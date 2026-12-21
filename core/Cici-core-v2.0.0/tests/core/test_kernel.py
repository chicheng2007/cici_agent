"""内核行为测试：不联网，全用 MockLLM。"""
import json
import tempfile
import time
import unittest
from pathlib import Path

from cici import Kernel, Task, Budget, MockLLM, call, answer, load_messages, load_state
from cici.core.kernel import heal_orphan_tool_calls, verify_pairing
from cici.core.llm import LLMError, extract_usage, loose_json, tool_calls_of, sanitize
from cici.core.record import FORMAT_VERSION, Recorder, read_events

FLAG = "flag{"


def make(script, **kw):
    """造一个内核 + 假分派器，返回 (kernel, events)"""
    events = []
    tools_seen = []

    def dispatch(name, args):
        tools_seen.append((name, args))
        if name == "boom":
            raise RuntimeError("工具炸了")
        if name == "echo":
            return args.get("text", "")
        return f"ok:{name}"

    k = Kernel(
        llm=MockLLM(script),
        dispatch=dispatch,
        tools=[{"type": "function", "function": {"name": "echo", "parameters": {}}},
               {"type": "function", "function": {"name": "boom", "parameters": {}}}],
        on_event=events.append,
        retry_base=0,
        **kw,
    )
    k._tools_seen = tools_seen
    return k, events


class TestLoop(unittest.TestCase):
    def test_plain_answer(self):
        k, events = make([answer("做完了")])
        r = k.run(Task(instruction="你好"))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(r.answer, "做完了")
        self.assertTrue(r.ok)
        self.assertEqual(r.steps, 1)
        self.assertEqual([e.kind for e in events][-1], "done")

    def test_tool_call_pairing(self):
        """不变量 1：每个 tool_call 必须有配对的 tool 消息，id 一致。"""
        k, _ = make([call("echo", {"text": "hi"}, id="c1"), answer("完了")])
        r = k.run(Task(instruction="x"))
        msgs = r.messages
        asst = [m for m in msgs if m.get("tool_calls")]
        tools = [m for m in msgs if m.get("role") == "tool"]
        self.assertEqual(len(asst), 1)
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["tool_call_id"], asst[0]["tool_calls"][0]["id"])
        self.assertEqual(tools[0]["content"], "hi")
        self.assertEqual(k._tools_seen, [("echo", {"text": "hi"})])

    def test_tool_exception_fed_back(self):
        """不变量 6：工具异常变成字符串，循环继续。"""
        k, _ = make([call("boom", {}), answer("知道了")])
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reason, "answer")
        tool_msg = [m for m in r.messages if m.get("role") == "tool"][0]
        self.assertIn("工具执行失败", tool_msg["content"])
        self.assertIn("RuntimeError", tool_msg["content"])

    def test_bad_json_arguments_not_executed(self):
        """参数解析失败时不执行工具，回填提示让模型重来。"""
        k, _ = make([call("echo", "这不是 JSON"), answer("重试成功")])
        r = k.run(Task(instruction="x"))
        self.assertEqual(k._tools_seen, [])
        tool_msg = [m for m in r.messages if m.get("role") == "tool"][0]
        self.assertIn("工具未执行", tool_msg["content"])
        self.assertEqual(r.answer, "重试成功")

    def test_fake_text_call_detected(self):
        """纯调用体的文本伪调用要被分派出去。"""
        k, events = make([
            {"role": "assistant", "content": '{"name": "echo", "arguments": {"text": "读到"}}'},
            answer("结束"),
        ])
        r = k.run(Task(instruction="x"))
        self.assertEqual(k._tools_seen, [("echo", {"text": "读到"})])
        asst_evt = [e for e in events if e.kind == "assistant"][0]
        self.assertTrue(asst_evt.data["synthetic"])
        self.assertEqual(r.reason, "answer")

    def test_json_in_answer_not_executed(self):
        """评审 #4：答复正文里摘录的目标 JSON 不能被当成调用。"""
        k, _ = make([
            {"role": "assistant",
             "content": '接口返回了 {"name": "admin", "arguments": {"role": "root"}} 这种结构，说明有越权'},
        ])
        r = k.run(Task(instruction="x"))
        self.assertEqual(k._tools_seen, [])
        self.assertEqual(r.reason, "answer")
        self.assertIn("越权", r.answer)

    def test_unknown_tool_name_not_synthetic(self):
        """纯 JSON 但工具名不在名单里 → 仍是散文。"""
        k, _ = make([{"role": "assistant", "content": '{"name": "admin", "arguments": {"a": 1}}'}])
        r = k.run(Task(instruction="x"))
        self.assertEqual(k._tools_seen, [])
        self.assertEqual(r.reason, "answer")

    def test_reasoning_in_history_pi_align(self):
        """[PI-ALIGN] 推理内容进历史（对齐 Pi 的 thinking 回传，让模型接着想）。"""
        k, _ = make([{"role": "assistant", "content": "答案", "reasoning_content": "一大堆思考" * 50}])
        r = k.run(Task(instruction="x"))
        self.assertTrue(any("reasoning_content" in m for m in r.messages))

    def test_append_only(self):
        """不变量 2：历史只追加，前缀稳定。"""
        k, _ = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}), answer("好")])
        k.run(Task(instruction="x"))
        seen = k.llm.seen
        self.assertEqual(len(seen), 3)
        for i in range(len(seen) - 1):
            self.assertEqual(seen[i + 1][:len(seen[i])], seen[i], f"第 {i} 次调用的前缀被改写了")

    def test_multi_call_stop_heals_orphans(self):
        """单步上限触发时，剩余调用补哨兵，历史自洽。"""
        multi = {"role": "assistant", "content": None, "tool_calls": [
            {"id": "a", "type": "function", "function": {"name": "echo", "arguments": '{"text":"1"}'}},
            {"id": "b", "type": "function", "function": {"name": "echo", "arguments": '{"text":"2"}'}},
        ]}
        k, _ = make([multi, answer("好")], max_calls_per_step=1)
        r = k.run(Task(instruction="x"))
        self.assertEqual(len(k._tools_seen), 1)
        self.assertIsNone(verify_pairing(r.messages))
        self.assertTrue(any("未执行" in str(m.get("content")) for m in r.messages))


class TestBudget(unittest.TestCase):
    def test_steps_exhausted(self):
        k, _ = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}), call("echo", {"text": "c"})])
        r = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r.reason, "steps")
        self.assertEqual(r.steps, 2)
        self.assertFalse(r.ok)

    def test_cost_budget(self):
        k, _ = make([call("echo", {"text": "a"}), answer("不会到这")], max_retries=1)
        k.llm.usage = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}
        r = k.run(Task(instruction="x", budget=Budget(steps=5, cost=1.0, price_in=2.0, price_out=8.0)))
        self.assertEqual(r.reason, "budget")
        self.assertGreaterEqual(r.cost, 10.0)

    def test_cache_priced_billing(self):
        """评审 #9：缓存命中的 input 按 price_in_cached 计，不该按全价。"""
        k, _ = make([call("echo", {"text": "a"}), answer("好")], max_retries=1)
        k.llm.usage = {"prompt_tokens": 1_000_000, "completion_tokens": 0,
                       "prompt_cache_hit_tokens": 1_000_000}
        budget = Budget(steps=5, price_in=1.0, price_out=4.0, price_in_cached=0.02)
        r = k.run(Task(instruction="x", budget=budget))
        # 两次模型调用，每次 1M 输入全部命中缓存
        self.assertAlmostEqual(r.cost, 0.04, places=6)
        self.assertEqual(r.cache_hit_tokens, 2_000_000)

    def test_reasoning_tokens_metered(self):
        """思考 token 计入观测，但不进历史。"""
        k, _ = make([answer("好")], max_retries=1)
        k.llm.usage = {"prompt_tokens": 10, "completion_tokens": 500,
                       "completion_tokens_details": {"reasoning_tokens": 480}}
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reasoning_tokens, 480)

    def test_usage_missing_metering_gap(self):
        """供应商不返回 usage 时不能崩，要留痕。"""
        k, events = make([answer("好")], max_retries=1)
        k.llm.usage = {}
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(r.cost, 0.0)
        self.assertTrue(any(e.kind == "metering_gap" for e in events))

    def test_request_stop(self):
        k, _ = make([call("echo", {"text": "a"}), answer("不该到这")])
        k.request_stop()
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reason, "interrupted")
        self.assertEqual(k._tools_seen, [])

    def test_retry_then_success(self):
        class Flaky(MockLLM):
            def __init__(self, script, fails=2):
                super().__init__(script)
                self.fails = fails

            def chat(self, messages, tools):
                if self.fails > 0:
                    self.fails -= 1
                    raise LLMError("HTTP 429")
                return super().chat(messages, tools)

        events = []
        k = Kernel(Flaky([answer("恢复成功")]), lambda n, a: "", on_event=events.append, retry_base=0)
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(r.answer, "恢复成功")
        self.assertEqual(len([e for e in events if e.kind == "retry"]), 2)

    def test_fatal_after_retries(self):
        class Dead(MockLLM):
            def chat(self, messages, tools):
                raise LLMError("HTTP 500")

        k = Kernel(Dead([]), lambda n, a: "", max_retries=2, retry_base=0)
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reason, "fatal")
        self.assertIn("HTTP 500", r.error or "")

    def test_seconds_checked_after_dispatch(self):
        """评审 #11：长工具跑完后立刻收尾，不再多付一次模型调用。"""

        class Slow(MockLLM):
            calls = 0

            def chat(self, messages, tools):
                Slow.calls += 1
                return super().chat(messages, tools)

        def slow_dispatch(name, args):
            time.sleep(0.05)
            return "扫描完成"

        llm = Slow([call("echo", {"text": "a"}), answer("不该到这")], usage={"prompt_tokens": 1})
        k = Kernel(llm, slow_dispatch, tools=[{"type": "function", "function": {"name": "echo"}}],
                   retry_base=0)
        r = k.run(Task(instruction="x", budget=Budget(steps=5, seconds=0.01)))
        self.assertEqual(r.reason, "budget")
        self.assertEqual(llm.calls, 1)


class TestSuccess(unittest.TestCase):
    def test_success_predicate(self):
        k, _ = make([call("echo", {"text": "flag{abc}"}), answer("想继续但判据先命中")])
        r = k.run(Task(instruction="x", success=lambda tail: any(FLAG in str(x.get("content", "")) for x in tail)))
        self.assertEqual(r.reason, "success")
        self.assertEqual(r.steps, 1)

    def test_success_ignores_instruction(self):
        """评审 #1：题面里的 flag{...} 示例不能让首步假赢。"""
        k, _ = make([call("echo", {"text": "没有"}), answer("还没拿到")])
        r = k.run(Task(instruction="提交形如 flag{test} 的内容", success=lambda tail: any(
            FLAG in str(x.get("content", "")) for x in tail)))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(r.steps, 2)

    def test_flag_in_plain_answer(self):
        """评审 #2：flag 写在普通答复里也算 success。"""
        k, _ = make([answer("拿到了 flag{abc}")])
        r = k.run(Task(instruction="x", success=lambda tail: any(
            FLAG in str(x.get("content", "")) for x in tail)))
        self.assertEqual(r.reason, "success")
        self.assertIn("flag{abc}", r.answer)

    def test_win_on_budget_step(self):
        """评审 #2：恰好在超支那一步命中，要记 success 而不是 budget。"""
        k, _ = make([call("echo", {"text": "flag{win}"}), answer("不该到这")], max_retries=1)
        k.llm.usage = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}
        r = k.run(Task(
            instruction="x",
            budget=Budget(steps=5, cost=0.001, price_in=2.0, price_out=8.0),
            success=lambda tail: any(FLAG in str(m.get("content", "")) for m in tail),
        ))
        self.assertEqual(r.reason, "success")

    def test_success_exception_contained(self):
        """评审 #5：判据自己抛异常，不崩、留痕。"""
        def bad(tail):
            raise ValueError("正则写错了")

        k, events = make([call("echo", {"text": "a"}), answer("结束")])
        r = k.run(Task(instruction="x", success=bad))
        self.assertEqual(r.reason, "answer")
        self.assertTrue(any(e.kind == "success_error" for e in events))


class TestResume(unittest.TestCase):
    def test_resume_from_jsonl(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "run.jsonl"
            with Recorder(path, model="mock-a") as rec:
                k1, _ = make([call("echo", {"text": "a"}), call("echo", {"text": "b"})])
                k1.recorder = rec
                r1 = k1.run(Task(instruction="先干活", budget=Budget(steps=1)))
            self.assertEqual(r1.reason, "steps")

            msgs = load_messages(path)
            self.assertEqual(msgs[0]["role"], "system")
            self.assertEqual(msgs[1]["content"], "先干活")

            with Recorder(path, model="mock-a") as rec2:
                k2, _ = make([answer("续跑完成")])
                k2.recorder = rec2
                r2 = k2.resume(path)
            self.assertEqual(r2.reason, "answer")
            self.assertEqual(r2.answer, "续跑完成")
            self.assertEqual(k2.llm.seen[0][1]["content"], "先干活")

    def test_resume_no_double_system(self):
        """评审 #3：JSONL 即真相，resume 不重复插 system。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "run.jsonl"
            with Recorder(path) as rec:
                k1, _ = make([call("echo", {"text": "a"})])
                k1.recorder = rec
                k1.run(Task(instruction="题目", budget=Budget(steps=1)))
            with Recorder(path) as rec2:
                k2, _ = make([answer("完成")])
                k2.recorder = rec2
                r2 = k2.resume(path)
            systems = [m for m in r2.messages if m.get("role") == "system"]
            self.assertEqual(len(systems), 1)
            self.assertEqual(k2.llm.seen[0][0]["role"], "system")

    def test_resume_rejects_other_challenge(self):
        """评审 #8：instruction 不一致时默认留痕，strict 时拒绝。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "run.jsonl"
            with Recorder(path) as rec:
                k1, _ = make([call("echo", {"text": "a"})])
                k1.recorder = rec
                k1.run(Task(instruction="A 题", budget=Budget(steps=1)))

            k2, events = make([answer("x")], strict_resume=True)
            r2 = k2.resume(path, instruction="B 题")
            self.assertEqual(r2.reason, "fatal")
            self.assertIn("instruction", r2.error or "")

            k3, events3 = make([answer("x")])
            r3 = k3.resume(path, instruction="B 题")
            self.assertEqual(r3.reason, "answer")
            self.assertTrue(any(e.kind == "resume_mismatch" for e in events3))

    def test_seq_stable_across_resume(self):
        """评审 #8：seq 跨续跑单调，step 是循环局部。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "run.jsonl"
            with Recorder(path) as rec:
                k1, _ = make([call("echo", {"text": "a"})])
                k1.recorder = rec
                k1.run(Task(instruction="题目", budget=Budget(steps=1)))
            with Recorder(path) as rec2:
                k2, _ = make([answer("完成")])
                k2.recorder = rec2
                k2.resume(path)

            rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
            seqs = [r["seq"] for r in rows]
            self.assertEqual(seqs, list(range(1, len(rows) + 1)))
            self.assertEqual(len({r["run_id"] for r in rows}), 1)
            k2.recorder.close()
            self.assertTrue(all(r["v"] == FORMAT_VERSION for r in rows))
            self.assertIn("model", rows[0])

    def test_replay_messages_stable(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "run.jsonl"
            with Recorder(path) as rec:
                k, _ = make([call("echo", {"text": "a"}), answer("完成")])
                k.recorder = rec
                r = k.run(Task(instruction="重放"))
            self.assertEqual(len(load_messages(path)), len(r.messages))

    def test_heal_orphan_tool_calls(self):
        msgs = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "echo", "arguments": "{}"}},
                {"id": "c2", "type": "function", "function": {"name": "echo", "arguments": "{}"}},
            ]},
            {"role": "tool", "tool_call_id": "c1", "content": "ok"},
        ]
        added = heal_orphan_tool_calls(msgs)
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["tool_call_id"], "c2")
        self.assertIsNone(verify_pairing(msgs))


class TestBeforeCall(unittest.TestCase):
    def test_broken_pairing_rejected(self):
        """评审 #6：压缩钩子破坏配对时，内核拒收，不让 400 发生。"""
        def bad_compact(msgs):
            return [m for m in msgs if m.get("role") != "tool"]  # 删掉工具结果，拆散配对

        k, events = make([call("echo", {"text": "a"}), answer("结束")], before_call=bad_compact)
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reason, "answer")
        self.assertIsNone(verify_pairing(r.messages))
        self.assertTrue(any(e.kind == "compacted" and not e.data.get("ok") for e in events))

    def test_good_compaction_accepted(self):
        def trim(msgs):
            return msgs[:1] + msgs[-1:] if len(msgs) > 2 else msgs

        k, events = make([call("echo", {"text": "a"}), answer("结束")], before_call=trim)
        k.run(Task(instruction="x"))
        self.assertTrue(any(e.kind == "compacted" and e.data.get("ok") for e in events))


class TestMetering(unittest.TestCase):
    def test_usage_missing_not_zero(self):
        """复审 E：缺 usage 不能记 0，否则预算被静默击穿。"""
        k, events = make([answer("好")], max_retries=1)
        k.llm.usage = {}
        r = k.run(Task(instruction="x", budget=Budget(steps=10, cost=1.0)))
        self.assertGreater(r.cost, 0.0)
        gap = [e for e in events if e.kind == "metering_gap"][0]
        self.assertGreater(gap.data["estimated_cost"], 0)

    def test_metering_overspend_guard(self):
        """连续缺 usage 达阈值 → 停，且停之前已按估算计费。"""
        script = [call("echo", {"text": str(i)}) for i in range(10)]
        k, events = make(script, max_retries=1)
        k.llm.usage = {}
        r = k.run(Task(instruction="x", budget=Budget(steps=10, cost=1.0, meter_blind_limit=3)))
        self.assertEqual(r.reason, "budget")
        self.assertIn("metering blind", r.error or "")
        self.assertEqual(len([e for e in events if e.kind == "metering_gap"]), 3)
        self.assertGreater(r.cost, 0.0)
        self.assertIsNone(verify_pairing(r.messages))

    def test_cache_hit_over_prompt_clamped(self):
        """复审 P2：cache_hit > prompt 视为字段错配，按 0 计并留痕。"""
        k, events = make([answer("好")], max_retries=1)
        k.llm.usage = {"prompt_tokens": 100, "completion_tokens": 10,
                       "prompt_cache_hit_tokens": 500}
        r = k.run(Task(instruction="x", budget=Budget(steps=2, price_in=1.0, price_out=4.0)))
        self.assertEqual(r.cache_hit_tokens, 0)
        self.assertEqual(r.cache_miss_tokens, 100)
        self.assertAlmostEqual(r.cost, (100 * 1.0 + 10 * 4.0) / 1e6, places=8)
        self.assertTrue(any(e.kind == "metering_gap" and "anomalies" in str(e.data)
                            for e in events) or any(e.kind == "metering_gap" for e in events))


class TestAudit(unittest.TestCase):
    def test_inplace_edit_rejected(self):
        """复审 H：改了保留消息的字节（长度不变也算）→ 拒收。"""
        def edit(msgs):
            out = [dict(m) for m in msgs]
            for m in out:
                if m.get("role") == "tool":
                    m["content"] = str(m["content"])[:3] + "~"
            return out

        k, events = make([call("echo", {"text": "abcdefghi"}), answer("结束")], before_call=edit)
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reason, "answer")
        self.assertTrue(any(e.kind == "compacted" and not e.data.get("ok") for e in events))
        tool_msg = [m for m in r.messages if m.get("role") == "tool"][0]
        self.assertEqual(tool_msg["content"], "abcdefghi")

    def test_noop_before_call_keeps_epoch(self):
        """原样返回不 bump epoch：缓存没白丢。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k, events = make([call("echo", {"text": "a"}), answer("结束")],
                                 before_call=lambda msgs: msgs)
                k.recorder = rec
                k.run(Task(instruction="x"))
            rows = read_events(path)
        self.assertEqual({r["epoch"] for r in rows}, {0})
        self.assertTrue(all(e.data.get("how") == "noop"
                            for e in events if e.kind == "compacted" and e.data.get("ok")))

    def test_compacted_recorded(self):
        """复审 §8：compacted 要真落盘，审计链不断。"""
        def prune(msgs):
            # 保留 system + 首条 user + 最后一个单元，删掉中间的单元
            return msgs[:2] + msgs[-2:] if len(msgs) > 4 else msgs

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k, _ = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}), answer("结束")],
                            before_call=prune)
                k.recorder = rec
                k.run(Task(instruction="x"))
            rows = read_events(path)
        self.assertIn("compacted", {r["kind"] for r in rows})
        self.assertGreater(max(r["epoch"] for r in rows), 0)

    def test_heal_recorded_as_tool_message(self):
        """孤儿自愈：healed 事件 + 补出来的 tool 消息都进 JSONL。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k, _ = make([call("echo", {"text": "a"})], max_retries=1)
                k.llm.usage = {}
                k.recorder = rec
                r = k.run(Task(instruction="x", budget=Budget(steps=5, cost=1.0, meter_blind_limit=1)))
            rows = read_events(path)
        self.assertIn("healed", {r["kind"] for r in rows})
        self.assertTrue(any(r["kind"] == "message" and r["data"].get("role") == "tool" for r in rows))
        self.assertIsNone(verify_pairing(r.messages))

    def test_steps_answer_is_none(self):
        """非 answer 终态 answer=None，driver 从 messages / last_text 取。"""
        k, _ = make([call("echo", {"text": "a"}), call("echo", {"text": "b"})])
        r = k.run(Task(instruction="x", budget=Budget(steps=1)))
        self.assertEqual(r.reason, "steps")
        self.assertIsNone(r.answer)

    def test_resume_autocreates_recorder_and_seeds_seq(self):
        """复审 H：resume 自动建 Recorder，seq 从已有文件播种，不回零。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k1, _ = make([call("echo", {"text": "a"})])
                k1.recorder = rec
                k1.run(Task(instruction="题目", budget=Budget(steps=1)))

            k2, _ = make([answer("完成")])
            r2 = k2.resume(path)
            self.assertEqual(r2.reason, "answer")
            self.assertIsNotNone(k2.recorder)
            rows = read_events(path)
            self.assertEqual([r["seq"] for r in rows], list(range(1, len(rows) + 1)))
            self.assertEqual(len({r["run_id"] for r in rows}), 1)
            k2.recorder.close()

    def test_keep_last_units_enforced(self):
        """压缩契约：最近 K 个单元必须原样保留。"""
        def drop_all_but_head(msgs):
            return msgs[:2]

        k, events = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}), answer("结束")],
                         before_call=drop_all_but_head, keep_last_units=1)
        k.run(Task(instruction="x"))
        rejected = [e for e in events if e.kind == "compacted" and not e.data.get("ok")]
        self.assertTrue(any("最近" in str(e.data.get("error")) for e in rejected))


class TestParsing(unittest.TestCase):
    def test_loose_json_fenced(self):
        args, err = loose_json('```json\n{"a": 1}\n```')
        self.assertIsNone(err)
        self.assertEqual(args, {"a": 1})

    def test_loose_json_chatter(self):
        args, err = loose_json('好的，参数是 {"a": {"b": 2}} 就这样')
        self.assertIsNone(err)
        self.assertEqual(args, {"a": {"b": 2}})

    def test_loose_json_single_quotes(self):
        args, err = loose_json("{'a': 1}")
        self.assertIsNone(err)
        self.assertEqual(args, {"a": 1})

    def test_loose_json_broken(self):
        args, err = loose_json("{not json at all")
        self.assertIsNotNone(err)
        self.assertEqual(args, {})

    def test_tool_call_tag(self):
        calls = tool_calls_of({"role": "assistant",
                               "content": '<tool_call>{"name":"exec","arguments":{"cmd":"ls"}}</tool_call>'})
        self.assertEqual(calls[0]["name"], "exec")
        self.assertEqual(calls[0]["arguments"], {"cmd": "ls"})
        self.assertTrue(calls[0]["synthetic"])

    def test_sanitize_keeps_tool_calls(self):
        raw = {"role": "assistant", "content": None, "reasoning_content": "x",
               "tool_calls": [{"id": "c1", "function": {"name": "exec", "arguments": "{}"}}],
               "_usage": {"prompt_tokens": 1}}
        clean = sanitize(raw)
        self.assertIn("reasoning_content", clean)
        self.assertNotIn("_usage", clean)
        self.assertEqual(clean["tool_calls"][0]["id"], "c1")
        self.assertEqual(clean["tool_calls"][0]["function"]["arguments"], "{}")

    def test_extract_usage_variants(self):
        a = extract_usage({"prompt_tokens": 10, "completion_tokens": 5,
                           "prompt_tokens_details": {"cached_tokens": 8},
                           "completion_tokens_details": {"reasoning_tokens": 4}})
        self.assertEqual((a["prompt_tokens"], a["cache_hit_tokens"], a["reasoning_tokens"]), (10, 8, 4))
        b = extract_usage({"input_tokens": 7, "output_tokens": 3, "prompt_cache_hit_tokens": 5})
        self.assertEqual((b["prompt_tokens"], b["completion_tokens"], b["cache_hit_tokens"]), (7, 3, 5))
        c = extract_usage({})
        self.assertEqual(c["prompt_tokens"], 0)
        # DeepSeek 实测：同时给 hit / miss，直接用 miss，不再靠 prompt-hit 推
        d = extract_usage({"prompt_tokens": 100, "completion_tokens": 5,
                           "prompt_cache_hit_tokens": 60, "prompt_cache_miss_tokens": 40})
        self.assertEqual((d["cache_hit_tokens"], d["cache_miss_tokens"]), (60, 40))


if __name__ == "__main__":
    unittest.main(verbosity=2)
