import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plugin  # noqa: E402


class WeixinTest(unittest.TestCase):
    def setUp(self):
        self.ch = plugin.Weixin()
        self.ch.token, self.ch.account, self.ch.base = "tok", "bot", "https://x"

    def test_headers(self):
        h = plugin.headers("tok", b"abc")
        self.assertEqual(h["Authorization"], "Bearer tok")
        self.assertEqual(h["AuthorizationType"], "ilink_bot_token")
        self.assertEqual(h["Content-Length"], "3")

    def test_parse(self):
        m = {"from_user_id": "u", "message_id": 5, "context_token": "c",
             "item_list": [{"type": 1, "text_item": {"text": "hi"}}, {"type": 2}]}
        self.assertEqual(plugin.parse_msg(m, "bot"), ("u", "u", "hi", 5, "c"))
        self.assertIsNone(plugin.parse_msg(dict(m, from_user_id="bot"), "bot"))

    def test_poll_and_send(self):
        upd = {"ret": 0, "get_updates_buf": "cur", "msgs": [
            {"from_user_id": "u", "message_id": "m", "context_token": "ctx",
             "item_list": [{"type": 1, "text_item": {"text": "hey"}}]}]}
        with mock.patch.object(plugin.ac, "http_json", return_value=upd), \
                mock.patch.object(plugin.ac, "emit_inbound") as em:
            self.ch.poll_once()
        em.assert_called_once_with("u", "u", "hey", message_id="m")
        self.assertEqual(self.ch.cursor, "cur")
        with mock.patch.object(plugin.ac, "http_json", return_value={"ret": 0}) as hj:
            self.ch.send("u", "reply")
        url, body = hj.call_args[0][1], json.loads(hj.call_args[0][2])
        self.assertEqual(url, "https://x/ilink/bot/sendmessage")
        self.assertEqual(body["msg"]["context_token"], "ctx")
        self.assertEqual(body["msg"]["item_list"][0]["text_item"]["text"], "reply")
        self.assertEqual(body["base_info"]["channel_version"], "2.2.0")

    def test_send_retries_without_token(self):
        self.ch.tokens["u"] = "old"
        with mock.patch.object(plugin.ac, "http_json", side_effect=[{"ret": -14}, {"ret": 0}]) as hj:
            self.ch.send("u", "x")
        self.assertNotIn("context_token", json.loads(hj.call_args[0][2])["msg"])


if __name__ == "__main__":
    unittest.main()
