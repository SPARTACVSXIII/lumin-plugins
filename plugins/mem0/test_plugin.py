import json
import os
import subprocess
import sys
import threading
import tomllib
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lumin_memory as mem  # noqa: E402
import plugin  # noqa: E402


class Fake:
    """A local HTTP server that answers each request with the next scripted
    reply (`body` text, or `(status, headers, body)`) and records what it got
    as `(method, path, headers, json body)`."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self):
                n = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(n) if n else b""
                fake.requests.append((self.command, self.path,
                                      {k.lower(): v for k, v in self.headers.items()},
                                      json.loads(raw) if raw else None))
                reply = fake.replies.pop(0) if fake.replies else "{}"
                status, headers, body = (200, {}, reply) if isinstance(reply, str) else reply
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body.encode())))
                self.end_headers()
                self.wfile.write(body.encode())

            do_GET = do_POST = do_PATCH = do_DELETE = _serve

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def opener():
    """Straight to the fake: no proxy from the environment."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), mem.NoRedirect)


def manifest():
    with open(os.path.join(HERE, "plugin.toml"), "rb") as f:
        return tomllib.load(f)


def rpc_session(env, messages):
    """Run plugin.py as the host does: JSON-RPC lines on stdin, replies on
    stdout. HTTP_PROXY points nowhere and NO_PROXY exempts the fake, so a
    request that did not honour the environment would fail."""
    full = {"PATH": os.environ.get("PATH", ""), "HTTP_PROXY": "http://127.0.0.1:9",
            "NO_PROXY": "127.0.0.1", "http_proxy": "http://127.0.0.1:9",
            "no_proxy": "127.0.0.1"}
    full.update(env)
    lines = "".join(json.dumps({"jsonrpc": "2.0", "id": i + 1, "method": m, "params": p}) + "\n"
                    for i, (m, p) in enumerate(messages))
    out = subprocess.run([sys.executable, os.path.join(HERE, "plugin.py")], input=lines,
                         capture_output=True, text=True, env=full, timeout=30, cwd=HERE)
    return [json.loads(l) for l in out.stdout.splitlines() if l.strip()]


def client(fake, ns="lumin-work"):
    return plugin.Mem0(fake.url, "k", ns, opener())


class Mem0Shapes(unittest.TestCase):
    def test_remember_posts_a_user_message_under_the_namespace(self):
        fake = Fake(['{"event_id":"ev-1","status":"PENDING"}'])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).remember("Prefers tabs", "user"), "ev-1")
        method, path, headers, body = fake.requests[0]
        self.assertEqual((method, path), ("POST", "/v3/memories/add/"))
        self.assertEqual(headers["authorization"], "Token k")
        self.assertEqual(body, {"messages": [{"role": "user", "content": "Prefers tabs"}],
                                "user_id": "lumin-work"})

    def test_recall_filters_by_namespace_and_keeps_scores(self):
        fake = Fake(['{"results":[{"id":"m-1","memory":"Prefers tabs","score":0.82}]}'])
        self.addCleanup(fake.close)
        hits = client(fake).recall("indentation", 5)
        _, path, _, body = fake.requests[0]
        self.assertEqual(path, "/v3/memories/search/")
        self.assertEqual(body, {"query": "indentation",
                                "filters": {"user_id": "lumin-work"}, "top_k": 5})
        self.assertEqual(hits, [{"id": "m-1", "class": "semantic",
                                 "content": "Prefers tabs", "score": 0.82}])

    def test_recent_lists_the_namespace(self):
        fake = Fake(['{"results":[{"id":"a","memory":"one"},{"id":"b","memory":"two"}]}'])
        self.addCleanup(fake.close)
        hits = client(fake).recent(1)
        _, path, _, body = fake.requests[0]
        self.assertEqual(path, "/v3/memories/")
        self.assertEqual(body["filters"], {"user_id": "lumin-work"})
        self.assertEqual([h["id"] for h in hits], ["a"])

    def test_forget_deletes_literal_matches_only(self):
        fake = Fake(['{"count":2,"results":[{"id":"m-1","memory":"Prefers tabs"},'
                     '{"id":"m-2","memory":"Uses vim"}]}',
                     '{"message":"Memory deleted successfully!"}'])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).forget("TABS"), 1)
        self.assertEqual(len(fake.requests), 2)
        _, path, _, body = fake.requests[0]
        self.assertEqual(path, "/v3/memories/")
        self.assertEqual(body["keywords"], "TABS")
        self.assertEqual(fake.requests[1][:2], ("DELETE", "/v1/memories/m-1/"))

    def test_forgetting_nothing_asks_nothing(self):
        fake = Fake([])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).forget("   "), 0)
        self.assertEqual(fake.requests, [])


class Failures(unittest.TestCase):
    def test_an_http_error_names_the_status(self):
        fake = Fake([(401, {}, '{"detail":"bad key"}')])
        self.addCleanup(fake.close)
        with self.assertRaises(mem.RpcError) as e:
            client(fake).recall("q", 3)
        self.assertIn("HTTP 401", e.exception.message)
        self.assertIn("bad key", e.exception.message)

    def test_a_redirect_is_not_followed_and_the_token_goes_nowhere_else(self):
        other = Fake(['{"results":[]}'])
        self.addCleanup(other.close)
        fake = Fake([(307, {"location": other.url + "/v3/memories/search/"}, "")])
        self.addCleanup(fake.close)
        with self.assertRaises(mem.RpcError):
            client(fake).recall("q", 3)
        self.assertEqual(other.requests, [])

    def test_a_service_that_is_down_is_an_error_not_a_crash(self):
        fake = Fake([])
        url = fake.url
        fake.close()
        with self.assertRaises(mem.RpcError):
            plugin.Mem0(url, None, "lumin", opener()).recall("q", 1)


class OverTheWire(unittest.TestCase):
    def test_the_memory_methods_over_json_rpc(self):
        fake = Fake(['{"event_id":"ev-9"}',
                     '{"results":[{"id":"m-1","memory":"Prefers tabs","score":0.5}]}'])
        self.addCleanup(fake.close)
        env = {"MEM0_BASE_URL": fake.url, "MEM0_API_KEY": "secret",
               "MEM0_NAMESPACE": "team a/b"}
        init, saved, found, bye = rpc_session(env, [
            ("initialize", {}),
            ("memory/remember", {"content": "Prefers tabs", "scope": "user"}),
            ("memory/recall", {"query": "tabs", "k": 3}),
            ("shutdown", None)])
        self.assertEqual(init["result"]["capabilities"], ["memory"])
        self.assertEqual(saved["result"], {"id": "ev-9"})
        self.assertEqual(found["result"]["hits"][0]["content"], "Prefers tabs")
        self.assertIsNone(bye["result"])
        self.assertEqual(fake.requests[0][2]["authorization"], "Token secret")
        self.assertEqual(fake.requests[0][3]["user_id"], "team-a-b")

    def test_a_failing_service_comes_back_as_a_json_rpc_error(self):
        fake = Fake([(500, {}, "boom")])
        self.addCleanup(fake.close)
        (reply,) = rpc_session({"MEM0_BASE_URL": fake.url},
                               [("memory/recall", {"query": "q", "k": 1})])
        self.assertEqual(reply["error"]["code"], -32000)
        self.assertIn("HTTP 500", reply["error"]["message"])

    def test_bad_params_and_unknown_methods(self):
        replies = rpc_session({}, [("memory/remember", {"content": "  "}),
                                   ("memory/forget", {}),
                                   ("memory/nope", {})])
        self.assertEqual([r["error"]["code"] for r in replies], [-32602, -32602, -32601])


class Manifest(unittest.TestCase):
    def test_it_reaches_the_service_host_and_nothing_else(self):
        m = manifest()
        self.assertEqual(m["name"], "mem0")
        self.assertEqual(m["capabilities"], ["memory"])
        self.assertEqual(m["egress"]["hosts"], ["api.mem0.ai"])
        self.assertIn("MEM0_API_KEY", m["egress"]["env"])

    def test_the_default_base_url_is_on_that_host(self):
        self.assertEqual(plugin.DEFAULT_BASE_URL, "https://api.mem0.ai")
        self.assertEqual(mem.namespace(None), "lumin")


if __name__ == "__main__":
    unittest.main()
