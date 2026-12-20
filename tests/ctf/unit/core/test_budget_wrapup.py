"""预算耗尽收尾（v0.35.0）：撞线前给模型一次不带工具的纯文本收尾机会。"""
from __future__ import annotations

import queue
import unittest

from cici import Budget, Kernel, MockLLM, Task, answer, call
from cici.drivers import make_check


def _spec(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {}}}


class _ToolsMock(MockLLM):
    """记录每次 chat 传入的 tools，顺便保留 MockLLM 的脚本行为。"""

    def __init__(self, script, **kw):
        super().__init__(script, **kw)
        self.tools_seen: list[list[dict]] = []

    def chat(self, messages, tools):
        self.tools_seen.append(tools)
        return super().chat(messages, tools)


class TestBudgetWrapup(unittest.TestCase):
    def test_steps_wrapup_returns_conclusion(self):
        """步数撞线：多调一次纯文本模型（tools=[]），把结论写进 answer。"""
        llm = _ToolsMock([call("echo", {"text": "hi"}), answer("结论：候选 flag{x}，已排除 AES")])
        k = Kernel(llm, lambda n, a: "hi", tools=[_spec("echo")], retry_base=0)
        r = k.run(Task(instruction="x", budget=Budget(steps=1)))
        self.assertEqual(r.reason, "steps")
        self.assertEqual(r.answer, "结论：候选 flag{x}，已排除 AES")
        self.assertIn("预算即将耗尽", llm.seen[-1][-1]["content"])
        self.assertEqual(llm.tools_seen[-1], [])
        self.assertEqual(llm.calls, 2)

    def test_wrapup_flag_becomes_success(self):
        """收尾答复里若含真 flag，直接翻成 success。"""
        llm = MockLLM([call("echo", {"text": "hi"}), answer("确认了：flag{x}")])
        k = Kernel(llm, lambda n, a: "hi", tools=[_spec("echo")], retry_base=0)
        r = k.run(Task(instruction="x", success=make_check("flag{x}"),
                       budget=Budget(steps=1)))
        self.assertEqual(r.reason, "success")
        self.assertEqual(r.answer, "确认了：flag{x}")
        self.assertEqual(r.steps, 1)

    def test_disabled_old_behavior(self):
        """budget_wrapup=False：老行为，answer=None、不多调一次模型。"""
        llm = MockLLM([call("echo", {"text": "hi"}), answer("不该到这")])
        k = Kernel(llm, lambda n, a: "hi", tools=[_spec("echo")],
                   budget_wrapup=False, retry_base=0)
        r = k.run(Task(instruction="x", budget=Budget(steps=1)))
        self.assertEqual(r.reason, "steps")
        self.assertIsNone(r.answer)
        self.assertEqual(llm.calls, 1)
        self.assertFalse(any("预算即将耗尽" in str(m.get("content"))
                             for m in r.messages))

    def test_wrapup_error_and_interactive_skip(self):
        """收尾那次 LLM 抛 LLMError 不影响退出；交互式不 wrapup。"""
        events = []
        # 脚本只有一条：收尾调用时 MockLLM 抛 LLMError
        k = Kernel(MockLLM([call("echo", {"text": "hi"})]), lambda n, a: "hi",
                   tools=[_spec("echo")], max_retries=1, retry_base=0,
                   on_event=events.append)
        r = k.run(Task(instruction="x", budget=Budget(steps=1)))
        self.assertEqual(r.reason, "steps")
        self.assertIsNone(r.answer)
        self.assertIn("mock", r.error or "")
        self.assertTrue(any(e.kind == "budget" and e.data.get("limit") == "wrapup_failed"
                            for e in events))

        inbox: queue.Queue = queue.Queue()
        llm = MockLLM([call("echo", {"text": "hi"}), answer("不该到这")])
        k2 = Kernel(llm, lambda n, a: "hi", tools=[_spec("echo")],
                    inbox=inbox, interactive=True, retry_base=0)
        r2 = k2.run(Task(instruction="x", budget=Budget(steps=1)))
        self.assertEqual(r2.reason, "steps")
        self.assertIsNone(r2.answer)
        self.assertEqual(llm.calls, 1)
        self.assertFalse(any("预算即将耗尽" in str(m.get("content"))
                             for m in r2.messages))


if __name__ == "__main__":
    unittest.main(verbosity=2)
