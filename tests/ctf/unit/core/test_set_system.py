"""v0.53.0 Kernel.set_system：运行中替换基础系统提示（通用 ↔ CTF 模式）。"""
from __future__ import annotations

import unittest

from cici.core import Kernel, MockLLM, Task


def _run_two_steps(mid_hook):
    """跑两步：第 1 步后调 mid_hook(kernel) 换 system，第 2 步看 messages。"""
    llm = MockLLM([
        {"role": "assistant", "content": None,
         "tool_calls": [{"id": "c1", "type": "function",
                         "function": {"name": "echo", "arguments": "{}"}}]},
        {"role": "assistant", "content": "done"},
    ])
    k = Kernel(llm=llm, dispatch=lambda n, a: "ok", tools=[],
               system="原始提示", retry_base=0,
               on_event=lambda e: mid_hook(k, e))
    k.run(Task(instruction="hi", workspace="."))
    return llm


class TestSetSystem(unittest.TestCase):
    def test_set_system_replaces_base_next_step(self):
        def hook(k, e):
            if getattr(e, "kind", "") == "assistant":     # 第一次 assistant（带 tool_call）后换
                k.set_system("新的系统提示")

        llm = _run_two_steps(hook)
        self.assertGreaterEqual(len(llm.seen), 2)
        self.assertTrue(llm.seen[0][0]["content"].startswith("原始提示"))
        self.assertEqual(llm.seen[1][0]["role"], "system")
        self.assertTrue(llm.seen[1][0]["content"].startswith("新的系统提示"))
        self.assertNotIn("原始提示", llm.seen[1][0]["content"])

    def test_empty_text_is_ignored(self):
        def hook(k, e):
            if getattr(e, "kind", "") == "assistant":
                k.set_system("")
                self.assertEqual(k.system, "原始提示")

        llm = _run_two_steps(hook)
        self.assertTrue(llm.seen[1][0]["content"].startswith("原始提示"))

    def test_combines_with_suffix(self):
        def hook(k, e):
            if getattr(e, "kind", "") == "assistant":
                k.set_system("B")
                k.set_system_suffix("【规则】")

        llm = _run_two_steps(hook)
        self.assertEqual(llm.seen[1][0]["content"], "B\n\n【规则】")

    def test_suffix_cleared_keeps_new_base(self):
        state = {"step": 0}

        def hook(k, e):
            if getattr(e, "kind", "") != "assistant":
                return
            state["step"] += 1
            if state["step"] == 1:
                k.set_system("B")
                k.set_system_suffix("【规则】")
            else:
                k.set_system_suffix("")

        # 三步：assistant(带 tool_call) → 换 system → assistant(带 tool_call) → 撤 suffix → 终结
        llm = MockLLM([
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "c1", "type": "function",
                             "function": {"name": "echo", "arguments": "{}"}}]},
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "c2", "type": "function",
                             "function": {"name": "echo", "arguments": "{}"}}]},
            {"role": "assistant", "content": "done"},
        ])
        k = Kernel(llm=llm, dispatch=lambda n, a: "ok", tools=[],
                   system="原始提示", retry_base=0,
                   on_event=lambda e: hook(k, e))
        k.run(Task(instruction="hi", workspace="."))
        self.assertEqual(llm.seen[1][0]["content"], "B\n\n【规则】")
        self.assertEqual(llm.seen[2][0]["content"], "B")


if __name__ == "__main__":
    unittest.main(verbosity=2)
