"""v0.5.5 深 fuzz 轮的回归：畸形 tools、坏字节日志、跨 run 用量、日志拼接。

来源：
  - 畸形 tools → 构造期 AttributeError
  - 日志尾部非 UTF-8 → load_state / resume 抛 UnicodeDecodeError
  - run 前 report_external_usage 被清空 → 预算少算
  - 日志里混入无 run_id 的合法 message 行 → 重建多一条，配对坏掉
"""
import json
import tempfile
import unittest
from pathlib import Path

from cici import Budget, Kernel, MockLLM, Recorder, Task, answer, load_state, verify_pairing


def make(script, **kw):
    events = []

    def dispatch(name, args):
        return args.get("text", "") if name == "echo" else f"ok:{name}"

    k = Kernel(llm=MockLLM(script), dispatch=dispatch, on_event=events.append,
               retry_base=0, **kw)
    return k, events


class TestMalformedTools(unittest.TestCase):
    def test_function_not_dict(self):
        """A：tools 是外部组装的数据，function 写成字符串不能把构造带走。"""
        k, _ = make([answer("好")], tools=[{"type": "function", "function": "not-a-dict"}])
        self.assertEqual(k.tool_names, set())
        r = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r.reason, "answer")

    def test_non_dict_elements(self):
        k, _ = make([answer("好")], tools=[None, 42, "str", {"function": {"name": ""}}])
        self.assertEqual(k.tool_names, set())


class TestCorruptLog(unittest.TestCase):
    def test_invalid_utf8_tail_is_skipped(self):
        """B：进程写中文写到一半被杀会留半截 UTF-8，不能因此让日志永远读不了。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                rec.append("message", 0, {"role": "system", "content": "系统"})
                rec.append("message", 0, {"role": "user", "content": "题目"})
            with path.open("ab") as fh:
                fh.write(b"\xff\xfe broken bytes\n")
            msgs = load_state(path)["messages"]
            self.assertEqual([m["content"] for m in msgs], ["系统", "题目"])

    def test_resume_with_bad_bytes_returns_result(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                rec.append("message", 0, {"role": "system", "content": "s"})
                rec.append("message", 0, {"role": "user", "content": "题"})
            with path.open("ab") as fh:
                fh.write(b"\xff\xfe\n")
            k, _ = make([answer("续上了")])
            r = k.resume(path)
            self.assertEqual(r.reason, "answer")
            k.close()

    def test_foreign_or_unowned_lines_are_ignored(self):
        """C：日志被拼接 / 被外部插了一行合法 message，不能拼进历史。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                rec.append("message", 0, {"role": "system", "content": "s"})
                rec.append("message", 0, {"role": "user", "content": "题"})
                rec.append("message", 1, {"role": "assistant", "content": "答"})
            with path.open("a", encoding="utf-8") as fh:
                # 无 run_id 的合法 message 行（外部插入）
                fh.write(json.dumps({"kind": "message", "data": {"role": "tool"},
                                     "tool_call_id": "ghost"}) + "\n")
                # 属于另一次 run 的行（日志被 cat 拼接）
                fh.write(json.dumps({"v": 1, "run_id": "other-run", "seq": 99, "kind": "message",
                                     "data": {"role": "user", "content": "别的题"}}) + "\n")
            msgs = load_state(path)["messages"]
            self.assertEqual([m.get("content") for m in msgs], ["s", "题", "答"])
            self.assertIsNone(verify_pairing(msgs))


class TestPendingUsageAcrossRuns(unittest.TestCase):
    def test_usage_reported_before_run_is_charged(self):
        """D：策略在 run 之前花掉的钱必须算进预算，不能被 run 开头的清空丢掉。"""
        k, _ = make([answer("好")])
        k.report_external_usage("preprocess", {"prompt_tokens": 1000, "completion_tokens": 100})
        r = k.run(Task(instruction="x", budget=Budget(steps=2, price_in=1.0, price_out=4.0)))
        # 1000*1.0 + 100*4.0 = 1400 单位 / 1e6 = 0.0014，再加上本步 mock 的 100/20
        self.assertGreater(r.cost, 0.0014)

    def test_usage_reported_between_runs_is_charged(self):
        k, _ = make([answer("一"), answer("二")])
        k.run(Task(instruction="x", budget=Budget(steps=2, price_in=1.0, price_out=4.0)))
        k.report_external_usage("driver", {"prompt_tokens": 1000, "completion_tokens": 0})
        r2 = k.run(Task(instruction="x", budget=Budget(steps=2, price_in=1.0, price_out=4.0)))
        self.assertGreaterEqual(r2.cost, 0.001)


if __name__ == "__main__":
    unittest.main()
