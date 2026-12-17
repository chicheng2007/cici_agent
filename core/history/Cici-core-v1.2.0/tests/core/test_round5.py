"""v0.5.8：把前四轮报告里挂着的「已知问题」逐条修掉。

- `Recorder` 两个实例续写同一文件（无文件锁）→ seq 不再撞
- `resume` 后判据看不见上一段 run 的 flag → `Task.judge_history` 显式开启
- 缺 usage 的成本估算只用历史均值 → 与上一步实际成本取大
- 设了 cost 预算但没设价格 → 内核要明说「这预算不生效」
"""
import json
import tempfile
import unittest
from pathlib import Path

from cici import Budget, Kernel, MockLLM, Recorder, Task, answer, call, load_state
from cici.core.record import Recorder as R


def make(script, **kw):
    events = []

    def dispatch(name, args):
        return args.get("text", "") if name == "echo" else f"ok:{name}"

    k = Kernel(llm=MockLLM(script), dispatch=dispatch, on_event=events.append,
               tools=[{"type": "function", "function": {"name": "echo", "parameters": {}}}],
               retry_base=0, **kw)
    return k, events


class TestRecorderConcurrency(unittest.TestCase):
    def test_two_writers_same_run_keep_seq_unique(self):
        """A：两个 Recorder 交替写同一文件，seq 必须唯一且连续。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            a = R(path, model="m", run_id="R")
            b = R(path, model="m", run_id="R")
            for i in range(10):
                (a if i % 2 else b).append("message", i,
                                           {"role": "assistant", "content": f"m{i}"})
            a.close()
            b.close()
            rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
            seqs = [r["seq"] for r in rows]
            self.assertEqual(seqs, list(range(1, 11)))
            self.assertEqual(len(load_state(path)["messages"]), 10)

    def test_external_append_is_resynced(self):
        """A2：文件被外部追加过（size 变化），下一次写要接在后面。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            a = R(path, model="m", run_id="R")
            a.append("message", 0, {"role": "user", "content": "一"})
            with path.open("a", encoding="utf-8") as fh:      # 模拟另一个进程
                fh.write(json.dumps({"v": 1, "run_id": "R", "model": "m", "epoch": 0,
                                     "seq": 2, "step": 0, "t": 0, "kind": "message",
                                     "data": {"role": "user", "content": "二"}}) + "\n")
            a.append("message", 0, {"role": "user", "content": "三"})
            a.close()
            seqs = [json.loads(l)["seq"] for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.assertEqual(seqs, [1, 2, 3])


class TestJudgeHistory(unittest.TestCase):
    def _run_then_resume(self, judge_history):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k1 = Kernel(MockLLM([call("look", {}), answer("先到这")]),
                            lambda n, a: "flag{from_run_1}", recorder=rec, retry_base=0)
                k1.run(Task(instruction="找 flag", budget=Budget(steps=1)))
            k2, _ = make([answer("已经拿到了")])
            r = k2.resume(path, task=Task(instruction="找 flag", budget=Budget(steps=3),
                                          success=lambda tail: any(
                                              "flag{" in str(m.get("content")) for m in tail),
                                          judge_history=judge_history))
            k2.close()
            return r

    def test_default_does_not_see_old_history(self):
        """B：默认语义不变——续跑只看本次新增。"""
        self.assertEqual(self._run_then_resume(False).reason, "answer")

    def test_enabled_sees_old_history(self):
        """B2：显式开启后，上一段 run 里的 flag 能进判据。"""
        self.assertEqual(self._run_then_resume(True).reason, "success")

    def test_first_run_with_flag_off_is_unchanged(self):
        k, _ = make([answer("done")])
        seen = []
        r = k.run(Task(instruction="x", budget=Budget(steps=2),
                       success=lambda tail: (seen.append(list(tail)), False)[1]))
        self.assertEqual(r.reason, "answer")
        # 首次 run 默认只装本次新增：没有 system / 题面
        self.assertEqual([m.get("role") for m in seen[0]], ["assistant"])


class TestCostEstimate(unittest.TestCase):
    def test_uses_last_step_as_floor(self):
        """C：缺 usage 的估算不能低于上一步的实际成本。"""
        k, _ = make([answer("x")])
        k._last_step_cost = 0.8
        est = k._estimate_step_cost(Budget(), cost_so_far=1.0, step=3)
        self.assertEqual(est, 0.8)             # 均值 0.5，上一步 0.8 → 取 0.8

    def test_zero_price_cost_budget_warns(self):
        """D：设了 cost 预算但价格为 0 → 明说「不生效」，而不是静默当没超。"""
        k, events = make([answer("x")])
        k.run(Task(instruction="x", budget=Budget(steps=2, cost=1.0)))
        warns = [e for e in events if e.kind == "budget" and e.step == 0]
        self.assertTrue(warns)
        self.assertIn("不会生效", str(warns[0].data.get("note")))

    def test_price_set_no_warning(self):
        k, events = make([answer("x")])
        k.run(Task(instruction="x", budget=Budget(steps=2, cost=1.0, price_in=1.0, price_out=4.0)))
        self.assertFalse([e for e in events if e.kind == "budget" and e.step == 0])


if __name__ == "__main__":
    unittest.main()
