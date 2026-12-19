"""工具并行执行与 length 截断保护。"""
from __future__ import annotations

import time
import unittest

from cici.core import Kernel, MockLLM, Task, answer


def _tool_spec(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {}}}


def _two_calls(names=("slow_a", "slow_b")) -> dict:
    return {
        "role": "assistant", "content": None,
        "tool_calls": [
            {"id": f"c{i}", "type": "function",
             "function": {"name": name, "arguments": "{}"}}
            for i, name in enumerate(names, 1)
        ],
    }


class TestParallelTools(unittest.TestCase):
    def test_two_tools_overlap_and_keep_call_order(self):
        def dispatch(name, args):
            time.sleep(0.2)
            return f"res:{name}"

        llm = MockLLM([_two_calls(), answer("done")])
        k = Kernel(llm, dispatch, tools=[_tool_spec("slow_a"), _tool_spec("slow_b")],
                   retry_base=0)
        t0 = time.monotonic()
        r = k.run(Task(instruction="x"))
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 0.35, f"两个 0.2s 工具没有并行，耗时 {elapsed:.2f}s")
        tool_msgs = [m for m in r.messages if m.get("role") == "tool"]
        self.assertEqual([m.get("name") for m in tool_msgs], ["slow_a", "slow_b"])
        self.assertEqual([m.get("tool_call_id") for m in tool_msgs], ["c1", "c2"])
        self.assertEqual([m["content"] for m in tool_msgs], ["res:slow_a", "res:slow_b"])

    def test_sequential_tool_stays_serial(self):
        order = []

        def dispatch(name, args):
            order.append(name)
            time.sleep(0.1)
            return f"res:{name}"

        llm = MockLLM([_two_calls(("session", "exec")), answer("done")])
        k = Kernel(llm, dispatch, tools=[_tool_spec("session"), _tool_spec("exec")],
                   retry_base=0)
        t0 = time.monotonic()
        r = k.run(Task(instruction="x"))
        elapsed = time.monotonic() - t0
        self.assertGreaterEqual(elapsed, 0.18)
        self.assertEqual([m.get("name") for m in r.messages if m.get("role") == "tool"],
                         ["session", "exec"])


class TestLengthProtection(unittest.TestCase):
    def test_length_truncation_skips_all_dispatch(self):
        dispatched = []

        def dispatch(name, args):
            dispatched.append((name, args))
            return "should-not-run"

        truncated = {
            "role": "assistant", "content": None, "_finish_reason": "length",
            "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "exec", "arguments": '{"command":"echo hi"}'}},
            ],
        }
        llm = MockLLM([truncated, answer("re-done")])
        k = Kernel(llm, dispatch, tools=[_tool_spec("exec")], retry_base=0)
        r = k.run(Task(instruction="x"))
        self.assertEqual(dispatched, [])
        tool_msgs = [m for m in r.messages if m.get("role") == "tool"]
        self.assertEqual(len(tool_msgs), 1)
        self.assertEqual(tool_msgs[0]["tool_call_id"], "c1")
        self.assertIn("工具调用未执行", tool_msgs[0]["content"])
        self.assertIn("token 上限", tool_msgs[0]["content"])
        self.assertIn("exec", tool_msgs[0]["content"])
        self.assertEqual(r.reason, "answer")


if __name__ == "__main__":
    unittest.main(verbosity=2)
