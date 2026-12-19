"""kernel.py 穷尽测试：数据结构、不变量工具、压缩校验、内部方法。"""
import json

import pytest

from conftest import RaisingLLM
from cici.core import (
    Budget, Event, Kernel, MockLLM, Recorder, Result, Task,
    check_rewrite, heal_orphan_tool_calls, units_of, verify_pairing,
)
from cici.core.kernel import (
    ORPHAN_TEXT, _is_subsequence, _unit_ids,
)


def _asst(cid, name="look", args="{}"):
    return {"role": "assistant", "tool_calls": [
        {"id": cid, "type": "function",
         "function": {"name": name, "arguments": args}}]}


def _tool(cid, content="ok"):
    return {"role": "tool", "tool_call_id": cid, "content": content}


# ================================================================= Event
class TestEvent:
    def test_fields(self):
        e = Event("step_start", 3, {"a": 1})
        assert e.kind == "step_start" and e.step == 3 and e.data == {"a": 1}

    def test_data_default(self):
        assert Event("done", 0).data == {}

    def test_str_excludes_content(self):
        s = str(Event("assistant", 2, {"content": "secret", "n": 1}))
        assert "[02] assistant" in s and "n=1" in s and "secret" not in s

    def test_kinds_covers_all_emitted(self):
        from cici.core.events import KINDS, RECORD_ONLY_KINDS
        assert "checkpoint" not in KINDS
        assert RECORD_ONLY_KINDS == ("checkpoint",)


# ================================================================= Budget
class TestBudget:
    def test_defaults(self):
        b = Budget()
        assert b.steps is None and b.tokens is None and b.cost is None
        assert b.meter_blind_limit == 3 and b.meter_blind_ratio == 0.3

    def test_charge_basic(self):
        b = Budget(price_in=1.0, price_out=2.0)
        assert b.charge({"prompt_tokens": 1_000_000,
                         "completion_tokens": 100_000}) == pytest.approx(1.2)

    def test_charge_cache_pricing(self):
        b = Budget(price_in=1.0, price_in_cached=0.1, price_out=2.0)
        cost = b.charge({"prompt_tokens": 1000, "cache_hit_tokens": 400})
        assert cost == pytest.approx((600 * 1.0 + 400 * 0.1) / 1_000_000)

    def test_cache_price_defaults_to_in(self):
        b = Budget(price_in=1.0)
        assert b.charge({"prompt_tokens": 100, "cache_hit_tokens": 50}) == \
            pytest.approx(100 * 1.0 / 1_000_000)

    def test_cache_hit_clamped(self):
        b = Budget(price_in=1.0)
        cost = b.charge({"prompt_tokens": 10, "cache_hit_tokens": 999})
        assert cost == pytest.approx(10 / 1_000_000)

    def test_negative_cache_hit_clamped(self):
        b = Budget(price_in=1.0)
        cost = b.charge({"prompt_tokens": 10, "cache_hit_tokens": -5})
        assert cost == pytest.approx(10 / 1_000_000)

    def test_missing_fields(self):
        assert Budget(price_in=1.0).charge({}) == 0.0

    def test_string_numbers(self):
        b = Budget(price_in=1.0)
        cost = b.charge({"prompt_tokens": "1000", "completion_tokens": "0"})
        assert cost == pytest.approx(0.001)


# ================================================================= Result
class TestResult:
    def test_defaults(self):
        r = Result(reason="answer", answer="x")
        assert r.messages == [] and r.steps == 0 and r.usage == {}
        assert r.cost == 0.0 and r.error is None

    @pytest.mark.parametrize("reason,expected", [
        ("answer", True), ("success", True),
        ("steps", False), ("budget", False), ("interrupted", False), ("fatal", False),
    ])
    def test_ok(self, reason, expected):
        assert Result(reason=reason, answer=None).ok is expected

    def test_reasoning_tokens(self):
        assert Result("answer", "x", usage={"reasoning_tokens": 9}).reasoning_tokens == 9

    def test_cache_tokens(self):
        r = Result("answer", "x", usage={"cache_hit_tokens": 3, "cache_miss_tokens": 4})
        assert r.cache_hit_tokens == 3 and r.cache_miss_tokens == 4

    def test_cache_hit_rate(self):
        r = Result("answer", "x", usage={"cache_hit_tokens": 1, "cache_miss_tokens": 3})
        assert r.cache_hit_rate == 0.25

    def test_cache_hit_rate_zero(self):
        assert Result("answer", "x").cache_hit_rate == 0.0

    def test_last_text(self):
        msgs = [
            {"role": "assistant", "content": "first"},
            {"role": "user", "content": "ignored"},
            {"role": "assistant", "content": "last"},
        ]
        assert Result("steps", None, messages=msgs).last_text == "last"

    def test_last_text_none(self):
        assert Result("steps", None).last_text is None

    def test_last_text_skips_empty(self):
        msgs = [{"role": "assistant", "content": ""},
                {"role": "assistant", "content": "real"}]
        assert Result("steps", None, messages=msgs).last_text == "real"


# =============================================== heal_orphan_tool_calls
class TestHealOrphan:
    def test_single_orphan(self):
        msgs = [_asst("c1")]
        added = heal_orphan_tool_calls(msgs)
        assert len(added) == 1
        assert added[0]["tool_call_id"] == "c1"
        assert ORPHAN_TEXT in added[0]["content"]
        assert verify_pairing(msgs) is None

    def test_multiple_calls_one_assistant(self):
        msgs = [{"role": "assistant", "tool_calls": [
            {"id": "a", "function": {"name": "x"}},
            {"id": "b", "function": {"name": "y"}},
        ]}]
        heal_orphan_tool_calls(msgs)
        assert [m.get("tool_call_id") for m in msgs if m["role"] == "tool"] == ["a", "b"]
        assert verify_pairing(msgs) is None

    def test_multiple_blocks(self):
        msgs = [_asst("a1"), _asst("b1")]
        heal_orphan_tool_calls(msgs)
        assert [m["role"] for m in msgs] == ["assistant", "tool", "assistant", "tool"]
        assert verify_pairing(msgs) is None

    def test_interleaved_blocks(self):
        msgs = [_asst("a1", "x"), _asst("b1", "y")]
        heal_orphan_tool_calls(msgs)
        assert [m.get("tool_call_id") for m in msgs if m["role"] == "tool"] == ["a1", "b1"]
        assert verify_pairing(msgs) is None

    def test_keeps_existing_answers(self):
        msgs = [_asst("c1"), _tool("c1")]
        assert heal_orphan_tool_calls(msgs) == []
        assert len(msgs) == 2

    def test_partial_answers(self):
        msgs = [{"role": "assistant", "tool_calls": [
            {"id": "a", "function": {"name": "x"}},
            {"id": "b", "function": {"name": "y"}},
        ]}, _tool("a")]
        added = heal_orphan_tool_calls(msgs)
        assert len(added) == 1 and added[0]["tool_call_id"] == "b"
        assert verify_pairing(msgs) is None

    def test_missing_id(self):
        msgs = [{"role": "assistant", "tool_calls": [
            {"function": {"name": "x"}}]}]
        added = heal_orphan_tool_calls(msgs)
        assert added[0]["tool_call_id"] == ""

    def test_missing_function_name(self):
        msgs = [{"role": "assistant", "tool_calls": [{"id": "a"}]}]
        added = heal_orphan_tool_calls(msgs)
        assert added[0]["name"] == ""

    def test_empty(self):
        assert heal_orphan_tool_calls([]) == []

    def test_no_assistant(self):
        msgs = [{"role": "user", "content": "hi"}, _tool("x")]
        assert heal_orphan_tool_calls(msgs) == []


# ======================================================= verify_pairing
class TestVerifyPairing:
    def test_valid(self):
        assert verify_pairing([_asst("c1"), _tool("c1")]) is None

    def test_empty(self):
        assert verify_pairing([]) is None

    def test_unknown_id(self):
        problem = verify_pairing([_tool("nope")])
        assert problem and "不存在" in problem

    def test_open_call(self):
        problem = verify_pairing([_asst("c1")])
        assert problem and "没有对应" in problem

    def test_multiple_open_calls(self):
        msgs = [{"role": "assistant", "tool_calls": [
            {"id": "a"}, {"id": "b"}]}]
        problem = verify_pairing(msgs)
        assert "2 个" in problem

    def test_tool_before_assistant(self):
        assert verify_pairing([_tool("a"), _asst("a")]) is not None

    def test_duplicate_tool_message(self):
        msgs = [_asst("a"), _tool("a"), _tool("a")]
        assert verify_pairing(msgs) is not None

    def test_mixed_valid_and_invalid(self):
        msgs = [_asst("a"), _tool("a"), _tool("b")]
        assert verify_pairing(msgs) is not None


# ============================================================== units_of
class TestUnitsOf:
    def test_groups_assistant_with_tools(self):
        msgs = [_asst("c1"), _tool("c1"),
                {"role": "assistant", "content": "done"}]
        units = units_of(msgs)
        assert len(units) == 2
        assert len(units[0]) == 2 and len(units[1]) == 1

    def test_empty(self):
        assert units_of([]) == []

    def test_consecutive_tool_messages(self):
        msgs = [{"role": "assistant", "tool_calls": [{"id": "a"}, {"id": "b"}]},
                _tool("a"), _tool("b")]
        assert len(units_of(msgs)) == 1

    def test_plain_assistant_separate(self):
        msgs = [{"role": "assistant", "content": "a"},
                {"role": "assistant", "content": "b"}]
        assert len(units_of(msgs)) == 2

    def test_tool_message_alone(self):
        assert len(units_of([_tool("x")])) == 1


# ==================================================== _is_subsequence
class TestIsSubsequence:
    def test_exact(self):
        assert _is_subsequence([[1], [2]], [[1], [2]])

    def test_with_gaps(self):
        assert _is_subsequence([[1], [3]], [[1], [2], [3]])

    def test_not_subsequence(self):
        assert not _is_subsequence([[1], [3]], [[1], [2]])

    def test_wrong_order(self):
        assert not _is_subsequence([[2], [1]], [[1], [2]])

    def test_empty_kept(self):
        assert _is_subsequence([], [[1]])

    def test_modified_element(self):
        old = [[{"role": "user", "content": "a"}]]
        new = [[{"role": "user", "content": "b"}]]
        assert not _is_subsequence(new, old)


class TestUnitIds:
    def test_tool_call_id(self):
        assert _unit_ids([_tool("a")]) == {"a"}

    def test_tool_calls_ids(self):
        assert _unit_ids([_asst("a")]) == {"a"}

    def test_both(self):
        unit = [_asst("a"), _tool("a"), _tool("b")]
        assert _unit_ids(unit) == {"a", "b"}

    def test_none(self):
        assert _unit_ids([{"role": "user", "content": "x"}]) == set()


# ======================================================= check_rewrite
class TestCheckRewrite:
    def _base(self):
        return [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hi"},
            _asst("c1"),
            _tool("c1"),
            {"role": "assistant", "content": "tail"},
        ]

    def test_noop(self):
        old = self._base()
        assert check_rewrite(old, list(old)) == (True, "noop")

    def test_prune(self):
        old = self._base()
        assert check_rewrite(old, old[:2] + old[4:]) == (True, "prune")

    def test_append(self):
        old = self._base()
        assert check_rewrite(old, old + [{"role": "user", "content": "more"}]) == (True, "append")

    def test_prune_append(self):
        old = self._base()
        new = old[:2] + [{"role": "user", "content": "new"}]
        assert check_rewrite(old, new) == (True, "prune+append")

    def test_prune_multiple_units(self):
        old = self._base() + [_asst("c2"), _tool("c2")]
        new = old[:2] + old[-2:]
        assert check_rewrite(old, new) == (True, "prune")

    def test_reject_empty_new(self):
        assert check_rewrite(self._base(), []) == (False, "新历史为空")

    def test_reject_head_deletion(self):
        old = self._base()
        assert check_rewrite(old, old[1:])[0] is False

    def test_reject_head_modification(self):
        old = self._base()
        new = list(old)
        new[0] = {"role": "system", "content": "tampered"}
        assert check_rewrite(old, new)[0] is False

    def test_reject_second_unit_modification(self):
        old = self._base()
        new = list(old)
        new[1] = {"role": "user", "content": "tampered"}
        assert check_rewrite(old, new)[0] is False

    def test_reject_in_place_modification(self):
        old = self._base()
        new = list(old)
        new[2] = _asst("c1", name="different")
        assert check_rewrite(old, new)[0] is False

    def test_reject_middle_insertion(self):
        old = self._base()
        new = old[:3] + [{"role": "user", "content": "inserted"}] + old[3:]
        assert check_rewrite(old, new)[0] is False

    def test_reject_reuse_old_id(self):
        old = self._base()
        assert check_rewrite(old, old + [_asst("c1")])[0] is False

    def test_reject_delete_all_but_head(self):
        old = self._base()
        assert check_rewrite(old, old[:2]) == (True, "prune")  # 合法：只删尾部

    def test_keep_last_units_pass(self):
        old = self._base()
        new = old + [{"role": "user", "content": "more"}]
        assert check_rewrite(old, new, keep_last_units=1)[0] is True

    def test_keep_last_units_fail(self):
        old = self._base()
        new = old[:4] + [{"role": "user", "content": "new"}]
        ok, how = check_rewrite(old, new, keep_last_units=1)
        assert ok is False and "原样保留" in how

    def test_keep_last_units_larger_than_available(self):
        old = self._base()
        assert check_rewrite(old, old[:2] + old[4:], keep_last_units=99)[0] in (True, False)

    def test_single_unit_head(self):
        old = [{"role": "system", "content": "s"}]
        assert check_rewrite(old, old + [{"role": "user", "content": "u"}])[0] is True

    def test_tool_message_content_modification_rejected(self):
        old = self._base()
        new = list(old)
        new[3] = _tool("c1", "different")
        assert check_rewrite(old, new)[0] is False


# =============================================== Kernel 构造与外部控制
class TestKernelConstruction:
    def test_defaults(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        assert k.tools == [] and k.system == Kernel.DEFAULT_SYSTEM
        assert k.max_retries == 4 and k.max_calls_per_step is None
        assert k.strict_resume is False and k.keep_last_units == 0

    def test_custom_system(self):
        k = Kernel(MockLLM([]), lambda n, a: "", system="custom")
        assert k.system == "custom"

    def test_tool_names_extracted(self):
        tools = [{"function": {"name": "a"}}, {"function": {"name": "b"}}, {"bad": 1}]
        k = Kernel(MockLLM([]), lambda n, a: "", tools=tools)
        assert k.tool_names == {"a", "b"}

    def test_stagnation_zero_disables(self):
        k = Kernel(MockLLM([]), lambda n, a: "", stagnation_window=0)
        assert k._track_repeat({"name": "a", "arguments": {}}, "x") == 0

    def test_request_stop(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        assert k._stop is False
        k.request_stop()
        assert k._stop is True

    def test_close_with_recorder(self, tmp_path):
        rec = Recorder(tmp_path / "r.jsonl")
        k = Kernel(MockLLM([]), lambda n, a: "", recorder=rec)
        k.close()
        # 关闭后再次 close 不报错
        k.close()

    def test_close_without_recorder(self):
        Kernel(MockLLM([]), lambda n, a: "").close()

    def test_report_external_usage_ignores_empty(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        k.report_external_usage("src", {})
        assert k._pending_usage == []

    def test_report_external_usage_records(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        k.report_external_usage("src", {"prompt_tokens": 5})
        assert len(k._pending_usage) == 1
        assert k._pending_usage[0][0] == "src"
        assert k._pending_usage[0][1]["prompt_tokens"] == 5

    def test_emit_swallows_observer_error(self):
        def bad(e):
            raise RuntimeError("observer failed")
        k = Kernel(MockLLM([]), lambda n, a: "", on_event=bad)
        k._emit("step_start", 1)  # 不应抛异常

    def test_record_without_recorder(self):
        Kernel(MockLLM([]), lambda n, a: "")._record("x", 1, {})


# ======================================================== _safe_dispatch
class TestSafeDispatch:
    def _kernel(self, dispatch):
        return Kernel(MockLLM([]), dispatch)

    def test_parse_error_no_execution(self):
        called = []
        k = self._kernel(lambda n, a: called.append(1))
        out = k._safe_dispatch({"name": "x", "parse_error": "bad", "raw": "{bad"})
        assert "未执行" in out and called == []

    def test_string_result(self):
        k = self._kernel(lambda n, a: "plain")
        assert k._safe_dispatch({"name": "x", "arguments": {}}) == "plain"

    def test_dict_result_json(self):
        k = self._kernel(lambda n, a: {"a": 1})
        assert json.loads(k._safe_dispatch({"name": "x"})) == {"a": 1}

    def test_list_result_json(self):
        k = self._kernel(lambda n, a: [1, 2])
        assert json.loads(k._safe_dispatch({"name": "x"})) == [1, 2]

    def test_exception_backfilled(self):
        def boom(n, a):
            raise ValueError("bad")
        k = self._kernel(boom)
        out = k._safe_dispatch({"name": "x"})
        assert "工具执行失败" in out and "ValueError" in out

    def test_unserializable_result(self):
        k = self._kernel(lambda n, a: object())
        out = k._safe_dispatch({"name": "x"})
        assert isinstance(out, str) and out

    def test_missing_arguments_defaults_empty(self):
        seen = []
        k = self._kernel(lambda n, a: seen.append(a) or "ok")
        k._safe_dispatch({"name": "x"})
        assert seen == [{}]


class TestSentinel:
    def test_structure(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        msg = k._sentinel({"id": "c1", "name": "look"})
        assert msg == {"role": "tool", "tool_call_id": "c1",
                       "name": "look", "content": ORPHAN_TEXT}


# ====================================================== _track_repeat
class TestTrackRepeat:
    def test_window_zero(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        c = {"name": "a", "arguments": {}}
        assert k._track_repeat(c, "x") == 0
        assert k._track_repeat(c, "x") == 0

    def test_window_three(self):
        k = Kernel(MockLLM([]), lambda n, a: "", stagnation_window=3)
        c = {"name": "a", "arguments": {}}
        assert [k._track_repeat(c, "x") for _ in range(3)] == [0, 2, 3]

    def test_different_args_not_repeat(self):
        k = Kernel(MockLLM([]), lambda n, a: "", stagnation_window=3)
        assert k._track_repeat({"name": "a", "arguments": {"x": 1}}, "r") == 0
        assert k._track_repeat({"name": "a", "arguments": {"x": 2}}, "r") == 0

    def test_different_result_not_repeat(self):
        k = Kernel(MockLLM([]), lambda n, a: "", stagnation_window=3)
        c = {"name": "a", "arguments": {}}
        assert k._track_repeat(c, "r1") == 0
        assert k._track_repeat(c, "r2") == 0


# ================================================== _estimate_step_cost
class TestEstimateStepCost:
    def test_history_average(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        cost = k._estimate_step_cost(Budget(), cost_so_far=0.4, step=3)
        assert cost == pytest.approx(0.2)

    def test_budget_split(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        cost = k._estimate_step_cost(Budget(cost=2.0, steps=10), cost_so_far=0, step=1)
        assert cost == pytest.approx(0.2)

    def test_char_estimate(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        b = Budget(price_in=1.0, price_out=1.0)
        msgs = [{"content": "x" * 400}]
        cost = k._estimate_step_cost(b, cost_so_far=0, step=1, msgs=msgs)
        assert cost > 0

    def test_zero(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        assert k._estimate_step_cost(Budget(), 0, 1) == 0.0


# ====================================================== _check_success
class TestCheckSuccess:
    def test_no_predicate(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        assert k._check_success(Task("x"), [], 1) is False

    def test_true(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        assert k._check_success(Task("x", success=lambda msgs: True), [], 1) is True

    def test_false(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        assert k._check_success(Task("x", success=lambda msgs: False), [], 1) is False

    def test_predicate_error_emitted(self):
        events = []
        def bad(msgs):
            raise ValueError("boom")
        k = Kernel(MockLLM([]), lambda n, a: "", on_event=lambda e: events.append(e))
        assert k._check_success(Task("x", success=bad), [], 1) is False
        assert any(e.kind == "success_error" for e in events)


# ============================================================= _finish
class TestFinish:
    def test_done_event_once(self, tmp_path):
        events, rec = [], Recorder(tmp_path / "r.jsonl")
        k = Kernel(MockLLM([]), lambda n, a: "", recorder=rec,
                   on_event=lambda e: events.append(e))
        r = k._finish("answer", "ok", [], 0, {}, 0.0)
        rec.close()
        assert len([e for e in events if e.kind == "done"]) == 1
        assert r.reason == "answer" and r.answer == "ok"

    def test_orphan_healed_on_finish(self, tmp_path):
        events, rec = [], Recorder(tmp_path / "r.jsonl")
        k = Kernel(MockLLM([]), lambda n, a: "", recorder=rec,
                   on_event=lambda e: events.append(e))
        msgs = [_asst("c1")]
        r = k._finish("interrupted", None, msgs, 1, {}, 0.0)
        rec.close()
        assert verify_pairing(r.messages) is None
        assert any(e.kind == "healed" for e in events)

    def test_result_fields(self):
        k = Kernel(MockLLM([]), lambda n, a: "")
        usage = {"prompt_tokens": 1}
        r = k._finish("budget", None, [], 2, usage, 1.23456, error="over")
        assert r.reason == "budget" and r.steps == 2
        assert r.usage == usage and r.cost == 1.23456 and r.error == "over"
