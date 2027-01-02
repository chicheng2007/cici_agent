"""#32：上下文窗口探测 + CICI_CONTEXT_WINDOW 兜底；finish_reason=length 无人调用时追加「继续」。"""
from __future__ import annotations

import os
import unittest
from unittest import mock

from cici import providers
from cici.core import Kernel, MockLLM, Task
from cici.drivers import assemble
from cici.drivers.assemble import Assemble, build_kernel, swap_llm


class FakeLLM:
    def __init__(self, model="local-x", base_url="http://127.0.0.1:9/v1", api_key="k"):
        self.model = model
        self.base_url = base_url
        self.api_key = api_key

    def chat(self, messages, tools):
        return {"content": "ok"}


class TestContextWindow(unittest.TestCase):
    def setUp(self):
        providers.clear_context_cache()
        self._env = os.environ.pop("CICI_CONTEXT_WINDOW", None)

    def tearDown(self):
        if self._env is not None:
            os.environ["CICI_CONTEXT_WINDOW"] = self._env
        else:
            os.environ.pop("CICI_CONTEXT_WINDOW", None)
        providers.clear_context_cache()

    def test_env_table_fallback_order(self):
        os.environ["CICI_CONTEXT_WINDOW"] = "32768"
        self.assertEqual(providers.context_window_for("deepseek-flash"), 32768)
        self.assertEqual(providers.context_window_for("whatever"), 32768)
        os.environ["CICI_CONTEXT_WINDOW"] = "abc"          # 非法值忽略
        self.assertEqual(providers.context_window_for("deepseek-flash"), 128_000)
        self.assertEqual(providers.context_window_for("kimi-k3.1-pro"), 256_000)
        self.assertEqual(providers.context_window_for("MiniMax-M4"), 200_000)
        self.assertEqual(providers.context_window_for("unknown-model"), 128_000)

    def test_detect_shapes_and_margin_and_cache(self):
        calls = []

        def fake_json(url, key, timeout=3.0):
            calls.append(url)
            if "h:4" in url:
                return None
            if url.endswith("/v1/models"):
                return {"data": [{"id": "llama-x", "max_model_len": 32768}]}
            if url.endswith("/props"):
                if "h:2" in url:
                    return {"default_generation_settings": {}}   # 没 n_ctx → 继续探 /health
                return {"default_generation_settings": {"n_ctx": 20480}}
            if url.endswith("/health"):
                return {"max_context": 65536}
            if url.endswith("/models"):
                return {"data": [{"id": "m-meta", "meta": {"n_ctx": 4096}},
                                 {"id": "m-ctx", "context_length": 8192}]}
            return None

        with mock.patch.object(providers, "_ctx_json", side_effect=fake_json):
            # /models 的 max_model_len（base 带 /v1）
            self.assertEqual(providers.context_window_for("llama-x", "http://h:1/v1", "k"),
                             int(32768 * 0.8))
            n_calls = len(calls)
            # 第二次同样参数走缓存，不再发请求
            self.assertEqual(providers.context_window_for("llama-x", "http://h:1/v1", "k"),
                             int(32768 * 0.8))
            self.assertEqual(len(calls), n_calls)
            # /models 里没有该模型 → 探 /props 的 n_ctx
            self.assertEqual(providers.context_window_for("other-model", "http://h:1/v1", "k"),
                             int(20480 * 0.8))
            # /props 也没有 → /health 的 max_context
            calls.clear()
            self.assertEqual(providers.context_window_for("zzz", "http://h:2/v1", "k"),
                             int(65536 * 0.8))
            self.assertTrue(any(u.endswith("/health") for u in calls))
            # 无 /v1 的 base：只问 /models，不拼 /props /health
            calls.clear()
            self.assertEqual(providers.context_window_for("m-ctx", "http://h:3", "k"),
                             int(8192 * 0.8))
            self.assertEqual(providers.context_window_for("m-meta", "http://h:3", "k"),
                             int(4096 * 0.8))
            self.assertFalse(any(u.endswith("/props") for u in calls))
            # 全失败 → 兜底 128K
            calls.clear()
            self.assertEqual(providers.context_window_for("nope", "http://h:4/v1", "k"), 128_000)

    def test_detect_false_skips_network(self):
        with mock.patch.object(providers, "_ctx_json", side_effect=AssertionError("不该发请求")):
            self.assertEqual(
                providers.context_window_for("x", "http://h:1/v1", "k", detect=False), 128_000)

    def test_assemble_uses_window_and_swap_syncs(self):
        def fake_json(url, key, timeout=3.0):
            if url.endswith("/models"):
                return {"data": [{"id": "local-x", "context_length": 32768},
                                 {"id": "local-y", "context_length": 8192}]}
            return None

        with mock.patch.object(providers, "_ctx_json", side_effect=fake_json):
            llm = FakeLLM(model="local-x")
            _k, hooks = build_kernel(llm=llm, dispatch=lambda n, a: "",
                                     system="s", opts=Assemble(model="local-x", ws="/tmp"))
            self.assertEqual(hooks["compactor"].context_tokens, int(32768 * 0.8))
            swap_llm(_k, hooks, llm, "local-y")
            self.assertEqual(hooks["compactor"].context_tokens, int(8192 * 0.8))
            # 换回已知云模型时直接用表值
            swap_llm(_k, hooks, llm, "kimi-k3.1-pro")
            self.assertEqual(hooks["compactor"].context_tokens, 256_000)


class TestLengthContinue(unittest.TestCase):
    def _run(self, script):
        events = []
        k = Kernel(llm=MockLLM(script), dispatch=lambda n, a: "",
                   tools=[], on_event=lambda e: events.append(e))
        res = k.run(Task(instruction="解一下", workspace="/tmp"))
        return res, events

    def test_length_without_calls_nudges_continue(self):
        res, events = self._run([
            {"content": "前半截分析……", "_finish_reason": "length"},
            {"content": "完整答案"},
        ])
        self.assertEqual(res.reason, "answer")
        self.assertEqual(res.answer, "完整答案")
        self.assertEqual(res.steps, 2)
        trunc = [e for e in events if getattr(e, "kind", "") == "llm_truncated"]
        self.assertEqual(len(trunc), 1)
        self.assertEqual(trunc[0].data.get("action"), "continue")
        # 第二轮带上了「继续」提示
        users = [m for m in res.messages if m.get("role") == "user"
                 and "被截断" in str(m.get("content") or "")]
        self.assertEqual(len(users), 1)

    def test_at_most_two_nudges(self):
        res, events = self._run([
            {"content": "a", "_finish_reason": "length"},
            {"content": "b", "_finish_reason": "length"},
            {"content": "c", "_finish_reason": "length"},
        ])
        trunc = [e for e in events if getattr(e, "kind", "") == "llm_truncated"]
        self.assertEqual(len(trunc), 2)
        self.assertEqual(res.reason, "answer")
        self.assertEqual(res.steps, 3)

    def test_length_with_tool_calls_keeps_old_behavior(self):
        res, events = self._run([
            {"content": "", "_finish_reason": "length",
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "exec", "arguments": "{\"command\": \"ls\"}"}}]},
            {"content": "好了"},
        ])
        self.assertEqual(res.reason, "answer")
        trunc = [e for e in events if getattr(e, "kind", "") == "llm_truncated"]
        self.assertEqual(len(trunc), 0)
        # 老行为：工具调用不执行，补一条 tool 说明
        told = [m for m in res.messages if m.get("role") == "tool"
                and "未执行" in str(m.get("content") or "")]
        self.assertEqual(len(told), 1)


if __name__ == "__main__":
    unittest.main()
