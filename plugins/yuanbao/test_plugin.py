import hashlib
import hmac
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plugin  # noqa: E402
from plugin import f_bytes, f_varint, parse, get_s, get_i  # noqa: E402


class FakeWS:
    closed = False

    def __init__(self):
        self.sent = []

    def send_binary(self, b):
        self.sent.append(b)

    def close(self):
        self.closed = True


class YuanbaoTest(unittest.TestCase):
    def test_varint(self):
        self.assertEqual(plugin.varint(300), b"\xac\x02")
        self.assertEqual(plugin.read_varint(b"\xac\x02", 0), (300, 2))
        self.assertEqual(len(plugin.varint(-1)), 10)
        self.assertEqual(f_bytes(2, "hi"), b"\x12\x02hi")
        self.assertEqual(f_varint(1, 0), b"")
        self.assertEqual(f_bytes(1, "", always=True), b"\x0a\x00")

    def test_sign(self):
        b = plugin.sign_body("k", "s", nonce="n", ts="t")
        self.assertEqual(b["signature"], hmac.new(b"s", b"ntks", hashlib.sha256).hexdigest())

    def test_auth_bind_roundtrip(self):
        r = parse(plugin.auth_bind_req("bot", "", "tok"))
        self.assertEqual(get_s(r, 1), "ybBot")
        a = parse(r[2][0])
        self.assertEqual((get_s(a, 1), get_s(a, 2), get_s(a, 3)), ("bot", "bot", "tok"))
        self.assertEqual(get_s(parse(r[3][0]), 10), "17")

    def test_inbound_proto_and_json(self):
        el = f_bytes(1, "TIMTextElem") + f_bytes(2, f_bytes(1, "hello"))
        push = f_bytes(1, "C2C.CallbackAfterSendMsg") + f_bytes(2, "u1") + f_bytes(12, "m1") + f_bytes(13, el)
        self.assertEqual(plugin.parse_inbound(push), ("u1", "c2c:u1", "hello", "m1"))
        js = b'{"from_account":"u","group_code":"g","msg_id":"x","msg_body":[{"msg_type":"TIMTextElem","msg_content":{"text":"hey"}}]}'
        self.assertEqual(plugin.parse_inbound(js), ("u", "group:g", "hey", "x"))
        self.assertIsNone(plugin.parse_inbound(f_bytes(1, "Group.CallbackAfterRecallMsg") + f_bytes(2, "u")))

    def test_push_ack_emit_and_send(self):
        ch = plugin.Yuanbao()
        ch.ws, ch.bot_id = FakeWS(), "bot"
        el = f_bytes(1, "TIMTextElem") + f_bytes(2, f_bytes(1, "hi"))
        data = f_bytes(2, "u1") + f_bytes(6, "g1") + f_bytes(13, el)
        h = plugin.head(plugin.PUSH, "inbound_message", 5, "pm", "mod", need_ack=True)
        with mock.patch.object(plugin.ac, "emit_inbound") as em:
            ch.handle(plugin.conn_msg(h, data))
        em.assert_called_once_with("u1", "group:g1", "hi", message_id=None)
        ack = parse(parse(ch.ws.sent[0])[1][0])
        self.assertEqual((get_i(ack, 1), get_s(ack, 4)), (plugin.PUSH_ACK, "pm"))
        ch.send("c2c:u1", "yo")
        f = parse(ch.ws.sent[1])
        hd = parse(f[1][0])
        self.assertEqual((get_s(hd, 2), get_s(hd, 5)), ("send_c2c_message", plugin.BIZ_MODULE))
        body = parse(f[2][0])
        self.assertEqual((get_s(body, 2), get_s(body, 3)), ("u1", "bot"))
        txt = parse(parse(body[5][0])[2][0])
        self.assertEqual(get_s(txt, 1), "yo")
        with self.assertRaises(plugin.ac.RpcError):
            ch.send("bad", "x")

    def test_auth_fail_closes(self):
        ch = plugin.Yuanbao()
        ch.ws = FakeWS()
        ch.handle(plugin.conn_msg(plugin.head(plugin.RSP, "auth-bind", 1, "a", "conn_access"),
                                  f_varint(1, 41) + f_bytes(2, "bad")))
        self.assertTrue(ch.ws.closed)


if __name__ == "__main__":
    unittest.main()
