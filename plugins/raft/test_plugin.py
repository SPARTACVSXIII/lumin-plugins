import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plugin  # noqa: E402


class RaftTest(unittest.TestCase):
    def setUp(self):
        self.got = []
        self.b = plugin.Bridge("tok", "p", emit=lambda *a, **k: self.got.append((a, k)))

    def test_wake_validation_and_dedup(self):
        self.assertEqual(self.b.wake(b'{"eventId":"e1"}')[0], 202)
        self.assertEqual(self.got[0][0][1], "raft")
        self.assertEqual(self.got[0][1], {"message_id": "e1"})
        self.assertTrue(self.b.wake(b'{"eventId":"e1"}')[1]["duplicate"])
        self.assertEqual(len(self.got), 1)
        self.assertEqual(self.b.wake(b'{"id":"x","meta":{"text":"leak"}}')[0], 400)
        self.assertEqual(self.b.wake(b'{"foo":1}')[0], 400)
        self.assertEqual(self.b.wake(b"[1]")[0], 400)
        self.assertEqual(self.b.wake(b"x" * 20000)[0], 413)

    def test_http_auth(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), plugin.make_handler(self.b))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        try:
            with urllib.request.urlopen(base + "/health") as r:
                self.assertEqual(r.status, 200)
            req = urllib.request.Request(base + "/wake", data=b'{"id":"a"}', method="POST")
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(req)
            self.assertEqual(e.exception.code, 401)
            req.add_header("x-raft-bridge-token", "tok")
            with urllib.request.urlopen(req) as r:
                self.assertEqual(r.status, 202)
                self.assertTrue(json.loads(r.read())["accepted"])
        finally:
            srv.shutdown()


if __name__ == "__main__":
    unittest.main()
