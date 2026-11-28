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


def cb(body, rid="r1"):
    return {"cmd": "aibot_msg_callback", "headers": {"req_id": rid}, "body": body}


class WeComTest(unittest.TestCase):
    def test_subscribe(self):
        f = plugin.subscribe_frame("b", "s")
        self.assertEqual(f["cmd"], "aibot_subscribe")
        self.assertEqual(f["body"]["bot_id"], "b")
        self.assertTrue(f["headers"]["req_id"].startswith("subscribe-"))

    def test_parse(self):
        p = plugin.parse_callback(cb({"msgid": "m", "from": {"userid": "u"}, "msgtype": "text",
                                      "text": {"content": "hi"}}))
        self.assertEqual(p, ("u", "u", "hi", "m", "r1"))
        mixed = {"msgtype": "mixed", "chatid": "g", "from": {"userid": "u"},
                 "mixed": {"msg_item": [{"msgtype": "text", "text": {"content": "a"}},
                                        {"msgtype": "image"}]}}
        self.assertEqual(plugin.parse_callback(cb(mixed))[1:3], ("g", "a"))
        self.assertIsNone(plugin.parse_callback({"cmd": "ping"}))

    def test_reply_and_proactive(self):
        ch = plugin.WeCom()
        ch.ws = FakeWS()
        with mock.patch.object(plugin.ac, "emit_inbound"):
            ch.handle_frame(cb({"msgid": "m", "chatid": "g", "from": {"userid": "u"},
                                "msgtype": "text", "text": {"content": "hi"}}, "rq"))
        ch.send("g", "yo")
        self.assertEqual(ch.ws.sent[-1]["cmd"], "aibot_respond_msg")
        self.assertEqual(ch.ws.sent[-1]["headers"]["req_id"], "rq")
        self.assertEqual(ch.ws.sent[-1]["body"]["markdown"]["content"], "yo")
        ch.send("dm-user", "x")
        self.assertEqual(ch.ws.sent[-1]["cmd"], "aibot_send_msg")
        self.assertEqual(ch.ws.sent[-1]["body"]["chatid"], "dm-user")

    def test_subscribe_failure_closes(self):
        ch = plugin.WeCom()
        ch.ws = FakeWS()
        ch.handle_frame({"headers": {"req_id": "s"}, "errcode": 40001}, "s")
        self.assertTrue(ch.ws.closed)


if __name__ == "__main__":
    unittest.main()
