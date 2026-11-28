#!/usr/bin/env python3
"""SimpleX channel plugin: talks to `simplex-chat -p 5225` over websocket."""
import itertools
import json
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

WS_URL = "ws://127.0.0.1:5225"
_corr = itertools.count(1)


def command(cmd):
    return {"corrId": "lumin-%d" % next(_corr), "cmd": cmd}


def send_cmd(target, text):
    """target is `@<contactId>` or `#<groupId>`."""
    if not target or target[0] not in "@#":
        raise ac.RpcError(-32602, "simplex: target must be @contactId or #groupId")
    return "/_send %s json %s" % (target, json.dumps(
        [{"msgContent": {"type": "text", "text": text}}], ensure_ascii=False))


def parse_event(ev):
    """Daemon event → list of (sender, chat, text) plus an optional accept cmd."""
    resp = ev.get("resp") if isinstance(ev.get("resp"), dict) else ev
    t = resp.get("type")
    if t == "contactRequest":
        rid = (resp.get("contactRequest") or {}).get("contactRequestId")
        return [], ("/accept %s" % rid) if rid is not None else None
    if t == "newChatItems":
        items = resp.get("chatItems") or []
    elif t == "newChatItem":
        items = [resp.get("chatItem") or {}]
    else:
        return [], None
    out = []
    for it in items:
        info, ci = it.get("chatInfo") or {}, it.get("chatItem") or {}
        d = ci.get("chatDir") or {}
        if d.get("type") in ("directSnd", "groupSnd"):
            continue
        c = ci.get("content") or {}
        if c.get("type") != "rcvMsgContent":
            continue
        text = ((c.get("msgContent") or {}).get("text") or "").strip()
        if not text:
            continue
        if info.get("type") == "group":
            gid = (info.get("groupInfo") or {}).get("groupId")
            sender = (d.get("groupMember") or {}).get("memberId", "")
            out.append((str(sender), "#%s" % gid, text))
        else:
            cid = (info.get("contact") or {}).get("contactId")
            out.append((str(cid), "@%s" % cid, text))
    return out, None


class SimpleX(ac.Channel):
    name = "simplex"
    max_len = 8000
    format = "markdown"

    def __init__(self):
        self.ws = None
        self.stop_ev = threading.Event()

    def start(self):
        self.url = ac.env("SIMPLEX_WS_URL", WS_URL)
        self.accept = ac.env("SIMPLEX_AUTO_ACCEPT", "1") not in ("0", "false", "no")
        ac.start_thread(ac.reconnect_loop, self.connect_once, self.stop_ev, "simplex")

    def connect_once(self):
        self.ws = ac.WebSocket.connect(self.url)
        ac.log("simplex: connected to %s" % self.url)
        while True:
            raw = self.ws.recv_text()
            if raw is None:
                return
            self.handle(json.loads(raw))

    def handle(self, ev):
        msgs, accept = parse_event(ev)
        if accept and self.accept:
            self.ws.send_text(json.dumps(command(accept)))
        for sender, chat, text in msgs:
            ac.emit_inbound(sender, chat, text)

    def send(self, target, text, thread=None):
        if not self.ws or self.ws.closed:
            raise ac.RpcError(-32000, "simplex: daemon not connected")
        self.ws.send_text(json.dumps(command(send_cmd(target, text))))
        return None

    def stop(self):
        self.stop_ev.set()
        if self.ws:
            self.ws.close()


if __name__ == "__main__":
    ac.run(SimpleX())
