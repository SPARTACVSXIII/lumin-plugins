import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plugin  # noqa: E402

MSG = {"id": "m2", "channel_id": "ch1", "author_id": "u1", "thread_root_id": "m1", "body": "hi"}


class ClickClackTest(unittest.TestCase):
    def setUp(self):
        self.ch = plugin.ClickClack()
        self.ch.base, self.ch.token, self.ch.workspace, self.ch.bot_id = "https://cc.example", "T", "w1", "bot"

    def test_targets(self):
        self.assertEqual(plugin.parse_target("channel:c"), ("channel", "c"))
        self.assertEqual(plugin.parse_target("dm:d"), ("dm", "d"))
        self.assertEqual(plugin.parse_target("general"), ("channel", "general"))
        with self.assertRaises(plugin.ac.RpcError):
            plugin.parse_target("foo:bar")
        self.assertEqual(plugin.message_path("thread", "m 1"), "/api/messages/m%201/thread/replies")

    def test_parse(self):
        self.assertEqual(plugin.parse_message(MSG, "bot"), ("u1", "channel:ch1", "hi", "m2", "m1"))
        self.assertEqual(plugin.parse_message(dict(MSG, thread_root_id="m2", channel_id=None,
                                                   direct_conversation_id="d"))[1:5],
                         ("dm:d", "hi", "m2", None))
        self.assertIsNone(plugin.parse_message(dict(MSG, author_id="bot"), "bot"))
        self.assertIsNone(plugin.parse_message(dict(MSG, kind="agent_progress")))

    def test_poll(self):
        events = {"events": [{"cursor": "c1", "type": "message.created", "payload": {"message_id": "m2"}},
                             {"cursor": "c2", "type": "channel.updated", "payload": {}}]}

        def fake(method, url, body=None, headers=None):
            self.assertEqual(headers["Authorization"], "Bearer T")
            return events if "realtime" in url else {"message": MSG}
        with mock.patch.object(plugin.ac, "http_json", side_effect=fake) as hj, \
                mock.patch.object(plugin.ac, "emit_inbound") as em:
            self.ch.poll_once()
        self.assertIn("workspace_id=w1", hj.call_args_list[0][0][1])
        self.assertEqual(hj.call_args_list[1][0][1], "https://cc.example/api/messages/m2")
        em.assert_called_once_with("u1", "channel:ch1", "hi", message_id="m2", thread="m1")
        self.assertEqual(self.ch.cursor, "c2")

    def test_send(self):
        with mock.patch.object(plugin.ac, "http_json", return_value={"message": {"id": "s"}}) as hj:
            self.assertEqual(self.ch.send("dm:d1", "yo"), "s")
            self.assertEqual(hj.call_args[0][:3], ("POST", "https://cc.example/api/dms/d1/messages", {"body": "yo"}))
            self.ch.send("channel:c", "yo", thread="r")
            self.assertEqual(hj.call_args[0][1], "https://cc.example/api/messages/r/thread/replies")
        with mock.patch.object(plugin.ac, "http_json", return_value={}):
            with self.assertRaises(plugin.ac.RpcError):
                self.ch.send("c", "x")


if __name__ == "__main__":
    unittest.main()
