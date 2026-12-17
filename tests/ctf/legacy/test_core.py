"""Cici core 包的核心行为测试。

覆盖：
  - llm.py   宽松解析 / usage 归一化 / sanitize
  - kernel.py 不变量工具 / 压缩钩子校验 / 预算计费 / 主循环退出路径
  - record.py JSONL 落盘与重建 / checkpoint / 断点续跑
"""
import json
import sys
from pathlib import Path

import pytest

# 让测试直接 import cici.core as core 包（无需安装）
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cici.core import (  # noqa: E402
    Budget, Event, FormatError, Kernel, MockLLM, Recorder, Task,
    answer, call, check_rewrite, extract_usage, heal_orphan_tool_calls,
    load_messages, load_state, tool_calls_of, units_of, verify_pairing,
)
from cici.core.llm import LLMError, loose_json, parse_text_calls, sanitize  # noqa: E402


# ===================================================================== llm.py
class TestLooseJson:
    def test_dict_passthrough(self):
        assert loose_json({"a": 1}) == ({"a": 1}, None)

    def test_plain_json_string(self):
        assert loose_json('{"path": "."}') == ({"path": "."}, None)

    def test_fenced_json(self):
        assert loose_json('```json\n{"x": 2}\n```') == ({"x": 2}, None)

    def test_single_quotes_repaired(self):
        assert loose_json("{'x': 2}") == ({"x": 2}, None)

    def test_noise_around_json(self):
        assert loose_json('result: {"x": 3} trailing') == ({"x": 3}, None)

    def test_invalid_returns_error(self):
        val, err = loose_json('{"x": ')
        assert val == {} and err

    def test_non_dict_json_rejected(self):
        val, err = loose_json("[1, 2, 3]")
        assert val == {} and "顶层不是对象" in err

    def test_none_returns_error(self):
        val, err = loose_json(None)
        assert val == {} and err


class TestParseTextCalls:
    def test_tool_call_tag(self):
        content = '<tool_call>{"name": "look", "arguments": {"path": "."}}</tool_call>'
        found = parse_text_calls(content, valid_names={"look"})
        assert len(found) == 1
        assert found[0]["name"] == "look"
        assert found[0]["arguments"] == {"path": "."}
        assert found[0]["synthetic"] is True

    def test_fake_call_object(self):
        found = parse_text_calls('{"name": "boom", "arguments": {}}',
                                 valid_names={"boom"})
        assert len(found) == 1 and found[0]["name"] == "boom"

    def test_action_line(self):
        content = 'Action: look\n{"path": "sub"}'
        found = parse_text_calls(content, valid_names={"look"})
        assert len(found) == 1 and found[0]["arguments"] == {"path": "sub"}

    def test_require_pure_rejects_embedded_json(self):
        content = '我看了一下 {"name": "look", "arguments": {}} 这个结构'
        assert parse_text_calls(content, valid_names={"look"}) == []

    def test_require_pure_false_accepts_embedded(self):
        content = '注意 {"name": "look", "arguments": {"path": "."}} 这段'
        found = parse_text_calls(content, valid_names={"look"}, require_pure=False)
        assert any(c["name"] == "look" for c in found)

    def test_valid_names_filter(self):
        content = '<tool_call>{"name": "evil", "arguments": {}}</tool_call>'
        assert parse_text_calls(content, valid_names={"look"}) == []


class TestToolCallsOf:
    def test_proper_tool_calls(self):
        msg = call("look", {"path": "."})
        calls = tool_calls_of(msg)
        assert len(calls) == 1
        assert calls[0]["name"] == "look"
        assert calls[0]["arguments"] == {"path": "."}
        assert calls[0]["synthetic"] is False

    def test_invalid_arguments_flagged(self):
        msg = call("look", "{bad json")
        calls = tool_calls_of(msg)
        assert calls and calls[0]["parse_error"]

    def test_falls_back_to_text(self):
        msg = {"role": "assistant", "content":
               '<tool_call>{"name": "look", "arguments": {}}</tool_call>'}
        calls = tool_calls_of(msg, valid_names={"look"})
        assert calls and calls[0]["synthetic"] is True


class TestExtractUsage:
    def test_deepseek_style(self):
        u = extract_usage({
            "prompt_tokens": 1000, "completion_tokens": 200,
            "prompt_cache_hit_tokens": 600, "prompt_cache_miss_tokens": 400,
            "completion_tokens_details": {"reasoning_tokens": 50},
        })
        assert u["prompt_tokens"] == 1000
        assert u["cache_hit_tokens"] == 600
        assert u["cache_miss_tokens"] == 400
        assert u["reasoning_tokens"] == 50
        assert u["total_tokens"] == 1200

    def test_alternate_field_names(self):
        u = extract_usage({"input_tokens": 30, "output_tokens": 10,
                           "input_tokens_details": {"cached_tokens": 5}})
        assert u["prompt_tokens"] == 30 and u["completion_tokens"] == 10
        assert u["cache_hit_tokens"] == 5

    def test_cache_hit_above_prompt_clamped(self):
        u = extract_usage({"prompt_tokens": 10, "cache_hit_tokens": 99})
        assert u["cache_hit_tokens"] == 0
        assert any("错配" in a or ">" in a for a in u["anomalies"])

    def test_cache_miss_derived(self):
        u = extract_usage({"prompt_tokens": 100, "cache_hit_tokens": 40})
        assert u["cache_miss_tokens"] == 60


class TestSanitize:
    def test_drops_internal_fields(self):
        msg = {"role": "assistant", "content": "ok", "reasoning": "secret",
               "_usage": {"x": 1}, "tool_calls": None}
        clean = sanitize(msg)
        assert clean == {"role": "assistant", "content": "ok"}
        assert "reasoning" not in clean and "_usage" not in clean

    def test_keeps_tool_call_structure(self):
        clean = sanitize(call("look", {"path": "."}))
        assert clean["tool_calls"][0]["function"]["name"] == "look"
        assert json.loads(clean["tool_calls"][0]["function"]["arguments"]) == {"path": "."}


# ================================================================== kernel.py
def _asst(cid):
    return {"role": "assistant", "tool_calls": [
        {"id": cid, "type": "function",
         "function": {"name": "look", "arguments": "{}"}}]}


class TestInvariants:
    def test_heal_single_orphan(self):
        msgs = [_asst("c1")]
        added = heal_orphan_tool_calls(msgs)
        assert len(added) == 1
        assert verify_pairing(msgs) is None
        assert added[0]["content"]  # 哨兵文本非空

    def test_heals_all_blocks_not_only_last(self):
        msgs = [_asst("a1"), _asst("b1")]
        heal_orphan_tool_calls(msgs)
        assert [m["role"] for m in msgs] == [
            "assistant", "tool", "assistant", "tool"]
        assert [m.get("tool_call_id") for m in msgs if m["role"] == "tool"] == ["a1", "b1"]
        assert verify_pairing(msgs) is None

    def test_heal_keeps_existing_answers(self):
        msgs = [_asst("c1"),
                {"role": "tool", "tool_call_id": "c1", "content": "ok"}]
        assert heal_orphan_tool_calls(msgs) == []
        assert len(msgs) == 2

    def test_verify_pairing_detects_unknown_id(self):
        msgs = [{"role": "tool", "tool_call_id": "nope", "content": "x"}]
        problem = verify_pairing(msgs)
        assert problem and "不存在" in problem

    def test_verify_pairing_detects_open_call(self):
        problem = verify_pairing([_asst("c1")])
        assert problem and "没有对应" in problem

    def test_units_of_groups_assistant_with_tools(self):
        msgs = [_asst("c1"),
                {"role": "tool", "tool_call_id": "c1", "content": "ok"},
                {"role": "assistant", "content": "done"}]
        units = units_of(msgs)
        assert len(units) == 2
        assert len(units[0]) == 2 and len(units[1]) == 1


class TestCheckRewrite:
    def _base(self):
        return [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hi"},
            _asst("c1"),
            {"role": "tool", "tool_call_id": "c1", "content": "ok"},
            {"role": "assistant", "content": "tail"},
        ]

    def test_noop(self):
        old = self._base()
        assert check_rewrite(old, list(old)) == (True, "noop")

    def test_prune_whole_units(self):
        old = self._base()
        new = old[:2] + old[4:]
        assert check_rewrite(old, new) == (True, "prune")

    def test_append(self):
        old = self._base()
        new = old + [{"role": "assistant", "content": "more"}]
        assert check_rewrite(old, new) == (True, "append")

    def test_prune_append(self):
        old = self._base()
        new = old[:2] + [{"role": "assistant", "content": "new"}]
        assert check_rewrite(old, new) == (True, "prune+append")

    def test_reject_head_deletion(self):
        old = self._base()
        assert check_rewrite(old, old[1:])[0] is False

    def test_reject_in_place_modification(self):
        old = self._base()
        new = list(old)
        new[0] = {"role": "system", "content": "tampered"}
        assert check_rewrite(old, new)[0] is False

    def test_reject_reusing_old_tool_call_id(self):
        old = self._base()
        new = old + [_asst("c1")]
        ok, how = check_rewrite(old, new)
        assert ok is False and "id" in how

    def test_keep_last_units_guard(self):
        old = self._base()
        # 丢掉尾部单元、追加新单元 → 最近 1 个旧单元没原样保留
        new = old[:4] + [{"role": "assistant", "content": "new"}]
        ok, how = check_rewrite(old, new, keep_last_units=1)
        assert ok is False and "原样保留" in how
        # 保留尾单元再追加 → 通过
        new2 = old + [{"role": "assistant", "content": "more"}]
        assert check_rewrite(old, new2, keep_last_units=1)[0] is True


class TestBudget:
    def test_charge_basic(self):
        b = Budget(price_in=1.0, price_out=2.0)
        cost = b.charge({"prompt_tokens": 1_000_000, "completion_tokens": 100_000})
        assert cost == pytest.approx(1.2)

    def test_charge_cache_pricing(self):
        b = Budget(price_in=1.0, price_in_cached=0.1, price_out=2.0)
        cost = b.charge({"prompt_tokens": 1000, "cache_hit_tokens": 400,
                         "completion_tokens": 0})
        assert cost == pytest.approx((600 * 1.0 + 400 * 0.1) / 1_000_000)

    def test_cache_hit_clamped(self):
        b = Budget(price_in=1.0)  # 缓存单价默认等于全价
        cost = b.charge({"prompt_tokens": 10, "cache_hit_tokens": 999})
        # clamp 到 prompt=10，不会出现负数 token，成本等于 10 个全价 token
        assert cost == pytest.approx(10 * 1.0 / 1_000_000)


class TestKernelRun:
    def _run(self, script, budget=None, success=None):
        k = Kernel(MockLLM(script), lambda n, a: "ok", retry_base=0)
        return k.run(Task(instruction="do it", budget=budget or Budget(steps=5),
                          success=success))

    def test_answer_path(self):
        r = self._run([answer("hello")])
        assert r.reason == "answer" and r.answer == "hello" and r.ok

    def test_success_path(self):
        r = self._run([answer("flag{done}")],
                      success=lambda tail: any("flag{done}" in str(m.get("content"))
                                               for m in tail))
        assert r.reason == "success" and r.ok

    def test_tool_dispatch_and_pairing(self):
        seen = []
        k = Kernel(MockLLM([call("look", {"path": "."}), answer("done")]),
                   lambda n, a: seen.append((n, a)) or "listed", retry_base=0)
        r = k.run(Task(instruction="do it", budget=Budget(steps=5)))
        assert seen == [("look", {"path": "."})]
        assert r.reason == "answer"
        assert verify_pairing(r.messages) is None
        assert any(m.get("role") == "tool" and m.get("content") == "listed"
                   for m in r.messages)

    def test_tool_exception_is_backfilled(self):
        def boom(n, a):
            raise ValueError("bad tool")
        k = Kernel(MockLLM([call("boom", {}), answer("done")]), boom, retry_base=0)
        r = k.run(Task(instruction="do it", budget=Budget(steps=5)))
        contents = [m.get("content", "") for m in r.messages if m.get("role") == "tool"]
        assert any("工具执行失败" in c and "ValueError" in c for c in contents)
        assert verify_pairing(r.messages) is None

    def test_steps_budget_exhaustion(self):
        script = [call("look", {}), call("look", {}), call("look", {})]
        r = self._run(script, budget=Budget(steps=2))
        assert r.reason == "steps" and not r.ok

    def test_retry_on_llm_error(self):
        class Flaky:
            model = "flaky"
            attempts = 0

            def chat(self, messages, tools):
                self.attempts += 1
                if self.attempts == 1:
                    raise LLMError("429")
                return answer("recovered")

        flaky = Flaky()
        k = Kernel(flaky, lambda n, a: "", max_retries=2, retry_base=0)
        r = k.run(Task(instruction="do it", budget=Budget(steps=5)))
        assert r.reason == "answer" and flaky.attempts == 2

    def test_events_emitted(self):
        events = []
        k = Kernel(MockLLM([call("look", {}), answer("done")]),
                   lambda n, a: "ok", retry_base=0,
                   on_event=lambda e: events.append(e))
        k.run(Task(instruction="do it", budget=Budget(steps=5)))
        kinds = {e.kind for e in events}
        assert {"step_start", "assistant", "tool_start", "tool_end", "done"} <= kinds
        assert all(isinstance(e, Event) for e in events)

    def test_request_stop_is_soft(self):
        k = Kernel(MockLLM([call("look", {}), answer("never")]),
                   lambda n, a: "ok", retry_base=0)
        # 第一步开始后立即请求停止
        original_chat = k.llm.chat

        def chat_then_stop(messages, tools):
            msg = original_chat(messages, tools)
            k.request_stop()
            return msg

        k.llm.chat = chat_then_stop
        r = k.run(Task(instruction="do it", budget=Budget(steps=5)))
        assert r.reason == "interrupted"
        assert verify_pairing(r.messages) is None  # 剩余 tool_call 补哨兵

    def test_metering_gap_emitted_when_no_usage(self):
        events = []
        llm = MockLLM([answer("no usage")])
        llm.usage = {}  # 绕过构造函数中 `usage or 默认` 的兜底
        k = Kernel(llm, lambda n, a: "", retry_base=0,
                   on_event=lambda e: events.append(e))
        r = k.run(Task(instruction="do it", budget=Budget(steps=1)))
        assert any(e.kind == "metering_gap" for e in events)
        assert r.reason == "answer"


# ================================================================== record.py
class TestRecorder:
    def test_append_and_rebuild(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p, run_id="r1", model="m1") as rec:
            rec.append("message", 1, {"role": "system", "content": "s"})
            rec.append("message", 1, {"role": "user", "content": "u"})
            rec.append("message", 2, {"role": "assistant", "content": "a"})
        assert load_messages(p) == [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": "a"},
        ]
        assert len(p.read_text(encoding="utf-8").splitlines()) == 3

    def test_checkpoint_rebuild(self, tmp_path):
        p = tmp_path / "r.jsonl"
        snap = [{"role": "system", "content": "s"},
                {"role": "user", "content": "u"}]
        with Recorder(p, run_id="r1") as rec:
            rec.append("message", 1, snap[0])
            rec.append("message", 1, snap[1])
            rec.append("message", 2, {"role": "assistant", "content": "old"})
            ep = rec.checkpoint(snap, 2)  # 压缩：只保留两条
            assert ep == 1
            rec.append("message", 3, {"role": "assistant", "content": "new"})
        # 重建应来自 checkpoint 快照 + 其后 message，不含被裁掉的 "old"
        assert load_messages(p) == snap + [{"role": "assistant", "content": "new"}]

    def test_state_watermark(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p, run_id="r1") as rec:
            rec.append("message", 1, {"role": "system", "content": "s"})
            rec.append("message", 2, {"role": "user", "content": "u"})
        state = load_state(p)
        assert state["seq_high"] == 2
        assert state["meta"]["run_id"] == "r1"

    def test_format_version_rejected(self, tmp_path):
        p = tmp_path / "r.jsonl"
        p.write_text(json.dumps({"v": 99, "kind": "message",
                                 "data": {"role": "user", "content": "x"}}) + "\n",
                     encoding="utf-8")
        with pytest.raises(FormatError):
            load_messages(p)

    def test_corrupt_lines_skipped(self, tmp_path):
        p = tmp_path / "r.jsonl"
        p.write_text("not json\n\n" + json.dumps({
            "v": 1, "kind": "message", "seq": 1,
            "data": {"role": "user", "content": "ok"}}) + "\n", encoding="utf-8")
        assert load_messages(p) == [{"role": "user", "content": "ok"}]


class TestResume:
    def test_resume_continues_history(self, tmp_path):
        p = tmp_path / "r.jsonl"
        # 第一次运行：一步工具调用后预算耗尽，留下可续跑历史
        with Recorder(p, model="mock-v1") as rec:
            k1 = Kernel(MockLLM([call("look", {"path": "."})], model="mock-v1"),
                        lambda n, a: "ok", recorder=rec, retry_base=0)
            r1 = k1.run(Task(instruction="do it", budget=Budget(steps=1)))
        assert r1.reason == "steps"
        n1 = len(load_messages(p))

        # 第二次：从同一文件续跑，脚本给一个 answer
        k2 = Kernel(MockLLM([answer("resumed!")], model="mock-v1"),
                    lambda n, a: "ok", retry_base=0)
        r2 = k2.resume(p, task=Task(instruction="do it", budget=Budget(steps=3)))
        assert r2.reason == "answer" and r2.answer == "resumed!"
        assert len(r2.messages) > n1
        assert verify_pairing(r2.messages) is None

    def test_strict_resume_rejects_mismatch(self, tmp_path):
        p = tmp_path / "r.jsonl"
        with Recorder(p, model="mock-v1") as rec:
            k1 = Kernel(MockLLM([call("look", {})], model="mock-v1"),
                        lambda n, a: "ok", recorder=rec, retry_base=0)
            k1.run(Task(instruction="do it", budget=Budget(steps=1)))

        k2 = Kernel(MockLLM([answer("x")], model="other-model"),
                    lambda n, a: "ok", retry_base=0)
        r = k2.resume(p, instruction="do it", strict=True)
        assert r.reason == "fatal" and r.error and "校验失败" in r.error
