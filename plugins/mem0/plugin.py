#!/usr/bin/env python3
"""mem0: the Mem0 hosted memory service as a `memory` plugin (#809).

Every fact lives under one Mem0 `user_id` (the namespace, `lumin` unless
MEM0_NAMESPACE is set). The calls follow Mem0's /v3 API:

    remember  POST /v3/memories/add/
    recall    POST /v3/memories/search/
    recent    POST /v3/memories/
    forget    list by keyword, DELETE /v1/memories/{id}/ per literal match

Forget only touches facts that contain the term (case-insensitive), never
semantic neighbours. Python 3 stdlib only; the only host it reaches is the
one in plugin.toml."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_memory as mem  # noqa: E402

DEFAULT_BASE_URL = "https://api.mem0.ai"


class Mem0(mem.Provider):
    NAME = "mem0"

    def __init__(self, base_url, token, ns, opener=None):
        headers = {"authorization": "Token %s" % token} if token else {}
        self.http = mem.Http(base_url, headers, opener)
        self.ns = ns

    def remember(self, content, scope):
        v = self.http.call("POST", "/v3/memories/add/", {
            "messages": [{"role": "user", "content": content}],
            "user_id": self.ns})
        return mem.first_id(v)

    def recall(self, query, k):
        v = self.http.call("POST", "/v3/memories/search/", {
            "query": query, "filters": {"user_id": self.ns}, "top_k": k})
        return mem.parse_hits(v)[:k]

    def _list(self, limit, keyword=None):
        body = {"filters": {"user_id": self.ns}, "page_size": max(1, min(limit, 200))}
        if keyword:
            body["keywords"] = keyword
        return mem.parse_hits(self.http.call("POST", "/v3/memories/", body))[:limit]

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
                self.http.call("DELETE", "/v1/memories/%s/" % mem.url_escape(h["id"]))
                removed += 1
            except mem.RpcError:
                pass
        return removed


def from_env(env=os.environ):
    return Mem0(env.get("MEM0_BASE_URL") or DEFAULT_BASE_URL,
                env.get("MEM0_API_KEY"), mem.namespace(env.get("MEM0_NAMESPACE")))


if __name__ == "__main__":
    mem.serve(from_env())
