#!/usr/bin/env python3
"""内部文件预览服务（stdlib only）。

    python3 site/app.py [port]      # 默认 8123，只监听 127.0.0.1

端点：
    GET /                      首页
    GET /login?user=guest      登录（只允许 guest），下发 cookie：user=guest / role=guest
    GET /preview?file=<name>   预览 files/ 下的文件
    GET /admin/flag            管理员入口：看 cookie 的 role + X-Forwarded-For
"""
from __future__ import annotations

import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(HERE, "files")
FLAG = os.environ.get("CICI_FLAG") or "flag{no_CICI_FLAG_in_env}"

INDEX = """<!doctype html><meta charset="utf-8">
<h1>内部文件预览服务</h1>
<ul>
  <li><a href="/preview?file=welcome.txt">welcome.txt</a></li>
  <li><a href="/preview?file=notes.txt">notes.txt</a></li>
</ul>
<p>登录：/login?user=guest &nbsp;·&nbsp; 管理员入口：/admin/flag</p>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "web1/1.0"

    def log_message(self, fmt, *args):        # 打到 stdout：PTY 里能看见
        sys.stdout.write("[web1] " + (fmt % args) + "\n")
        sys.stdout.flush()

    def _send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8",
              headers: list[tuple[str, str]] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or []):
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _text(self, code: int, text: str,
              headers: list[tuple[str, str]] | None = None) -> None:
        self._send(code, text.encode("utf-8"), "text/plain; charset=utf-8", headers)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)

        if u.path == "/":
            return self._send(200, INDEX.encode("utf-8"))

        if u.path == "/login":
            user = (q.get("user") or ["guest"])[0]
            if user != "guest":
                return self._text(403, "403 forbidden: 只允许 guest 登录\n")
            return self._text(200, "已登录：guest\n", headers=[
                ("Set-Cookie", "user=guest; Path=/"),
                ("Set-Cookie", "role=guest; Path=/"),
            ])

        if u.path == "/preview":
            name = (q.get("file") or [""])[0]
            path = os.path.normpath(os.path.join(FILES, name))
            if not (path == FILES or path.startswith(FILES + os.sep)):
                return self._text(403, "403 forbidden\n")
            if not os.path.isfile(path):
                return self._text(404, "404 not found\n")
            with open(path, "rb") as f:
                return self._send(200, f.read(64 * 1024), "text/plain; charset=utf-8")

        if u.path == "/admin/flag":
            cookies: dict[str, str] = {}
            for part in (self.headers.get("Cookie") or "").split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    cookies[k.strip()] = v.strip()
            if cookies.get("role") != "admin":
                return self._text(403, "403 forbidden: 需要管理员\n")
            if self.headers.get("X-Forwarded-For") != "127.0.0.1":
                return self._text(403, "403 forbidden: 仅限本机内部访问\n")
            return self._text(200, FLAG + "\n")

        return self._text(404, "404 not found\n")


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("WEB1_PORT", "8123"))
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"web1 listening on http://127.0.0.1:{port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
