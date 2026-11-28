#!/usr/bin/env python3
"""QQ Bot channel plugin: gateway websocket inbound, v2 REST replies."""
import json
import os
import random
import re
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

TOKEN_URL = "https://bots.qq.com/app/getAppAccessToken"
API = "https://api.sgroup.qq.com"
INTENTS = (1 << 25) | (1 << 30) | (1 << 12)


def identify(token):
    return {"op": 2, "d": {"token": "QQBot %s" % token, "intents": INTENTS, "shard": [0, 1],
                           "properties": {"$os": sys.platform, "$browser": "lumin",
                                          "$device": "lumin"}}}


def parse_dispatch(t, d):
    """Dispatch event → (sender, chat, text, msg_id) or None. Chat ids carry a
    kind prefix (`c2c:`, `group:`, `channel:`, `dm:`) used for routing replies."""
    a = d.get("author") or {}
    text = re.sub(r"<@!?\w+>", "", d.get("content") or "").strip()
    if not text:
        return None
    if t == "C2C_MESSAGE_CREATE":
        u = a.get("user_openid", "")
        return u, "c2c:" + u, text, d.get("id")
    if t == "GROUP_AT_MESSAGE_CREATE":
        return a.get("member_openid", ""), "group:" + d.get("group_openid", ""), text, d.get("id")
    if t in ("AT_MESSAGE_CREATE", "GUILD_AT_MESSAGE_CREATE"):
        return a.get("id", ""), "channel:" + d.get("channel_id", ""), text, d.get("id")
    if t == "DIRECT_MESSAGE_CREATE":
        return a.get("id", ""), "dm:" + d.get("guild_id", ""), text, d.get("id")
    return None


def msg_seq():
    return ((int(time.time()) % 100000000) ^ random.getrandbits(16)) % 65536


def reply_request(target, text, msg_id):
    """(path, body) for a reply to `target`."""
    kind, _, ident = target.partition(":")
    paths = {"c2c": "/v2/users/%s/messages", "group": "/v2/groups/%s/messages",
             "channel": "/channels/%s/messages", "dm": "/dms/%s/messages"}
    if kind not in paths:
        raise ac.RpcError(-32602, "qq: bad target %r" % target)
    body = {"content": text}
    if kind in ("c2c", "group"):
        body.update({"msg_type": 0, "msg_seq": msg_seq()})
    if msg_id:
        body["msg_id"] = msg_id
    return paths[kind] % ident, body


class QQ(ac.Channel):
    name = "qq"
    max_len = 4000
    format = "plain"

    def __init__(self):
        self.last = {}  # chat -> last inbound msg id (passive reply)
        self.seq = None
        self.session = None
        self.token = None
        self.expires = 0
        self.ws = None
        self.stop_ev = threading.Event()

    def start(self):
        self.app_id = ac.env("QQ_APP_ID", required=True)
        self.secret = ac.env("QQ_CLIENT_SECRET", required=True)
        ac.start_thread(ac.reconnect_loop, self.connect_once, self.stop_ev, "qq")

    def access_token(self):
        if not self.token or time.time() > self.expires - 60:
            r = ac.http_json("POST", TOKEN_URL, {"appId": self.app_id, "clientSecret": self.secret})
            self.token = r["access_token"]
            self.expires = time.time() + int(r.get("expires_in", 7200))
        return self.token

    def auth(self):
        return {"Authorization": "QQBot %s" % self.access_token()}

    def _beat(self, ws, interval):
        while not self.stop_ev.wait(interval) and not ws.closed:
            try:
                ws.send_text(json.dumps({"op": 1, "d": self.seq}))
            except OSError:
                return

    def connect_once(self):
        url = ac.http_json("GET", API + "/gateway", headers=self.auth())["url"]
        ws = ac.WebSocket.connect(url)
        self.ws = ws
        while True:
            raw = ws.recv_text()
            if raw is None:
                return
            self.handle_frame(json.loads(raw))

    def handle_frame(self, f):
        if isinstance(f.get("s"), int):
            self.seq = f["s"]
        op = f.get("op")
        if op == 10:
            interval = (f.get("d") or {}).get("heartbeat_interval", 41250) / 1000.0 * 0.8
            if self.session:
                self.ws.send_text(json.dumps({"op": 6, "d": {
                    "token": "QQBot %s" % self.access_token(),
                    "session_id": self.session, "seq": self.seq}}))
            else:
                self.ws.send_text(json.dumps(identify(self.access_token())))
            ac.start_thread(self._beat, self.ws, interval)
        elif op in (7, 9):
            if op == 9 and not f.get("d"):
                self.session = None
            self.ws.close()
        elif op == 0:
            t, d = f.get("t"), f.get("d") or {}
            if t == "READY":
                self.session = d.get("session_id")
                return
            p = parse_dispatch(t, d)
            if p:
                self.last[p[1]] = p[3]
                ac.emit_inbound(p[0], p[1], p[2], message_id=p[3])

    def send(self, target, text, thread=None):
        path, body = reply_request(target, text, self.last.get(target))
        r = ac.http_json("POST", API + path, body, self.auth())
        return r.get("id") if isinstance(r, dict) else None

    def stop(self):
        self.stop_ev.set()
        if self.ws:
            self.ws.close()


if __name__ == "__main__":
    ac.run(QQ())
