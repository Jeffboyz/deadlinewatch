"""Watcher tests: header profiles, decompression, refusal classification.

Runs a throwaway HTTP server on 127.0.0.1 (allowlisted for the test)
and checks the fetch behavior the live run depends on:
- a page that refuses the configured UA (403) but serves browsers is
  fetched via the browser-compatible profile, and says so;
- gzip bodies are decoded;
- a Cloudflare-style challenge page is classified as a bot challenge,
  not a generic failure;
- a host outside the allowlist is refused before any request.
"""

import gzip
import http.server
import os
import tempfile
import threading
import unittest
import urllib.error

from deadlinewatch.watcher import fetch

PAGE = "<html><head><title>Ok</title></head><body>hello deadlines</body></html>"
CHALLENGE = (
    "<html><head><title>Just a moment...</title></head>"
    "<body>challenges.cloudflare.com</body></html>"
)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the test output clean
        pass

    def do_GET(self):
        if self.path == "/ok":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/picky":
            if "Chrome" in self.headers.get("User-Agent", ""):
                body = PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(403)
        elif self.path == "/gzip":
            body = gzip.compress(PAGE.encode())
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/challenge":
            body = CHALLENGE.encode()
            self.send_response(403)
            self.send_header("Content-Type", "text/html")
            if "gzip" in self.headers.get("Accept-Encoding", ""):
                body = gzip.compress(body)
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)


class TestFetch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()
        cls.hosts = {"127.0.0.1"}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def _fetch(self, path):
        return fetch(self.url(path), self.hosts, timeout=5, retries=1,
                     backoff=0.01, user_agent="DeadlineWatchTest/0.1",
                     snapshot_dir=self.tmp)

    def test_plain_fetch(self):
        result = self._fetch("/ok")
        self.assertEqual(result.status, 200)
        self.assertIn("hello deadlines", result.text)
        self.assertEqual(result.via, "configured headers")
        self.assertTrue(os.path.exists(result.snapshot))

    def test_refusal_falls_back_to_browser_profile(self):
        result = self._fetch("/picky")
        self.assertEqual(result.status, 200)
        self.assertEqual(result.via, "browser-compatible headers")

    def test_gzip_decoded(self):
        result = self._fetch("/gzip")
        self.assertEqual(result.status, 200)
        self.assertIn("hello deadlines", result.text)

    def test_bot_challenge_classified(self):
        with self.assertRaises(urllib.error.URLError) as ctx:
            self._fetch("/challenge")
        self.assertIn("bot-challenge", str(ctx.exception))

    def test_off_allowlist_refused(self):
        with self.assertRaises(urllib.error.URLError) as ctx:
            fetch("https://example.com/", self.hosts, timeout=5, retries=0,
                  backoff=0.01, user_agent="DeadlineWatchTest/0.1",
                  snapshot_dir=self.tmp)
        self.assertIn("not on the allowlist", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
