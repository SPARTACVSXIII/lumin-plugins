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


def item(info, d, text):
    return {"chatInfo": info, "chatItem": {"chatDir": d, "content": {
        "type": "rcvMsgContent", "msgContent": {"type": "text", "text": text}}}}


class SimplexTest(unittest.TestCase):
    def test_parse(self):
        ev = {"resp": {"type": "newChatItems", "chatItems": [
            item({"type": "direct", "contact": {"contactId": 7}}, {"type": "directRcv"}, "hi"),
            item({"type": "group", "groupInfo": {"groupId": 3}},
                 {"type": "groupRcv", "groupMember": {"memberId": "mm"}}, "yo"),
            item({"type": "direct", "contact": {"contactId": 7}}, {"type": "directSnd"}, "mine")]}}
        msgs, acc = plugin.parse_event(ev)
        self.assertEqual(msgs, [("7", "@7", "hi"), ("mm", "#3", "yo")])
        self.assertIsNone(acc)
        _, acc = plugin.parse_event({"type": "contactRequest",
                                     "contactRequest": {"contactRequestId": 9}})
        self.assertEqual(acc, "/accept 9")

    def test_send(self):
        ch = plugin.SimpleX()
        ch.ws = FakeWS()
        ch.send("@7", "hello")
        cmd = ch.ws.sent[0]["cmd"]
        self.assertTrue(cmd.startswith("/_send @7 json "))
        self.assertEqual(json.loads(cmd.split(" json ", 1)[1])[0]["msgContent"]["text"], "hello")
        self.assertIn("corrId", ch.ws.sent[0])
        with self.assertRaises(plugin.ac.RpcError):
            ch.send("bob", "x")

    def test_handle_accepts_and_emits(self):
        ch = plugin.SimpleX()
        ch.ws, ch.accept = FakeWS(), True
        ch.handle({"type": "contactRequest", "contactRequest": {"contactRequestId": 1}})
        self.assertEqual(ch.ws.sent[0]["cmd"], "/accept 1")
        with mock.patch.object(plugin.ac, "emit_inbound") as em:
            ch.handle({"type": "newChatItem", "chatItem": item(
                {"type": "direct", "contact": {"contactId": 2}}, {"type": "directRcv"}, "x")})
        em.assert_called_once_with("2", "@2", "x")


if __name__ == "__main__":
    unittest.main()
