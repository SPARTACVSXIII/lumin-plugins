import os
import shutil
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import plugin  # noqa: E402


class UnitTest(unittest.TestCase):
    def test_target(self):
        self.assertEqual(plugin.parse_target(" +15550001 "), "+15550001")
        with self.assertRaises(plugin.ac.RpcError):
            plugin.parse_target("")

    def test_no_node(self):
        with mock.patch.dict(os.environ, {"PHOTON_NODE": ""}), \
                mock.patch.object(plugin.shutil, "which", return_value=None):
            with self.assertRaises(plugin.ac.RpcError) as cm:
                plugin.Photon().start()
        self.assertIn("Node.js", cm.exception.message)

    def test_send_formatting(self):
        ch = plugin.Photon()
        ch.sidecar = mock.Mock()
        ch.sidecar.call.return_value = "id1"
        self.assertEqual(ch.send("chat1", "hi"), "id1")
        ch.sidecar.call.assert_called_once_with("send", space="chat1", text="hi")

    def test_inbound_event(self):
        with mock.patch.object(plugin.ac, "emit_inbound") as em:
            plugin.on_event({"type": "message", "sender": "s", "chat": "c", "text": "t", "id": "i"})
        em.assert_called_once_with("s", "c", "t", message_id="i")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class SidecarTest(unittest.TestCase):
    """Runs the real sidecar.mjs against mock_spectrum.mjs (spectrum-ts test double)."""

    def start(self, secret):
        mod = "file://" + os.path.join(HERE, "mock_spectrum.mjs")
        env = dict(os.environ, PHOTON_PROJECT_ID="p", PHOTON_PROJECT_SECRET=secret,
                   PHOTON_SPECTRUM_MODULE=mod, PHOTON_IMESSAGE_MODULE=mod)
        self.events = []
        sc = plugin.Sidecar([shutil.which("node"), os.path.join(HERE, "sidecar.mjs")], env, self.events.append)
        self.addCleanup(sc.close)
        return sc

    def test_bridge(self):
        sc = self.start("good")
        sc.wait_ready(20)
        deadline = time.time() + 10
        while not self.events and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        self.assertEqual(self.events, [{"type": "message", "sender": "+15550001", "chat": "chat1",
                                        "text": "hello", "id": "m1"}])
        self.assertEqual(sc.call("send", space="chat1", text="yo"), "out:chat1:yo")
        self.assertEqual(sc.call("send", space="+15559999", text="dm"), "out:dm:+15559999:dm")
        with self.assertRaises(plugin.ac.RpcError) as cm:
            sc.call("send", space="boom", text="x")
        self.assertIn("send failed", cm.exception.message)

    def test_auth_failure(self):
        with self.assertRaises(plugin.ac.RpcError) as cm:
            self.start("bad").wait_ready(20)
        self.assertIn("unauthorized", cm.exception.message)


if __name__ == "__main__":
    unittest.main()
