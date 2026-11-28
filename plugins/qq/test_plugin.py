import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plugin  # noqa: E402


class FakeWS:
    closed = False

    def __init__(self):
        self.sent = []

    def send_text(self, t):
        self.sent.append(json.loads(t))

    def close(self):
        self.closed = True


class QQTest(unittest.TestCase):
    def test_parse(self):
        p = plugin.parse_dispatch("GROUP_AT_MESSAGE_CREATE",
                                  {"id": "m", "content": "<@!123> hi", "group_openid": "g",
                                   "author": {"member_openid": "u"}})
        self.assertEqual(p, ("u", "group:g", "hi", "m"))
        p = plugin.parse_dispatch("C2C_MESSAGE_CREATE",
                                  {"id": "m2", "content": "yo", "author": {"user_openid": "o"}})
        self.assertEqual(p, ("o", "c2c:o", "yo", "m2"))
        self.assertIsNone(plugin.parse_dispatch("READY", {"content": "x"}))

    def test_reply_request(self):
        path, body = plugin.reply_request("group:g", "hey", "m")
        self.assertEqual(path, "/v2/groups/g/messages")
        self.assertEqual((body["msg_type"], body["msg_id"], body["content"]), (0, "m", "hey"))
        self.assertTrue(0 <= body["msg_seq"] < 65536)
        path, body = plugin.reply_request("channel:c", "x", None)
        self.assertEqual(path, "/channels/c/messages")
        self.assertNotIn("msg_id", body)
        with self.assertRaises(plugin.ac.RpcError):
            plugin.reply_request("bogus", "x", None)

    def test_hello_identify_dispatch_send(self):
        ch = plugin.QQ()
        ch.ws, ch.token, ch.expires = FakeWS(), "T", 1e12
        with mock.patch.object(plugin.ac, "start_thread"):
            ch.handle_frame({"op": 10, "d": {"heartbeat_interval": 1000}})
        self.assertEqual(ch.ws.sent[0]["op"], 2)
        self.assertEqual(ch.ws.sent[0]["d"]["token"], "QQBot T")
        ch.handle_frame({"op": 0, "s": 3, "t": "READY", "d": {"session_id": "S"}})
        self.assertEqual((ch.session, ch.seq), ("S", 3))
        with mock.patch.object(plugin.ac, "emit_inbound") as em:
            ch.handle_frame({"op": 0, "s": 4, "t": "C2C_MESSAGE_CREATE",
                             "d": {"id": "m", "content": "hi", "author": {"user_openid": "o"}}})
        em.assert_called_once_with("o", "c2c:o", "hi", message_id="m")
        with mock.patch.object(plugin.ac, "http_json", return_value={"id": "r"}) as hj:
            self.assertEqual(ch.send("c2c:o", "back"), "r")
        a = hj.call_args[0]
        self.assertEqual(a[1], plugin.API + "/v2/users/o/messages")
        self.assertEqual(a[2]["msg_id"], "m")
        self.assertEqual(a[3]["Authorization"], "QQBot T")


if __name__ == "__main__":
    unittest.main()
