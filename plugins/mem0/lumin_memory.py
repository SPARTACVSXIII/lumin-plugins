"""Shared helper for LUMIN `memory` plugins (Python 3 stdlib only).

Vendored into every memory plugin directory by ``plugins/sync-lib.sh``; edit
the copy in ``plugins/_lib`` and re-run the script.

A memory plugin subclasses :class:`Provider` (remember, recall, recent,
forget) and calls :func:`serve`. The helper speaks the ``memory/*`` methods
of crates/lumin-plugin/PROTOCOL.md, turns a hosted service's JSON into
hits, and makes the one kind of HTTP request such a plugin needs: a JSON
call that follows no redirect (a token must not leave for another host) and
reads a bounded reply. Requests go through the proxy the host sets in
``HTTP_PROXY`` / ``HTTPS_PROXY``, which only lets the manifest's
``[egress].hosts`` through.
"""
import json
import sys
import urllib.error
import urllib.request

import lumin_rpc as rpc  # noqa: F401  (re-exported for plugins)
from lumin_rpc import RpcError

TIMEOUT = 8
MAX_BODY = 4 * 1024 * 1024
FORGET_SCAN = 100


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url, code, "redirect to %s refused" % newurl, headers, fp)


def default_opener():
    return urllib.request.build_opener(NoRedirect)


def truncate(text, n=200):
    return text[:n]


def url_escape(s):
    """Percent-encode everything but ``A-Za-z0-9-_.~`` (a path segment)."""
    out = []
    for b in s.encode("utf-8"):
        c = chr(b)
        if c.isascii() and (c.isalnum() or c in "-_.~"):
            out.append(c)
        else:
            out.append("%%%02X" % b)
    return "".join(out)


def namespace(raw):
    """The namespace every fact lives under: ``lumin`` unless ``raw`` is
    set. Characters the services refuse become ``-``; at most 100."""
    raw = (raw or "").strip() or "lumin"
    clean = "".join(c if (c.isascii() and c.isalnum()) or c in "-_" else "-"
                    for c in raw)[:100]
    return clean or "lumin"


class Http:
    """One service's JSON API: ``call(method, path, body)``."""

    def __init__(self, base_url, headers=None, opener=None):
        self.base_url = base_url.rstrip("/")
        self.headers = dict(headers or {})
        self.opener = opener or default_opener()

    def call(self, method, path, body=None):
        url = self.base_url + path
        data = None
        headers = {"accept": "application/json",
                   "user-agent": "lumin-memory-plugin"}
        headers.update(self.headers)
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["content-type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=TIMEOUT) as resp:
                text = resp.read(MAX_BODY).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            detail = e.read(2048).decode("utf-8", "replace") if e.fp else ""
            e.close()
            raise RpcError(-32000, "%s: HTTP %d: %s" % (url, e.code, truncate(detail or e.reason)))
        except (urllib.error.URLError, OSError) as e:
            raise RpcError(-32000, "%s: %s" % (url, getattr(e, "reason", e)))
        if not text.strip():
            return None
        try:
            return json.loads(text)
        except ValueError as e:
            raise RpcError(-32000, "%s: bad JSON: %s" % (url, e))


def hit(id_, content, score):
    return {"id": id_, "class": "semantic", "content": content, "score": score}


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def parse_hits(v):
    """``{"results"|"memories"|"items"|"data"|"memoryEntries": [...]}`` or a
    bare array to hits. Items are strings, or objects with ``content`` /
    ``text`` / ``memory`` / ``chunk``. A missing score is ``1/(rank+1)``."""
    arr = None
    if isinstance(v, dict):
        for k in ("results", "memories", "items", "data", "memoryEntries"):
            if isinstance(v.get(k), list):
                arr = v[k]
                break
    elif isinstance(v, list):
        arr = v
    out = []
    for i, item in enumerate(arr or []):
        rank = 1.0 / (i + 1)
        if isinstance(item, str):
            out.append(hit(str(i), item, rank))
            continue
        if not isinstance(item, dict):
            continue
        content = next((item[k] for k in ("content", "text", "memory", "chunk")
                        if isinstance(item.get(k), str)), None)
        if content is None:
            continue
        raw_id = item.get("id")
        if isinstance(raw_id, str):
            id_ = raw_id
        elif raw_id is not None:
            id_ = json.dumps(raw_id)
        else:
            id_ = str(i)
        score = next((float(item[k]) for k in ("score", "relevance", "similarity")
                      if _number(item.get(k))), rank)
        out.append(hit(id_, content, score))
    return out


def first_id(v, keys=("id", "event_id", "operation_id")):
    """The id of the thing a write created, or ``""``."""
    if isinstance(v, dict):
        for k in keys:
            if v.get(k) is not None:
                return v[k] if isinstance(v[k], str) else json.dumps(v[k])
    return ""


class Provider:
    """What a memory plugin implements. Each method works on one service."""

    NAME = "memory"
    VERSION = "0.1.0"

    def remember(self, content, scope):
        raise NotImplementedError

    def recall(self, query, k):
        raise NotImplementedError

    def recent(self, k):
        raise NotImplementedError

    def forget(self, term):
        raise NotImplementedError


def handler(provider):
    """The ``handle(method, params)`` of a JSON-RPC plugin over `provider`."""

    def handle(method, params):
        if method == "initialize":
            return {"name": provider.NAME, "version": provider.VERSION,
                    "capabilities": ["memory"], "tools": []}
        if method == "memory/remember":
            content = params.get("content")
            if not isinstance(content, str) or not content.strip():
                raise RpcError(-32602, "content is required")
            return {"id": provider.remember(content, params.get("scope") or "project") or ""}
        if method == "memory/recall":
            k = max(1, int(params.get("k") or 5))
            return {"hits": provider.recall(params.get("query") or "", k)[:k]}
        if method == "memory/recent":
            k = max(1, int(params.get("k") or 5))
            return {"hits": provider.recent(k)[:k]}
        if method == "memory/forget":
            term = params.get("term")
            if not isinstance(term, str):
                raise RpcError(-32602, "term is required")
            return {"removed": provider.forget(term)}
        if method == "shutdown":
            return None
        raise RpcError(-32601, "method not found: %s" % method)

    return handle


def serve(provider):
    rpc.run(handler(provider), sys.stdin, sys.stdout)
