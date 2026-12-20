"""流式与模型注册表（1.6.0）。

流式的契约很小：适配器 `chat_stream(messages, tools)` 吐增量，
`Kernel(stream=True)` 聚合成与 `chat()` 相同形状的消息，同时逐段发 `assistant_delta`。
"""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cici import Budget, Kernel, MockLLM, Task, answer, call
from cici.engine.ports import LLMError
from cici.providers import OpenAILLM, ProviderRegistry


def make(script, **kw):
    events = []
    k = Kernel(MockLLM(script), lambda n, a: f"ok:{a.get('text')}",
               tools=[{"type": "function", "function": {"name": "echo", "parameters": {}}}],
               on_event=events.append, retry_base=0, **kw)
    return k, events


class TestKernelStream(unittest.TestCase):
    def test_deltas_and_final_message(self):
        k, events = make([answer("你好世界，这是流式")], stream=True)
        r = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r.reason, "answer")
        deltas = [e.data["delta"] for e in events if e.kind == "assistant_delta"]
        self.assertGreater(len(deltas), 1)
        self.assertEqual("".join(deltas), "你好世界，这是流式")
        self.assertEqual(r.messages[-1]["content"], "你好世界，这是流式")

    def test_stream_off_by_default(self):
        k, events = make([answer("整段")])
        k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertFalse([e for e in events if e.kind == "assistant_delta"])

    def test_tool_calls_are_aggregated(self):
        k, events = make([call("echo", {"text": "hi"}), answer("完")], stream=True)
        r = k.run(Task(instruction="x", budget=Budget(steps=3)))
        self.assertEqual(r.reason, "answer")
        tool_msgs = [m for m in r.messages if m.get("role") == "tool"]
        self.assertEqual(tool_msgs[0]["content"], "ok:hi")     # 参数聚合正确
        self.assertTrue([e for e in events if e.kind == "assistant_delta"])

    def test_stream_error_retries(self):
        class Flaky(MockLLM):
            def __init__(self):
                super().__init__([answer("第二次才好")])
                self.fails = 1

            def chat_stream(self, messages, tools):
                if self.fails > 0:
                    self.fails -= 1
                    raise LLMError("stream interrupted: ConnectionResetError")
                yield from super().chat_stream(messages, tools)

        events = []
        k = Kernel(Flaky(), lambda n, a: "ok", on_event=events.append, retry_base=0,
                   max_retries=3, stream=True)
        r = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(r.answer, "第二次才好")
        self.assertTrue([e for e in events if e.kind == "retry"])


class TestProviderRegistry(unittest.TestCase):
    def test_register_and_get(self):
        reg = ProviderRegistry()
        a, b = MockLLM([]), MockLLM([])
        reg.register("a", a)
        reg.register("b", b)
        self.assertEqual(reg.default, "a")
        self.assertIs(reg.get(), a)
        self.assertIs(reg.get("b"), b)
        self.assertIn("a", reg)
        self.assertEqual(len(reg), 2)

    def test_duplicate_requires_replace(self):
        reg = ProviderRegistry(default="a")
        reg.register("a", MockLLM([]))
        with self.assertRaises(ValueError):
            reg.register("a", MockLLM([]))
        reg.register("a", MockLLM([]), replace=True)

    def test_unknown(self):
        reg = ProviderRegistry()
        with self.assertRaises(KeyError):
            reg.get("nope")
        reg.register("a", MockLLM([]))
        with self.assertRaises(KeyError):
            reg.get("nope")


class _SSE(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    chunks: list[bytes] = []
    broken = False

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        if self.broken:
            # 声明 500 字节只发一点：读的时候 IncompleteRead → LLMError
            self.send_header("Content-Length", "500")
        self.end_headers()
        for c in self.chunks:
            self.wfile.write(c)
            self.wfile.flush()
        if self.broken:
            try:
                self.connection.shutdown(2)
            except OSError:
                pass
        self.close_connection = True


def serve(chunks, broken=False):
    handler = type("H", (_SSE,), {"chunks": chunks, "broken": broken})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    llm = OpenAILLM(base_url=f"http://127.0.0.1:{srv.server_address[1]}",
                    api_key="k", model="m", timeout=2)
    return llm, srv


class TestOpenAIStream(unittest.TestCase):
    def test_parses_sse(self):
        chunks = [
            b'data: {"choices":[{"delta":{"content":"\xe4\xbd\xa0"}}]}\n\n',
            b'data: {"choices":[{"delta":{"content":"\xe5\xa5\xbd"}}]}\n\n',
            b'data: {"choices":[{"delta":{},"finish_reason":"stop"}],'
            b'"usage":{"prompt_tokens":5,"completion_tokens":2}}\n\n',
            b"data: [DONE]\n\n",
        ]
        llm, srv = serve(chunks)
        try:
            got = list(llm.chat_stream([{"role": "user", "content": "x"}], []))
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual([c.get("delta") for c in got if "delta" in c], ["你", "好"])
        self.assertTrue(any(c.get("finish_reason") == "stop" for c in got))
        self.assertTrue(any(c.get("usage", {}).get("prompt_tokens") == 5 for c in got))

    def test_skips_junk_lines(self):
        chunks = [
            b"event: ping\n\n",
            b"data: not-json\n\n",
            b'data: {"choices":[{"delta":{"content":"x"}}]}\n\n',
            b"data: [DONE]\n\n",
        ]
        llm, srv = serve(chunks)
        try:
            got = list(llm.chat_stream([{"role": "user", "content": "x"}], []))
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual([c.get("delta") for c in got if "delta" in c], ["x"])

    def test_tool_call_deltas(self):
        chunks = [
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"c1",'
            b'"function":{"name":"echo","arguments":"{\\"a\\":"}}]}}]}\n\n',
            b'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
            b'"function":{"arguments":"1}"}}]}}]}\n\n',
            b"data: [DONE]\n\n",
        ]
        llm, srv = serve(chunks)
        try:
            got = list(llm.chat_stream([{"role": "user", "content": "x"}], []))
        finally:
            srv.shutdown()
            srv.server_close()
        names = [t["function"].get("name") for c in got for t in c.get("tool_calls", [])
                 if t["function"].get("name")]
        args = "".join(t["function"].get("arguments") or ""
                       for c in got for t in c.get("tool_calls", []))
        self.assertEqual(names, ["echo"])
        self.assertEqual(args, '{"a":1}')

    def test_broken_stream_does_not_crash(self):
        """半截流：按行迭代遇 EOF 只是提前结束，不抛；
        真 RST 由 chat_stream 的 except 分支兜底（内核侧那条用 MockLLM 的 LLMError 测了）。"""
        chunks = [b'data: {"choices":[{"delta":{"content":"x"}}]}\n\n']
        llm, srv = serve(chunks, broken=True)
        try:
            got = list(llm.chat_stream([{"role": "user", "content": "x"}], []))
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertTrue(any(c.get("delta") == "x" for c in got))


if __name__ == "__main__":
    unittest.main()
