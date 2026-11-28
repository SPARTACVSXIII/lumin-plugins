import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plugin  # noqa: E402


class FakeWS:
    def __init__(self):
        self.sent = []

    def send_text(self, t):
        self.sent.append(json.loads(t))


class DingTalkTest(unittest.TestCase):
    def test_parse(self):
        d = json.dumps({"senderStaffId": "s1", "conversationId": "c1", "msgId": "m1",
                        "text": {"content": " hi "}, "sessionWebhook": "https://hook"})
        self.assertEqual(plugin.parse_message(d), ("s1", "c1", "hi", "m1", "https://hook"))
        self.assertIsNone(plugin.parse_message("{}"))

    def test_open_body(self):
        b = plugin.open_body("id", "sec")
        self.assertEqual(b["clientId"], "id")
        self.assertIn({"type": "CALLBACK", "topic": plugin.BOT_TOPIC}, b["subscriptions"])

    def test_frame_ack_inbound_and_send(self):
        ch = plugin.DingTalk()
        ch.ws = FakeWS()
        ch.handle_frame({"type": "SYSTEM", "headers": {"topic": "ping", "messageId": "p"}, "data": "x"})
        self.assertEqual(ch.ws.sent[0]["headers"]["messageId"], "p")
        data = json.dumps({"senderId": "u", "conversationId": "c", "msgId": "m",
                           "text": {"content": "yo"}, "sessionWebhook": "https://hook/x"})
        with mock.patch.object(plugin.ac, "emit_inbound") as em:
            ch.handle_frame({"type": "CALLBACK", "headers": {"topic": plugin.BOT_TOPIC, "messageId": "q"},
                             "data": data})
        em.assert_called_once_with("u", "c", "yo", message_id="m")
        self.assertEqual(ch.ws.sent[1]["code"], 200)
        with mock.patch.object(plugin.ac, "http_json", return_value={"errcode": 0}) as hj:
            ch.send("c", "**hello**")
        args = hj.call_args[0]
        self.assertEqual(args[1], "https://hook/x")
        self.assertEqual(args[2]["markdown"]["text"], "**hello**")
        with self.assertRaises(plugin.ac.RpcError):
            ch.send("unknown", "x")


if __name__ == "__main__":
    unittest.main()
