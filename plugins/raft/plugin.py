#!/usr/bin/env python3
"""Raft channel plugin. Raft's `agent bridge` posts content-free wake hints
to a loopback HTTP endpoint; each new hint becomes one inbound turn that asks
the agent to read and answer pending messages with the `raft` CLI. Replies
are therefore delivered by the agent's own tool calls, so `channel/send`
only logs."""
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_channel as ac  # noqa: E402

MAX_BODY = 16384
FORBIDDEN = {"body", "content", "message", "messages", "preview", "snippet", "text"}
ID_KEYS = ("eventId", "attemptId", "messageId", "delivery_id", "wake_id", "id")
DEDUP_SECS = 24 * 3600
CHAT = "raft"
PROMPT = ("Raft wake hint received. New Raft messages may be pending. Use the `raft` CLI "
          "(profile %s) to read the pending messages and reply to them.")


def has_forbidden(v):
    if isinstance(v, dict):
        return any(k in FORBIDDEN or has_forbidden(x) for k, x in v.items())
    if isinstance(v, list):
        return any(has_forbidden(x) for x in v)
    return False


def event_id(obj):
    for k in ID_KEYS:
        if obj.get(k) not in (None, ""):
            return str(obj[k])
    return None


class Bridge:
    """Wake validation + dedup, independent of the HTTP server (testable)."""

    def __init__(self, token, profile, emit=None):
        self.token, self.profile = token, profile
        self.seen = {}
        self.emit = emit or ac.emit_inbound
        self.lock = threading.Lock()

    def authorized(self, header):
        return bool(header) and hmac.compare_digest(header, self.token)

    def wake(self, raw):
        """Returns (status, json body)."""
        if len(raw) > MAX_BODY:
            return 413, {"ok": False, "error": "too_large"}
        try:
            obj = json.loads(raw or b"{}")
        except ValueError:
            return 400, {"ok": False, "error": "bad_json"}
        if not isinstance(obj, dict):
            return 400, {"ok": False, "error": "not_object"}
        if has_forbidden(obj):
            return 400, {"ok": False, "error": "content_not_allowed"}
        eid = event_id(obj)
        if eid is None:
            return 400, {"ok": False, "error": "missing_event_id"}
        key = hashlib.sha256(("id:" + eid).encode()).hexdigest()
        now = time.time()
        with self.lock:
            self.seen = {k: t for k, t in self.seen.items() if now - t < DEDUP_SECS}
            if key in self.seen:
                return 202, {"ok": True, "accepted": True, "duplicate": True}
            self.seen[key] = now
        self.emit("raft", CHAT, PROMPT % self.profile, message_id=eid)
        return 202, {"ok": True, "accepted": True}


def make_handler(bridge):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self, code, obj):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/health":
                return self._reply(200, {"ok": True})
            if not bridge.authorized(self.headers.get("x-raft-bridge-token")):
                return self._reply(401, {"error": "unauthorized"})
            if self.path.startswith("/activity/drain"):
                return self._reply(200, {"schema": "raft-activity-drain.v1", "events": [],
                                         "dropped": 0})
            self._reply(404, {"error": "not_found"})

        def do_POST(self):
            if not bridge.authorized(self.headers.get("x-raft-bridge-token")):
                return self._reply(401, {"error": "unauthorized"})
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._reply(413, {"ok": False, "error": "too_large"})
            raw = self.rfile.read(n)
            if self.path == "/wake":
                return self._reply(*bridge.wake(raw))
            if self.path == "/activity":
                return self._reply(202, {"ok": True})
            self._reply(404, {"error": "not_found"})

    return H


class Raft(ac.Channel):
    name = "raft"
    max_len = 8000
    format = "markdown"

    def __init__(self):
        self.server = None
        self.child = None

    def start(self):
        profile = ac.env("RAFT_PROFILE", required=True)
        token = secrets.token_hex(32)
        self.bridge = Bridge(token, profile)
        port = int(ac.env("RAFT_BRIDGE_PORT", "0"))
        self.server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(self.bridge))
        ac.start_thread(self.server.serve_forever)
        endpoint = "http://127.0.0.1:%d/wake" % self.server.server_address[1]
        envv = dict(os.environ, RAFT_CHANNEL_TOKEN=token, RAFT_PROFILE=profile)
        cmd = [ac.env("RAFT_BIN", "raft"), "--profile", profile, "agent", "bridge",
               "--wake-adapter", "wake-channel", "--wake-channel-endpoint", endpoint]
        try:
            self.child = subprocess.Popen(cmd, env=envv, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=sys.stderr)
        except OSError as e:
            raise ac.RpcError(-32000, "raft: cannot start `%s`: %s" % (cmd[0], e))
        ac.log("raft: bridge listening on %s" % endpoint)

    def send(self, target, text, thread=None):
        ac.log("raft: reply delivered by the agent via the raft CLI (%d chars)" % len(text))
        return None

    def stop(self):
        if self.child:
            self.child.terminate()
        if self.server:
            self.server.shutdown()


if __name__ == "__main__":
    ac.run(Raft())
