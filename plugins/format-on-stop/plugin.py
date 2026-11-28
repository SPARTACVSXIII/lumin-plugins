#!/usr/bin/env python3
"""format-on-stop: remembers the files the agent's `edit` and `write` calls
touched (`post_tool_use`), and when the turn ends (`stop`) runs the project's
formatter over them. It never runs git and never commits: the files are
only rewritten in place, and only when the formatter changed them.

Every formatter is used as a filter (file content on stdin, formatted
content on stdout), so a file the formatter cannot parse is left untouched
and the error comes back to the agent. Python 3 stdlib only, no network."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_rpc as rpc  # noqa: E402

NAME = "format-on-stop"
VERSION = "0.1.0"
WRITERS = ("edit", "write")
CONFIG = os.path.join(".lumin", "format-on-stop.json")
MAX_BYTES = 1024 * 1024
# The host gives a hook 10 s; stop short of that so the reply still lands.
BUDGET_SECS = 8.0
PER_FILE_SECS = 5.0

WEB = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".json", ".css", ".scss", ".html", ".vue")

STATE = {"workspace": None, "pending": {}}  # session id -> {absolute path: None}


# ---- which formatter -------------------------------------------------------

def rust_edition(path, root):
    """The edition of the nearest Cargo.toml (up to `root`) that names one."""
    d = os.path.dirname(path)
    while True:
        try:
            with open(os.path.join(d, "Cargo.toml"), encoding="utf-8") as f:
                m = re.search(r'^\s*edition\s*=\s*"(\d{4})"', f.read(), re.M)
            if m:
                return m.group(1)
        except OSError:
            pass
        if os.path.realpath(d) == os.path.realpath(root) or os.path.dirname(d) == d:
            return "2021"
        d = os.path.dirname(d)


def local_bin(root, name):
    p = os.path.join(root, "node_modules", ".bin", name)
    return p if os.access(p, os.X_OK) else None


def prettier_configured(root):
    if any(os.path.exists(os.path.join(root, n)) for n in (
            ".prettierrc", ".prettierrc.json", ".prettierrc.yaml", ".prettierrc.yml",
            ".prettierrc.js", ".prettierrc.cjs", "prettier.config.js", "prettier.config.cjs",
            "prettier.config.mjs")):
        return True
    try:
        with open(os.path.join(root, "package.json"), encoding="utf-8") as f:
            return "prettier" in json.load(f)
    except (OSError, ValueError):
        return False


def load_config(root):
    """`.lumin/format-on-stop.json`: {".ext": ["cmd", "arg", ...] | null}."""
    try:
        with open(os.path.join(root, CONFIG), encoding="utf-8") as f:
            cfg = json.load(f)
    except OSError:
        return {}
    except ValueError as e:
        raise rpc.RpcError(-32602, "%s is not valid JSON: %s" % (CONFIG, e))
    out = cfg.get("formatters", cfg) if isinstance(cfg, dict) else {}
    return {k: v for k, v in out.items()
            if k.startswith(".") and (v is None or (isinstance(v, list) and v))}


def formatter_for(path, root, config):
    """argv of the stdin->stdout formatter for `path`, or None. `{file}` in
    an argument stands for the file's path."""
    ext = os.path.splitext(path)[1].lower()
    if ext in config:
        return config[ext]
    if ext == ".rs" and shutil.which("rustfmt"):
        return ["rustfmt", "--edition", rust_edition(path, root)]
    if ext == ".py":
        if shutil.which("ruff"):
            return ["ruff", "format", "--stdin-filename", "{file}", "-"]
        if shutil.which("black"):
            return ["black", "-q", "--stdin-filename", "{file}", "-"]
    if ext == ".go" and shutil.which("gofmt"):
        return ["gofmt"]
    if ext in WEB:
        exe = local_bin(root, "prettier")
        if exe is None and prettier_configured(root):
            exe = shutil.which("prettier")
        if exe:
            return [exe, "--stdin-filepath", "{file}"]
    return None


# ---- running it ------------------------------------------------------------

def inside(path, root):
    rp, rr = os.path.realpath(path), os.path.realpath(root)
    return rp == rr or rp.startswith(rr + os.sep)


def format_file(path, argv, root, timeout):
    """Returns "changed", "unchanged" or an error string."""
    try:
        with open(path, "rb") as f:
            before = f.read(MAX_BYTES + 1)
    except OSError as e:
        return "cannot read: %s" % e
    if len(before) > MAX_BYTES:
        return "unchanged"  # too big to be worth a formatter run
    cmd = [a.replace("{file}", path) for a in argv]
    try:
        p = subprocess.run(cmd, input=before, cwd=root, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "timed out after %.0fs" % timeout
    except OSError as e:
        return "cannot run %s: %s" % (cmd[0], e)
    if p.returncode != 0:
        msg = (p.stderr or p.stdout).decode("utf-8", "replace").strip()
        return "%s exited %d: %s" % (os.path.basename(cmd[0]), p.returncode,
                                     " ".join(msg.split())[:400])
    if p.stdout == before or not p.stdout:
        return "unchanged"
    tmp = "%s.fmt-%d" % (path, os.getpid())
    try:
        with open(tmp, "wb") as f:
            f.write(p.stdout)
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return "cannot write: %s" % e
    return "changed"


def run_stop(session, root, stop_hook_active):
    files = list(STATE["pending"].pop(session, {}))
    if not files:
        return {"action": "continue"}
    changed, failed, skipped = [], [], []
    try:
        config = load_config(root)
    except rpc.RpcError as e:
        config = {}
        failed.append(e.message)
    deadline = time.monotonic() + BUDGET_SECS
    for path in files:
        rel = os.path.relpath(path, root)
        if not os.path.isfile(path) or not inside(path, root):
            continue
        argv = formatter_for(path, root, config)
        if argv is None:
            skipped.append(rel)
            continue
        left = deadline - time.monotonic()
        if left <= 0:
            skipped.append(rel)
            continue
        r = format_file(path, argv, root, min(PER_FILE_SECS, left))
        if r == "changed":
            changed.append(rel)
        elif r != "unchanged":
            failed.append("%s: %s" % (rel, r))
    if changed:
        rpc.log("format-on-stop: formatted %s" % ", ".join(changed))
    if skipped:
        rpc.log("format-on-stop: no formatter for %s" % ", ".join(skipped), "debug")
    if not failed:
        return {"action": "continue"}
    message = "format-on-stop: the formatter refused:\n- " + "\n- ".join(failed)
    if stop_hook_active:
        # Already continued once for this: report, don't loop.
        rpc.log(message, "warn")
        return {"action": "continue"}
    return {"action": "block", "message": message}


def record(session, payload, root):
    if payload.get("tool") not in WRITERS:
        return
    path = (payload.get("input") or {}).get("path")
    if not isinstance(path, str) or not path:
        return
    path = os.path.normpath(os.path.join(payload.get("cwd") or root, os.path.expanduser(path)))
    if inside(path, root):
        STATE["pending"].setdefault(session, {})[path] = None


def hook_event(params):
    payload = params.get("payload") or {}
    event = params.get("event") or payload.get("hook_event_name")
    session = payload.get("session_id") or ""
    root = payload.get("cwd") or STATE["workspace"]
    if not root:
        return {"action": "continue"}
    if event == "session_start":
        STATE["pending"].pop(session, None)
    elif event == "post_tool_use":
        record(session, payload, root)
    elif event == "stop":
        return run_stop(session, root, bool(payload.get("stop_hook_active")))
    return {"action": "continue"}


def handle(method, params):
    if method == "initialize":
        STATE["workspace"] = params.get("workspace")
        return {"name": NAME, "version": VERSION,
                "capabilities": params.get("capabilities", []), "tools": []}
    if method == "hooks/event":
        return hook_event(params)
    if method == "shutdown":
        return None
    raise rpc.RpcError(-32601, "method not found: %s" % method)


if __name__ == "__main__":
    rpc.run(handle)
