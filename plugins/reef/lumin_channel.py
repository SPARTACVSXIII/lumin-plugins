"""Shared helper for LUMIN channel plugins (Python 3 stdlib only).

Vendored into every plugin directory by ``plugins/sync-lib.sh``; edit the
copy in ``plugins/_lib`` and re-run the script.

A plugin subclasses :class:`Channel`, overrides ``send`` (and optionally
``react`` / ``edit`` / ``delete`` / ``start``), then calls :func:`run`.
Inbound messages go to the host with :func:`emit_inbound`.

Also provides :func:`http_json` and a minimal RFC 6455 :class:`WebSocket`
client (TLS via ``ssl``, masked text frames, ping/pong, close).
"""
import base64
import json
import os
import socket
import ssl
import struct
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

_OUT_LOCK = threading.Lock()
_out = sys.stdout


def _write(msg):
    line = json.dumps(msg, ensure_ascii=False) + "\n"
    with _OUT_LOCK:
        _out.write(line)
        _out.flush()


def notify(method, params):
    _write({"jsonrpc": "2.0", "method": method, "params": params})


def log(message, level="info"):
    """Send a `log` notification (shown in the host's log)."""
    notify("log", {"level": level, "message": str(message)})


def emit_inbound(sender, chat, text, message_id=None, account=None, thread=None):
    """Hand one user message to the host (`channel/inbound`)."""
    p = {"sender": str(sender), "chat": str(chat), "text": str(text)}
    if message_id is not None:
        p["message_id"] = str(message_id)
    if account is not None:
        p["account"] = str(account)
    if thread is not None:
        p["thread"] = str(thread)
    notify("channel/inbound", p)


def env(name, default=None, required=False):
    v = os.environ.get(name, "").strip()
    if not v:
        if required:
            raise RpcError(-32000, "missing env %s" % name)
        return default
    return v


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class Channel:
    """Override ``send``; set ``name`` / ``max_len`` / ``format``."""

    name = "channel"
    max_len = 4000
    format = "plain"
    #: Largest file ``send_file`` takes (bytes); the host checks it first.
    max_upload = 50 * 1024 * 1024

    def features(self):
        out = []
        for f in ("react", "edit", "delete"):
            if getattr(type(self), f) is not getattr(Channel, f):
                out.append(f)
        if type(self).send_file is not Channel.send_file:
            out.append("files")
        return out

    def start(self):
        """Called once after `initialize`; start background threads here."""

    def send(self, target, text, thread=None):
        """Deliver ``text``; return a message id or None."""
        raise RpcError(-32601, "send unsupported")

    def react(self, target, message_id, emoji):
        raise RpcError(-32601, "react unsupported")

    def edit(self, target, message_id, text):
        raise RpcError(-32601, "edit unsupported")

    def delete(self, target, message_id):
        raise RpcError(-32601, "delete unsupported")

    def send_file(self, target, path, name, mime, kind, thread=None):
        """Upload the local file ``path`` (``kind``: image, video, audio,
        voice or document); return a message id or None."""
        raise RpcError(-32601, "send_file unsupported")

    def stop(self):
        """Called on `shutdown`."""


def dispatch(ch, method, params):
    """Handle one request; returns the result or raises RpcError."""
    params = params or {}
    if method == "initialize":
        ch.start()
        return {"name": ch.name, "version": "0.1.0",
                "capabilities": params.get("capabilities", []), "tools": []}
    if method == "channel/describe":
        return {"name": ch.name, "max_len": ch.max_len, "format": ch.format,
                "features": ch.features(), "max_upload": ch.max_upload}
    if method == "channel/send":
        mid = ch.send(params.get("target", ""), params.get("text", ""), params.get("thread"))
        out = {"ok": True}
        if mid is not None:
            out["message_id"] = str(mid)
        return out
    if method == "channel/send_file":
        mid = ch.send_file(params["target"], params["path"], params["name"],
                           params.get("mime", "application/octet-stream"),
                           params.get("kind", "document"), params.get("thread"))
        out = {"ok": True}
        if mid is not None:
            out["message_id"] = str(mid)
        return out
    if method == "channel/react":
        ch.react(params["target"], params["message_id"], params["emoji"])
        return {}
    if method == "channel/edit":
        ch.edit(params["target"], params["message_id"], params["text"])
        return {}
    if method == "channel/delete":
        ch.delete(params["target"], params["message_id"])
        return {}
    if method == "shutdown":
        ch.stop()
        return {}
    raise RpcError(-32601, "method not found: %s" % method)


def run(ch, stdin=None):
    """JSON-RPC stdio loop (one message per line). Returns on EOF/shutdown."""
    stdin = stdin or sys.stdin
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "method" not in msg or "id" not in msg:
            continue  # notifications / stray replies
        method = msg["method"]
        try:
            result = dispatch(ch, method, msg.get("params"))
            _write({"jsonrpc": "2.0", "id": msg["id"], "result": result})
        except RpcError as e:
            _write({"jsonrpc": "2.0", "id": msg["id"],
                    "error": {"code": e.code, "message": e.message}})
        except Exception as e:  # noqa: BLE001
            _write({"jsonrpc": "2.0", "id": msg["id"],
                    "error": {"code": -32000, "message": "%s: %s" % (type(e).__name__, e)}})
        if method == "shutdown":
            return


def http_json(method, url, body=None, headers=None, timeout=30, form=False):
    """HTTP request; JSON (or form) body; returns parsed JSON (or {} / text)."""
    h = dict(headers or {})
    data = None
    if body is not None:
        if form:
            data = urllib.parse.urlencode(body).encode()
            h.setdefault("Content-Type", "application/x-www-form-urlencoded")
        elif isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        else:
            data = json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise RpcError(-32000, "HTTP %d from %s: %s" % (e.code, url, detail))
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        return raw.decode("utf-8", "replace")


# ---------------------------------------------------------------- websocket

OP_CONT, OP_TEXT, OP_BIN, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 8, 9, 10
_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def encode_frame(opcode, payload, mask=True, mask_key=None):
    """One FIN frame; client frames are masked."""
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    head = bytes([0x80 | opcode])
    n = len(payload)
    mbit = 0x80 if mask else 0
    if n < 126:
        head += bytes([mbit | n])
    elif n < 65536:
        head += bytes([mbit | 126]) + struct.pack(">H", n)
    else:
        head += bytes([mbit | 127]) + struct.pack(">Q", n)
    if not mask:
        return head + payload
    key = mask_key if mask_key is not None else os.urandom(4)
    masked = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
    return head + key + masked


def accept_key(key):
    import hashlib
    return base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest()).decode()


class WebSocket:
    """Blocking RFC 6455 client. ``recv`` returns (opcode, bytes) for
    text/binary messages, answers pings itself, and returns (OP_CLOSE, b"")
    when the peer closes."""

    def __init__(self, sock):
        self.sock = sock
        self._buf = b""
        self._lock = threading.Lock()
        self.closed = False

    @classmethod
    def connect(cls, url, headers=None, timeout=30, sock=None):
        u = urllib.parse.urlsplit(url)
        secure = u.scheme == "wss"
        port = u.port or (443 if secure else 80)
        if sock is None:
            sock = socket.create_connection((u.hostname, port), timeout=timeout)
            if secure:
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=u.hostname)
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        key = base64.b64encode(os.urandom(16)).decode()
        host = u.hostname if u.port is None else "%s:%d" % (u.hostname, u.port)
        lines = ["GET %s HTTP/1.1" % path, "Host: %s" % host, "Upgrade: websocket",
                 "Connection: Upgrade", "Sec-WebSocket-Key: %s" % key,
                 "Sec-WebSocket-Version: 13"]
        for k, v in (headers or {}).items():
            lines.append("%s: %s" % (k, v))
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        ws = cls(sock)
        resp = ws._read_until(b"\r\n\r\n").decode("latin-1")
        status = resp.split("\r\n", 1)[0]
        if " 101 " not in status + " ":
            raise ConnectionError("websocket handshake failed: %s" % status)
        hdrs = {}
        for line in resp.split("\r\n")[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                hdrs[k.strip().lower()] = v.strip()
        if hdrs.get("sec-websocket-accept") != accept_key(key):
            raise ConnectionError("websocket handshake: bad Sec-WebSocket-Accept")
        sock.settimeout(None)
        return ws

    def _read_until(self, marker):
        while marker not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("connection closed during handshake")
            self._buf += chunk
        head, self._buf = self._buf.split(marker, 1)
        return head

    def _read(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("websocket connection closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send_frame(self, opcode, payload):
        with self._lock:
            self.sock.sendall(encode_frame(opcode, payload))

    def send_text(self, text):
        self._send_frame(OP_TEXT, text)

    def send_binary(self, data):
        self._send_frame(OP_BIN, data)

    def ping(self, data=b""):
        self._send_frame(OP_PING, data)

    def read_frame(self):
        b1, b2 = self._read(2)
        fin, opcode = b1 & 0x80, b1 & 0x0F
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._read(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._read(8))[0]
        key = self._read(4) if b2 & 0x80 else None
        data = self._read(n)
        if key:
            data = bytes(b ^ key[i % 4] for i, b in enumerate(data))
        return bool(fin), opcode, data

    def recv(self):
        parts, first = [], None
        while True:
            fin, op, data = self.read_frame()
            if op == OP_PING:
                self._send_frame(OP_PONG, data)
                continue
            if op == OP_PONG:
                continue
            if op == OP_CLOSE:
                if not self.closed:
                    try:
                        self._send_frame(OP_CLOSE, data[:2])
                    except OSError:
                        pass
                self.closed = True
                return OP_CLOSE, b""
            if op != OP_CONT:
                first = op
            parts.append(data)
            if fin:
                return first, b"".join(parts)

    def recv_text(self):
        """Next text/binary message decoded as UTF-8, or None on close."""
        op, data = self.recv()
        if op == OP_CLOSE:
            return None
        return data.decode("utf-8", "replace")

    def close(self, code=1000):
        if not self.closed:
            self.closed = True
            try:
                self._send_frame(OP_CLOSE, struct.pack(">H", code))
            except OSError:
                pass
        try:
            self.sock.close()
        except OSError:
            pass


def reconnect_loop(connect_once, stop_event, name="channel", base=1.0, cap=60.0):
    """Run ``connect_once()`` forever with exponential backoff until stopped."""
    delay = base
    while not stop_event.is_set():
        try:
            connect_once()
            delay = base
        except Exception as e:  # noqa: BLE001
            log("%s: connection error: %s" % (name, e), "warn")
        if stop_event.wait(delay):
            return
        delay = min(cap, delay * 2)


def start_thread(fn, *args):
    t = threading.Thread(target=fn, args=args, daemon=True)
    t.start()
    return t
