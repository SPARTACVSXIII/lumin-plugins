#!/usr/bin/env python3
"""Yuanbao channel plugin: sign-token auth, then ConnMsg protobuf frames
(hand-encoded: varint + length-delimited only) over a binary websocket."""
import datetime
import hashlib
import hmac
import itertools
import json
import os
import secrets
import sys
import threading
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

API_DOMAIN = "https://bot.yuanbao.tencent.com"
SIGN_PATH = "/api/v5/robotLogic/sign-token"
WS_URL = "wss://bot-wss.yuanbao.tencent.com/wss/connection"
INSTANCE_ID = "17"
VERSION = "0.1.0"
BIZ_MODULE = "yuanbao_openclaw_proxy"
REQ, RSP, PUSH, PUSH_ACK = 0, 1, 2, 3
FATAL_CLOSE = {4012, 4013, 4014, 4018, 4019, 4021}

# ------------------------------------------------------------------ protobuf


def varint(n):
    if n < 0:
        n &= 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        if not n:
            out.append(b)
            return bytes(out)
        out.append(b | 0x80)


def f_varint(fn, n, always=False):
    return b"" if not n and not always else varint(fn << 3) + varint(int(n))


def f_bytes(fn, b, always=False):
    if isinstance(b, str):
        b = b.encode("utf-8")
    return b"" if not b and not always else varint((fn << 3) | 2) + varint(len(b)) + b


def read_varint(data, pos):
    shift = n = 0
    while True:
        b = data[pos]
        pos += 1
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n, pos
        shift += 7


def parse(data):
    """→ {field: [values]} (ints for varints, bytes otherwise)."""
    out, pos = {}, 0
    while pos < len(data):
        tag, pos = read_varint(data, pos)
        fn, wt = tag >> 3, tag & 7
        if wt == 0:
            v, pos = read_varint(data, pos)
        elif wt == 2:
            n, pos = read_varint(data, pos)
            v, pos = data[pos:pos + n], pos + n
        elif wt == 1:
            v, pos = data[pos:pos + 8], pos + 8
        elif wt == 5:
            v, pos = data[pos:pos + 4], pos + 4
        else:
            raise ValueError("bad wire type %d" % wt)
        out.setdefault(fn, []).append(v)
    return out


def get_s(f, n):
    v = f.get(n)
    return v[0].decode("utf-8", "replace") if v and isinstance(v[0], bytes) else ""


def get_i(f, n):
    v = f.get(n)
    return v[0] if v and isinstance(v[0], int) else 0


def head(cmd_type, cmd, seq, msg_id, module, need_ack=False):
    return (f_varint(1, cmd_type) + f_bytes(2, cmd) + f_varint(3, seq) + f_bytes(4, msg_id)
            + f_bytes(5, module) + f_varint(6, 1 if need_ack else 0))


def conn_msg(h, data=b""):
    return f_bytes(1, h, always=True) + f_bytes(2, data)


def auth_bind_req(uid, source, token, route_env=""):
    auth = f_bytes(1, uid) + f_bytes(2, source or "bot") + f_bytes(3, token)
    dev = (f_bytes(1, VERSION) + f_bytes(2, sys.platform) + f_bytes(10, INSTANCE_ID, True)
           + f_bytes(24, VERSION))
    return f_bytes(1, "ybBot", True) + f_bytes(2, auth) + f_bytes(3, dev) + f_bytes(5, route_env)


def text_elem(text):
    return f_bytes(1, "TIMTextElem") + f_bytes(2, f_bytes(1, text))


def c2c_req(msg_id, to, frm, text):
    return (f_bytes(1, msg_id) + f_bytes(2, to, True) + f_bytes(3, frm)
            + f_varint(4, secrets.randbits(31)) + f_bytes(5, text_elem(text)))


def group_req(msg_id, group, frm, text, ref=""):
    return (f_bytes(1, msg_id) + f_bytes(2, group, True) + f_bytes(3, frm)
            + f_bytes(5, str(secrets.randbits(31))) + f_bytes(6, text_elem(text)) + f_bytes(7, ref))


def parse_inbound(data):
    """InboundMessagePush (protobuf or JSON) → (sender, chat, text, msg_id) or None."""
    try:
        j = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        j = None
    if isinstance(j, dict):
        cmd, frm, group = j.get("callback_command", ""), j.get("from_account", ""), j.get("group_code", "")
        mid = j.get("msg_id") or j.get("msg_key")
        parts = [(e.get("msg_content") or {}).get("text", "") for e in j.get("msg_body") or []
                 if e.get("msg_type") == "TIMTextElem"]
    else:
        f = parse(data)
        cmd, frm, group = get_s(f, 1), get_s(f, 2), get_s(f, 6)
        mid = get_s(f, 12) or get_s(f, 11)
        parts = []
        for el in f.get(13, []):
            e = parse(el)
            if get_s(e, 1) == "TIMTextElem" and e.get(2):
                parts.append(get_s(parse(e[2][0]), 1))
    if "Recall" in cmd or "WithDraw" in cmd:
        return None
    text = "".join(parts).strip()
    if not text or not frm:
        return None
    chat = ("group:" + group) if group else ("c2c:" + frm)
    return frm, chat, text, mid or None


def beijing_now():
    tz = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(tz).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def sign_body(app_key, secret, nonce=None, ts=None):
    nonce = nonce or secrets.token_hex(16)
    ts = ts or beijing_now()
    s = hmac.new(secret.encode(), (nonce + ts + app_key + secret).encode(), hashlib.sha256).hexdigest()
    return {"app_key": app_key, "nonce": nonce, "signature": s, "timestamp": ts}


class Yuanbao(ac.Channel):
    name = "yuanbao"
    max_len = 4000
    format = "markdown"

    def __init__(self):
        self.seq = itertools.count(1)
        self.ws = None
        self.bot_id = ""
        self.stop_ev = threading.Event()

    def start(self):
        self.app_key = ac.env("YUANBAO_APP_ID", required=True)
        self.secret = ac.env("YUANBAO_APP_SECRET", required=True)
        self.bot_id = ac.env("YUANBAO_BOT_ID", "")
        self.ws_url = ac.env("YUANBAO_WS_URL", WS_URL)
        self.api = ac.env("YUANBAO_API_DOMAIN", API_DOMAIN).rstrip("/")
        ac.start_thread(ac.reconnect_loop, self.connect_once, self.stop_ev, "yuanbao")

    def sign_token(self):
        hdr = {"X-AppVersion": VERSION, "X-OperationSystem": sys.platform,
               "X-Instance-Id": INSTANCE_ID, "X-Bot-Version": VERSION}
        for _ in range(3):
            r = ac.http_json("POST", self.api + SIGN_PATH, sign_body(self.app_key, self.secret), hdr)
            if r.get("code") == 0:
                return r["data"]
            if r.get("code") != 10099:
                break
            time.sleep(1)
        raise RuntimeError("yuanbao sign-token failed: %s" % r)

    def _frame(self, cmd_type, cmd, msg_id, module, data=b""):
        return conn_msg(head(cmd_type, cmd, next(self.seq), msg_id, module), data)

    def _beat(self, ws):
        while not self.stop_ev.wait(30) and not ws.closed:
            try:
                ws.send_binary(self._frame(REQ, "ping", uuid.uuid4().hex, "conn_access"))
            except OSError:
                return

    def connect_once(self):
        d = self.sign_token()
        self.bot_id = d.get("bot_id") or self.bot_id
        ws = ac.WebSocket.connect(self.ws_url)
        self.ws = ws
        ws.send_binary(self._frame(REQ, "auth-bind", uuid.uuid4().hex, "conn_access",
                                   auth_bind_req(self.bot_id, d.get("source"), d["token"])))
        ac.start_thread(self._beat, ws)
        while True:
            op, data = ws.recv()
            if op == ac.OP_CLOSE:
                return
            self.handle(data)

    def handle(self, raw):
        f = parse(raw)
        h = parse(f[1][0]) if f.get(1) else {}
        data = f[2][0] if f.get(2) else b""
        ctype, cmd = get_i(h, 1), get_s(h, 2)
        if ctype == RSP and cmd == "auth-bind":
            r = parse(data)
            if get_i(r, 1) != 0:
                ac.log("yuanbao: auth-bind failed: %s" % get_s(r, 2), "error")
                self.ws.close()
            return
        if ctype != PUSH:
            return
        if get_i(h, 6):
            self.ws.send_binary(conn_msg(head(PUSH_ACK, cmd, next(self.seq), get_s(h, 4), get_s(h, 5))))
        p = parse_inbound(data)
        if p:
            ac.emit_inbound(p[0], p[1], p[2], message_id=p[3])

    def send(self, target, text, thread=None):
        if not self.ws or self.ws.closed:
            raise ac.RpcError(-32000, "yuanbao: not connected")
        kind, _, ident = target.partition(":")
        mid = uuid.uuid4().hex
        if kind == "c2c":
            body, cmd = c2c_req(mid, ident, self.bot_id, text), "send_c2c_message"
        elif kind == "group":
            body, cmd = group_req(mid, ident, self.bot_id, text), "send_group_message"
        else:
            raise ac.RpcError(-32602, "yuanbao: bad target %r" % target)
        self.ws.send_binary(self._frame(REQ, cmd, mid, BIZ_MODULE, body))
        return mid

    def stop(self):
        self.stop_ev.set()
        if self.ws:
            self.ws.close()


if __name__ == "__main__":
    ac.run(Yuanbao())
