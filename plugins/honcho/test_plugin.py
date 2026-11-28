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


def client(fake, dialectic=False):
    return plugin.Honcho(fake.url, "hk", "lumin", dialectic, opener())


SETUP = ['{"id":"lumin"}', '{"id":"user"}', '{"id":"lumin-memory"}']


class Shapes(unittest.TestCase):
    def test_remember_sets_up_workspace_peer_and_session_once(self):
        fake = Fake(SETUP + ['[{"id":"msg1","content":"Works in UTC+7","peer_id":"user"}]',
                             '[{"id":"msg2","content":"x","peer_id":"user"}]'])
        self.addCleanup(fake.close)
        c = client(fake)
        self.assertEqual(c.remember("Works in UTC+7", "user"), "msg1")
        self.assertEqual(c.remember("x", "user"), "msg2")
        reqs = [(m, p) for m, p, _, _ in fake.requests]
        self.assertEqual(reqs, [
            ("POST", "/v3/workspaces"),
            ("POST", "/v3/workspaces/lumin/peers"),
            ("POST", "/v3/workspaces/lumin/sessions"),
            ("POST", "/v3/workspaces/lumin/sessions/lumin-memory/messages"),
            ("POST", "/v3/workspaces/lumin/sessions/lumin-memory/messages")])
        self.assertEqual(fake.requests[0][3], {"id": "lumin"})
        self.assertEqual(fake.requests[2][3], {"id": "lumin-memory", "peers": {"user": {}}})
        self.assertEqual(fake.requests[3][3],
                         {"messages": [{"content": "Works in UTC+7", "peer_id": "user"}]})
        self.assertEqual(fake.requests[0][2]["authorization"], "Bearer hk")

    def test_a_failed_setup_is_retried(self):
        fake = Fake([(500, {}, "down")] + SETUP + ['[{"id":"m"}]'])
        self.addCleanup(fake.close)
        c = client(fake)
        with self.assertRaises(mem.RpcError):
            c.remember("x", "user")
        self.assertFalse(c.ready)
        self.assertEqual(c.remember("x", "user"), "m")

    def test_recall_with_the_dialectic_puts_its_answer_first(self):
        fake = Fake(SETUP + ['{"content":"The user works from Bangkok time."}',
                             '[{"id":"msg1","content":"Works in UTC+7","peer_id":"user"}]'])
        self.addCleanup(fake.close)
        hits = client(fake, dialectic=True).recall("what timezone?", 5)
        chat, search = fake.requests[3], fake.requests[4]
        self.assertEqual(chat[1], "/v3/workspaces/lumin/peers/user/chat")
        self.assertEqual(chat[3], {"query": "what timezone?"})
        self.assertEqual(search[1], "/v3/workspaces/lumin/peers/user/search")
        self.assertEqual(search[3], {"query": "what timezone?", "limit": 5})
        self.assertEqual(hits[0]["id"], "honcho-dialectic")
        self.assertIn("Bangkok", hits[0]["content"])
        self.assertEqual(hits[1]["content"], "Works in UTC+7")

    def test_recall_without_the_dialectic_only_searches(self):
        fake = Fake(SETUP + ['[{"id":"msg1","content":"Works in UTC+7"}]'])
        self.addCleanup(fake.close)
        hits = client(fake).recall("timezone", 5)
        self.assertEqual(len(fake.requests), 4)
        self.assertEqual([h["content"] for h in hits], ["Works in UTC+7"])

    def test_recent_reads_the_session_newest_first(self):
        fake = Fake(SETUP + ['[{"id":"a","content":"one"},{"id":"b","content":"two"}]'])
        self.addCleanup(fake.close)
        hits = client(fake).recent(2)
        self.assertEqual(
            fake.requests[3][1],
            "/v3/workspaces/lumin/sessions/lumin-memory/messages/list?size=2&reverse=true")
        self.assertEqual([h["id"] for h in hits], ["a", "b"])

    def test_forget_is_refused_with_the_reason(self):
        fake = Fake([])
        self.addCleanup(fake.close)
        with self.assertRaises(mem.RpcError) as e:
            client(fake).forget("UTC")
        self.assertIn("not offered", e.exception.message)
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
        fake = Fake(SETUP + ['[{"id":"msg9"}]'] + ['[{"id":"m1","content":"Works in UTC+7"}]'])
        self.addCleanup(fake.close)
        env = {"HONCHO_BASE_URL": fake.url, "HONCHO_API_KEY": "secret",
               "HONCHO_DIALECTIC": "0"}
        init, saved, found, forgot, bye = rpc_session(env, [
            ("initialize", {}),
            ("memory/remember", {"content": "Works in UTC+7", "scope": "user"}),
            ("memory/recall", {"query": "timezone", "k": 3}),
            ("memory/forget", {"term": "UTC"}),
            ("shutdown", None)])
        self.assertEqual(init["result"]["capabilities"], ["memory"])
        self.assertEqual(saved["result"], {"id": "msg9"})
        self.assertEqual(found["result"]["hits"][0]["content"], "Works in UTC+7")
        self.assertIn("not offered", forgot["error"]["message"])
        self.assertEqual(fake.requests[0][2]["authorization"], "Bearer secret")

    def test_the_dialectic_is_opt_in_by_environment(self):
        self.assertFalse(plugin.from_env({}).dialectic)
        self.assertTrue(plugin.from_env({"HONCHO_DIALECTIC": "1"}).dialectic)

    def test_a_failing_service_comes_back_as_a_json_rpc_error(self):
        fake = Fake([(500, {}, "boom")] * 4)
        self.addCleanup(fake.close)
        (reply,) = rpc_session({"HONCHO_BASE_URL": fake.url},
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
        self.assertEqual(m["name"], "honcho")
        self.assertEqual(m["capabilities"], ["memory"])
        self.assertEqual(m["egress"]["hosts"], ["api.honcho.dev"])
        self.assertIn("HONCHO_API_KEY", m["egress"]["env"])
        self.assertNotIn("*", "".join(m["egress"]["hosts"]))


if __name__ == "__main__":
    unittest.main()
