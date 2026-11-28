#!/usr/bin/env python3
"""byterover: the ByteRover context tree as a `memory` plugin (#809).

BYTEROVER_BASE_URL names the service (no default: ByteRover runs where the
user runs it; list its host in plugin.toml's `[egress].hosts`). The calls:

    remember  POST /curate {content}
    recall    POST /query {query, k}; the reply is one synthesized `result`
              string, returned as a single hit
    recent    not offered (no hits)
    forget    not supported

Python 3 stdlib only."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_memory as mem  # noqa: E402


class ByteRover(mem.Provider):
    NAME = "byterover"

    def __init__(self, base_url, token, opener=None):
        headers = {"authorization": "Bearer %s" % token} if token else {}
        self.http = mem.Http(base_url, headers, opener) if base_url else None

    def _http(self):
        if self.http is None:
            raise mem.RpcError(-32000, "byterover: set BYTEROVER_BASE_URL to the service's address")
        return self.http

    def remember(self, content, scope):
        v = self._http().call("POST", "/curate", {"content": content})
        if isinstance(v, dict) and isinstance(v.get("memory"), dict):
            return mem.first_id(v["memory"], ("id",))
        return mem.first_id(v, ("id",))

    def recall(self, query, k):
        v = self._http().call("POST", "/query", {"query": query, "k": k})
        if isinstance(v, dict) and isinstance(v.get("result"), str):
            text = v["result"]
            return [mem.hit("byterover", text, 1.0)] if text.strip() else []
        return mem.parse_hits(v)[:k]

    def recent(self, k):
        return []

    def forget(self, term):
        raise mem.RpcError(-32000, "byterover: forget is not supported")


def from_env(env=os.environ):
    return ByteRover((env.get("BYTEROVER_BASE_URL") or "").strip(), env.get("BYTEROVER_API_KEY"))


if __name__ == "__main__":
    mem.serve(from_env())
