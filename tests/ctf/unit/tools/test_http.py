"""http 工具：GET / POST / 状态码 / 持久 cookie / 自定义头 / 连接失败。"""
from __future__ import annotations

import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cici.tools import build


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a):        # 别往 stderr 刷日志
        pass

    def _send(self, code: int, body: bytes, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/hello":
            self._send(200, b"hello http")
        elif self.path == "/set-cookie":
            self._send(200, b"cookie set", {"Set-Cookie": "role=guest; Path=/"})
        elif self.path == "/whoami":
            got = self.headers.get("Cookie", "")
            self._send(200, f"cookie={got}".encode())
        elif self.path == "/hdr":
            self._send(200, ("x-test=" + self.headers.get("X-Test", "")).encode())
        elif self.path == "/404":
            self._send(404, b"not here")
        else:
            self._send(200, b"root")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        self._send(200, b"echo:" + body)


class TestHttpTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        cls.port = cls.srv.server_address[1]
        cls.t = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.work = Path(self._tmp.name)
        self.specs, self.dispatch = build(self.work, tools=["http"])
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        cleanup = getattr(self.dispatch, "cleanup", None)
        if cleanup:
            cleanup()
        self._tmp.cleanup()

    # -- 接线 --------------------------------------------------------------
    def test_registered(self):
        names = [s["function"]["name"] for s in self.specs]
        self.assertIn("http", names)

    def test_only_with_tools_flag(self):
        specs, _ = build(self.work, tools=[])
        self.assertNotIn("http", [s["function"]["name"] for s in specs])

    # -- 基本请求 ----------------------------------------------------------
    def test_get_ok(self):
        out = self.dispatch("http", {"url": self.base + "/hello"})
        self.assertIn("HTTP 200", out)
        self.assertIn("hello http", out)

    def test_404_is_returned_not_raised(self):
        out = self.dispatch("http", {"url": self.base + "/404"})
        self.assertIn("HTTP 404", out)
        self.assertIn("not here", out)

    def test_post_body(self):
        out = self.dispatch("http", {"url": self.base + "/echo", "method": "POST",
                                     "body": "abc=1"})
        self.assertIn("echo:abc=1", out)

    def test_custom_header(self):
        out = self.dispatch("http", {"url": self.base + "/hdr",
                                     "headers": {"X-Test": "xyz"}})
        self.assertIn("x-test=xyz", out)

    # -- cookie 持久 -------------------------------------------------------
    def test_cookie_persists_across_calls(self):
        self.dispatch("http", {"url": self.base + "/set-cookie"})
        out = self.dispatch("http", {"url": self.base + "/whoami"})
        self.assertIn("role=guest", out)

    # -- 边界 --------------------------------------------------------------
    def test_missing_url(self):
        out = self.dispatch("http", {})
        self.assertIn("缺少 url", out)

    def test_connection_failed(self):
        out = self.dispatch("http", {"url": "http://127.0.0.1:1/x", "timeout": 3})
        self.assertIn("请求失败", out)


if __name__ == "__main__":
    unittest.main()
