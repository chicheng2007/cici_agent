"""交互式会话命中 success 时只记账+广播，不提前退出（TUI 会话保活）。"""
from __future__ import annotations

import queue
import threading
import time
import unittest

from cici import Kernel, MockLLM, Task, answer, call
from cici.drivers import make_check


def _tool_spec(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {}}}


def _wait_until(pred, timeout: float = 3.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


class TestInteractiveSolved(unittest.TestCase):
    def test_interactive_success_keeps_session_alive(self):
        inbox: queue.Queue = queue.Queue()
        events = []
        llm = MockLLM([answer("解出 flag{abcd}"), answer("第二轮回答")])
        k = Kernel(llm, lambda n, a: "ok", tools=[], inbox=inbox,
                   interactive=True, await_timeout=0.01,
                   on_event=events.append, retry_base=0)
        box = {}

        def runner():
            box["r"] = k.run(Task(instruction="开始", success=make_check(None)))

        t = threading.Thread(target=runner, daemon=True)
        t.start()
        self.assertTrue(_wait_until(
            lambda: any(e.kind == "solved" for e in events)
            and any(e.kind == "awaiting_input" for e in events)))
        self.assertTrue(t.is_alive(), "交互式命中 success 后不应退出")
        self.assertTrue(any(e.kind == "solved" for e in events))

        inbox.put("第二句")
        self.assertTrue(_wait_until(lambda: len(llm.seen) >= 2))
        self.assertTrue(_wait_until(
            lambda: sum(1 for e in events if e.kind == "awaiting_input") >= 2))
        self.assertTrue(t.is_alive(), "第二轮答完仍应等待下一句")

        inbox.put(None)
        t.join(timeout=3)
        self.assertFalse(t.is_alive())
        r = box["r"]
        self.assertEqual(r.reason, "success")
        self.assertEqual(r.answer, "解出 flag{abcd}")

    def test_non_interactive_success_returns_immediately(self):
        llm = MockLLM([answer("flag{abcd}")])
        k = Kernel(llm, lambda n, a: "ok", tools=[], retry_base=0)
        r = k.run(Task(instruction="开始", success=make_check(None)))
        self.assertEqual(r.reason, "success")
        self.assertEqual(r.answer, "flag{abcd}")

    def test_tool_result_flag_does_not_exit_interactive(self):
        inbox: queue.Queue = queue.Queue()
        events = []
        llm = MockLLM([call("exec", {"command": "echo flag{abcd}"}), answer("看到了")])
        k = Kernel(llm, lambda n, a: "flag{abcd}", tools=[_tool_spec("exec")],
                   inbox=inbox, interactive=True, await_timeout=0.01,
                   on_event=events.append, retry_base=0)
        box = {}

        def runner():
            box["r"] = k.run(Task(instruction="开始", success=make_check(None)))

        t = threading.Thread(target=runner, daemon=True)
        t.start()
        self.assertTrue(_wait_until(
            lambda: any(e.kind == "solved" for e in events)
            and any(e.kind == "awaiting_input" for e in events)))
        self.assertTrue(t.is_alive(), "工具输出里的 flag 不应让交互式会话退出")

        inbox.put(None)
        t.join(timeout=3)
        self.assertFalse(t.is_alive())
        self.assertEqual(box["r"].reason, "success")


if __name__ == "__main__":
    unittest.main(verbosity=2)
