#!/usr/bin/env python3
"""Zalo personal-account channel plugin.

Runs ``node sidecar.mjs`` (zca-js) and bridges its line-delimited JSON to the
LUMIN channel protocol.
"""
import itertools
import json
import os
import shutil
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lumin_channel as ac  # noqa: E402

READY_SECS = 60
SEND_SECS = 30


def parse_target(raw):
    """``group:ID`` / ``user:ID`` / bare user id -> (thread_id, is_group)."""
    value = (raw or "").strip()
    kind, sep, ident = value.partition(":")
    if sep and kind in ("group", "user") and ident.strip():
        return ident.strip(), kind == "group"
    if value and not sep:
        return value, False
    raise ac.RpcError(-32602, "invalid zalouser target: %r" % raw)


class Sidecar:
    """A Node child process speaking line-delimited JSON."""

    def __init__(self, argv, env, on_event):
        self.proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=sys.stderr, env=env, cwd=HERE, text=True, bufsize=1)
        self.on_event = on_event
        self.ids = itertools.count(1)
        self.pending = {}
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self.fatal = None
        threading.Thread(target=self.read_loop, daemon=True).start()

    def read_loop(self):
        for line in self.proc.stdout:
            self.handle_line(line)
        self.fatal = self.fatal or "sidecar exited (code %s)" % self.proc.poll()
        self.ready.set()
        with self.lock:
            for slot in self.pending.values():
                slot["error"] = self.fatal
                slot["done"].set()

    def handle_line(self, line):
        try:
            msg = json.loads(line)
        except ValueError:
            return
        if "id" in msg and msg.get("type") is None:
            with self.lock:
                slot = self.pending.get(msg["id"])
            if slot:
                slot.update(msg)
                slot["done"].set()
            return
        typ = msg.get("type")
        if typ == "ready":
            self.ready.set()
        elif typ == "fatal":
            self.fatal = msg.get("error") or "sidecar failed"
            self.ready.set()
        elif typ == "log":
            ac.log(msg.get("message", ""), msg.get("level", "info"))
        else:
            self.on_event(msg)

    def wait_ready(self, timeout=READY_SECS):
        if not self.ready.wait(timeout):
            self.close()
            raise ac.RpcError(-32000, "sidecar did not become ready in %ds" % timeout)
        if self.fatal:
            raise ac.RpcError(-32000, self.fatal)

    def call(self, op, timeout=SEND_SECS, **params):
        if self.fatal:
            raise ac.RpcError(-32000, self.fatal)
        rid = next(self.ids)
        slot = {"done": threading.Event()}
        with self.lock:
            self.pending[rid] = slot
        try:
            self.proc.stdin.write(json.dumps(dict(params, id=rid, op=op)) + "\n")
            self.proc.stdin.flush()
            if not slot["done"].wait(timeout):
                raise ac.RpcError(-32000, "sidecar %s timed out" % op)
        finally:
            with self.lock:
                self.pending.pop(rid, None)
        if slot.get("error"):
            raise ac.RpcError(-32000, slot["error"])
        return slot.get("result")

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def find_node():
    node = os.environ.get("ZALOUSER_NODE") or shutil.which("node")
    if not node:
        raise ac.RpcError(-32000, "zalouser needs Node.js: install node (>=18) and run "
                                  "`npm install` in the plugin directory")
    return node


def on_event(msg):
    if msg.get("type") == "message":
        ac.emit_inbound(msg["sender"], msg["chat"], msg["text"], message_id=msg.get("id"))


class ZaloUser(ac.Channel):
    name = "zalouser"
    max_len = 2000

    def __init__(self):
        self.sidecar = None

    def start(self):
        node = find_node()
        ac.env("ZALOUSER_CREDENTIALS", required=True)
        self.sidecar = Sidecar([node, os.path.join(HERE, "sidecar.mjs")], dict(os.environ), on_event)
        self.sidecar.wait_ready()

    def send(self, target, text, thread=None):
        if self.sidecar is None:
            raise ac.RpcError(-32000, "zalouser: not started")
        tid, group = parse_target(target)
        return self.sidecar.call("send", thread=tid, group=group, text=text)

    def stop(self):
        if self.sidecar:
            self.sidecar.close()


if __name__ == "__main__":
    ac.run(ZaloUser())
