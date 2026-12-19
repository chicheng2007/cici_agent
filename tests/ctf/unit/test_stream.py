"""P1-5 流式调用：SSE 解析与组装、非流式回退、空闲超时。"""
from __future__ import annotations

import io
import json
import os
import time
import unittest
import urllib.error
from unittest import mock

from cici.core.llm import LLMError, OpenAILLM


class FakeStream:
    def __init__(self, lines):
        self._lines = list(lines)
        self._i = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def readline(self):
        if self._i >= len(self._lines):
            return b""
        line = self._lines[self._i]
        self._i += 1
        time.sleep(0.002)
        if isinstance(line, bytes):
            return line
        return (line + "\n").encode("utf-8")


def _sse(lines: list[str]):
    captured = {}

    def fake_urlopen(req, timeout=None):
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        return FakeStream(lines)

    llm = OpenAILLM(base_url="http://example.test/v1", api_key="k",
                    model="deepseek-flash", stream=True)
    with mock.patch("cici.core.llm.urllib.request.urlopen", fake_urlopen):
        msg = llm._chat_once([{"role": "user", "content": "hi"}], [])
    return captured["payload"], msg


STREAM_LINES = [
    ": keepalive",
    "",
    'data: {"choices":[{"delta":{"reasoning_content":"先"}}]}',
    'data: {"choices":[{"delta":{"reasoning_content":"想"}}]}',
    'data: {"choices":[{"delta":{"content":"Hel"}}]}',
    'data: {"choices":[{"delta":{"content":"lo"}}]}',
    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function",'
    '"function":{"name":"exec","arguments":"{\\"command\\":"}}]}}]}',
    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
    '"function":{"arguments":"\\"ls\\"}"}}]}}]}',
    'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}',
    'data: {"choices":[],"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}}',
    "data: [DONE]",
]


class TestStreaming(unittest.TestCase):
    def test_sse_assembled_like_full_response(self):
        payload, msg = _sse(STREAM_LINES)
        self.assertTrue(payload.get("stream"))
        self.assertEqual(payload.get("stream_options"), {"include_usage": True})
        self.assertEqual(msg.get("role"), "assistant")
        self.assertEqual(msg.get("content"), "Hello")
        self.assertEqual(msg.get("reasoning_content"), "先想")
        self.assertEqual(msg.get("_finish_reason"), "tool_calls")
        self.assertEqual(msg.get("_usage"),
                         {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})
        self.assertEqual(msg.get("tool_calls"), [{
            "id": "call_1", "type": "function",
            "function": {"name": "exec", "arguments": '{"command":"ls"}'},
        }])

    def test_missing_tool_call_id_is_synthesized(self):
        lines = [
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,'
            '"function":{"name":"exec","arguments":"{}"}}]}}]}',
            'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}',
            "data: [DONE]",
        ]
        _, msg = _sse(lines)
        self.assertTrue(msg["tool_calls"][0]["id"])
        self.assertEqual(msg["content"], None)
        self.assertNotIn("reasoning_content", msg)

    def test_non_stream_path_kept(self):
        captured = {}

        class FakeFull:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return json.dumps({
                    "choices": [{"message": {"role": "assistant", "content": "ok"},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                }).encode()

        def fake_urlopen(req, timeout=None):
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            return FakeFull()

        llm = OpenAILLM(base_url="http://example.test/v1", api_key="k",
                        model="deepseek-flash", stream=False)
        with mock.patch("cici.core.llm.urllib.request.urlopen", fake_urlopen):
            msg = llm._chat_once([{"role": "user", "content": "hi"}], [])
        self.assertNotIn("stream", captured["payload"])
        self.assertNotIn("stream_options", captured["payload"])
        self.assertEqual(msg["content"], "ok")
        self.assertEqual(msg["_finish_reason"], "stop")

    def test_env_disables_stream(self):
        old = os.environ.get("CICI_STREAM")
        os.environ["CICI_STREAM"] = "0"
        try:
            llm = OpenAILLM(base_url="http://example.test/v1", api_key="k", model="m")
        finally:
            if old is None:
                os.environ.pop("CICI_STREAM", None)
            else:
                os.environ["CICI_STREAM"] = old
        self.assertFalse(llm.stream)

    def test_stream_400_falls_back_to_non_stream(self):
        calls = []

        class FakeFull:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return json.dumps({
                    "choices": [{"message": {"role": "assistant", "content": "ok"},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                }).encode()

        def fake_urlopen(req, timeout=None):
            payload = json.loads(req.data.decode("utf-8"))
            calls.append(payload)
            if payload.get("stream"):
                raise urllib.error.HTTPError(
                    req.full_url, 400, "Bad Request", {},
                    io.BytesIO(b'{"error":"stream_options not supported"}'))
            return FakeFull()

        llm = OpenAILLM(base_url="http://example.test/v1", api_key="k",
                        model="m", stream=True)
        with mock.patch("cici.core.llm.urllib.request.urlopen", fake_urlopen):
            msg = llm._chat_once([{"role": "user", "content": "hi"}], [])
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0].get("stream"))
        self.assertNotIn("stream", calls[1])
        self.assertFalse(llm.stream)
        self.assertEqual(msg["content"], "ok")

    def test_idle_timeout_raises_llm_error(self):
        class SlowStream(FakeStream):
            def readline(self):
                time.sleep(0.3)
                return b""

        old = os.environ.get("CICI_STREAM_IDLE_TIMEOUT")
        os.environ["CICI_STREAM_IDLE_TIMEOUT"] = "0.05"
        try:
            llm = OpenAILLM(base_url="http://example.test/v1", api_key="k",
                            model="m", stream=True)
            with mock.patch("cici.core.llm.urllib.request.urlopen",
                            lambda req, timeout=None: SlowStream([])):
                with self.assertRaises(LLMError) as cm:
                    llm._chat_once([{"role": "user", "content": "hi"}], [])
        finally:
            if old is None:
                os.environ.pop("CICI_STREAM_IDLE_TIMEOUT", None)
            else:
                os.environ["CICI_STREAM_IDLE_TIMEOUT"] = old
        self.assertIn("流式读取超时", str(cm.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
