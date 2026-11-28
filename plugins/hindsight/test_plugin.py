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


def client(fake, ns="lumin", token=None):
    return plugin.Hindsight(fake.url, token, ns, opener())


class Shapes(unittest.TestCase):
    def test_remember_retains_asynchronously_in_the_bank(self):
        fake = Fake(['{"success":true,"bank_id":"lumin","items_count":1,"async":true,"operation_id":"op-1"}'])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).remember("Alice owns the billing service", "project"), "op-1")
        method, path, headers, body = fake.requests[0]
        self.assertEqual((method, path), ("POST", "/v1/default/banks/lumin/memories"))
        self.assertNotIn("authorization", headers, "no key, no header")
        self.assertEqual(body, {"items": [{"content": "Alice owns the billing service",
                                           "context": "lumin"}], "async": True})

    def test_a_key_goes_as_a_bearer_token(self):
        fake = Fake(['{"operation_id":"op"}'])
        self.addCleanup(fake.close)
        client(fake, token="hk").remember("x", "user")
        self.assertEqual(fake.requests[0][2]["authorization"], "Bearer hk")

    def test_recall_asks_the_bank(self):
        fake = Fake(['{"results":[{"id":"f1","text":"Alice owns the billing service","type":"world"}]}'])
        self.addCleanup(fake.close)
        hits = client(fake).recall("who owns billing", 3)
        _, path, _, body = fake.requests[0]
        self.assertEqual(path, "/v1/default/banks/lumin/memories/recall")
        self.assertEqual(body["query"], "who owns billing")
        self.assertEqual(hits[0]["content"], "Alice owns the billing service")

    def test_the_bank_name_is_cleaned_and_escaped(self):
        fake = Fake(['{}'])
        self.addCleanup(fake.close)
        client(fake, ns=mem.namespace("my bank/1")).recall("q", 1)
        self.assertEqual(fake.requests[0][1], "/v1/default/banks/my-bank-1/memories/recall")

    def test_forget_invalidates_only_literal_matches(self):
        fake = Fake(['{"items":[{"id":"f1","text":"Alice owns the billing service"},'
                     '{"id":"f2","text":"Bob owns search"}],"total":2}', '{}'])
        self.addCleanup(fake.close)
        self.assertEqual(client(fake).forget("billing"), 1)
        self.assertEqual(fake.requests[0][:2], (
            "GET", "/v1/default/banks/lumin/memories/list?state=valid&limit=100&q=billing"))
        method, path, _, body = fake.requests[1]
        self.assertEqual((method, path), ("PATCH", "/v1/default/banks/lumin/memories/f1"))
        self.assertEqual(body["state"], "invalidated")

    def test_recent_lists_valid_memories(self):
        fake = Fake(['{"items":[{"id":"f1","text":"one"}]}'])
        self.addCleanup(fake.close)
        hits = client(fake).recent(7)
        self.assertEqual(fake.requests[0][1],
                         "/v1/default/banks/lumin/memories/list?state=valid&limit=7")
        self.assertEqual(hits[0]["id"], "f1")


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
        fake = Fake(['{"operation_id":"op-9"}',
                     '{"results":[{"id":"f1","text":"Alice owns billing"}]}'])
        self.addCleanup(fake.close)
        env = {"HINDSIGHT_BASE_URL": fake.url, "HINDSIGHT_NAMESPACE": "team"}
        init, saved, found, bye = rpc_session(env, [
            ("initialize", {}),
            ("memory/remember", {"content": "Alice owns billing", "scope": "project"}),
            ("memory/recall", {"query": "billing", "k": 3}),
            ("shutdown", None)])
        self.assertEqual(init["result"]["capabilities"], ["memory"])
        self.assertEqual(saved["result"], {"id": "op-9"})
        self.assertEqual(found["result"]["hits"][0]["content"], "Alice owns billing")
        self.assertEqual(fake.requests[0][1], "/v1/default/banks/team/memories")

    def test_a_failing_service_comes_back_as_a_json_rpc_error(self):
        fake = Fake([(500, {}, "boom")] * 4)
        self.addCleanup(fake.close)
        (reply,) = rpc_session({"HINDSIGHT_BASE_URL": fake.url},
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
        self.assertEqual(m["name"], "hindsight")
        self.assertEqual(m["capabilities"], ["memory"])
        self.assertEqual(m["egress"]["hosts"], ["localhost"])
        self.assertIn("HINDSIGHT_API_KEY", m["egress"]["env"])
        self.assertNotIn("*", "".join(m["egress"]["hosts"]))

    def test_the_default_is_the_self_hosted_api(self):
        self.assertEqual(plugin.DEFAULT_BASE_URL, "http://localhost:8888")


if __name__ == "__main__":
    unittest.main()
