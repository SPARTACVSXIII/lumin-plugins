#!/usr/bin/env python3
"""Zalo Bot API channel plugin: getUpdates long-poll, sendMessage replies."""
import os
import socket
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

API = "https://bot-api.zaloplatforms.com"
POLL_SECS = 30


def method_url(base, token, method):
    return "%s/bot%s/%s" % (base.rstrip("/"), token, method)


def updates_of(resp):
    """getUpdates reply → list of updates (the API returns one or a list)."""
    if not isinstance(resp, dict) or not resp.get("ok"):
        return []
    r = resp.get("result")
    if isinstance(r, list):
        return r
    return [r] if isinstance(r, dict) else []


def parse_update(u):
    """Update → (sender, chat, text, message_id) or None."""
    if u.get("event_name") != "message.text.received":
        return None
    m = u.get("message") or {}
    text = (m.get("text") or "").strip()
    frm = m.get("from") or {}
    if not text or frm.get("is_bot"):
        return None
    return frm.get("id", ""), (m.get("chat") or {}).get("id", ""), text, m.get("message_id")


class Zalo(ac.Channel):
    name = "zalo"
    max_len = 2000
    format = "plain"

    def __init__(self):
        self.stop_ev = threading.Event()

    def start(self):
        self.token = ac.env("ZALO_BOT_TOKEN", required=True)
        self.base = ac.env("ZALO_API_URL", API)
        ac.start_thread(ac.reconnect_loop, self.poll_forever, self.stop_ev, "zalo")

    def call(self, method, body, timeout=30):
        return ac.http_json("POST", method_url(self.base, self.token, method), body, timeout=timeout)

    def poll_once(self):
        try:
            r = self.call("getUpdates", {"timeout": str(POLL_SECS)}, timeout=POLL_SECS + 5)
        except (socket.timeout, TimeoutError):
            return
        except ac.RpcError as e:
            if "HTTP 408" in e.message:
                return
            raise
        for u in updates_of(r):
            p = parse_update(u)
            if p:
                ac.emit_inbound(p[0], p[1], p[2], message_id=p[3])

    def poll_forever(self):
        while not self.stop_ev.is_set():
            self.poll_once()

    def send(self, target, text, thread=None):
        r = self.call("sendMessage", {"chat_id": target, "text": text})
        if not isinstance(r, dict) or not r.get("ok"):
            raise ac.RpcError(-32000, "zalo sendMessage failed: %s" % r)
        return (r.get("result") or {}).get("message_id")

    def stop(self):
        self.stop_ev.set()


if __name__ == "__main__":
    ac.run(Zalo())
