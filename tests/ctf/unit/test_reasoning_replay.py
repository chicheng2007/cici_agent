"""推理回放 / thinking 开关 / _finish_reason / 400 降级。"""
from __future__ import annotations

import json
import os
import time
import unittest
from unittest import mock

from cici.core import Kernel, LLMError, MockLLM, Task, answer, call
from cici.core.llm import OpenAILLM, sanitize


def _tool_spec(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {}}}


class TestReasoningReplay(unittest.TestCase):
    def _run(self, replay: bool):
        first = call("exec", {"command": "ls"})
        first["reasoning_content"] = "先看文件"
        llm = MockLLM([first, answer("done")])
        seen = []

        def dispatch(name, args):
            seen.append((name, args))
            return "ok"

        k = Kernel(llm, dispatch, tools=[_tool_spec("exec")],
                   replay_reasoning=replay, retry_base=0)
        r = k.run(Task(instruction="x"))
        self.assertTrue(r.ok)
        # 第 2 次模型调用收到的 messages 里应有第 1 步的 assistant
        assistant = [m for m in llm.seen[1] if m.get("role") == "assistant"][-1]
        return assistant

    def test_replay_on_keeps_reasoning_content(self):
        assistant = self._run(True)
        self.assertEqual(assistant.get("reasoning_content"), "先看文件")
        self.assertNotIn("先看文件", assistant.get("content") or "")

    def test_replay_off_drops_reasoning(self):
        assistant = self._run(False)
        self.assertNotIn("reasoning_content", assistant)


class TestSanitize(unittest.TestCase):
    def test_keep_reasoning_not_in_content(self):
        raw = {"role": "assistant", "content": "", "reasoning_content": "先想想"}
        out = sanitize(raw, keep_reasoning=True)
        self.assertEqual(out["reasoning_content"], "先想想")
        self.assertNotIn("先想想", str(out.get("content") or ""))

    def test_default_drops_reasoning(self):
        raw = {"role": "assistant", "content": "x", "reasoning_content": "想了想"}
        out = sanitize(raw)
        self.assertNotIn("reasoning_content", out)

    def test_empty_reasoning_not_replayed(self):
        raw = {"role": "assistant", "content": "x", "reasoning_content": "  "}
        self.assertNotIn("reasoning_content", sanitize(raw, keep_reasoning=True))


class TestOpenAIPayload(unittest.TestCase):
    def _call_once(self, thinking, env_effort=None, reasoning_effort=None):
        captured = {}

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return json.dumps({
                    "choices": [{
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "length",
                    }],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                }).encode()

        def fake_urlopen(req, timeout=None):
            captured["payload"] = json.loads(req.data.decode("utf-8"))
            return FakeResp()

        old = os.environ.get("CICI_REASONING_EFFORT")
        if env_effort is None:
            os.environ.pop("CICI_REASONING_EFFORT", None)
        else:
            os.environ["CICI_REASONING_EFFORT"] = env_effort
        try:
            llm = OpenAILLM(base_url="http://example.test/v1", api_key="k",
                            model="deepseek-flash", thinking=thinking,
                            reasoning_effort=reasoning_effort)
            with mock.patch("cici.core.llm.urllib.request.urlopen", fake_urlopen):
                msg = llm._chat_once([{"role": "user", "content": "hi"}], [])
        finally:
            if old is None:
                os.environ.pop("CICI_REASONING_EFFORT", None)
            else:
                os.environ["CICI_REASONING_EFFORT"] = old
        return captured["payload"], msg

    def test_thinking_enabled_and_effort(self):
        payload, msg = self._call_once(True, env_effort="high")
        self.assertEqual(payload.get("thinking"), {"type": "enabled"})
        self.assertEqual(payload.get("reasoning_effort"), "high")
        self.assertEqual(msg.get("_finish_reason"), "length")

    def test_effort_defaults_to_high(self):
        # 对齐 Pi：env 未设时也发 reasoning_effort=high
        payload, _ = self._call_once(True, env_effort=None)
        self.assertEqual(payload.get("reasoning_effort"), "high")

    def test_thinking_none_omits_fields(self):
        payload, _ = self._call_once(None)
        self.assertNotIn("thinking", payload)
        self.assertNotIn("reasoning_effort", payload)

    def test_param_overrides_env(self):
        payload, _ = self._call_once(True, env_effort="high", reasoning_effort="low")
        self.assertEqual(payload.get("reasoning_effort"), "low")

    def test_env_overrides_default(self):
        payload, _ = self._call_once(True, env_effort="low")
        self.assertEqual(payload.get("reasoning_effort"), "low")

    def test_thinking_false_omits_both_fields(self):
        payload, _ = self._call_once(False, env_effort="max")
        self.assertNotIn("thinking", payload)
        self.assertNotIn("reasoning_effort", payload)


class TestReasoning400Downgrade(unittest.TestCase):
    def test_downgrade_disables_replay_and_retries_immediately(self):
        class FakeLLM:
            model = "fake-v1"

            def __init__(self):
                self.calls = []
                self.ok_calls = 0

            def chat(self, messages, tools):
                self.calls.append([dict(m) for m in messages])
                if any(m.get("reasoning_content") for m in messages if isinstance(m, dict)):
                    raise LLMError("HTTP 400: reasoning_content is not supported")
                self.ok_calls += 1
                if self.ok_calls == 1:
                    msg = call("exec", {"command": "ls"})
                    msg["reasoning_content"] = "先看文件"
                    return msg
                return answer("done")

        def dispatch(name, args):
            return "ok"

        llm = FakeLLM()
        events = []
        k = Kernel(llm, dispatch, tools=[_tool_spec("exec")],
                   replay_reasoning=True, retry_base=5, on_event=events.append)
        t0 = time.monotonic()
        r = k.run(Task(instruction="x"))
        elapsed = time.monotonic() - t0
        self.assertTrue(r.ok)
        self.assertFalse(k.replay_reasoning)
        self.assertLess(elapsed, 1.0)  # 降级重试不该退避 5 秒
        self.assertTrue(any(getattr(e, "kind", "") == "reasoning_replay_disabled" for e in events))
        # 降级后重试的请求里已经剥掉 reasoning_content
        last_msgs = llm.calls[-1]
        self.assertFalse(any("reasoning_content" in m for m in last_msgs))


if __name__ == "__main__":
    unittest.main(verbosity=2)
