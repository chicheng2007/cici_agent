"""L2 阶段复核 + L3 stalled（v0.32.0）。"""
from __future__ import annotations

import queue
import threading
import time
import unittest

from cici import Kernel, MockLLM, Task, answer, call


def _spec(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {}}}


def _wait_until(pred, timeout: float = 3.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


class TestStageReview(unittest.TestCase):
    def test_review_injected_after_eight_repeats(self):
        script = [call("echo", {"text": "x"}, id=f"c{i}") for i in range(8)] + [answer("done")]
        k = Kernel(MockLLM(script), lambda n, a: "ok", tools=[_spec("echo")], retry_base=0)
        r = k.run(Task(instruction="x"))
        reviews = [m for m in r.messages
                   if m.get("role") == "user" and "【阶段复核】" in str(m.get("content"))]
        self.assertEqual(len(reviews), 1)
        msg = reviews[0]["content"]
        self.assertIn("最近 8 次工具调用", msg)
        self.assertIn("重复 8", msg)
        self.assertIn("失败 0", msg)
        self.assertIn("当前假设", msg)

    def test_no_review_without_pattern_or_when_off(self):
        script = [call("echo", {"text": f"x{i}"}, id=f"c{i}") for i in range(8)]
        script += [answer("done")]
        k = Kernel(MockLLM(script), lambda n, a: "ok", tools=[_spec("echo")], retry_base=0)
        r = k.run(Task(instruction="x"))
        self.assertFalse(any("【阶段复核】" in str(m.get("content"))
                             for m in r.messages))

        script2 = [call("echo", {"text": "x"}, id=f"d{i}") for i in range(8)] + [answer("done")]
        k2 = Kernel(MockLLM(script2), lambda n, a: "ok", tools=[_spec("echo")],
                    retry_base=0, review_every=0)
        r2 = k2.run(Task(instruction="x"))
        self.assertFalse(any("【阶段复核】" in str(m.get("content"))
                             for m in r2.messages))


class TestStalled(unittest.TestCase):
    def test_stalled_after_three_answers_without_success(self):
        k = Kernel(MockLLM([answer("a"), answer("b"), answer("c")]),
                   lambda n, a: "", tools=[], retry_base=0)
        r = k.run(Task(instruction="x", success=lambda tail: False))
        self.assertEqual(r.reason, "stalled")
        self.assertFalse(r.ok)
        self.assertEqual(r.steps, 3)
        self.assertEqual(k.llm.calls, 3)

    def test_interactive_does_not_stall(self):
        inbox: queue.Queue = queue.Queue()
        events = []
        llm = MockLLM([answer("a"), answer("b")])
        k = Kernel(llm, lambda n, a: "", tools=[], inbox=inbox, interactive=True,
                   await_timeout=0.01, on_event=events.append, retry_base=0)
        box = {}

        def runner():
            box["r"] = k.run(Task(instruction="x", success=lambda tail: False))

        t = threading.Thread(target=runner, daemon=True)
        t.start()
        self.assertTrue(_wait_until(
            lambda: sum(1 for e in events if e.kind == "awaiting_input") >= 1))
        self.assertTrue(t.is_alive())
        inbox.put("继续")
        self.assertTrue(_wait_until(lambda: len(llm.seen) >= 2))
        self.assertTrue(_wait_until(
            lambda: sum(1 for e in events if e.kind == "awaiting_input") >= 2))
        self.assertTrue(t.is_alive(), "交互式不应因无成功证据被 stalled 踹掉")
        inbox.put(None)
        t.join(timeout=3)
        self.assertFalse(t.is_alive())
        self.assertNotEqual(box["r"].reason, "stalled")
        self.assertEqual(box["r"].reason, "answer")


if __name__ == "__main__":
    unittest.main(verbosity=2)
