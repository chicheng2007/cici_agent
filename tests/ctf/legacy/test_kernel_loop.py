"""Kernel.run 主循环穷尽测试：所有退出路径、预算、重试、压缩、计量。"""
import json
import time

import pytest

from conftest import RaisingLLM
from cici.core import (
    Budget, Kernel, MockLLM, Recorder, Task,
    answer, call, load_messages, verify_pairing,
)
from cici.core.llm import LLMError

from cici.core.kernel import ORPHAN_TEXT


def _run(k, instruction="do it", steps=5, **task_kw):
    return k.run(Task(instruction=instruction, budget=Budget(steps=steps), **task_kw))


# ============================================================ 基本退出路径
class TestBasicExitPaths:
    def test_answer(self):
        k = Kernel(MockLLM([answer("hello")]), lambda n, a: "")
        r = _run(k)
        assert r.reason == "answer" and r.answer == "hello" and r.ok

    def test_success(self):
        k = Kernel(MockLLM([answer("flag")]), lambda n, a: "",
                   )
        r = k.run(Task("x", success=lambda msgs: any("flag" in str(m.get("content"))
                                                     for m in msgs)))
        assert r.reason == "success" and r.ok

    def test_success_takes_priority_over_answer(self):
        k = Kernel(MockLLM([answer("flag")]), lambda n, a: "")
        r = k.run(Task("x", success=lambda msgs: True))
        assert r.reason == "success"

    def test_steps_exhausted(self):
        k = Kernel(MockLLM([call("a", {}), call("b", {}), call("c", {})]),
                   lambda n, a: "ok")
        r = _run(k, steps=2)
        assert r.reason == "steps" and not r.ok

    def test_custom_system_in_history(self):
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "", system="SYS")
        r = _run(k)
        assert r.messages[0] == {"role": "system", "content": "SYS"}

    def test_instruction_in_history(self):
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "")
        r = _run(k, instruction="QUESTION")
        assert r.messages[1] == {"role": "user", "content": "QUESTION"}

    def test_reasoning_not_in_history(self):
        msg = {"role": "assistant", "content": "ok", "reasoning": "secret",
               "_usage": {"prompt_tokens": 1}}
        k = Kernel(MockLLM([msg]), lambda n, a: "")
        r = _run(k)
        assert all("reasoning" not in m for m in r.messages)

    def test_final_answer_is_last_text(self):
        k = Kernel(MockLLM([answer("final")]), lambda n, a: "")
        r = _run(k)
        assert r.last_text == "final"


# ============================================================ 工具执行
class TestToolExecution:
    def test_single_tool(self):
        seen = []
        k = Kernel(MockLLM([call("look", {"path": "."}), answer("done")]),
                   lambda n, a: seen.append((n, a)) or "listed")
        r = _run(k)
        assert seen == [("look", {"path": "."})]
        assert verify_pairing(r.messages) is None
        assert any(m.get("role") == "tool" and m.get("content") == "listed"
                   for m in r.messages)

    def test_multiple_calls_in_one_step(self):
        multi = {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"c{i}", "type": "function",
             "function": {"name": f"t{i}", "arguments": "{}"}} for i in range(3)]}
        seen = []
        k = Kernel(MockLLM([multi, answer("done")]),
                   lambda n, a: seen.append(n) or "ok")
        r = _run(k)
        assert sorted(seen) == ["t0", "t1", "t2"]   # 并行执行，完成顺序不保证
        assert verify_pairing(r.messages) is None

    def test_tool_exception_backfilled(self):
        def boom(n, a):
            raise ValueError("bad")
        k = Kernel(MockLLM([call("boom", {}), answer("done")]), boom)
        r = _run(k)
        contents = [m.get("content", "") for m in r.messages if m.get("role") == "tool"]
        assert any("工具执行失败" in c and "ValueError" in c for c in contents)
        assert verify_pairing(r.messages) is None

    def test_parse_error_tool_not_executed(self):
        seen = []
        k = Kernel(MockLLM([call("look", "{bad"), answer("done")]),
                   lambda n, a: seen.append(n) or "ok")
        r = _run(k)
        assert seen == []
        contents = [m.get("content", "") for m in r.messages if m.get("role") == "tool"]
        assert any("未执行" in c for c in contents)

    def test_non_string_result_json(self):
        k = Kernel(MockLLM([call("look", {}), answer("done")]),
                   lambda n, a: {"a": 1})
        r = _run(k)
        contents = [m.get("content") for m in r.messages if m.get("role") == "tool"]
        assert json.loads(contents[0]) == {"a": 1}

    def test_max_calls_per_step_sentinels(self):
        multi = {"role": "assistant", "content": None, "tool_calls": [
            {"id": f"c{i}", "type": "function",
             "function": {"name": f"t{i}", "arguments": "{}"}} for i in range(3)]}
        k = Kernel(MockLLM([multi, answer("done")]), lambda n, a: "ok",
                   max_calls_per_step=1)
        r = _run(k)
        tools = [m for m in r.messages if m.get("role") == "tool"]
        assert ORPHAN_TEXT in tools[1]["content"]
        assert ORPHAN_TEXT in tools[2]["content"]
        assert verify_pairing(r.messages) is None

    def test_soft_stop_fills_sentinels(self):
        multi = {"role": "assistant", "content": None, "tool_calls": [
            {"id": "a", "type": "function", "function": {"name": "a", "arguments": "{}"}},
            {"id": "b", "type": "function", "function": {"name": "b", "arguments": "{}"}},
        ]}
        k = Kernel(MockLLM([multi, answer("never")]), lambda n, a: "ok")
        original = k.llm.chat

        def stop_after_chat(messages, tools):
            msg = original(messages, tools)
            k.request_stop()
            return msg

        k.llm.chat = stop_after_chat
        r = _run(k)
        assert r.reason == "interrupted"
        tools = [m for m in r.messages if m.get("role") == "tool"]
        assert any(ORPHAN_TEXT in m["content"] for m in tools)
        assert verify_pairing(r.messages) is None


# ============================================================== 预算
class TestBudgets:
    def test_token_budget(self):
        k = Kernel(MockLLM([call("a", {}), call("b", {})],
                           usage={"prompt_tokens": 100, "completion_tokens": 50}),
                   lambda n, a: "ok")
        r = k.run(Task("x", budget=Budget(steps=5, tokens=120)))
        assert r.reason == "budget"

    def test_cost_budget(self):
        k = Kernel(MockLLM([call("a", {}), call("b", {})],
                           usage={"prompt_tokens": 1000}),
                   lambda n, a: "ok")
        r = k.run(Task("x", budget=Budget(steps=5, cost=0.0005, price_in=1.0)))
        assert r.reason == "budget" and r.cost > 0

    def test_seconds_budget(self):
        def slow(n, a):
            time.sleep(0.02)
            return "ok"
        k = Kernel(MockLLM([call("a", {})]), slow, retry_base=0)
        r = k.run(Task("x", budget=Budget(steps=3, seconds=0.005)))
        assert r.reason == "budget"

    def test_success_before_step_budget(self):
        k = Kernel(MockLLM([answer("win")]), lambda n, a: "")
        r = k.run(Task("x", success=lambda msgs: True,
                       budget=Budget(steps=1)))
        assert r.reason == "success"

    def test_success_before_token_budget(self):
        k = Kernel(MockLLM([answer("win")], usage={"prompt_tokens": 1000}),
                   lambda n, a: "")
        r = k.run(Task("x", success=lambda msgs: True,
                       budget=Budget(steps=3, tokens=1)))
        assert r.reason == "success"

    def test_success_before_cost_budget(self):
        k = Kernel(MockLLM([answer("win")], usage={"prompt_tokens": 1000}),
                   lambda n, a: "")
        r = k.run(Task("x", success=lambda msgs: True,
                       budget=Budget(steps=3, cost=0.000001, price_in=1.0)))
        assert r.reason == "success"

    def test_success_after_tool_before_budget(self):
        k = Kernel(MockLLM([call("a", {}), answer("never")]), lambda n, a: "ok")
        r = k.run(Task("x", success=lambda msgs: any(m.get("role") == "tool"
                                                     for m in msgs),
                       budget=Budget(steps=1, tokens=1)))
        assert r.reason == "success"


# ============================================================ 重试
class TestRetry:
    def test_retry_then_success(self, no_sleep):
        llm = RaisingLLM([LLMError("429"), answer("ok")])
        k = Kernel(llm, lambda n, a: "", max_retries=2, retry_base=0)
        r = _run(k)
        assert r.reason == "answer" and llm.calls == 2

    def test_retry_exhausted_fatal(self, no_sleep):
        llm = RaisingLLM([LLMError("down")])
        k = Kernel(llm, lambda n, a: "", max_retries=2, retry_base=0)
        r = _run(k)
        assert r.reason == "fatal" and llm.calls == 2 and r.error

    def test_max_retries_zero_still_tries_once(self, no_sleep):
        llm = RaisingLLM([LLMError("down")])
        k = Kernel(llm, lambda n, a: "", max_retries=0, retry_base=0)
        r = _run(k)
        assert r.reason == "fatal" and llm.calls == 1

    def test_retry_event_has_delay(self, no_sleep):
        events = []
        llm = RaisingLLM([LLMError("429"), answer("ok")])
        k = Kernel(llm, lambda n, a: "", max_retries=2, retry_base=1,
                   on_event=lambda e: events.append(e))
        _run(k)
        retries = [e for e in events if e.kind == "retry"]
        assert len(retries) == 1 and retries[0].data["delay"] == 1

    def test_retry_exponential_backoff(self, no_sleep):
        events = []
        llm = RaisingLLM([LLMError("429"), LLMError("429"), LLMError("429")])
        k = Kernel(llm, lambda n, a: "", max_retries=3, retry_base=1,
                   on_event=lambda e: events.append(e))
        _run(k)
        delays = [e.data["delay"] for e in events if e.kind == "retry"]
        assert delays == [1, 2]

    def test_fatal_event_on_llm_error(self, no_sleep):
        events = []
        llm = RaisingLLM([LLMError("down")])
        k = Kernel(llm, lambda n, a: "", max_retries=1, retry_base=0,
                   on_event=lambda e: events.append(e))
        _run(k)
        assert any(e.kind == "fatal" for e in events)


# ======================================================== 计量盲区
class TestMetering:
    def _llm_no_usage(self, script):
        llm = MockLLM(script)
        llm.usage = {}
        return llm

    def test_metering_gap_event(self):
        events = []
        k = Kernel(self._llm_no_usage([answer("x")]), lambda n, a: "",
                   on_event=lambda e: events.append(e))
        r = _run(k, steps=1)
        assert any(e.kind == "metering_gap" for e in events)
        assert r.reason == "answer"

    def test_blind_limit_stops(self):
        # 必须用工具调用让循环继续；answer 会直接结束，累积不到阈值
        k = Kernel(self._llm_no_usage([call("a", {}), call("b", {}), call("c", {})]),
                   lambda n, a: "ok")
        r = k.run(Task("x", budget=Budget(steps=6, meter_blind_limit=2)))
        assert r.reason == "budget" and "metering blind" in r.error

    def test_blind_ratio_stops(self):
        # 第1步无 usage（估算），第2步有 usage 但价格=0 → 估算占比 100%
        # 需用工具调用让循环进入第2步
        class MixedLLM:
            model = "mixed"
            n = 0

            def chat(self, messages, tools):
                self.n += 1
                if self.n == 1:
                    return call("a", {})
                msg = call("b", {})
                msg["_usage"] = {"prompt_tokens": 100}
                return msg

        k = Kernel(MixedLLM(), lambda n, a: "ok")
        r = k.run(Task("x", budget=Budget(steps=5, cost=2.0,
                                          meter_blind_limit=0,
                                          meter_blind_ratio=0.3)))
        assert r.reason == "budget" and "unreliable" in r.error

    def test_anomaly_recorded(self):
        events = []
        k = Kernel(MockLLM([answer("x")],
                           usage={"prompt_tokens": 10, "cache_hit_tokens": 99}),
                   lambda n, a: "", on_event=lambda e: events.append(e))
        _run(k, steps=1)
        assert any(e.kind == "metering_gap" for e in events)

    def test_usage_resets_blind_streak(self):
        events = []
        # 盲、有、盲 → 连续计数被重置，不触发连续阈值 3
        msgs = []
        for i in range(3):
            m = answer(str(i))
            if i == 1:
                m["_usage"] = {"prompt_tokens": 1}
            msgs.append(m)
        llm = MockLLM(msgs)
        llm.usage = {}
        k = Kernel(llm, lambda n, a: "", on_event=lambda e: events.append(e))
        r = k.run(Task("x", budget=Budget(steps=3, meter_blind_limit=3)))
        assert r.reason == "answer"


# ==================================================== before_call 压缩钩子
class TestBeforeCall:
    def test_noop(self):
        # 契约（v0.27.0）：钩子返回同一个对象 = noop 快路径，不再 emit compacted
        events = []
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "",
                   before_call=lambda msgs: msgs,
                   on_event=lambda e: events.append(e))
        _run(k, steps=1)
        assert not [e for e in events if e.kind == "compacted"]

    def test_prune_writes_checkpoint(self, tmp_path):
        events, rec = [], Recorder(tmp_path / "r.jsonl")
        script = [call("a", {}), answer("done")]

        def compact(msgs):
            if len(msgs) >= 4:
                return msgs[:2]  # 删掉 assistant+tool 单元，保留头部
            return msgs

        k = Kernel(MockLLM(script), lambda n, a: "ok", recorder=rec,
                   before_call=compact, on_event=lambda e: events.append(e))
        _run(k)
        rec.close()
        c = [e for e in events if e.kind == "compacted" and e.data.get("ok")]
        assert any(x.data["how"] == "prune" and x.data["epoch"] == 1 for x in c)
        assert len(load_messages(tmp_path / "r.jsonl")) >= 2

    def test_append(self):
        events = []
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "",
                   before_call=lambda msgs: msgs + [{"role": "user", "content": "extra"}],
                   on_event=lambda e: events.append(e))
        _run(k, steps=1)
        c = [e for e in events if e.kind == "compacted"]
        assert any(e.data.get("how") == "append" for e in c)

    def test_exception_falls_back(self):
        events = []
        def bad(msgs):
            raise RuntimeError("compactor down")
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "",
                   before_call=bad, on_event=lambda e: events.append(e))
        r = _run(k, steps=1)
        c = [e for e in events if e.kind == "compacted"]
        assert c and c[0].data["ok"] is False
        assert r.reason == "answer"

    def test_non_list_falls_back(self):
        events = []
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "",
                   before_call=lambda msgs: "not a list",
                   on_event=lambda e: events.append(e))
        r = _run(k, steps=1)
        assert r.reason == "answer"
        assert any(e.data.get("ok") is False for e in events if e.kind == "compacted")

    def test_empty_list_falls_back(self):
        events = []
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "",
                   before_call=lambda msgs: [],
                   on_event=lambda e: events.append(e))
        r = _run(k, steps=1)
        assert r.reason == "answer"

    def test_broken_pairing_rejected(self):
        events = []
        # 返回一条 orphan tool 消息，破坏配对
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "",
                   before_call=lambda msgs: msgs + [
                       {"role": "tool", "tool_call_id": "ghost", "content": "x"}],
                   on_event=lambda e: events.append(e))
        r = _run(k, steps=1)
        assert r.reason == "answer"
        c = [e for e in events if e.kind == "compacted"]
        assert any("不存在" in str(e.data.get("error")) for e in c)

    def test_head_modification_rejected(self):
        events = []
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "",
                   before_call=lambda msgs: [
                       {"role": "system", "content": "tampered"}] + msgs[1:],
                   on_event=lambda e: events.append(e))
        _run(k, steps=1)
        assert any(e.data.get("ok") is False for e in events if e.kind == "compacted")

    def test_keep_last_units_respected(self):
        events = []
        script = [call("a", {}), answer("done")]
        def compact(msgs):
            # 试图删掉尾部 user 单元（第一次调用时不存在，第二次有）
            if len(msgs) >= 4:
                return msgs[:2] + msgs[3:]
            return msgs
        k = Kernel(MockLLM(script), lambda n, a: "ok",
                   before_call=compact, keep_last_units=1,
                   on_event=lambda e: events.append(e))
        _run(k)
        # 至少有一次因 keep_last 被拒
        assert any(e.data.get("ok") is False for e in events if e.kind == "compacted")


# ==================================================== 外部用量与用量计费
class TestExternalUsage:
    def test_external_usage_merged(self):
        events = []
        holder = {}

        def compactor(msgs):
            holder["k"].report_external_usage("compactor", {"prompt_tokens": 1000})
            return msgs

        k = Kernel(MockLLM([answer("x")], usage={"prompt_tokens": 100}),
                   lambda n, a: "", before_call=compactor,
                   on_event=lambda e: events.append(e))
        holder["k"] = k
        r = k.run(Task("x", budget=Budget(steps=2, price_in=1.0)))
        ext = [e for e in events if e.kind == "external_usage"]
        assert len(ext) == 1 and ext[0].data["source"] == "compactor"
        assert r.usage["prompt_tokens"] == 1100

    def test_external_usage_cost_stop(self):
        holder = {}

        def compactor(msgs):
            holder["k"].report_external_usage("compactor", {"prompt_tokens": 1000})
            return msgs

        k = Kernel(MockLLM([answer("x")]), lambda n, a: "", before_call=compactor)
        holder["k"] = k
        r = k.run(Task("x", budget=Budget(steps=2, cost=0.0005, price_in=1.0)))
        assert r.reason == "budget" and "compaction" in str(r.error)


# ==================================================== synthetic 伪调用集成
class TestSyntheticIntegration:
    def test_text_call_backfilled_and_dispatched(self):
        tools = [{"type": "function", "function": {"name": "look"}}]
        script = [
            {"role": "assistant", "content":
             '<tool_call>{"name": "look", "arguments": {"path": "."}}</tool_call>'},
            answer("done"),
        ]
        k = Kernel(MockLLM(script), lambda n, a: "ok", tools=tools)
        r = _run(k)
        assert r.reason == "answer"
        assert verify_pairing(r.messages) is None
        asst = [m for m in r.messages if m.get("role") == "assistant" and m.get("tool_calls")]
        assert len(asst) == 1
        tc = asst[0]["tool_calls"][0]
        assert tc["function"]["name"] == "look"
        assert "-" in tc["id"]  # 带 salt

    def test_unknown_synthetic_name_not_called(self):
        script = [{"role": "assistant", "content":
                   '<tool_call>{"name": "evil", "arguments": {}}</tool_call>'},
                  answer("done")]
        seen = []
        k = Kernel(MockLLM(script), lambda n, a: seen.append(n) or "ok")
        r = _run(k)
        assert seen == [] and r.reason == "answer"


# ==================================================== 格式化错误 fatal
class TestFatalPaths:
    def test_high_version_resume_fatal(self, tmp_path):
        p = tmp_path / "future.jsonl"
        p.write_text(json.dumps({"v": 99, "kind": "message",
                                 "data": {"role": "user", "content": "x"}}) + "\n",
                     encoding="utf-8")
        k = Kernel(MockLLM([]), lambda n, a: "")
        from cici.core import Task as T
        r = k.run(T("x", resume_from=p))
        assert r.reason == "fatal" and r.error

    def test_empty_script_midrun_fatal(self):
        k = Kernel(MockLLM([call("a", {})]), lambda n, a: "ok")
        r = _run(k, steps=5)
        assert r.reason == "fatal" and r.error


# ============================================================== 事件流
class TestEventStream:
    def test_full_event_order(self):
        events = []
        k = Kernel(MockLLM([call("a", {}), answer("done")]), lambda n, a: "ok",
                   on_event=lambda e: events.append(e))
        _run(k)
        kinds = [e.kind for e in events]
        assert kinds[0] == "step_start"
        assert "tool_start" in kinds and "tool_end" in kinds
        assert events[-1].kind == "done"
        i_start = kinds.index("tool_start")
        i_end = kinds.index("tool_end")
        assert i_start < i_end

    def test_assistant_event_has_tool_names(self):
        events = []
        k = Kernel(MockLLM([call("look", {}), answer("done")]), lambda n, a: "ok",
                   on_event=lambda e: events.append(e))
        _run(k)
        a = [e for e in events if e.kind == "assistant"]
        assert a[0].data["tool_calls"] == ["look"]

    def test_done_event_cost(self):
        events = []
        k = Kernel(MockLLM([answer("x")], usage={"prompt_tokens": 1000}),
                   lambda n, a: "", on_event=lambda e: events.append(e))
        k.run(Task("x", budget=Budget(steps=2, price_in=1.0)))
        done = [e for e in events if e.kind == "done"][-1]
        assert done.data["cost"] > 0
