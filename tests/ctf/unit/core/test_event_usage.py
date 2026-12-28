"""回合事件带 usage：awaiting_input / done 的 data 带 token 汇总（TUI 收尾行 tok/s）。"""
from __future__ import annotations

import queue
import threading
import time
import unittest

from cici import Kernel, MockLLM, Task, answer

USAGE = {"prompt_tokens": 1200, "completion_tokens": 350}


def _wait_until(pred, timeout: float = 3.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


class TestEventUsage(unittest.TestCase):
    def test_done_event_carries_usage(self):
        events = []
        llm = MockLLM([answer("做完了")], usage=dict(USAGE))
        k = Kernel(llm, lambda n, a: "ok", tools=[],
                   on_event=events.append, retry_base=0)
        r = k.run(Task(instruction="你好"))
        self.assertEqual(r.reason, "answer")
        done = [e for e in events if e.kind == "done"][-1]
        u = done.data["usage"]
        self.assertEqual(u["prompt_tokens"], 1200)
        self.assertEqual(u["completion_tokens"], 350)
        self.assertEqual(u["total_tokens"], 1550)
        self.assertIn("cache_hit_tokens", u)

    def test_interactive_awaiting_input_carries_usage(self):
        inbox: queue.Queue = queue.Queue()
        events = []
        llm = MockLLM([answer("第一轮")], usage=dict(USAGE))
        k = Kernel(llm, lambda n, a: "ok", tools=[], inbox=inbox,
                   interactive=True, await_timeout=0.01,
                   on_event=events.append, retry_base=0)
        box = {}
        t = threading.Thread(target=lambda: box.setdefault(
            "r", k.run(Task(instruction="开始"))), daemon=True)
        t.start()
        self.assertTrue(_wait_until(
            lambda: any(e.kind == "awaiting_input" for e in events)))
        aw = [e for e in events if e.kind == "awaiting_input"][-1]
        self.assertEqual(aw.data["usage"]["prompt_tokens"], 1200)
        self.assertEqual(aw.data["usage"]["completion_tokens"], 350)
        self.assertTrue(t.is_alive(), "交互式应继续等待下一句")

        inbox.put(None)
        t.join(timeout=3)
        self.assertFalse(t.is_alive())
        done = [e for e in events if e.kind == "done"][-1]
        self.assertEqual(done.data["usage"]["completion_tokens"], 350)
        self.assertEqual(box["r"].reason, "answer")


if __name__ == "__main__":
    unittest.main(verbosity=2)
