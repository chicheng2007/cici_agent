"""core/context.py 单测：初始消息 / tool_call 规范化 / 压缩钩子应用与校验。"""
from __future__ import annotations

import json
import unittest

from cici.core import context


def _history() -> list[dict]:
    return [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
        {"role": "assistant", "content": None,
         "tool_calls": [{"id": "c1", "type": "function",
                         "function": {"name": "exec", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "name": "exec", "content": "r1"},
        {"role": "assistant", "content": None,
         "tool_calls": [{"id": "c2", "type": "function",
                         "function": {"name": "exec", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c2", "name": "exec", "content": "r2"},
        {"role": "assistant", "content": "end"},
    ]


class _FakeRecorder:
    def __init__(self) -> None:
        self.checkpoints = []
        self.epoch = 0

    def checkpoint(self, msgs, step):
        self.checkpoints.append((msgs, step))
        self.epoch += 1
        return self.epoch


class TestContext(unittest.TestCase):
    def test_initial_messages_records(self):
        calls = []
        msgs = context.initial_messages(
            "SYS", "hi", record=lambda kind, step, data: calls.append((kind, step, data)))
        self.assertEqual(msgs, [
            {"role": "system", "content": "SYS"},
            {"role": "user", "content": "hi"},
        ])
        self.assertEqual(calls, [
            ("message", 0, {"role": "system", "content": "SYS"}),
            ("message", 0, {"role": "user", "content": "hi"}),
        ])
        only_sys = context.initial_messages("SYS", "")
        self.assertEqual(only_sys, [{"role": "system", "content": "SYS"}])

    def test_as_tool_call(self):
        out = context.as_tool_call({"id": "c1", "name": "x", "arguments": {"a": 1}})
        self.assertEqual(out, {
            "id": "c1", "type": "function",
            "function": {"name": "x", "arguments": '{"a": 1}'},
        })
        raw = context.as_tool_call({"id": "c2", "name": "x", "arguments": '{"a": 2}'})
        self.assertEqual(raw["function"]["arguments"], '{"a": 2}')

    def test_noop_hook_fast_path(self):
        msgs = _history()
        emits, records, rec = [], [], _FakeRecorder()
        out = context.apply_before_call(
            msgs, 2, before_call=lambda m: m, recorder=rec,
            emit=lambda *a, **k: emits.append((a, k)),
            record=lambda *a: records.append(a))
        self.assertIs(out, msgs)
        self.assertEqual(emits, [])
        self.assertEqual(records, [])
        self.assertEqual(rec.checkpoints, [])

    def test_shortened_history_checkpoints_and_emits(self):
        msgs = _history()
        new = msgs[:2] + msgs[4:]
        emits, records, rec = [], [], _FakeRecorder()
        out = context.apply_before_call(
            msgs, 2, before_call=lambda m: new, recorder=rec,
            emit=lambda *a, **k: emits.append((a, k)),
            record=lambda *a: records.append(a))
        self.assertEqual(out, new)
        self.assertEqual(len(rec.checkpoints), 1)
        self.assertEqual(rec.checkpoints[0][1], 2)
        self.assertEqual(emits[0][0][0], "compacted")
        self.assertEqual(emits[0][0][1], 2)
        data = emits[0][1]
        self.assertIs(data["ok"], True)
        self.assertEqual(data["how"], "prune")
        self.assertEqual(data["before"], 7)
        self.assertEqual(data["after"], 5)
        self.assertEqual(data["epoch"], 1)
        self.assertEqual(records[0][0], "compacted")
        self.assertEqual(records[0][2]["after"], 5)

    def test_broken_pairing_rejected(self):
        msgs = _history()
        bad = msgs + [{"role": "tool", "tool_call_id": "bogus",
                       "name": "exec", "content": "?"}]
        emits, records, rec = [], [], _FakeRecorder()
        out = context.apply_before_call(
            msgs, 3, before_call=lambda m: bad, recorder=rec,
            emit=lambda *a, **k: emits.append((a, k)),
            record=lambda *a: records.append(a))
        self.assertEqual(out, msgs)
        self.assertEqual(rec.checkpoints, [])
        data = emits[0][1]
        self.assertIs(data["ok"], False)
        self.assertIn("tool_call_id", data["error"])
        self.assertEqual(records[0][2]["ok"], False)

    def test_state_facts_injected_only_latest(self):
        msgs = _history()
        emits = []
        out1 = context.apply_before_call(
            msgs, 2, before_call=lambda m: m[:2] + m[4:],
            state_facts=lambda step: {"step": step},
            emit=lambda *a, **k: emits.append((a, k)))
        self.assertTrue(str(out1[-1].get("content")).startswith("【宿主状态】"))
        body1 = json.loads(out1[-1]["content"][len("【宿主状态】"):])
        self.assertEqual(body1, {"step": 2})

        out2 = context.apply_before_call(
            out1, 3, before_call=lambda m: m[:2] + m[4:],
            state_facts=lambda step: {"step": step},
            emit=lambda *a, **k: emits.append((a, k)))
        hosts = [m for m in out2 if str(m.get("content") or "").startswith("【宿主状态】")]
        self.assertEqual(len(hosts), 1)
        body2 = json.loads(hosts[0]["content"][len("【宿主状态】"):])
        self.assertEqual(body2, {"step": 3})


if __name__ == "__main__":
    unittest.main(verbosity=2)
