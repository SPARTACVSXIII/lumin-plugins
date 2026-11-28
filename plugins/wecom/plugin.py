#!/usr/bin/env python3
"""WeCom AI-bot channel plugin (websocket mode; no AES needed for text)."""
import json
import os
import sys
import threading
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

WS_URL = "wss://openws.work.weixin.qq.com"
HEARTBEAT = 30.0


def req_id(prefix):
    return "%s-%s" % (prefix, uuid.uuid4().hex)


def frame(cmd, body, rid=None):
    return {"cmd": cmd, "headers": {"req_id": rid or req_id(cmd)}, "body": body}


def subscribe_frame(bot_id, secret):
    return frame("aibot_subscribe", {"bot_id": bot_id, "secret": secret,
                                     "device_id": uuid.uuid4().hex}, req_id("subscribe"))


def extract_text(body):
    t = body.get("msgtype")
    if t == "text":
        return (body.get("text") or {}).get("content", "")
    if t == "voice":
        return (body.get("voice") or {}).get("content", "")
    if t == "mixed":
        items = (body.get("mixed") or {}).get("msg_item") or []
        return " ".join((i.get("text") or {}).get("content", "")
                        for i in items if i.get("msgtype") == "text")
    return ""


def parse_callback(f):
    """aibot_msg_callback frame → (sender, chat, text, msgid, req_id) or None."""
    if f.get("cmd") not in ("aibot_msg_callback", "aibot_callback"):
        return None
    b = f.get("body") or {}
    text = extract_text(b).strip()
    if not text:
        return None
    sender = (b.get("from") or {}).get("userid", "")
    chat = b.get("chatid") or sender
    return sender, chat, text, b.get("msgid"), (f.get("headers") or {}).get("req_id")


class WeCom(ac.Channel):
    name = "wecom"
    max_len = 4000
    format = "markdown"

    def __init__(self):
        self.reqs = {}  # chat -> latest inbound req_id (passive reply key)
        self.groups = set()
        self.ws = None
        self.stop_ev = threading.Event()

    def start(self):
        self.bot_id = ac.env("WECOM_BOT_ID", required=True)
        self.secret = ac.env("WECOM_SECRET", required=True)
        self.url = ac.env("WECOM_WEBSOCKET_URL", WS_URL)
        ac.start_thread(ac.reconnect_loop, self.connect_once, self.stop_ev, "wecom")

    def _heartbeat(self, ws):
        while not self.stop_ev.wait(HEARTBEAT) and not ws.closed:
            try:
                ws.send_text(json.dumps(frame("ping", {})))
            except OSError:
                return

    def connect_once(self):
        ws = ac.WebSocket.connect(self.url)
        self.ws = ws
        sub = subscribe_frame(self.bot_id, self.secret)
        ws.send_text(json.dumps(sub))
        ac.start_thread(self._heartbeat, ws)
        while True:
            raw = ws.recv_text()
            if raw is None:
                return
            self.handle_frame(json.loads(raw), sub["headers"]["req_id"])

    def handle_frame(self, f, sub_id=None):
        rid = (f.get("headers") or {}).get("req_id")
        if sub_id and rid == sub_id:
            code = (f.get("body") or {}).get("errcode", f.get("errcode", 0))
            if code:
                ac.log("wecom: subscribe failed: %s" % f, "error")
                self.ws.close()
            return
        if f.get("cmd") == "aibot_event_callback":
            if (f.get("body") or {}).get("event_type") == "disconnected_event":
                self.ws.close()
            return
        p = parse_callback(f)
        if p:
            sender, chat, text, mid, rid = p
            self.reqs[chat] = rid
            if (f.get("body") or {}).get("chatid"):
                self.groups.add(chat)
            ac.emit_inbound(sender, chat, text, message_id=mid)

    def outbound(self, target, text):
        body = {"msgtype": "markdown", "markdown": {"content": text}}
        rid = self.reqs.get(target)
        if rid:
            return frame("aibot_respond_msg", body, rid)
        if target in self.groups:
            raise ac.RpcError(-32000, "wecom: groups only accept passive replies")
        body["chatid"] = target
        return frame("aibot_send_msg", body)

    def send(self, target, text, thread=None):
        if not self.ws or self.ws.closed:
            raise ac.RpcError(-32000, "wecom: not connected")
        self.ws.send_text(json.dumps(self.outbound(target, text)))
        return None

    def stop(self):
        self.stop_ev.set()
        if self.ws:
            self.ws.close()


if __name__ == "__main__":
    ac.run(WeCom())
