"""core/guards.py 单测：L1 RepeatGuard / L2 StageReview / L3 Stagnation 与特征函数。"""
from __future__ import annotations

import unittest

from cici.core import Kernel, MockLLM
from cici.core import guards
from cici.drivers.compact import state_facts_of


class TestRepeatGuard(unittest.TestCase):
    def test_blocks_after_three_failures_and_resets(self):
        g = guards.RepeatGuard(after=3)
        c = {"name": "exec", "arguments": {"command": "false"}}
        self.assertIsNone(g.blocked(c))
        for _ in range(3):
            g.note(c, "exit=1 bad")
        self.assertEqual(g.counts[guards.call_sig(c)], 3)
        blocked = g.blocked(c)
        self.assertIsNotNone(blocked)
        self.assertIn("相同工具参数", blocked)
        self.assertIn("3 次", blocked)
        g.note(c, "exit=0 ok")
        self.assertIsNone(g.blocked(c))
        self.assertEqual(g.counts, {})

    def test_zero_disabled(self):
        g = guards.RepeatGuard(after=0)
        c = {"name": "exec", "arguments": {}}
        g.note(c, "exit=1")
        g.note(c, "exit=1")
        self.assertEqual(g.counts, {})
        self.assertIsNone(g.blocked(c))


class TestStageReview(unittest.TestCase):
    def test_duplicates_trigger_and_advance_counter(self):
        r = guards.StageReview(every=8)
        names = ["exec", "exec", "exec", "a", "b", "c", "d", "e"]
        for name in names:
            r.note({"name": name, "arguments": {}}, "ok")
        text = r.review(1)
        self.assertIsNotNone(text)
        self.assertIn("【阶段复核】", text)
        self.assertIn("重复 3、失败 0", text)
        self.assertEqual(r.last_review_at, 8)
        self.assertIsNone(r.review(2))

    def test_distinct_and_disabled(self):
        r = guards.StageReview(every=8)
        for i in range(8):
            r.note({"name": "tool", "arguments": {"i": i}}, "ok")
        self.assertIsNone(r.review(1))
        self.assertEqual(r.last_review_at, 8)

        fails = guards.StageReview(every=8)
        for i in range(8):
            fails.note({"name": "tool", "arguments": {"i": 100 + i}}, "exit=1")
        text = fails.review(1)
        self.assertIsNotNone(text)
        self.assertIn("失败 8", text)

        off = guards.StageReview(every=0)
        off.note({"name": "x", "arguments": {}}, "ok")
        self.assertEqual(off.tool_results, 0)
        self.assertIsNone(off.review(1))


class TestStagnation(unittest.TestCase):
    def test_repeat_count_window(self):
        st = guards.Stagnation(window=3)
        c = {"name": "a", "arguments": {}}
        self.assertEqual([st.repeat_count(c, "x") for _ in range(3)], [0, 2, 3])
        self.assertEqual(st.repeat_count({"name": "a", "arguments": {"x": 1}}, "x"), 0)
        self.assertEqual(st.repeat_count(c, "different-result"), 0)

    def test_note_streak_emits_and_records(self):
        st = guards.Stagnation(window=3, threshold=3)
        emits, records = [], []
        c = {"name": "exec", "arguments": {"command": "python3 -c 'import AES'"}}

        def emit(kind, step, **data):
            emits.append((kind, step, data))

        def record(kind, step, data):
            records.append((kind, step, data))

        rets = [st.note(c, step, sig_fn=lambda _c: {"aes", "import"},
                        emit=emit, record=record)
                for step in (1, 2, 3)]
        self.assertEqual(rets, [0, 0, 3])
        self.assertEqual(st.streak, 3)
        self.assertEqual(st.last_tool, "exec")
        self.assertEqual(emits, [("stagnation", 3, {"streak": 3})])
        self.assertEqual(records, [("stagnation", 3, {"streak": 3})])

    def test_threshold_zero_escape_and_empty_sig(self):
        c = {"name": "exec", "arguments": {"command": "x y z"}}
        disabled = guards.Stagnation(threshold=0)
        emits = []
        disabled.note(c, 1, sig_fn=lambda _c: {"x"},
                      emit=lambda *a, **k: emits.append((a, k)))
        self.assertEqual(disabled.streak, 0)
        self.assertEqual(emits, [])

        esc = guards.Stagnation(threshold=0)
        for step in (1, 2, 3):
            esc.note(c, step, sig_fn=lambda _c: {"x"},
                     escape_enabled=True,
                     emit=lambda *a, **k: emits.append((a, k)))
        self.assertEqual(esc.streak, 3)
        self.assertEqual(emits, [])          # threshold=0 只更新 streak 不 emit
        esc.note(c, 4, sig_fn=lambda _c: set(), escape_enabled=True)
        self.assertEqual(esc.streak, 0)
        self.assertEqual(esc.recent_sigs, [])


class TestHelpers(unittest.TestCase):
    def test_call_sig_unserializable_and_looks_failed_table(self):
        sig = guards.call_sig({"name": "x", "arguments": {"obj": object()}})
        self.assertEqual(sig[0], "x")
        self.assertIsInstance(sig[1], str)

        cases = [
            ({"name": "x"}, "exit=0 ok", False),
            ({"name": "x"}, "exit=1 bad", True),
            ({"name": "x"}, "exit=-1 bad", True),
            ({"name": "x"}, "工具执行失败: ValueError: bad", True),
            ({"name": "x", "parse_error": "bad json"}, "whatever", True),
            ({"name": "x"}, "$ x\nok", False),
        ]
        for c, result, expected in cases:
            self.assertEqual(guards.looks_failed(c, result), expected, (c, result))

    def test_cmd_signature_filters_stopwords_and_non_commands(self):
        sig = guards.cmd_signature({"name": "exec", "arguments": {
            "command": "python3 -c \"from Crypto.Cipher import AES\""}})
        self.assertIn("crypto", sig)
        self.assertIn("aes", sig)
        self.assertNotIn("python", sig)
        self.assertNotIn("import", sig)
        self.assertEqual(guards.cmd_signature(
            {"name": "read_file", "arguments": {"path": "a.py"}}), set())
        self.assertEqual(guards.cmd_signature(
            {"name": "exec", "arguments": {"command": "   "}}), set())
        self.assertEqual(guards.cmd_signature(
            {"name": "exec", "arguments": {"script": "cat /tmp/x"}}), {"tmp"})

    def test_kernel_fail_counts_property_seen_by_state_facts(self):
        k = Kernel(MockLLM([]), lambda n, a: "ok")
        k._fail_counts = {("exec", "x" * 100): 2}
        self.assertEqual(k._fail_counts, {("exec", "x" * 100): 2})
        self.assertEqual(k._repeat.counts, {("exec", "x" * 100): 2})
        facts = state_facts_of(k, 1, "w")
        self.assertEqual(facts["failed_routes"],
                         [{"tool": "exec", "args": "x" * 80, "fails": 2}])


if __name__ == "__main__":
    unittest.main(verbosity=2)
