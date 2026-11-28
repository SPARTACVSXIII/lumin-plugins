#!/usr/bin/env python3
"""Weixin channel plugin: iLink bot API (getupdates long-poll + sendmessage)."""
import base64
import json
import os
import random
import socket
import sys
import threading
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

BASE = "https://ilinkai.weixin.qq.com"
BASE_INFO = {"channel_version": "2.2.0"}


def headers(token, body_bytes):
    uin = base64.b64encode(str(random.getrandbits(32)).encode()).decode()
    return {"Content-Type": "application/json", "AuthorizationType": "ilink_bot_token",
            "Content-Length": str(len(body_bytes)), "X-WECHAT-UIN": uin,
            "iLink-App-Id": "bot", "iLink-App-ClientVersion": "131584",
            "Authorization": "Bearer %s" % token}


def encode(body):
    b = dict(body)
    b["base_info"] = BASE_INFO
    return json.dumps(b, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def parse_msg(m, account):
    """One getupdates entry → (sender, chat, text, msg_id, context_token) or None."""
    sender = m.get("from_user_id", "")
    if not sender or sender == account:
        return None
    parts = [(i.get("text_item") or {}).get("text", "")
             for i in m.get("item_list") or [] if i.get("type") == 1]
    text = "".join(parts).strip()
    if not text:
        return None
    chat = m.get("room_id") or m.get("chat_room_id") or sender
    return sender, chat, text, m.get("message_id"), m.get("context_token")


def send_body(to, text, context_token):
    msg = {"from_user_id": "", "to_user_id": to,
           "client_id": "lumin-weixin-%s" % uuid.uuid4().hex,
           "message_type": 2, "message_state": 2,
           "item_list": [{"type": 1, "text_item": {"text": text}}]}
    if context_token:
        msg["context_token"] = context_token
    return {"msg": msg}


class Weixin(ac.Channel):
    name = "weixin"
    max_len = 2000
    format = "plain"

    def __init__(self):
        self.tokens = {}  # peer -> latest context_token
        self.cursor = ""
        self.seen = set()
        self.stop_ev = threading.Event()

    def start(self):
        self.token = ac.env("WEIXIN_TOKEN", required=True)
        self.account = ac.env("WEIXIN_ACCOUNT_ID", required=True)
        self.base = ac.env("WEIXIN_BASE_URL", BASE).rstrip("/")
        ac.start_thread(ac.reconnect_loop, self.poll_forever, self.stop_ev, "weixin")

    def post(self, path, body, timeout=30):
        data = encode(body)
        return ac.http_json("POST", "%s/%s" % (self.base, path), data,
                            headers(self.token, data), timeout=timeout)

    def poll_once(self):
        try:
            r = self.post("ilink/bot/getupdates", {"get_updates_buf": self.cursor}, timeout=35)
        except (socket.timeout, TimeoutError):
            return
        if not isinstance(r, dict):
            return
        if r.get("ret") == -14 or r.get("errcode") == -14:
            raise RuntimeError("weixin session expired: log in again for a new WEIXIN_TOKEN")
        if r.get("get_updates_buf"):
            self.cursor = r["get_updates_buf"]
        for m in r.get("msgs") or []:
            p = parse_msg(m, self.account)
            if not p or p[3] in self.seen:
                continue
            sender, chat, text, mid, ctx = p
            if mid:
                self.seen.add(mid)
            if ctx:
                self.tokens[chat] = ctx
            ac.emit_inbound(sender, chat, text, message_id=mid)

    def poll_forever(self):
        while not self.stop_ev.is_set():
            self.poll_once()

    def send(self, target, text, thread=None):
        r = self.post("ilink/bot/sendmessage", send_body(target, text, self.tokens.get(target)))
        code = r.get("ret", r.get("errcode", 0)) if isinstance(r, dict) else 0
        if code in (-14, -2) and self.tokens.get(target):
            r = self.post("ilink/bot/sendmessage", send_body(target, text, None))
            code = r.get("ret", r.get("errcode", 0)) if isinstance(r, dict) else 0
        if code:
            raise ac.RpcError(-32000, "weixin sendmessage failed: %s" % r)
        return None

    def stop(self):
        self.stop_ev.set()


if __name__ == "__main__":
    ac.run(Weixin())
