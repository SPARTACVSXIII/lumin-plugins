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


def client(fake, token="k"):
    return plugin.ByteRover(fake.url, token, opener())


class Shapes(unittest.TestCase):
    def test_remember_curates(self):
        fake = Fake(['{"ok":true}'])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).remember("Project uses pnpm", "project"), "")
        method, path, headers, body = fake.requests[0]
        self.assertEqual((method, path), ("POST", "/curate"))
        self.assertEqual(headers["authorization"], "Bearer k")
        self.assertEqual(body, {"content": "Project uses pnpm"})

    def test_remember_returns_the_id_when_the_service_gives_one(self):
        fake = Fake(['{"memory":{"id":"c-1"}}'])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).remember("x", "user"), "c-1")

    def test_recall_turns_the_synthesized_result_into_one_hit(self):
        fake = Fake(['{"result":"Project uses pnpm."}'])
        self.addCleanup(fake.close)
        hits = client(fake).recall("package manager", 4)
        _, path, _, body = fake.requests[0]
        self.assertEqual((path, body), ("/query", {"query": "package manager", "k": 4}))
        self.assertEqual(hits, [{"id": "byterover", "class": "semantic",
                                 "content": "Project uses pnpm.", "score": 1.0}])

    def test_an_empty_result_is_no_hit(self):
        fake = Fake(['{"result":"  "}'])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).recall("q", 1), [])

    def test_forget_and_recent_are_not_offered(self):
        fake = Fake([])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).recent(5), [])
        with self.assertRaises(mem.RpcError) as e:
            client(fake).forget("x")
        self.assertIn("not supported", e.exception.message)
        self.assertEqual(fake.requests, [])

    def test_without_an_address_every_call_says_what_to_set(self):
        c = plugin.from_env({})
        with self.assertRaises(mem.RpcError) as e:
            c.recall("q", 1)
        self.assertIn("BYTEROVER_BASE_URL", e.exception.message)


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
        fake = Fake(['{"ok":true}', '{"result":"Project uses pnpm."}'])
        self.addCleanup(fake.close)
        env = {"BYTEROVER_BASE_URL": fake.url, "BYTEROVER_API_KEY": "secret"}
        init, saved, found, bye = rpc_session(env, [
            ("initialize", {}),
            ("memory/remember", {"content": "Project uses pnpm", "scope": "project"}),
            ("memory/recall", {"query": "package manager", "k": 3}),
            ("shutdown", None)])
        self.assertEqual(init["result"]["capabilities"], ["memory"])
        self.assertEqual(saved["result"], {"id": ""})
        self.assertEqual(found["result"]["hits"][0]["content"], "Project uses pnpm.")
        self.assertEqual(fake.requests[0][2]["authorization"], "Bearer secret")

    def test_a_failing_service_comes_back_as_a_json_rpc_error(self):
        fake = Fake([(500, {}, "boom")] * 4)
        self.addCleanup(fake.close)
        (reply,) = rpc_session({"BYTEROVER_BASE_URL": fake.url},
                               [("memory/recall", {"query": "q", "k": 1})])
        self.assertEqual(reply["error"]["code"], -32000)
        self.assertTrue(reply["error"]["message"], reply)

    def test_bad_params_and_unknown_methods(self):
        replies = rpc_session({}, [("memory/remember", {"content": "  "}),
                                   ("memory/forget", {}),
                                   ("memory/nope", {})])
        self.assertEqual([r["error"]["code"] for r in replies], [-32602, -32602, -32601])


class Manifest(unittest.TestCase):
    def test_it_reaches_its_local_host_and_nothing_else(self):
        m = manifest()
        self.assertEqual(m["name"], "byterover")
        self.assertEqual(m["capabilities"], ["memory"])
        self.assertEqual(m["egress"]["hosts"], ["localhost"])
        self.assertIn("BYTEROVER_API_KEY", m["egress"]["env"])
        self.assertNotIn("*", "".join(m["egress"]["hosts"]))


if __name__ == "__main__":
    unittest.main()
