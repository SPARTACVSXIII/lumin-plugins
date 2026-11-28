"""Shared helper for LUMIN tool, hook and command plugins (Python 3
stdlib only).

Vendored into every such plugin directory by ``plugins/sync-lib.sh``; edit
the copy in ``plugins/_lib`` and re-run the script. (Channel plugins use
``lumin_channel.py`` instead.)

A plugin writes ``handle(method, params)`` and calls :func:`run`. The
handler returns the JSON result of one request, or raises
:class:`RpcError`. See crates/lumin-plugin/PROTOCOL.md.
"""
import json
import sys


class RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _write(out, msg):
    out.write(json.dumps(msg, ensure_ascii=False) + "\n")
    out.flush()


def log(message, level="info", out=None):
    """Send a `log` notification (shown in the host's log)."""
    _write(out or sys.stdout,
           {"jsonrpc": "2.0", "method": "log",
            "params": {"level": level, "message": str(message)}})


def run(handle, stdin=None, stdout=None):
    """JSON-RPC stdio loop, one message per line. Returns on EOF or after
    `shutdown`."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "method" not in msg or "id" not in msg:
            continue  # notifications and stray replies
        method = msg["method"]
        try:
            result = handle(method, msg.get("params") or {})
            _write(stdout, {"jsonrpc": "2.0", "id": msg["id"], "result": result})
        except RpcError as e:
            _write(stdout, {"jsonrpc": "2.0", "id": msg["id"],
                            "error": {"code": e.code, "message": e.message}})
        except Exception as e:  # noqa: BLE001
            _write(stdout, {"jsonrpc": "2.0", "id": msg["id"],
                            "error": {"code": -32603,
                                      "message": "%s: %s" % (type(e).__name__, e)}})
        if method == "shutdown":
            return
