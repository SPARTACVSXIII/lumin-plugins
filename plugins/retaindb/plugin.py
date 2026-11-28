#!/usr/bin/env python3
"""retaindb: the RetainDB memory service as a `memory` plugin (#809).

Facts live in one RetainDB project (`lumin` unless RETAINDB_NAMESPACE is
set) for one user id. The calls follow RetainDB's v1 API:

    remember  POST /v1/memory
    recall    POST /v1/memory/search      (pending writes included)
    recent    not offered (no hits)
    forget    search, DELETE /v1/memory/{id} for each literal match

The key goes in both `Authorization: Bearer` and `x-api-key`. Python 3
stdlib only; the only host it reaches is the one in plugin.toml."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_memory as mem  # noqa: E402

DEFAULT_BASE_URL = "https://api.retaindb.com"
USER = "lumin"


class RetainDb(mem.Provider):
    NAME = "retaindb"

    def __init__(self, base_url, token, project, opener=None):
        headers = {"authorization": "Bearer %s" % token, "x-api-key": token} if token else {}
        self.http = mem.Http(base_url, headers, opener)
        self.project = project

    def remember(self, content, scope):
        v = self.http.call("POST", "/v1/memory", {
            "project": self.project, "user_id": USER, "content": content,
            "memory_type": "factual", "importance": 0.7, "write_mode": "sync"})
        if isinstance(v, dict) and isinstance(v.get("memory"), dict) and "id" not in v:
            return mem.first_id(v["memory"], ("id",))
        return mem.first_id(v, ("id",))

    def recall(self, query, k):
        v = self.http.call("POST", "/v1/memory/search", {
            "project": self.project, "user_id": USER, "query": query,
            "top_k": k, "include_pending": True})
        return mem.parse_hits(v)[:k]

    def recent(self, k):
        return []

    def forget(self, term):
        needle = term.strip().lower()
        if not needle:
            return 0
        removed = 0
        for h in self.recall(term, 20):
            if needle not in h["content"].lower():
                continue
            try:
                self.http.call("DELETE", "/v1/memory/%s" % mem.url_escape(h["id"]))
                removed += 1
            except mem.RpcError:
                pass
        return removed


def from_env(env=os.environ):
    return RetainDb(env.get("RETAINDB_BASE_URL") or DEFAULT_BASE_URL, env.get("RETAINDB_API_KEY"),
                    (env.get("RETAINDB_NAMESPACE") or "").strip() or "lumin")


if __name__ == "__main__":
    mem.serve(from_env())
