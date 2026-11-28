#!/usr/bin/env python3
"""supermemory: the Supermemory hosted memory service as a `memory` plugin
(#809).

Every fact lives under one container tag (the namespace, `lumin` unless
SUPERMEMORY_NAMESPACE is set). The calls follow Supermemory's /v4 API:

    remember  POST /v4/memories
    recall    POST /v4/search            (hybrid mode)
    recent    POST /v4/memories/list     (newest first)
    forget    list, POST /v4/memories/forget-matching with the ids of the
              facts that literally contain the term

Forget never uses the service's agentic `query` mode, so a semantic
neighbour of the term is not forgotten. Python 3 stdlib only; the only host
it reaches is the one in plugin.toml."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_memory as mem  # noqa: E402

DEFAULT_BASE_URL = "https://api.supermemory.ai"


class Supermemory(mem.Provider):
    NAME = "supermemory"

    def __init__(self, base_url, token, ns, opener=None):
        headers = {"authorization": "Bearer %s" % token} if token else {}
        self.http = mem.Http(base_url, headers, opener)
        self.ns = ns

    def remember(self, content, scope):
        v = self.http.call("POST", "/v4/memories", {
            "memories": [{"content": content}], "containerTag": self.ns})
        # The created memory's id, else the document's.
        created = v.get("memories") if isinstance(v, dict) else None
        if isinstance(created, list) and created:
            return mem.first_id(created[0])
        return mem.first_id({"id": v.get("documentId")} if isinstance(v, dict) else None)

    def recall(self, query, k):
        v = self.http.call("POST", "/v4/search", {
            "q": query, "containerTag": self.ns, "searchMode": "hybrid", "limit": k})
        return mem.parse_hits(v)[:k]

    def _list(self, limit):
        v = self.http.call("POST", "/v4/memories/list", {
            "containerTags": [self.ns], "limit": limit,
            "sort": "createdAt", "order": "desc"})
        entries = v.get("memoryEntries") if isinstance(v, dict) else None
        return mem.parse_hits({"items": entries or []})[:limit]

    def recent(self, k):
        return self._list(k)

    def forget(self, term):
        needle = term.strip().lower()
        if not needle:
            return 0
        ids = [h["id"] for h in self._list(mem.FORGET_SCAN)
               if needle in h["content"].lower()]
        if not ids:
            return 0
        v = self.http.call("POST", "/v4/memories/forget-matching", {
            "containerTag": self.ns, "ids": ids, "reason": "forgotten from LUMIN"})
        count = v.get("count") if isinstance(v, dict) else None
        return count if isinstance(count, int) else len(ids)


def from_env(env=os.environ):
    return Supermemory(env.get("SUPERMEMORY_BASE_URL") or DEFAULT_BASE_URL,
                       env.get("SUPERMEMORY_API_KEY"),
                       mem.namespace(env.get("SUPERMEMORY_NAMESPACE")))


if __name__ == "__main__":
    mem.serve(from_env())
