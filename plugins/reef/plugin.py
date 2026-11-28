#!/usr/bin/env python3
"""Reef channel plugin (end-to-end encrypted claw-to-claw messaging).

Runs ``node sidecar.mjs`` (Reef v1 over the pinned @noble packages) and bridges
its line-delimited JSON to the LUMIN channel protocol.
"""
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lumin_channel as ac  # noqa: E402

READY_SECS = 60
SEND_SECS = 30
NOBLE = ("ciphers", "curves", "hashes")
ULID_RE = re.compile(r"^[0-7][0-9A-HJKMNP-TV-Z]{25}$")
PEER_RE = re.compile(r"^@?([a-z0-9][a-z0-9_-]{0,62})$", re.I)


def parse_target(raw):
    """``@handle`` / ``handle`` / ``user:handle`` -> relay peer handle."""
    value = (raw or "").strip()
    if value.startswith("user:"):
        value = value[5:].strip()
    m = PEER_RE.match(value)
    if not m:
        raise ac.RpcError(-32602, "invalid reef target: %r" % raw)
    return m.group(1)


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
    node = os.environ.get("REEF_NODE") or shutil.which("node")
    if not node:
        raise ac.RpcError(-32000, "reef needs Node.js: install node (>=22) and run "
                                  "`npm install` in the plugin directory")
    return node


def check_deps():
    """The real sidecar needs the pinned @noble packages from ``npm install``."""
    if os.environ.get("REEF_PROTOCOL_MODULE"):
        return
    missing = [p for p in NOBLE
               if not os.path.isfile(os.path.join(HERE, "node_modules", "@noble", p, "package.json"))]
    if missing:
        raise ac.RpcError(-32000, "reef: missing npm dependencies (@noble/%s); run `npm install` "
                                  "in %s" % (", @noble/".join(missing), HERE))


def on_event(msg):
    typ = msg.get("type")
    if typ == "message":
        ac.emit_inbound(msg["sender"], msg["sender"], msg["text"], message_id=msg.get("id"),
                        thread=msg.get("thread"))
    elif typ == "rejected":
        ac.log("reef: dropped message %s from @%s (%s)" % (msg.get("id"), msg.get("peer"),
                                                          msg.get("code")), "warn")


class Reef(ac.Channel):
    name = "reef"
    max_len = 30000  # plaintext limit is 32 KiB of canonical JSON

    def __init__(self):
        self.sidecar = None

    def start(self):
        node = find_node()
        check_deps()
        ac.env("REEF_RELAY_URL", required=True)
        ac.env("REEF_HANDLE", required=True)
        ac.env("LUMIN_PLUGIN_DATA", required=True)
        self.sidecar = Sidecar([node, os.path.join(HERE, "sidecar.mjs")], dict(os.environ), on_event)
        self.sidecar.wait_ready()

    def send(self, target, text, thread=None):
        if self.sidecar is None:
            raise ac.RpcError(-32000, "reef: not started")
        params = {"peer": parse_target(target), "text": text}
        if thread and ULID_RE.match(thread):
            params["thread"] = thread
        return self.sidecar.call("send", **params)

    def stop(self):
        if self.sidecar:
            self.sidecar.close()


if __name__ == "__main__":
    ac.run(Reef())
