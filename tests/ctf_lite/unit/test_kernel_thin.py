"""P1-4 内核做薄：noop 快路径、压缩估算缓存、停滞关闭跳过。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from cici.core import Kernel, MockLLM, Recorder, Task, answer, call
from cici.core.record import read_events
from cici.drivers.compact import Compactor, estimate_tokens


def _tool_spec(name: str) -> dict:
    return {"type": "function", "function": {"name": name, "parameters": {}}}


def _history() -> list[dict]:
    return [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
        {"role": "assistant", "content": "a1",
         "tool_calls": [{"id": "c1", "type": "function",
                         "function": {"name": "exec", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "exec", "content": "r1"},
        {"role": "assistant", "content": "a2",
         "tool_calls": [{"id": "c2", "type": "function",
                         "function": {"name": "exec", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c2", "name": "exec", "content": "r2"},
        {"role": "assistant", "content": "end"},
    ]


class FakeSummaryLLM:
    def __init__(self, content: str = "## 目标\n摘要"):
        self.content = content
        self.calls = 0

    def chat(self, messages, tools=None):
        self.calls += 1
        return {"role": "assistant", "content": self.content}


class TestKernelThin(unittest.TestCase):
    def test_noop_hook_fast_path(self):
        """before_call 返回同一对象 → 不 deepcopy、不校验、不发 compacted。"""
        with tempfile.TemporaryDirectory() as td:
            rec = Recorder(Path(td) / "t.jsonl", model="m")
            events = []
            llm = MockLLM([call("exec", {"command": "a"}), answer("done")])
            k = Kernel(llm, lambda n, a: "ok", tools=[_tool_spec("exec")],
                       before_call=lambda msgs: msgs, recorder=rec,
                       on_event=events.append, retry_base=0)
            with mock.patch("cici.core.kernel.copy.deepcopy") as mdc:
                r = k.run(Task(instruction="x"))
            rec.close()
            rows = read_events(rec.path)
        self.assertTrue(r.ok)
        self.assertEqual(mdc.call_count, 0)
        self.assertFalse([e for e in events if e.kind == "compacted"])
        self.assertFalse([x for x in rows if x.get("kind") == "compacted"])

    def test_changed_history_still_validated(self):
        with tempfile.TemporaryDirectory() as td:
            rec = Recorder(Path(td) / "t.jsonl", model="m")
            events = []
            k = Kernel(MockLLM([]), lambda n, a: "ok", recorder=rec,
                       on_event=events.append)
            msgs = _history()

            k.before_call = lambda m: m[:2] + m[4:]
            out = k._apply_before_call(msgs, step=2)
            self.assertEqual(out, msgs[:2] + msgs[4:])
            self.assertEqual(rec.epoch, 1)
            ok_events = [e for e in events if e.kind == "compacted"]
            self.assertTrue(any(e.data.get("ok") and e.data.get("how") == "prune"
                                for e in ok_events), ok_events)

            # 非法改写（改头）必须被 check_rewrite 拒绝并保留原 msgs
            k.before_call = lambda m: [dict(m[0], content="changed")] + m[1:]
            out2 = k._apply_before_call(msgs, step=3)
            self.assertEqual(out2, msgs)
            self.assertEqual(rec.epoch, 1)
            bad = [e for e in events if e.kind == "compacted" and not e.data.get("ok")]
            self.assertTrue(bad)
            rec.close()

    def test_compactor_estimate_incremental(self):
        msgs = [{"role": "system", "content": "s"},
                {"role": "user", "content": "u"}]
        for i in range(6):
            msgs.append({"role": "assistant", "content": f"msg {i} " + "a" * 40})
        comp = Compactor(FakeSummaryLLM(), context_tokens=100_000, reserve=1_000,
                         keep_recent=100)
        self.assertIs(comp(msgs), msgs)
        self.assertEqual(comp._est[1], estimate_tokens(msgs))
        self.assertEqual(comp._est[0], len(msgs))

        msgs2 = msgs + [{"role": "assistant", "content": "new " + "b" * 40},
                        {"role": "tool", "tool_call_id": "cX", "name": "exec",
                         "content": "ok"}]
        self.assertIs(comp(msgs2), msgs2)
        self.assertEqual(comp._est[1], estimate_tokens(msgs2))
        self.assertEqual(comp._est[0], len(msgs2))

        # 触发压缩后缓存重置；再调一次不再压缩
        fake = FakeSummaryLLM("## 目标\n压缩后的摘要")
        small = Compactor(fake, context_tokens=300, reserve=100, keep_recent=60)
        big = [{"role": "system", "content": "s"},
               {"role": "user", "content": "u"}]
        for i in range(12):
            big.append({"role": "assistant", "content": f"step {i} " + "x" * 80})
        out = small(big)
        self.assertIsNot(out, big)
        self.assertEqual(small._est, (len(out), estimate_tokens(out)))
        calls = fake.calls
        self.assertIs(small(out), out)
        self.assertEqual(fake.calls, calls)

    def test_stagnation_skipped_when_off(self):
        k = Kernel(MockLLM([]), lambda n, a: "ok", stagnation_threshold=0)
        c = {"name": "exec", "arguments": {"command": "echo hello world"}}
        with mock.patch.object(Kernel, "_cmd_signature", return_value={"hello"}) as sig:
            self.assertEqual(k._track_stagnation(c, 1), 0)
            self.assertEqual(sig.call_count, 0)
            k.stagnation_threshold = 3
            k._track_stagnation(c, 1)
            self.assertEqual(sig.call_count, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
