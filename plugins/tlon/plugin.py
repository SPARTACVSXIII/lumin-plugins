#!/usr/bin/env python3
"""Tlon (Urbit) channel plugin: Eyre login, channel SSE for chat DMs and
channel posts, pokes for replies."""
import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

DA_UNIX_EPOCH = 0x8000000CCE9E0D80 << 64


def da_from_unix_ms(ms):
    return DA_UNIX_EPOCH + (ms * (1 << 64)) // 1000


def scot_ud(n):
    s = str(n)
    groups = []
    while s:
        groups.insert(0, s[-3:])
        s = s[:-3]
    return ".".join(groups)


def sig(ship):
    return ship if ship.startswith("~") else "~" + ship


def story_text(story):
    out = []

    def walk(x):
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, list):
            for i in x:
                walk(i)
        elif isinstance(x, dict):
            for k, v in x.items():
                if k == "ship":
                    out.append(v)
                elif k in ("inline-code", "code"):
                    out.append(v)
                elif k == "break":
                    out.append("\n")
                elif k == "link":
                    out.append(v.get("content") or v.get("href", ""))
                elif k in ("bold", "italics", "strike", "blockquote", "inline"):
                    walk(v)
    for verse in story or []:
        if isinstance(verse, dict) and "inline" in verse:
            walk(verse["inline"])
            out.append("\n")
    return "".join(out).strip()


def story(text):
    return [{"inline": [line]} for line in text.split("\n")] or [{"inline": [""]}]


def parse_sse(chunk_lines):
    """Lines of one SSE event → (event_id, data dict) or None."""
    eid, data = None, []
    for line in chunk_lines:
        if line.startswith("id:"):
            eid = int(line[3:].strip())
        elif line.startswith("data:"):
            data.append(line[5:].strip())
    if not data:
        return None
    return eid, json.loads("\n".join(data))


def parse_dm(j, bot):
    """chat /v3 event → (sender, chat, text, id) or None."""
    whom = j.get("whom")
    essay = (((j.get("response") or {}).get("add") or {}).get("essay")) or {}
    if not whom or not essay:
        return None
    author = sig(essay.get("author", ""))
    if author == sig(bot):
        return None
    text = story_text(essay.get("content"))
    if not text:
        return None
    return author, whom, text, j.get("id")


def parse_post(j, bot):
    """channels /v2 event → (sender, chat, text, id, thread) or None."""
    nest = j.get("nest", "")
    post = (j.get("response") or {}).get("post") or {}
    rp = post.get("r-post") or {}
    if "set" in rp:
        essay, mid, thread = (rp.get("set") or {}).get("essay") or {}, post.get("id"), None
    elif "reply" in rp:
        rr = rp["reply"]
        essay = ((rr.get("r-reply") or {}).get("set") or {}).get("memo") or {}
        mid, thread = rr.get("id"), post.get("id")
    else:
        return None
    author = sig(essay.get("author", ""))
    if not nest or author == sig(bot):
        return None
    text = story_text(essay.get("content"))
    if not text:
        return None
    return author, nest, text, mid, thread


def dm_poke(bot, to, text, ms):
    mid = "%s/%s" % (sig(bot), scot_ud(da_from_unix_ms(ms)))
    return {"app": "chat", "mark": "chat-dm-action", "json": {
        "ship": sig(to), "diff": {"id": mid, "delta": {"add": {
            "memo": {"content": story(text), "author": sig(bot), "sent": ms},
            "kind": None, "time": None}}}}}


def post_poke(bot, nest, text, ms, thread=None):
    if thread:
        action = {"post": {"reply": {"id": thread, "action": {"add": {
            "content": story(text), "author": sig(bot), "sent": ms}}}}}
    else:
        action = {"post": {"add": {"content": story(text), "author": sig(bot), "sent": ms,
                                   "kind": "/chat", "blob": None, "meta": None}}}
    return {"app": "channels", "mark": "channel-action-1",
            "json": {"channel": {"nest": nest, "action": action}}}


class Tlon(ac.Channel):
    name = "tlon"
    max_len = 8000
    format = "plain"

    def __init__(self):
        self.cookie = None
        self.uid = None
        self.stop_ev = threading.Event()
        self.lock = threading.Lock()

    def start(self):
        self.url = ac.env("TLON_URL", required=True).rstrip("/")
        self.code = ac.env("TLON_CODE", required=True)
        host = urllib.parse.urlsplit(self.url).hostname or ""
        self.ship = ac.env("TLON_SHIP", host.split(".")[0]).lstrip("~")
        ac.start_thread(ac.reconnect_loop, self.connect_once, self.stop_ev, "tlon")

    def login(self):
        req = urllib.request.Request(self.url + "/~/login", method="POST",
                                     data=urllib.parse.urlencode({"password": self.code}).encode())
        with urllib.request.urlopen(req, timeout=30) as r:
            c = r.headers.get("Set-Cookie", "")
        if not c:
            raise RuntimeError("tlon login: no cookie")
        self.cookie = c.split(";")[0]

    def put(self, actions):
        return ac.http_json("PUT", "%s/~/channel/%s" % (self.url, self.uid), actions,
                            {"Cookie": self.cookie})

    def poke(self, p):
        a = dict(p, id=int(time.time() * 1000), action="poke", ship=self.ship)
        with self.lock:
            self.put([a])

    def connect_once(self):
        self.login()
        self.uid = "%d-%s" % (int(time.time()), uuid.uuid4().hex)
        self.put([{"id": 1, "action": "subscribe", "ship": self.ship, "app": "channels", "path": "/v2"},
                  {"id": 2, "action": "subscribe", "ship": self.ship, "app": "chat", "path": "/v3"}])
        req = urllib.request.Request("%s/~/channel/%s" % (self.url, self.uid),
                                     headers={"Accept": "text/event-stream", "Cookie": self.cookie})
        with urllib.request.urlopen(req, timeout=None) as r:
            lines = []
            for raw in r:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line:
                    lines.append(line)
                    continue
                ev = parse_sse(lines)
                lines = []
                if ev and self.handle(ev[1]) == "quit":
                    return
                if ev and ev[0] is not None:
                    with self.lock:
                        self.put([{"id": int(time.time() * 1000), "action": "ack",
                                   "event-id": ev[0]}])

    def handle(self, d):
        if d.get("response") == "quit":
            return "quit"
        if d.get("response") != "diff":
            return None
        j = d.get("json") or {}
        if d.get("id") == 2:
            p = parse_dm(j, self.ship)
            if p:
                ac.emit_inbound(p[0], p[1], p[2], message_id=p[3])
        elif d.get("id") == 1:
            p = parse_post(j, self.ship)
            if p:
                ac.emit_inbound(p[0], p[1], p[2], message_id=p[3], thread=p[4])
        return None

    def send(self, target, text, thread=None):
        ms = int(time.time() * 1000)
        if "/" in target:
            self.poke(post_poke(self.ship, target, text, ms, thread))
        else:
            self.poke(dm_poke(self.ship, target, text, ms))
        return None

    def stop(self):
        self.stop_ev.set()


if __name__ == "__main__":
    ac.run(Tlon())
