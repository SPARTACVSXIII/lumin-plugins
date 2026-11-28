#!/usr/bin/env python3
"""honcho: the Honcho hosted memory service as a `memory` plugin (#809).

Facts are messages of one session, written by one peer (the user), in one
workspace (the namespace, `lumin` unless HONCHO_NAMESPACE is set). The
calls follow Honcho's /v3 API:

    setup     POST /v3/workspaces, .../peers, .../sessions (get-or-create,
              once per process; a failed setup is retried on the next call)
    remember  POST .../sessions/{session}/messages
    recall    POST .../peers/{peer}/search, and with HONCHO_DIALECTIC=1 first
              POST .../peers/{peer}/chat (one model call on Honcho's side per
              recall); its answer comes first
    recent    POST .../sessions/{session}/messages/list?reverse=true
    forget    not offered: Honcho has no per-fact delete

Python 3 stdlib only; the only host it reaches is the one in plugin.toml."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumin_memory as mem  # noqa: E402

DEFAULT_BASE_URL = "https://api.honcho.dev"
PEER = "user"


class Honcho(mem.Provider):
    NAME = "honcho"

    def __init__(self, base_url, token, ns, dialectic=False, opener=None):
        headers = {"authorization": "Bearer %s" % token} if token else {}
        self.http = mem.Http(base_url, headers, opener)
        self.ns = ns
        self.dialectic = dialectic
        self.ready = False

    def _ws(self):
        return mem.url_escape(self.ns)

    def _session(self):
        return mem.url_escape("%s-memory" % self.ns)

    def _setup(self):
        if self.ready:
            return
        ws = self._ws()
        self.http.call("POST", "/v3/workspaces", {"id": self.ns})
        self.http.call("POST", "/v3/workspaces/%s/peers" % ws, {"id": PEER})
        self.http.call("POST", "/v3/workspaces/%s/sessions" % ws,
                       {"id": "%s-memory" % self.ns, "peers": {PEER: {}}})
        self.ready = True

    def remember(self, content, scope):
        self._setup()
        v = self.http.call(
            "POST", "/v3/workspaces/%s/sessions/%s/messages" % (self._ws(), self._session()),
            {"messages": [{"content": content, "peer_id": PEER}]})
        return mem.first_id(v[0] if isinstance(v, list) and v else None)

    def recall(self, query, k):
        self._setup()
        ws, peer = self._ws(), mem.url_escape(PEER)
        hits = []
        if self.dialectic and query.strip():
            v = self.http.call("POST", "/v3/workspaces/%s/peers/%s/chat" % (ws, peer),
                               {"query": query})
            answer = v.get("content") if isinstance(v, dict) else None
            if isinstance(answer, str) and answer.strip():
                hits.append(mem.hit("honcho-dialectic", answer, 1.0))
        hits += mem.parse_hits(self.http.call(
            "POST", "/v3/workspaces/%s/peers/%s/search" % (ws, peer),
            {"query": query, "limit": k}))
        return hits[:k]

    def recent(self, k):
        self._setup()
        v = self.http.call(
            "POST", "/v3/workspaces/%s/sessions/%s/messages/list?size=%d&reverse=true"
            % (self._ws(), self._session(), max(1, min(k, 100))), {})
        return mem.parse_hits(v)[:k]

    def forget(self, term):
        raise mem.RpcError(
            -32000, "honcho: forgetting single facts is not offered; delete the session "
                    "or conclusions in Honcho")


def from_env(env=os.environ):
    return Honcho(env.get("HONCHO_BASE_URL") or DEFAULT_BASE_URL, env.get("HONCHO_API_KEY"),
                  mem.namespace(env.get("HONCHO_NAMESPACE")),
                  dialectic=(env.get("HONCHO_DIALECTIC") or "").strip().lower()
                  in ("1", "true", "yes", "on"))


if __name__ == "__main__":
    mem.serve(from_env())
