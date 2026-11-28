#!/usr/bin/env python3
"""hindsight: Hindsight memory as a `memory` plugin (#809).

Hindsight is usually self-hosted (`hindsight-api` listens on
http://localhost:8888, the default here; HINDSIGHT_BASE_URL changes it, and
so must `[egress].hosts` in plugin.toml). Every fact lives in one bank (the
namespace, `lumin` unless HINDSIGHT_NAMESPACE is set). The calls follow
Hindsight's /v1 API:

    remember  POST /v1/default/banks/{bank}/memories     (retain, async)
    recall    POST /v1/default/banks/{bank}/memories/recall
    recent    GET  /v1/default/banks/{bank}/memories/list
    forget    list with q=, PATCH each literal match to state `invalidated`

Python 3 stdlib only."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_memory as mem  # noqa: E402

DEFAULT_BASE_URL = "http://localhost:8888"


class Hindsight(mem.Provider):
    NAME = "hindsight"

    def __init__(self, base_url, token, ns, opener=None):
        headers = {"authorization": "Bearer %s" % token} if token else {}
        self.http = mem.Http(base_url, headers, opener)
        self.bank = "/v1/default/banks/%s" % mem.url_escape(ns)

    def remember(self, content, scope):
        v = self.http.call("POST", self.bank + "/memories", {
            "items": [{"content": content, "context": "lumin"}], "async": True})
        return mem.first_id(v)

    def recall(self, query, k):
        v = self.http.call("POST", self.bank + "/memories/recall", {
            "query": query, "budget": "mid", "max_tokens": 1024})
        return mem.parse_hits(v)[:k]

    def _list(self, limit, keyword=None):
        path = "%s/memories/list?state=valid&limit=%d" % (self.bank, limit)
        if keyword:
            path += "&q=%s" % mem.url_escape(keyword)
        return mem.parse_hits(self.http.call("GET", path))[:limit]

    def recent(self, k):
        return self._list(k)

    def forget(self, term):
        needle = term.strip().lower()
        if not needle:
            return 0
        removed = 0
        for h in self._list(mem.FORGET_SCAN, term):
            if needle not in h["content"].lower():
                continue
            try:
                self.http.call("PATCH", "%s/memories/%s" % (self.bank, mem.url_escape(h["id"])),
                               {"state": "invalidated", "reason": "forgotten from LUMIN"})
                removed += 1
            except mem.RpcError:
                pass
        return removed


def from_env(env=os.environ):
    return Hindsight(env.get("HINDSIGHT_BASE_URL") or DEFAULT_BASE_URL,
                     env.get("HINDSIGHT_API_KEY"),
                     mem.namespace(env.get("HINDSIGHT_NAMESPACE")))


if __name__ == "__main__":
    mem.serve(from_env())
