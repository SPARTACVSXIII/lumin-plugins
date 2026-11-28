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


def client(fake, project="proj"):
    return plugin.RetainDb(fake.url, "rk", project, opener())


class Shapes(unittest.TestCase):
    def test_remember_writes_a_factual_memory_in_the_project(self):
        fake = Fake(['{"id":"r1","status":"stored"}'])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).remember("deploy rule", "project"), "r1")
        method, path, headers, body = fake.requests[0]
        self.assertEqual((method, path), ("POST", "/v1/memory"))
        self.assertEqual(headers["authorization"], "Bearer rk")
        self.assertEqual(headers["x-api-key"], "rk")
        self.assertEqual(body["project"], "proj")
        self.assertEqual(body["content"], "deploy rule")
        self.assertEqual((body["memory_type"], body["write_mode"]), ("factual", "sync"))

    def test_remember_reads_a_nested_id(self):
        fake = Fake(['{"memory":{"id":"r2"}}'])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).remember("x", "user"), "r2")

    def test_recall_includes_pending_writes(self):
        fake = Fake(['{"results":[{"id":"r1","content":"deploy on fridays is banned","score":0.7}]}'])
        self.addCleanup(fake.close)
        hits = client(fake).recall("deploy", 3)
        _, path, _, body = fake.requests[0]
        self.assertEqual(path, "/v1/memory/search")
        self.assertEqual((body["query"], body["top_k"], body["include_pending"]),
                         ("deploy", 3, True))
        self.assertEqual(hits[0]["content"], "deploy on fridays is banned")
        self.assertAlmostEqual(hits[0]["score"], 0.7)

    def test_forget_deletes_literal_matches_only(self):
        fake = Fake(['{"results":[{"id":"r1","content":"deploy on fridays is banned"},'
                     '{"id":"r2","content":"uses pnpm"}]}', '{}'])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).forget("Fridays"), 1)
        self.assertEqual(fake.requests[1][:2], ("DELETE", "/v1/memory/r1"))

    def test_recent_is_not_offered(self):
        fake = Fake([])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).recent(5), [])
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
        other = Fake(['{"results":[]}'] * 4)
        self.addCleanup(other.close)
        fake = Fake([(307, {"location": other.url + "/elsewhere"}, "")])
        self.addCleanup(fake.close)
        with self.assertRaises(mem.RpcError):
            client(fake).recall("q", 3)
        self.assertEqual(other.requests, [])

    def test_a_service_that_is_down_is_an_error_not_a_crash(self):
        fake = Fake([])
        fake.close()
        with self.assertRaises(mem.RpcError):
            client(fake).recall("q", 3)


class OverTheWire(unittest.TestCase):
    def test_the_memory_methods_over_json_rpc(self):
        fake = Fake(['{"id":"r9"}', '{"results":[{"id":"r9","content":"uses pnpm"}]}'])
        self.addCleanup(fake.close)
        env = {"RETAINDB_BASE_URL": fake.url, "RETAINDB_API_KEY": "secret",
               "RETAINDB_NAMESPACE": "team"}
        init, saved, found, bye = rpc_session(env, [
            ("initialize", {}),
            ("memory/remember", {"content": "uses pnpm", "scope": "project"}),
            ("memory/recall", {"query": "pnpm", "k": 3}),
            ("shutdown", None)])
        self.assertEqual(init["result"]["capabilities"], ["memory"])
        self.assertEqual(saved["result"], {"id": "r9"})
        self.assertEqual(found["result"]["hits"][0]["content"], "uses pnpm")
        self.assertEqual(fake.requests[0][3]["project"], "team")

    def test_a_failing_service_comes_back_as_a_json_rpc_error(self):
        fake = Fake([(500, {}, "boom")] * 4)
        self.addCleanup(fake.close)
        (reply,) = rpc_session({"RETAINDB_BASE_URL": fake.url},
                               [("memory/recall", {"query": "q", "k": 1})])
        self.assertEqual(reply["error"]["code"], -32000)
        self.assertTrue(reply["error"]["message"], reply)

    def test_bad_params_and_unknown_methods(self):
        replies = rpc_session({}, [("memory/remember", {"content": "  "}),
                                   ("memory/forget", {}),
                                   ("memory/nope", {})])
        self.assertEqual([r["error"]["code"] for r in replies], [-32602, -32602, -32601])


class Manifest(unittest.TestCase):
    def test_it_reaches_the_service_host_and_nothing_else(self):
        m = manifest()
        self.assertEqual(m["name"], "retaindb")
        self.assertEqual(m["capabilities"], ["memory"])
        self.assertEqual(m["egress"]["hosts"], ["api.retaindb.com"])
        self.assertIn("RETAINDB_API_KEY", m["egress"]["env"])
        self.assertNotIn("*", "".join(m["egress"]["hosts"]))


if __name__ == "__main__":
    unittest.main()
