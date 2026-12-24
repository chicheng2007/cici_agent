"""Kernel.set_system_suffix：运行中追加/撤销系统规则（团队模式职责）。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cici import Kernel, MockLLM, Recorder, Task, answer, call


ECHO_TOOL = {"type": "function", "function": {"name": "echo", "parameters": {}}}


def _dispatch(name, args):
    return f"ok:{name}"


class HookLLM(MockLLM):
    """每次 chat 之后调 hook(call_no, llm)，用来模拟运行中切换 suffix。"""

    def __init__(self, script, hook):
        super().__init__(script)
        self.hook = hook

    def chat(self, messages, tools):
        msg = super().chat(messages, tools)
        self.hook(self.calls, self)
        return msg


class TestSystemSuffix(unittest.TestCase):
    def test_initial_no_suffix_keeps_system_unchanged(self):
        llm = MockLLM([answer("ok")])
        k = Kernel(llm, _dispatch, system="SYS", retry_base=0)
        r = k.run(Task(instruction="hi"))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(llm.seen[0][0], {"role": "system", "content": "SYS"})

    def test_set_suffix_applies_next_step_and_keeps_base(self):
        def hook(call_no, llm):
            if call_no == 1:
                k.set_system_suffix("【规则X】")

        llm = HookLLM([call("echo", {"text": "1"}, id="c1"), answer("done")], hook)
        k = Kernel(llm, _dispatch, tools=[ECHO_TOOL], system="SYS", retry_base=0)
        r = k.run(Task(instruction="hi"))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(len(llm.seen), 2)
        self.assertEqual(llm.seen[0][0]["content"], "SYS")
        self.assertEqual(llm.seen[1][0]["content"], "SYS\n\n【规则X】")
        self.assertTrue(llm.seen[1][0]["content"].endswith("【规则X】"))
        self.assertIn("SYS", llm.seen[1][0]["content"])
        # 其它历史消息不动
        self.assertEqual(llm.seen[1][1], {"role": "user", "content": "hi"})
        self.assertEqual(r.messages[0]["content"], "SYS\n\n【规则X】")

    def test_clear_and_switch_suffix_no_duplication(self):
        def hook(call_no, llm):
            if call_no == 1:
                k.set_system_suffix("【A】")
            elif call_no == 2:
                k.set_system_suffix("【B】")
            elif call_no == 3:
                k.set_system_suffix("")
            elif call_no == 4:
                k.set_system_suffix("【C】")
            elif call_no == 5:
                k.set_system_suffix("")

        script = [call("echo", {"text": str(i)}, id=f"c{i}") for i in range(5)]
        script.append(answer("done"))
        llm = HookLLM(script, hook)
        k = Kernel(llm, _dispatch, tools=[ECHO_TOOL], system="SYS", retry_base=0)
        r = k.run(Task(instruction="hi"))
        self.assertEqual(r.reason, "answer")
        contents = [seen[0]["content"] for seen in llm.seen]
        self.assertEqual(contents, [
            "SYS",
            "SYS\n\n【A】",
            "SYS\n\n【B】",
            "SYS",
            "SYS\n\n【C】",
            "SYS",
        ])

    def test_resume_applies_suffix_to_historical_system(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "transcript.jsonl"
            k1 = Kernel(MockLLM([answer("first")]), _dispatch, system="SYS",
                        recorder=Recorder(path), retry_base=0)
            k1.run(Task(instruction="hi"))
            llm2 = MockLLM([answer("resumed")])
            k2 = Kernel(llm2, _dispatch, system="SYS", retry_base=0)
            k2.set_system_suffix("【RES】")
            r = k2.resume(path)
            self.assertEqual(r.reason, "answer")
            self.assertEqual(llm2.seen[0][0]["content"], "SYS\n\n【RES】")


if __name__ == "__main__":
    unittest.main(verbosity=2)
