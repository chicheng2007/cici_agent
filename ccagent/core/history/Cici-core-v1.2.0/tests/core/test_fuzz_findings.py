"""v0.5.4 审核（fuzz 轮）的回归：哨兵顺序、压缩器重排、预算/内容边界、软停、记录。

每条都是 fuzz 或手工复现过的真实行为：
seed 1028 / 1040 → 哨兵落盘顺序与内存相反；
seed 1044 → 压缩器重排/复制旧单元被接受；
seed 1000+ → `Budget(steps=None)` TypeError 逃逸；
seed 1009 → provider 返回 list content → AttributeError 逃逸。
"""
import datetime
import json
import tempfile
import unittest
from pathlib import Path

from cici import Budget, Kernel, MockLLM, Recorder, Task, answer, call, load_state
from cici.core.kernel import check_rewrite, heal_orphan_tool_calls, units_of


def make(script, **kw):
    events = []

    def dispatch(name, args):
        return args.get("text", "") if name == "echo" else f"ok:{name}"

    k = Kernel(llm=MockLLM(script), dispatch=dispatch, on_event=events.append,
               tools=[{"type": "function", "function": {"name": "echo", "parameters": {}}}],
               retry_base=0, **kw)
    return k, events


class TestHealOrder(unittest.TestCase):
    def test_returned_order_matches_history(self):
        """A：heal 返回的 added 必须是历史里的先后顺序（否则落盘顺序反了）。"""
        msgs = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "a", "arguments": "{}"}},
                {"id": "c2", "type": "function", "function": {"name": "b", "arguments": "{}"}},
                {"id": "c3", "type": "function", "function": {"name": "c", "arguments": "{}"}},
            ]},
        ]
        added = heal_orphan_tool_calls(msgs)
        in_history = [m for m in msgs if m.get("role") == "tool"]
        self.assertEqual([m["tool_call_id"] for m in added], ["c1", "c2", "c3"])
        self.assertEqual(added, in_history)

    def test_recorded_order_matches_memory(self):
        """A2：带 recorder 时，JSONL 重建 == Result.messages（fuzz seed 1028/1040）。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k, _ = make([call("echo", {"text": "a"})], max_calls_per_step=1)
                # 一次给 3 个调用，只执行 1 个，其余补哨兵
                k.llm.script[0]["tool_calls"] = [
                    {"id": f"c{i}", "type": "function",
                     "function": {"name": "echo", "arguments": "{}"}} for i in (1, 2, 3)
                ]
                k.recorder = rec
                r = k.run(Task(instruction="x", budget=Budget(steps=1)))
            rebuilt = load_state(path)["messages"]
            self.assertEqual(rebuilt, r.messages)
            self.assertEqual([m["tool_call_id"] for m in r.messages if m["role"] == "tool"],
                             ["c1", "c2", "c3"])


class TestCompactionRejectReorder(unittest.TestCase):
    def test_moved_unit_rejected(self):
        """B：把旧消息挪到末尾（不带 tool_call id）→ 拒。"""
        old = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "题"},
            {"role": "assistant", "content": "早期证据"},
            {"role": "assistant", "content": "后一句"},
        ]
        swapped = [old[0], old[1], old[3], old[2]]
        ok, how = check_rewrite(old, swapped)
        self.assertFalse(ok, f"重排被接受了: {how}")

    def test_duplicated_unit_rejected(self):
        """B2：把旧单元再贴一份到末尾 → 拒。"""
        old = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "题"},
            {"role": "assistant", "content": "早期证据"},
        ]
        duplicated = old + [dict(old[2])]
        ok, how = check_rewrite(old, duplicated)
        self.assertFalse(ok, f"重复被接受了: {how}")

    def test_normal_prune_append_still_ok(self):
        old = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "题"},
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "e", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "name": "e", "content": "结果 1"},
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": "c2", "type": "function", "function": {"name": "e", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c2", "name": "e", "content": "结果 2"},
        ]
        new = old[:2] + old[4:] + [{"role": "system", "content": "[摘要]"}]
        ok, how = check_rewrite(old, new)
        self.assertTrue(ok, how)
        self.assertEqual(how, "prune+append")


class TestBudgetAndContentBoundaries(unittest.TestCase):
    def test_steps_none_does_not_escape(self):
        """C：Budget(steps=None) 不许把 TypeError 抛出来（fuzz 最高频逃逸）。"""
        k, _ = make([answer("不该到这")])
        r = k.run(Task(instruction="x", budget=Budget(steps=None)))
        self.assertEqual(r.reason, "steps")
        self.assertEqual(r.steps, 0)

    def test_steps_string_is_coerced(self):
        k, _ = make([answer("好")])
        r = k.run(Task(instruction="x", budget=Budget(steps="2")))
        self.assertEqual(r.reason, "answer")

    def test_list_content_does_not_crash(self):
        """C2：provider 返回分段 content（list）时，工具解析不能崩（fuzz seed 1009）。"""
        k, _ = make([{"role": "assistant", "content": ["段落一", "段落二"]}])
        r = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(len(r.messages), 3)

    def test_resume_empty_history_is_fatal(self):
        """C3：空日志续跑返回 fatal，而不是抛 ValueError。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "empty.jsonl"
            path.write_text("", encoding="utf-8")
            k, _ = make([answer("x")])
            r = k.resume(path)
            self.assertEqual(r.reason, "fatal")
            self.assertIn("没有可续跑的历史", r.error)


class TestStopIsPerRun(unittest.TestCase):
    def test_stop_does_not_leak_to_next_run(self):
        """D：request_stop 只作用于当前 run；同一个 Kernel 复用不能秒杀第二次。"""
        k, _ = make([answer("一"), answer("二")])
        k.request_stop()
        r1 = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r1.reason, "interrupted")
        r2 = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r2.reason, "answer")


class TestActionLines(unittest.TestCase):
    def test_two_action_lines_each_get_own_arguments(self):
        """E：两行 Action 的 tail 不能互相吞（多步 ReAct 全废）。"""
        from cici.core.llm import parse_text_calls
        body = 'Action: look\n{"path": "a"}\nAction: read_file\n{"path": "b"}'
        calls = parse_text_calls(body, valid_names={"look", "read_file"})
        self.assertEqual([c["name"] for c in calls], ["look", "read_file"])
        self.assertEqual(calls[0]["arguments"], {"path": "a"})
        self.assertEqual(calls[1]["arguments"], {"path": "b"})
        for c in calls:
            self.assertIsNone(c["parse_error"])


class TestRecordSafety(unittest.TestCase):
    def test_unserializable_field_does_not_kill_run(self):
        """F：策略往消息里塞 datetime，记录不能把 run 带走。"""

        def dirty(msgs):
            return msgs + [{"role": "system", "content": "[摘要]", "at": datetime.datetime.now()}]

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k, _ = make([call("echo", {"text": "a"}), answer("结束")], before_call=dirty)
                k.recorder = rec
                r = k.run(Task(instruction="x", budget=Budget(steps=3)))
            self.assertEqual(r.reason, "answer")
            rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertTrue(rows)
            load_state(path)   # 能重建


if __name__ == "__main__":
    unittest.main()
