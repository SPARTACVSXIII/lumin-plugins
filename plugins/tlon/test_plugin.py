import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plugin  # noqa: E402

ESSAY = {"author": "~zod", "sent": 1, "content": [{"inline": ["hi ", {"bold": ["there"]}]}]}


class TlonTest(unittest.TestCase):
    def test_da(self):
        # 2000-01-01 is ~2000.1.1 = 0x8000000d... (known @da prefix 170.141.184.4)
        self.assertTrue(plugin.scot_ud(plugin.da_from_unix_ms(946684800000)).startswith("170.141.184."))
        self.assertEqual(plugin.scot_ud(1234567), "1.234.567")
        self.assertEqual(plugin.da_from_unix_ms(1000) - plugin.da_from_unix_ms(0), 1 << 64)

    def test_parse_sse(self):
        self.assertEqual(plugin.parse_sse(["id: 4", 'data: {"a":1}']), (4, {"a": 1}))
        self.assertIsNone(plugin.parse_sse(["id: 4"]))

    def test_parse_dm_and_post(self):
        dm = {"whom": "~zod", "id": "~zod/170.1", "response": {"add": {"essay": ESSAY}}}
        self.assertEqual(plugin.parse_dm(dm, "bus"), ("~zod", "~zod", "hi there", "~zod/170.1"))
        self.assertIsNone(plugin.parse_dm(dm, "zod"))
        post = {"nest": "chat/~bus/room", "response": {"post": {"id": "170.2",
                "r-post": {"reply": {"id": "170.3", "r-reply": {"set": {"memo": ESSAY}}}}}}}
        self.assertEqual(plugin.parse_post(post, "bus"),
                         ("~zod", "chat/~bus/room", "hi there", "170.3", "170.2"))

    def test_pokes(self):
        p = plugin.dm_poke("bus", "zod", "yo", 1000)
        self.assertEqual((p["app"], p["mark"]), ("chat", "chat-dm-action"))
        self.assertEqual(p["json"]["ship"], "~zod")
        self.assertTrue(p["json"]["diff"]["id"].startswith("~bus/170.141."))
        memo = p["json"]["diff"]["delta"]["add"]["memo"]
        self.assertEqual(memo["content"], [{"inline": ["yo"]}])
        q = plugin.post_poke("bus", "chat/~bus/room", "yo", 5, thread="170.2")
        self.assertEqual(q["mark"], "channel-action-1")
        self.assertEqual(q["json"]["channel"]["action"]["post"]["reply"]["id"], "170.2")

    def test_send_formats_put(self):
        ch = plugin.Tlon()
        ch.url, ch.uid, ch.cookie, ch.ship = "https://s", "u1", "urbauth=x", "bus"
        with mock.patch.object(plugin.ac, "http_json") as hj:
            ch.send("~zod", "hello")
        a = hj.call_args[0]
        self.assertEqual((a[0], a[1]), ("PUT", "https://s/~/channel/u1"))
        self.assertEqual(a[2][0]["action"], "poke")
        self.assertEqual(a[2][0]["ship"], "bus")
        self.assertEqual(a[3], {"Cookie": "urbauth=x"})

    def test_handle(self):
        ch = plugin.Tlon()
        ch.ship = "bus"
        with mock.patch.object(plugin.ac, "emit_inbound") as em:
            ch.handle({"id": 2, "response": "diff", "json": {
                "whom": "~zod", "id": "i", "response": {"add": {"essay": ESSAY}}}})
        em.assert_called_once_with("~zod", "~zod", "hi there", message_id="i")
        self.assertEqual(ch.handle({"response": "quit"}), "quit")


if __name__ == "__main__":
    unittest.main()
