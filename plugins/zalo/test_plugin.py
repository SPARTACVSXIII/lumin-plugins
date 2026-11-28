import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plugin  # noqa: E402

UPD = {"event_name": "message.text.received",
       "message": {"message_id": "m", "from": {"id": "u"}, "chat": {"id": "c", "chat_type": "PRIVATE"},
                   "date": 1, "text": "hi"}}


class ZaloTest(unittest.TestCase):
    def setUp(self):
        self.ch = plugin.Zalo()
        self.ch.token, self.ch.base = "T", plugin.API

    def test_parse(self):
        self.assertEqual(plugin.parse_update(UPD), ("u", "c", "hi", "m"))
        self.assertIsNone(plugin.parse_update({"event_name": "message.image.received"}))
        self.assertEqual(plugin.updates_of({"ok": True, "result": UPD}), [UPD])
        self.assertEqual(plugin.updates_of({"ok": False}), [])

    def test_poll(self):
        with mock.patch.object(plugin.ac, "http_json", return_value={"ok": True, "result": [UPD]}) as hj, \
                mock.patch.object(plugin.ac, "emit_inbound") as em:
            self.ch.poll_once()
        self.assertEqual(hj.call_args[0][1], "https://bot-api.zaloplatforms.com/botT/getUpdates")
        self.assertEqual(hj.call_args[0][2], {"timeout": "30"})
        em.assert_called_once_with("u", "c", "hi", message_id="m")

    def test_send(self):
        with mock.patch.object(plugin.ac, "http_json",
                               return_value={"ok": True, "result": {"message_id": "s"}}) as hj:
            self.assertEqual(self.ch.send("c", "yo"), "s")
        self.assertTrue(hj.call_args[0][1].endswith("/botT/sendMessage"))
        self.assertEqual(hj.call_args[0][2], {"chat_id": "c", "text": "yo"})
        with mock.patch.object(plugin.ac, "http_json", return_value={"ok": False}):
            with self.assertRaises(plugin.ac.RpcError):
                self.ch.send("c", "x")


if __name__ == "__main__":
    unittest.main()
