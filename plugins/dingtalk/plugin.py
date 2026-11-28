#!/usr/bin/env python3
"""DingTalk channel plugin: Stream Mode websocket inbound, sessionWebhook replies."""
import json
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

OPEN_URL = "https://api.dingtalk.com/v1.0/gateway/connections/open"
BOT_TOPIC = "/v1.0/im/bot/messages/get"


def open_body(client_id, secret):
    return {
        "clientId": client_id,
        "clientSecret": secret,
        "subscriptions": [{"type": "EVENT", "topic": "*"},
                          {"type": "CALLBACK", "topic": BOT_TOPIC}],
        "ua": "lumin-dingtalk/0.1",
    }


def ack(frame, data=None):
    """Reply frame for a SYSTEM ping or a CALLBACK/EVENT."""
    h = frame.get("headers", {})
    return {"code": 200, "message": "OK",
            "headers": {"contentType": "application/json", "messageId": h.get("messageId", "")},
            "data": data if data is not None else json.dumps({"response": None})}


def parse_message(data):
    """Bot message JSON → (sender, chat, text, msg_id, webhook) or None."""
    m = json.loads(data) if isinstance(data, str) else data
    text = (m.get("text") or {}).get("content", "").strip()
    if not text:
        items = ((m.get("content") or {}).get("richText")) or []
        text = " ".join(i.get("text", "") for i in items if isinstance(i, dict)).strip()
    if not text:
        return None
    sender = m.get("senderStaffId") or m.get("senderId", "")
    return sender, m.get("conversationId", ""), text, m.get("msgId"), m.get("sessionWebhook")


class DingTalk(ac.Channel):
    name = "dingtalk"
    max_len = 4000
    format = "markdown"

    def __init__(self):
        self.webhooks = {}  # conversationId -> latest sessionWebhook
        self.stop_ev = threading.Event()
        self.ws = None

    def start(self):
        self.cid = ac.env("DINGTALK_CLIENT_ID", required=True)
        self.secret = ac.env("DINGTALK_CLIENT_SECRET", required=True)
        ac.start_thread(ac.reconnect_loop, self.connect_once, self.stop_ev, "dingtalk")

    def connect_once(self):
        r = ac.http_json("POST", OPEN_URL, open_body(self.cid, self.secret))
        url = "%s?ticket=%s" % (r["endpoint"], r["ticket"])
        self.ws = ac.WebSocket.connect(url)
        ac.log("dingtalk: stream connected")
        while True:
            raw = self.ws.recv_text()
            if raw is None:
                return
            self.handle_frame(json.loads(raw))

    def handle_frame(self, f):
        h = f.get("headers", {})
        typ = f.get("type")
        if typ == "SYSTEM":
            if h.get("topic") == "ping":
                self.ws.send_text(json.dumps(ack(f, f.get("data"))))
            elif h.get("topic") == "disconnect":
                self.ws.close()
            return
        self.ws.send_text(json.dumps(ack(f)))
        if typ == "CALLBACK" and h.get("topic") == BOT_TOPIC:
            p = parse_message(f.get("data", "{}"))
            if p:
                sender, chat, text, mid, hook = p
                if hook:
                    self.webhooks[chat] = hook
                ac.emit_inbound(sender, chat, text, message_id=mid)

    def send(self, target, text, thread=None):
        hook = self.webhooks.get(target)
        if not hook:
            raise ac.RpcError(-32000, "no sessionWebhook for %s (user must message first)" % target)
        body = {"msgtype": "markdown", "markdown": {"title": text[:20] or "reply", "text": text}}
        r = ac.http_json("POST", hook, body)
        if isinstance(r, dict) and r.get("errcode") not in (None, 0):
            raise ac.RpcError(-32000, "dingtalk: %s" % r.get("errmsg"))
        return None

    def stop(self):
        self.stop_ev.set()
        if self.ws:
            self.ws.close()


if __name__ == "__main__":
    ac.run(DingTalk())
