import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin  # noqa: E402

NODE = shutil.which("node")
HAVE_NOBLE = all(os.path.isfile(os.path.join(HERE, "node_modules", "@noble", p, "package.json"))
                 for p in plugin.NOBLE)
# Without node_modules the bridging tests run against the test-only mock module.
PROTOCOL_ENV = {} if HAVE_NOBLE else {"REEF_PROTOCOL_MODULE": "./mock_protocol.mjs"}
if not HAVE_NOBLE:
    print("reef: node_modules/@noble missing; using mock_protocol.mjs for bridging tests "
          "(run `npm install` for real crypto)", file=sys.stderr)


class TargetTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(plugin.parse_target("@bob"), "bob")
        self.assertEqual(plugin.parse_target("user:bob_2"), "bob_2")
        self.assertEqual(plugin.parse_target("bob"), "bob")
        for bad in ("", "@", "bob#1", "a/b", "-x"):
            with self.assertRaises(plugin.ac.RpcError):
                plugin.parse_target(bad)


class StartupTest(unittest.TestCase):
    def test_missing_node(self):
        with mock.patch.dict(os.environ, {"REEF_NODE": ""}), \
                mock.patch.object(plugin.shutil, "which", return_value=None):
            with self.assertRaises(plugin.ac.RpcError) as cm:
                plugin.Reef().start()
        self.assertIn("Node.js", cm.exception.message)

    def test_missing_deps(self):
        empty = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, empty)
        env = {k: v for k, v in os.environ.items() if k != "REEF_PROTOCOL_MODULE"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(plugin, "HERE", empty), \
                mock.patch.object(plugin, "find_node", return_value="node"):
            with self.assertRaises(plugin.ac.RpcError) as cm:
                plugin.Reef().start()
        self.assertIn("npm install", cm.exception.message)
        self.assertIn("@noble/curves", cm.exception.message)

    def test_handle_line(self):
        events = []
        sc = plugin.Sidecar.__new__(plugin.Sidecar)
        sc.on_event, sc.pending, sc.fatal = events.append, {}, None
        sc.ready = plugin.threading.Event()
        sc.lock = plugin.threading.Lock()
        sc.handle_line('{"type":"ready","self":"alice#1"}')
        self.assertTrue(sc.ready.is_set())
        sc.handle_line('{"type":"message","sender":"bob","id":"x","text":"hi"}')
        self.assertEqual(events[-1]["text"], "hi")


@unittest.skipUnless(NODE, "node not installed")
class CryptoRoundTripTest(unittest.TestCase):
    @unittest.skipUnless(HAVE_NOBLE, "@noble packages not installed: run `npm install` in plugins/reef")
    def test_node_crypto(self):
        r = subprocess.run([NODE, "crypto_test.mjs"], cwd=HERE, capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("round trip ok", r.stdout)


@unittest.skipUnless(NODE, "node not installed")
class RelayTest(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data)
        env = dict(os.environ, MOCK_IDENTITY=os.path.join(self.data, "identity.json"), **PROTOCOL_ENV)
        self.relay = subprocess.Popen([NODE, "mock_relay.mjs"], cwd=HERE, env=env,
                                      stdout=subprocess.PIPE, text=True)
        self.addCleanup(self._kill_relay)
        self.base = "http://127.0.0.1:%d" % json.loads(self.relay.stdout.readline())["port"]
        self.inbound, self.logs = [], []
        patches = [
            mock.patch.dict(os.environ, dict(
                REEF_RELAY_URL=self.base, REEF_HANDLE="alice", REEF_KEY_EPOCH="1",
                LUMIN_PLUGIN_DATA=self.data, REEF_POLL_MS="150", REEF_WS="0", **PROTOCOL_ENV)),
            mock.patch.object(plugin.ac, "emit_inbound",
                              side_effect=lambda *a, **k: self.inbound.append((a, k))),
            mock.patch.object(plugin.ac, "log", side_effect=lambda m, level="info": self.logs.append(m)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.ch = plugin.Reef()
        self.ch.start()
        self.addCleanup(self.ch.stop)

    def _kill_relay(self):
        self.relay.kill()
        self.relay.wait()
        self.relay.stdout.close()

    def ctl(self, path, body=None):
        req = urllib.request.Request(self.base + path, data=json.dumps(body or {}).encode(),
                                     method="POST", headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def wait_for(self, pred, secs=10):
        end = time.time() + secs
        while time.time() < end:
            if pred():
                return True
            time.sleep(0.05)
        return False

    def test_identity_file_is_private(self):
        mode = stat.S_IMODE(os.stat(os.path.join(self.data, "identity.json")).st_mode)
        self.assertEqual(mode, 0o600)

    def test_inbound_decrypt_verify_and_ack(self):
        mid = self.ctl("/test/inject", {"text": "hello alice"})["id"]
        self.assertTrue(self.wait_for(lambda: self.inbound), self.logs)
        args, kw = self.inbound[0]
        self.assertEqual(args[:3], ("bob", "bob", "hello alice"))
        self.assertEqual(kw["message_id"], mid)
        self.assertTrue(self.wait_for(lambda: self.ctl("/test/sent")["acks"]))
        ack = self.ctl("/test/sent")["acks"][0]
        self.assertEqual((ack["id"], ack["status"], ack["valid"]), (mid, "accepted", True))

    def test_outbound_encrypt_and_sign(self):
        res = self.ch.send("@bob", "hi bob")
        self.assertEqual(res["status"], "queued")
        opened = self.ctl("/test/sent")["opened"]
        self.assertEqual(opened, [{"ok": True, "text": "hi bob", "from": "alice#1", "to": "bob#1"}])

    def test_send_to_unknown_peer_fails(self):
        with self.assertRaises(plugin.ac.RpcError):
            self.ch.send("@carol", "nope")

    def test_tampered_messages_rejected(self):
        self.ctl("/test/inject", {"text": "evil", "tamper": "ct"})
        self.ctl("/test/inject", {"text": "evil2", "tamper": "ts"})
        self.ctl("/test/inject", {"text": "good"})
        self.assertTrue(self.wait_for(lambda: self.inbound), self.logs)
        time.sleep(0.4)
        self.assertEqual([a[2] for a, _ in self.inbound], ["good"])
        rejected = [m for m in self.logs if "dropped message" in m]
        self.assertEqual(len(rejected), 2, self.logs)
        self.assertTrue(all("bad_signature" in m for m in rejected), rejected)


if __name__ == "__main__":
    unittest.main()
