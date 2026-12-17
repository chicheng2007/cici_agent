"""OpenAILLM 的 HTTP 层鲁棒性：网关发疯时只能出 LLMError。

来源：`scripts/fuzz_http.py` 在 v0.5.6 上跑出 58 次逃逸（UnicodeDecodeError / TypeError /
IncompleteRead），五类都是"网络层异常没被翻译成 LLMError"。
"""
import gzip
import http.server
import json
import threading
import unittest

from cici.core.llm import LLMError, OpenAILLM


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True


def serve(mode: str):
    """起一个只回 mode 的假网关，返回 (llm, shutdown)。"""

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(n)
            body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "好"},
                                                "finish_reason": "stop"}],
                               "usage": {"prompt_tokens": 10, "completion_tokens": 2}}).encode()
            if mode == "bad_bytes":
                body = b'{"choices": [{"message": {"content": "\xff\xfe"}}]}'
            elif mode == "gzip_declared":
                body = gzip.compress(body)
            elif mode == "gzip_undeclared":
                body = gzip.compress(body)
            elif mode == "top_null":
                body = b"null"
            elif mode == "top_array":
                body = b"[1,2,3]"
            elif mode == "top_string":
                body = b'"nope"'
            elif mode == "choices_empty":
                body = b'{"choices": []}'
            elif mode == "message_null":
                body = b'{"choices": [{"message": null}]}'
            elif mode == "message_str":
                body = b'{"choices": [{"message": "str"}]}'
            elif mode == "usage_list":
                body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "好"}}],
                                   "usage": []}).encode()
            elif mode == "truncated":
                self.send_response(200)
                self.send_header("Content-Length", "500")
                self.end_headers()
                self.wfile.write(body[:10])
                self.close_connection = True
                return
            elif mode == "http_429":
                self.send_response(429)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            elif mode == "http_400":
                self.send_response(400)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            self.send_response(200)
            if mode == "gzip_declared":
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = _Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    llm = OpenAILLM(base_url=f"http://127.0.0.1:{srv.server_address[1]}",
                    api_key="k", model="m", timeout=2)
    return llm, srv


class TestHttpRobustness(unittest.TestCase):
    def _call(self, mode):
        llm, srv = serve(mode)
        try:
            return llm.chat([{"role": "user", "content": "hi"}], [])
        finally:
            srv.shutdown()
            srv.server_close()

    def _assert_llm_error(self, mode):
        with self.assertRaises(LLMError):
            self._call(mode)

    def test_bad_utf8(self):
        """A：body 不是 UTF-8 → LLMError，不是 UnicodeDecodeError。"""
        self._assert_llm_error("bad_bytes")

    def test_gzip_declared_is_decoded(self):
        """B：网关无条件 gzip 并声明了 → 要解压，不能当乱码。"""
        msg = self._call("gzip_declared")
        self.assertEqual(msg["content"], "好")
        self.assertEqual(msg["_usage"]["prompt_tokens"], 10)

    def test_gzip_undeclared_is_llm_error(self):
        """B2：压缩了却不声明 → 读不了，但只能是 LLMError。"""
        self._assert_llm_error("gzip_undeclared")

    def test_top_level_shapes(self):
        """C：顶层 null / 数组 / 字符串 → LLMError。"""
        for mode in ("top_null", "top_array", "top_string"):
            with self.subTest(mode=mode):
                self._assert_llm_error(mode)

    def test_message_shapes(self):
        """C2：choices 空 / message 为 null 或字符串 → LLMError。"""
        for mode in ("choices_empty", "message_null", "message_str"):
            with self.subTest(mode=mode):
                self._assert_llm_error(mode)

    def test_truncated_body(self):
        """D：Content-Length 没读满（IncompleteRead）→ LLMError。"""
        self._assert_llm_error("truncated")

    def test_usage_not_dict(self):
        """E：usage 是数组 → 当没有 usage，不能把内核带崩。"""
        msg = self._call("usage_list")
        self.assertEqual(msg["_usage"], {})

    def test_status_codes_carry_retryable(self):
        """F：429 可重试，400 不可重试。"""
        llm, srv = serve("http_429")
        try:
            with self.assertRaises(LLMError) as cm:
                llm.chat([{"role": "user", "content": "hi"}], [])
            self.assertTrue(cm.exception.retryable)
        finally:
            srv.shutdown()
            srv.server_close()
        llm, srv = serve("http_400")
        try:
            with self.assertRaises(LLMError) as cm:
                llm.chat([{"role": "user", "content": "hi"}], [])
            self.assertFalse(cm.exception.retryable)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
