import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin  # noqa: E402


class TargetTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(plugin.parse_target("group:g1"), ("g1", True))
        self.assertEqual(plugin.parse_target("user:u1"), ("u1", False))
        self.assertEqual(plugin.parse_target("u2"), ("u2", False))
        with self.assertRaises(plugin.ac.RpcError):
            plugin.parse_target("chan:x")

    def test_no_node(self):
        with mock.patch.dict(os.environ, {"ZALOUSER_NODE": ""}), \
                mock.patch.object(plugin.shutil, "which", return_value=None):
            with self.assertRaises(plugin.ac.RpcError) as cm:
                plugin.ZaloUser().start()
        self.assertIn("Node.js", cm.exception.message)

    def test_handle_line(self):
        events = []
        sc = plugin.Sidecar.__new__(plugin.Sidecar)
        sc.on_event, sc.pending, sc.fatal = events.append, {}, None
        sc.lock, sc.ready = plugin.threading.Lock(), plugin.threading.Event()
        sc.handle_line('{"type":"message","sender":"a","chat":"user:a","text":"t"}\n')
        sc.handle_line("not json")
        sc.handle_line('{"type":"fatal","error":"login failed"}')
        self.assertEqual(events[0]["text"], "t")
        self.assertEqual(sc.fatal, "login failed")
        with self.assertRaises(plugin.ac.RpcError):
            sc.wait_ready(0.1)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class SidecarTest(unittest.TestCase):
    """Runs the real sidecar.mjs against mock_zca.mjs (zca-js test double)."""

    def start(self, cookie):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        creds = os.path.join(d, "c.json")
        with open(creds, "w") as f:
            json.dump({"imei": "i", "cookie": cookie, "userAgent": "ua"}, f)
        env = dict(os.environ, ZALOUSER_CREDENTIALS=creds,
                   ZALOUSER_ZCA_MODULE="file://" + os.path.join(HERE, "mock_zca.mjs"))
        self.events = []
        sc = plugin.Sidecar([shutil.which("node"), os.path.join(HERE, "sidecar.mjs")], env, self.events.append)
        self.addCleanup(sc.close)
        return sc

    def test_bridge(self):
        sc = self.start("good")
        sc.wait_ready(20)
        deadline = time.time() + 10
        while len(self.events) < 2 and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.events, [
            {"type": "message", "sender": "42", "chat": "user:42", "text": "hello", "id": "m1"},
            {"type": "message", "sender": "43", "chat": "group:g9", "text": "in group", "id": "m3"},
        ])
        self.assertEqual(sc.call("send", thread="g9", group=True, text="hi"), "sent:g9:1:hi")
        with self.assertRaises(plugin.ac.RpcError) as cm:
            sc.call("send", thread="boom", group=False, text="x")
        self.assertIn("send failed", cm.exception.message)

    def test_login_failure(self):
        sc = self.start("bad")
        with self.assertRaises(plugin.ac.RpcError) as cm:
            sc.wait_ready(20)
        self.assertIn("bad cookie", cm.exception.message)


if __name__ == "__main__":
    unittest.main()
