#!/usr/bin/env python3
"""ClickClack channel plugin.

Polls ``/api/realtime/events`` for a workspace, re-fetches the authoritative
message for ``message.created`` / ``thread.reply_created`` events and posts
replies to channels, DMs or threads with bearer-token REST calls.
"""
import os
import sys
import threading
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

POLL_SECS = 2.0
MESSAGE_EVENTS = ("message.created", "thread.reply_created")


def q(s):
    return urllib.parse.quote(str(s), safe="")


def parse_target(raw):
    """``channel:id`` | ``dm:id`` | ``thread:msg_id`` | bare channel id -> (kind, id)."""
    value = (raw or "").strip()
    if not value:
        raise ac.RpcError(-32602, "clickclack target is required")
    prefix, sep, body = value.partition(":")
    body = body.strip()
    if sep and prefix in ("channel", "dm", "thread") and body:
        return prefix, body
    if not sep:
        return "channel", value
    raise ac.RpcError(-32602, "unsupported clickclack target: %s" % raw)


def message_path(kind, ident):
    if kind == "thread":
        return "/api/messages/%s/thread/replies" % q(ident)
    if kind == "dm":
        return "/api/dms/%s/messages" % q(ident)
    return "/api/channels/%s/messages" % q(ident)


def chat_of(msg):
    if msg.get("direct_conversation_id"):
        return "dm:%s" % msg["direct_conversation_id"]
    return "channel:%s" % msg.get("channel_id", "")


def parse_message(msg, bot_id=None):
    """Message object -> (sender, chat, text, id, thread) or None."""
    if not isinstance(msg, dict):
        return None
    body, author = msg.get("body"), msg.get("author_id")
    if not body or not author or author == bot_id:
        return None
    if msg.get("kind") not in (None, "message"):
        return None
    root = msg.get("thread_root_id")
    thread = root if root and root != msg.get("id") else None
    return author, chat_of(msg), body, msg.get("id"), thread


class ClickClack(ac.Channel):
    name = "clickclack"
    max_len = 16000

    def __init__(self):
        self.stop_ev = threading.Event()
        self.cursor = ""
        self.bot_id = None

    def api(self, method, path, body=None):
        return ac.http_json(method, self.base + path, body,
                            {"Authorization": "Bearer %s" % self.token, "Accept": "application/json"})

    def start(self):
        self.base = ac.env("CLICKCLACK_BASE_URL", required=True).rstrip("/")
        self.token = ac.env("CLICKCLACK_TOKEN", required=True)
        self.workspace = ac.env("CLICKCLACK_WORKSPACE", required=True)
        me = self.api("GET", "/api/me")
        self.bot_id = (me.get("user") or {}).get("id") if isinstance(me, dict) else None
        page = self.events(tail=True)
        self.cursor = page.get("tail_cursor") or self.cursor
        ac.start_thread(self.poll_forever)

    def events(self, tail=False):
        query = {"workspace_id": self.workspace}
        if self.cursor:
            query["after_cursor"] = self.cursor
        if tail:
            query["include_tail"] = "true"
        r = self.api("GET", "/api/realtime/events?" + urllib.parse.urlencode(query))
        return r if isinstance(r, dict) else {}

    def poll_once(self):
        for ev in self.events().get("events") or []:
            if ev.get("cursor"):
                self.cursor = ev["cursor"]
            if ev.get("type") not in MESSAGE_EVENTS:
                continue
            payload = ev.get("payload") or {}
            mid = payload.get("message_id")
            if not mid or payload.get("author_id") == self.bot_id:
                continue
            try:
                msg = self.api("GET", "/api/messages/%s" % q(mid)).get("message")
            except ac.RpcError as e:
                ac.log("clickclack: skip message %s: %s" % (mid, e.message), "warn")
                continue
            p = parse_message(msg, self.bot_id)
            if p:
                ac.emit_inbound(p[0], p[1], p[2], message_id=p[3], thread=p[4])

    def poll_forever(self):
        while not self.stop_ev.is_set():
            try:
                self.poll_once()
            except Exception as e:  # noqa: BLE001
                ac.log("clickclack: poll error: %s" % e, "warn")
            self.stop_ev.wait(POLL_SECS)

    def send(self, target, text, thread=None):
        kind, ident = parse_target(target)
        if thread:
            kind, ident = "thread", thread
        r = self.api("POST", message_path(kind, ident), {"body": text})
        msg = r.get("message") if isinstance(r, dict) else None
        if not msg:
            raise ac.RpcError(-32000, "clickclack send failed: %s" % r)
        return msg.get("id")

    def edit(self, target, message_id, text):
        self.api("PATCH", "/api/messages/%s" % q(message_id), {"body": text})

    def stop(self):
        self.stop_ev.set()


if __name__ == "__main__":
    ac.run(ClickClack())
