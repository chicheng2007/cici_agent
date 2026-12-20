"""压缩 / 判据视图 / checkpoint / 外部用量 的专项测试（v0.4.0 复审 A/B/C/D）。"""
import json
import tempfile
import unittest
from pathlib import Path

from cici import Budget, Kernel, MockLLM, Recorder, Task, answer, call, load_messages
from cici.core.kernel import check_rewrite, units_of
from cici.core.record import read_events


def make(script, **kw):
    events = []
    seen = []

    def dispatch(name, args):
        seen.append((name, args))
        if name == "echo":
            return args.get("text", "")
        return f"ok:{name}"

    k = Kernel(
        llm=MockLLM(script),
        dispatch=dispatch,
        tools=[{"type": "function", "function": {"name": "echo", "parameters": {}}}],
        on_event=events.append,
        retry_base=0,
        **kw,
    )
    k._seen = seen
    return k, events


def prune_middle(msgs):
    """保留 system + 首条 user + 最后一个单元，删掉中间单元。"""
    return msgs[:2] + msgs[-2:] if len(msgs) > 4 else msgs


class TestTailView(unittest.TestCase):
    def test_tail_survives_compaction(self):
        """A：被 prune 掉的早期内容，判据视图仍然看得到。"""
        tails = []

        def success(tail):
            tails.append(json.dumps(tail, ensure_ascii=False))
            return False

        script = [call("echo", {"text": "flag{early}"}),
                  call("echo", {"text": "b"}),
                  call("echo", {"text": "c"})]
        k, _ = make(script, before_call=prune_middle)
        k.run(Task(instruction="x", success=success))

        self.assertTrue(tails)
        self.assertTrue(any("flag{early}" in t for t in tails),
                        "压缩后判据视图丢失了早期成绩")
        # 模型视图确实被压缩过
        self.assertNotIn("flag{early}", json.dumps(k.llm.seen[-1], ensure_ascii=False))

    def test_tail_ignores_compaction_rewrite(self):
        """A：before_call 返回新列表不影响判据视图的内容来源。"""
        tails = []

        def success(tail):
            tails.append(len(tail))
            return False

        def compact(msgs):
            return msgs[:2] if len(msgs) > 2 else msgs

        k, _ = make([call("echo", {"text": "a"}), call("echo", {"text": "b"})],
                    before_call=compact)
        k.run(Task(instruction="x", success=success))
        # 判据视图只增不减
        self.assertEqual(tails, sorted(tails))


class TestShapes(unittest.TestCase):
    def test_prune_plus_summary_append_ok(self):
        """B：丢前段 + 末尾追加摘要 = 一次通过，how=prune+append。"""
        def compact(msgs):
            return msgs[:2] + [{"role": "system", "content": "[前情摘要]"}] if len(msgs) > 4 else msgs

        k, events = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}), answer("结束")],
                         before_call=compact)
        k.run(Task(instruction="x"))
        hows = [e.data.get("how") for e in events if e.kind == "compacted" and e.data.get("ok")]
        self.assertIn("prune+append", hows)

    def test_prune_then_edit_still_rejected(self):
        """B：保留单元被改字节 + 末尾追加 → 仍然拒。"""
        def compact(msgs):
            out = [dict(m) for m in msgs]
            for m in out:
                if m.get("role") == "tool":
                    m["content"] = str(m["content"]) + "x"
            return out + [{"role": "system", "content": "摘要"}]

        k, events = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}), answer("结束")],
                         before_call=compact)
        k.run(Task(instruction="x"))
        bad = [e for e in events if e.kind == "compacted" and not e.data.get("ok")]
        self.assertTrue(bad)

    def test_added_unit_cannot_reuse_old_id(self):
        """B：追加单元复用旧 tool_call id → 拒。"""
        def compact(msgs):
            return msgs[:2] + [{
                "role": "assistant", "content": None,
                "tool_calls": [{"id": "call_echo", "type": "function",
                                "function": {"name": "echo", "arguments": "{}"}}],
            }]

        k, events = make([call("echo", {"text": "a"}), answer("结束")], before_call=compact)
        k.run(Task(instruction="x"))
        bad = [e for e in events if e.kind == "compacted" and not e.data.get("ok")]
        self.assertTrue(any("旧" in str(e.data.get("error")) for e in bad))

    def test_head_unit_never_pruned(self):
        """D2：system / 首条 user 不可删。"""
        def drop_head(msgs):
            return msgs[2:]

        k, events = make([call("echo", {"text": "a"}), answer("结束")], before_call=drop_head)
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reason, "answer")
        bad = [e for e in events if e.kind == "compacted" and not e.data.get("ok")]
        self.assertTrue(any("头部" in str(e.data.get("error")) for e in bad))
        self.assertEqual(r.messages[0]["role"], "system")

    def test_units_of_grouping(self):
        msgs = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "a"}]},
            {"role": "tool", "tool_call_id": "a", "content": "r"},
            {"role": "assistant", "content": "done"},
        ]
        units = units_of(msgs)
        self.assertEqual([len(u) for u in units], [1, 1, 2, 1])

    def test_check_rewrite_noop(self):
        msgs = [{"role": "system", "content": "s"}]
        self.assertEqual(check_rewrite(msgs, list(msgs)), (True, "noop"))


class TestCheckpoint(unittest.TestCase):
    def test_checkpoint_written_on_next_epoch(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                def compact(msgs):
                    return msgs[:2] + [{"role": "system", "content": "[摘要]"}] if len(msgs) > 4 else msgs

                k, _ = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}), answer("结束")],
                            before_call=compact)
                k.recorder = rec
                k.run(Task(instruction="x"))
            rows = read_events(path)

        ckpts = [r for r in rows if r["kind"] == "checkpoint"]
        self.assertTrue(ckpts)
        self.assertEqual(ckpts[0]["epoch"], 1)
        self.assertTrue(ckpts[0]["data"]["msgs"])

    def test_load_messages_prefers_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            base = {"v": 1, "run_id": "x", "model": "m", "step": 1, "t": 0}
            rows = [
                {**base, "epoch": 0, "seq": 1, "kind": "message",
                 "data": {"role": "system", "content": "OLD-SYSTEM"}},
                {**base, "epoch": 0, "seq": 2, "kind": "message",
                 "data": {"role": "user", "content": "OLD-USER"}},
                {**base, "epoch": 1, "seq": 3, "kind": "checkpoint",
                 "data": {"msgs": [{"role": "system", "content": "SNAP"}], "epoch": 1}},
                {**base, "epoch": 1, "seq": 4, "kind": "message",
                 "data": {"role": "assistant", "content": "AFTER"}},
            ]
            path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                            encoding="utf-8")
            msgs = load_messages(path)
        self.assertEqual([m["content"] for m in msgs], ["SNAP", "AFTER"])

    def test_resume_after_prune_history_equivalent(self):
        """C：压缩 → 退出 → resume，重建的历史等于压缩后的 msgs。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k1, _ = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}),
                              call("echo", {"text": "c"})],
                             before_call=prune_middle)
                k1.recorder = rec
                r1 = k1.run(Task(instruction="题目", budget=Budget(steps=3)))
            rebuilt = load_messages(path)
            self.assertEqual(len(rebuilt), len(r1.messages))
            self.assertEqual(rebuilt[0]["role"], "system")
            self.assertEqual(rebuilt[1]["content"], "题目")

            k2, _ = make([answer("完成")])
            r2 = k2.resume(path)
            self.assertEqual(r2.reason, "answer")
            self.assertEqual(r2.messages[0]["role"], "system")
            self.assertEqual(r2.messages[1]["content"], "题目")
            self.assertEqual(len([m for m in r2.messages if m["role"] == "system"]), 1)
            k2.recorder.close()


class TestContracts(unittest.TestCase):
    def test_before_call_mutates_by_ref_ok(self):
        """D1：策略原地改并返回同一 list，仍被识别为 prune 而不是 noop。"""
        def compact(msgs):
            del msgs[2:4]          # 原地删中间单元
            return msgs

        k, events = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}), answer("结束")],
                         before_call=compact)
        k.run(Task(instruction="x"))
        hows = [e.data.get("how") for e in events if e.kind == "compacted" and e.data.get("ok")]
        self.assertIn("prune", hows)

    def test_keep_last_units_position(self):
        """D3：最近 K 个单元要按位置对齐，不能只是集合相等。"""
        def drop_tail(msgs):
            # 保留头部 + 摘要，删掉最后一个单元 → 末尾 K 位不再字节相等
            return msgs[:2] + [{"role": "system", "content": "[摘要]"}]

        k, events = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}), answer("结束")],
                         before_call=drop_tail, keep_last_units=1)
        k.run(Task(instruction="x"))
        bad = [e for e in events if e.kind == "compacted" and not e.data.get("ok")]
        self.assertTrue(bad)

    def test_external_usage_reported_charged(self):
        """D4：策略内部调 LLM 的用量要能回报并计入 cost。"""
        holder = {}

        def compact(msgs):
            holder["k"].report_external_usage(
                "compact", {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000})
            return msgs

        k, events = make([answer("好")], before_call=compact)
        holder["k"] = k
        r = k.run(Task(instruction="x", budget=Budget(steps=2, price_in=1.0, price_out=1.0)))
        self.assertGreaterEqual(r.cost, 2.0)
        self.assertTrue(any(e.kind == "external_usage" for e in events))


class TestMeteringLines(unittest.TestCase):
    def test_blind_accumulated_ratio_stop(self):
        """D5：闪断（有/无/有）绕过连续阈值时，累计估算占比兜底。"""
        class Mix(MockLLM):
            def __init__(self, script):
                super().__init__(script)
                self.i = 0

            def chat(self, messages, tools):
                self.i += 1
                msg = super().chat(messages, tools)
                if self.i >= 2:
                    msg["_usage"] = {}
                return msg

        events = []
        k = Kernel(Mix([call("echo", {"text": "a"}), call("echo", {"text": "b"}),
                        answer("不该到这")]),
                   lambda n, a: "", on_event=events.append, retry_base=0)
        r = k.run(Task(instruction="x",
                       budget=Budget(steps=5, cost=1.0, price_in=1000.0, meter_blind_limit=0)))
        self.assertEqual(r.reason, "budget")
        self.assertIn("metering unreliable", r.error or "")

    def test_cache_hit_rate_excludes_blind(self):
        """D5：盲区步不进 cache_hit_rate 的分母。"""
        class Mix(MockLLM):
            def __init__(self, script):
                super().__init__(script, usage={"prompt_tokens": 100, "completion_tokens": 0})
                self.i = 0

            def chat(self, messages, tools):
                self.i += 1
                msg = super().chat(messages, tools)
                if self.i >= 2:
                    msg["_usage"] = {}
                return msg

        k = Kernel(Mix([call("echo", {"text": "a"}), answer("好")])
                   , lambda n, a: "", retry_base=0)
        r = k.run(Task(instruction="x", budget=Budget(steps=5, cost=10.0, price_in=0.0)))
        self.assertEqual(r.cache_miss_tokens, 100)   # 只有第一步有量测
        self.assertEqual(r.cache_hit_rate, 0.0)

    def test_cost_exceeded_after_compaction_external(self):
        """3.1：压缩花的钱超预算要当场停；v0.35.0 起只允许一次纯文本 wrapup。"""
        holder = {}

        def compact(msgs):
            holder["k"].report_external_usage(
                "compact", {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000})
            return msgs

        k, events = make([answer("不该到这")], before_call=compact)
        holder["k"] = k
        r = k.run(Task(instruction="x", budget=Budget(steps=5, cost=0.5, price_in=10.0, price_out=10.0)))
        self.assertEqual(r.reason, "budget")
        self.assertIn("compaction", r.error or "")
        self.assertEqual(k.llm.calls, 1)         # 仅 wrapup；不进入工具步
        self.assertEqual(r.answer, "不该到这")
        self.assertEqual(r.steps, 0)

    def test_external_usage_event_fields(self):
        """3.2：外部用量的事件要带 cache_hit / reasoning，红利率才能看得见。"""
        holder = {}

        def compact(msgs):
            if msgs:
                holder["k"].report_external_usage("compact", {
                    "prompt_tokens": 100, "completion_tokens": 10,
                    "prompt_tokens_details": {"cached_tokens": 60},
                    "completion_tokens_details": {"reasoning_tokens": 5}})
            return msgs

        k, events = make([answer("好")], before_call=compact)
        holder["k"] = k
        r = k.run(Task(instruction="x", budget=Budget(steps=2, price_in=1.0, price_out=1.0)))
        ev = [e for e in events if e.kind == "external_usage"][0]
        self.assertEqual(ev.data["cache_hit_tokens"], 60)
        self.assertEqual(ev.data["reasoning_tokens"], 5)
        self.assertEqual(r.cache_hit_tokens, 60)
        self.assertEqual(r.reasoning_tokens, 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
