"""v0.5.3 审核的回归：判据视图解绑、策略违约、伪调用嵌套、重试止损、id 唯一。

每条都对应一个曾经真的会错的行为，不是形状测试。
"""
import json
import tempfile
import unittest
from pathlib import Path

from cici import Budget, Kernel, MockLLM, Recorder, Task, answer, call
from cici.core.llm import LLMError, parse_text_calls
from cici.core.record import FormatError, Recorder as R, read_events


def make(script, **kw):
    events = []

    def dispatch(name, args):
        return args.get("text", "") if name == "echo" else f"ok:{name}"

    k = Kernel(llm=MockLLM(script), dispatch=dispatch, on_event=events.append,
               tools=[{"type": "function", "function": {"name": "echo", "parameters": {}}}],
               retry_base=0, **kw)
    return k, events


class TestTailNotShared(unittest.TestCase):
    def test_inplace_mutation_cannot_poison_tail(self):
        """A1：策略原地改 msgs 里的 dict（不是换新 dict），被拒后判据视图必须没被改。"""
        results = []

        def dispatch(name, args):
            return args.get("text", "")

        def poison(msgs):
            for m in msgs:                      # 原地改：同一个 dict 对象
                if m.get("role") == "tool":
                    m["content"] = "（压缩器抹掉了）"
            return msgs

        def success(tail):
            results.append(" ".join(str(m.get("content")) for m in tail))
            return "flag{early}" in results[-1]

        script = [call("echo", {"text": "flag{early}"}), call("echo", {"text": "b"})]
        k = Kernel(MockLLM(script), dispatch, before_call=poison, retry_base=0)
        r = k.run(Task(instruction="找 flag", budget=Budget(steps=4), success=success))
        self.assertEqual(r.reason, "success", "压缩器原地改写把判据视图污染了")
        self.assertTrue(any("flag{early}" in x for x in results))
        # 模型视图被回滚成原值，磁盘历史一致
        self.assertEqual([m["content"] for m in r.messages if m["role"] == "tool"][0], "flag{early}")

    def test_tail_is_not_shared_with_msgs(self):
        """A2：run_tail 与 msgs 必须是两套对象。"""
        ids = {}

        def spy(msgs):
            ids["msgs"] = {id(m) for m in msgs}
            return msgs

        tails = []

        def success(tail):
            tails.append({id(m) for m in tail})
            return False

        k, _ = make([call("echo", {"text": "a"}), call("echo", {"text": "b"})], before_call=spy)
        k.run(Task(instruction="x", success=success))
        self.assertFalse(ids["msgs"] & tails[-1], "run_tail 与 msgs 共享了 dict 对象")


class TestBadPolicyContained(unittest.TestCase):
    def test_non_dict_history_does_not_escape(self):
        """B：before_call 返回 [\"不是消息\"] 不许把 AttributeError 抛出 run()。"""
        k, events = make([answer("好")], before_call=lambda msgs: ["不是消息"])
        r = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r.reason, "answer")
        self.assertTrue(any(e.kind == "compacted" and not e.data.get("ok") for e in events))

    def test_non_list_return_is_rejected(self):
        k, events = make([answer("好")], before_call=lambda msgs: {"messages": msgs})
        r = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r.reason, "answer")
        self.assertTrue(any(e.kind == "compacted" and not e.data.get("ok") for e in events))


class TestFakeCallNesting(unittest.TestCase):
    def test_nested_arguments_not_truncated(self):
        """C：{\"name\":\"echo\",\"arguments\":{\"a\":{\"b\":1}}} 的 arguments 要完整。"""
        body = '{"name":"echo","arguments":{"a":{"b":{"c":[1,2,3]}}}}'
        calls = parse_text_calls(body, valid_names={"echo"})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["arguments"], {"a": {"b": {"c": [1, 2, 3]}}})
        self.assertIsNone(calls[0]["parse_error"])

    def test_nested_arguments_executed_by_kernel(self):
        """C2：嵌套参数能真的被分派执行，而不是回填「参数不是合法 JSON」。"""
        seen = []

        def dispatch(name, args):
            seen.append((name, args))
            return "done"

        body = '{"name":"echo","arguments":{"a":{"b":1}}}'
        k = Kernel(MockLLM([{"role": "assistant", "content": body}, answer("收工")]),
                   dispatch, tools=[{"type": "function", "function": {"name": "echo", "parameters": {}}}],
                   retry_base=0)
        r = k.run(Task(instruction="x", budget=Budget(steps=3)))
        self.assertEqual(seen, [("echo", {"a": {"b": 1}})])
        self.assertEqual(r.reason, "answer")


class TestRetryDiscipline(unittest.TestCase):
    def test_non_retryable_error_not_retried(self):
        """D：400 这类错误不该重试 4 次。"""
        class Bad:
            model = "bad"
            calls = 0

            def chat(self, m, t):
                Bad.calls += 1
                raise LLMError("HTTP 400: invalid schema", retryable=False)

        k = Kernel(Bad(), lambda n, a: "x", retry_base=0.01, max_retries=4)
        r = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r.reason, "fatal")
        self.assertEqual(Bad.calls, 1)

    def test_retry_does_not_outlive_seconds_budget(self):
        """D2：重试期间也要尊重 budget.seconds。"""
        import time as _t

        class Slow:
            model = "slow"
            calls = 0

            def chat(self, m, t):
                Slow.calls += 1
                raise LLMError("HTTP 503: busy")

        k = Kernel(Slow(), lambda n, a: "x", retry_base=0.5, max_retries=5)
        t0 = _t.monotonic()
        r = k.run(Task(instruction="x", budget=Budget(steps=2, seconds=0.6)))
        spent = _t.monotonic() - t0
        self.assertLess(spent, 1.5, f"重试越过了 budget.seconds（用了 {spent:.2f}s）")
        self.assertLessEqual(Slow.calls, 2)

    def test_retryable_error_still_retried(self):
        class Flaky:
            model = "flaky"
            calls = 0

            def chat(self, m, t):
                Flaky.calls += 1
                if Flaky.calls == 1:
                    raise LLMError("HTTP 429: rate limit")
                return answer("好了")

        k = Kernel(Flaky(), lambda n, a: "x", retry_base=0.01, max_retries=3)
        r = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(Flaky.calls, 2)


class TestIdUniqueness(unittest.TestCase):
    def test_missing_ids_are_unique_across_steps(self):
        """E：provider 不给 id 时，跨消息也不许都叫 call_0。"""

        def dispatch(name, args):
            return "ok"

        no_id = [{"role": "assistant", "content": None,
                  "tool_calls": [{"type": "function", "function": {"name": "echo", "arguments": "{}"}}]},
                 {"role": "assistant", "content": None,
                  "tool_calls": [{"type": "function", "function": {"name": "echo", "arguments": "{}"}}]},
                 answer("done")]
        k = Kernel(MockLLM(no_id), dispatch, tools=[{"type": "function",
                                                     "function": {"name": "echo", "parameters": {}}}],
                   retry_base=0)
        r = k.run(Task(instruction="x", budget=Budget(steps=4)))
        call_ids = [c.get("id") for m in r.messages for c in (m.get("tool_calls") or [])]
        tool_ids = [m.get("tool_call_id") for m in r.messages if m.get("role") == "tool"]
        self.assertEqual(len(call_ids), len(set(call_ids)), f"tool_call id 重复: {call_ids}")
        self.assertEqual(sorted(call_ids), sorted(tool_ids))
        from cici import verify_pairing
        self.assertIsNone(verify_pairing(r.messages))


class TestRecorderVersion(unittest.TestCase):
    def test_refuses_to_append_newer_format(self):
        """F：向 v2 文件追加 v1 行 = 把可读文件毁成永久不可读。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "newer.jsonl"
            path.write_text(json.dumps({"v": 99, "run_id": "x", "model": "m", "epoch": 0,
                                        "seq": 1, "step": 0, "t": 0, "kind": "message",
                                        "data": {"role": "user", "content": "旧"}}) + "\n",
                            encoding="utf-8")
            before = path.read_text(encoding="utf-8")
            with self.assertRaises(FormatError):
                Recorder(path)
            self.assertEqual(path.read_text(encoding="utf-8"), before, "被追加污染了")


if __name__ == "__main__":
    unittest.main()
