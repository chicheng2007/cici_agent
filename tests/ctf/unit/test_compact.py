"""上下文压缩：触发、切分、摘要追加、失败/截断放弃。"""
from __future__ import annotations

import json
import unittest

from cici.core.kernel import check_rewrite, verify_pairing
from cici.core.llm import LLMError
from cici.drivers.compact import SUMMARY_MARKER, Compactor, state_facts_of


class SummaryLLM:
    def __init__(self, resp=None, exc=None):
        self.resp = resp
        self.exc = exc
        self.calls = []

    def chat(self, messages, tools=None):
        self.calls.append((messages, tools))
        if self.exc is not None:
            raise self.exc
        return dict(self.resp or {})


def _seq(n_turns: int = 20, body_chars: int = 120) -> list[dict]:
    msgs = [
        {"role": "system", "content": "你是 agent"},
        {"role": "user", "content": "题目：找 flag"},
    ]
    for i in range(n_turns):
        msgs.append({
            "role": "assistant",
            "content": f"step {i} " + "a" * body_chars,
            "tool_calls": [{
                "id": f"call_{i}", "type": "function",
                "function": {"name": "exec", "arguments": json.dumps({"command": f"echo {i}"})},
            }],
        })
        msgs.append({
            "role": "tool", "tool_call_id": f"call_{i}", "name": "exec",
            "content": f"out {i} " + "b" * body_chars,
        })
    msgs.append({"role": "assistant", "content": "final answer"})
    return msgs


def _compactor(llm, **kw):
    defaults = dict(context_tokens=1000, reserve=100, keep_recent=300)
    defaults.update(kw)
    return Compactor(llm, **defaults)


class TestStateFactsOf(unittest.TestCase):
    def test_state_facts_of_kernel_fields_and_cap(self):
        class FakeK:
            _solved = True
            _fail_counts = {("exec", "x" * 100): 2, ("py", "short"): 1}

        facts = state_facts_of(FakeK(), 7, "/ws/alias")
        self.assertEqual(facts["step"], 7)
        self.assertEqual(facts["cwd"], "/ws/alias")
        self.assertTrue(facts["solved"])
        routes = facts["failed_routes"]
        self.assertEqual(len(routes), 2)
        self.assertEqual(routes[0]["tool"], "exec")
        self.assertEqual(len(routes[0]["args"]), 80)
        self.assertEqual(routes[0]["fails"], 2)
        self.assertEqual(routes[1], {"tool": "py", "args": "short", "fails": 1})

        self.assertEqual(state_facts_of(None, 1, "/x"), {
            "step": 1, "cwd": "/x", "solved": False, "failed_routes": []})


class TestCompactor(unittest.TestCase):
    def test_compacts_and_passes_kernel_validation(self):
        msgs = _seq()
        usage = {"prompt_tokens": 50, "completion_tokens": 20}
        llm = SummaryLLM({
            "role": "assistant",
            "content": "## 目标\n找回 flag\n## 下一步\n继续",
            "_usage": usage,
        })
        comp = _compactor(llm)
        usages = []
        comp.on_usage = lambda src, u: usages.append((src, u))

        out = comp(msgs)
        self.assertIsNot(out, msgs)
        self.assertLess(len(out), len(msgs))
        ok, how = check_rewrite(msgs, out)
        self.assertTrue(ok, how)
        self.assertEqual(how, "prune+append")
        self.assertIsNone(verify_pairing(out))

        # 头部 system + 首条 user 原样保留
        self.assertEqual(out[:2], msgs[:2])
        # 尾部保留最新消息，摘要追加在最后一条 user
        self.assertIn(msgs[-1], out[:-1])
        self.assertEqual(out[-1]["role"], "user")
        self.assertIn(SUMMARY_MARKER, out[-1]["content"])
        self.assertIn("## 目标", out[-1]["content"])

        req_msgs, req_tools = llm.calls[0]
        self.assertEqual(req_tools, [])
        prompt = req_msgs[-1]["content"]
        self.assertIn("## 目标", prompt)
        self.assertIn("## 关键上下文", prompt)
        self.assertIn("更早的对话", prompt)
        self.assertIn("step 0", prompt)
        self.assertEqual(usages, [("compact", usage)])

    def test_below_threshold_is_noop_same_list(self):
        msgs = _seq(n_turns=2)
        llm = SummaryLLM({"content": "不应调用"})
        comp = Compactor(llm, context_tokens=128_000, reserve=16_384)
        out = comp(msgs)
        self.assertIs(out, msgs)
        self.assertEqual(llm.calls, [])

    def test_llm_error_returns_original(self):
        msgs = _seq()
        llm = SummaryLLM(exc=LLMError("HTTP 500"))
        out = _compactor(llm)(msgs)
        self.assertIs(out, msgs)

    def test_length_response_returns_original(self):
        msgs = _seq()
        llm = SummaryLLM({"role": "assistant", "content": "半截摘要",
                          "_finish_reason": "length"})
        out = _compactor(llm)(msgs)
        self.assertIs(out, msgs)

    def test_empty_response_returns_original(self):
        msgs = _seq()
        llm = SummaryLLM({"role": "assistant", "content": "   "})
        out = _compactor(llm)(msgs)
        self.assertIs(out, msgs)

    def test_update_prompt_mentions_previous_summary(self):
        msgs = _seq()
        # 在旧消息里放一份上一轮摘要
        msgs.insert(2, {"role": "user", "content": f"{SUMMARY_MARKER}\n旧摘要内容"})
        llm = SummaryLLM({"role": "assistant", "content": "## 目标\n更新后的摘要"})
        out = _compactor(llm)(msgs)
        self.assertIsNot(out, msgs)
        prompt = llm.calls[0][0][-1]["content"]
        self.assertIn("上一份摘要", prompt)
        self.assertIn("旧摘要内容", prompt)
        self.assertIn("并入", prompt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
