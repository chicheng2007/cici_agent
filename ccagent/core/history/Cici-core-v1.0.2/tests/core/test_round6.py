"""v0.5.9：多进程写同一记录、判据视图落盘、压缩器追加介质校验、坏历史、记录失败。

- 两个进程并行写同一 JSONL → `seq` 不撞（`flock` / `msvcrt.locking`）
- `judge_history=True` 时 checkpoint 存 `run_tail`，续跑用它精确恢复判据
- 压缩器追加无 role / tool 无 id / assistant 全空的消息 → 拒（provider 会 400）
- 历史里 `tool_calls` 不是 list（手工改过 / 旧版本）→ 不崩
- `Kernel.close()` 之后再 run → 记录失败只发事件，不带走 run
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from cici import Budget, Kernel, MockLLM, Recorder, Task, answer, call, load_state, verify_pairing
from cici.core.invariants import heal_orphan_tool_calls

PROJECT = Path(__file__).resolve().parents[2]


def make(script, **kw):
    events = []

    def dispatch(name, args):
        return args.get("text", "") if name == "echo" else f"ok:{name}"

    k = Kernel(llm=MockLLM(script), dispatch=dispatch, on_event=events.append,
               tools=[{"type": "function", "function": {"name": "echo", "parameters": {}}}],
               retry_base=0, **kw)
    return k, events


class TestMultiProcessRecorder(unittest.TestCase):
    def test_parallel_processes_keep_seq_unique(self):
        """A：3 个进程并行写同一文件，seq 必须唯一且连续。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            procs = []
            for idx in range(3):
                code = (
                    "import sys\n"
                    f"sys.path.insert(0, {str(PROJECT)!r})\n"
                    "from cici.core.record import Recorder\n"
                    f"rec = Recorder({str(path)!r}, model='m', run_id='R')\n"
                    "for i in range(15):\n"
                    f"    rec.append('message', i, {{'role': 'assistant', 'content': 'p{idx}-' + str(i)}})\n"
                    "rec.close()\n"
                )
                procs.append(subprocess.Popen([sys.executable, "-c", code],
                                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE))
            for p in procs:
                _, err = p.communicate(timeout=60)
                self.assertEqual(p.returncode, 0, err.decode("utf-8", "replace")[:500])
            rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
            seqs = sorted(r["seq"] for r in rows)
            self.assertEqual(seqs, list(range(1, 46)))
            self.assertEqual(len(load_state(path)["messages"]), 45)


class TestJudgeHistoryPersisted(unittest.TestCase):
    def _run(self, steps):
        tmp = tempfile.mkdtemp()
        path = Path(tmp) / "r.jsonl"

        def prune(msgs):
            return msgs[:2] + msgs[-2:] if len(msgs) > 4 else msgs

        with Recorder(path) as rec:
            k = Kernel(MockLLM([call("look", {"n": i}) for i in range(1, 6)] + [answer("先到这")]),
                       lambda n, a: "flag{in_history}", before_call=prune, recorder=rec,
                       retry_base=0)
            r = k.run(Task(instruction="找 flag", budget=Budget(steps=steps),
                           judge_history=True))
        return path, r

    def test_checkpoint_stores_run_tail(self):
        """B：开了 judge_history，压缩时把判据视图一起快照。"""
        path, r = self._run(3)
        state = load_state(path)
        self.assertTrue(state.get("run_tail"), "checkpoint 里没有 run_tail")
        self.assertGreaterEqual(len(state["run_tail"]), len(state["messages"]))

    def test_resume_uses_persisted_tail(self):
        """B2：续跑时判据以快照为准，能看见被 prune 掉的早期证据。"""
        path, _ = self._run(3)
        k, _ = make([answer("已经拿到了")])
        seen = []

        def success(tail):
            seen.append(len(tail))
            return any("flag{" in str(m.get("content")) for m in tail)

        r = k.resume(path, task=Task(instruction="找 flag", budget=Budget(steps=3),
                                     success=success, judge_history=True))
        self.assertEqual(r.reason, "success")
        self.assertTrue(seen)
        k.close()

    def test_without_judge_history_no_tail_written(self):
        path, _ = self._run(3)
        # 同一个文件已经写了 run_tail；换个新文件验证默认不写
        tmp = tempfile.mkdtemp()
        p2 = Path(tmp) / "r.jsonl"

        def prune(msgs):
            return msgs[:2] + msgs[-2:] if len(msgs) > 4 else msgs

        with Recorder(p2) as rec:
            k = Kernel(MockLLM([call("look", {"n": i}) for i in range(1, 6)]),
                       lambda n, a: "ok", before_call=prune, recorder=rec, retry_base=0)
            k.run(Task(instruction="x", budget=Budget(steps=3)))
        self.assertIsNone(load_state(p2).get("run_tail"))


class TestAppendedShape(unittest.TestCase):
    def _compacted(self, before, steps=4):
        k, events = make([call("look", {"n": i}) for i in range(1, 6)] + [answer("end")],
                         before_call=before)
        r = k.run(Task(instruction="x", budget=Budget(steps=steps)))
        return r, [e.data for e in events if e.kind == "compacted"]

    def test_missing_role_rejected(self):
        """C：追加 {"content": "摘要"}（无 role）→ 拒。"""
        _, logs = self._compacted(lambda msgs: msgs + [{"content": "摘要"}])
        self.assertTrue(any(not d.get("ok") and "role" in str(d.get("error")) for d in logs))

    def test_tool_without_id_rejected(self):
        _, logs = self._compacted(lambda msgs: msgs + [{"role": "tool", "content": "伪造"}])
        self.assertTrue(any(not d.get("ok") for d in logs))

    def test_empty_assistant_rejected(self):
        _, logs = self._compacted(lambda msgs: msgs + [{"role": "assistant"}])
        self.assertTrue(any(not d.get("ok") for d in logs))

    def test_summary_still_accepted(self):
        """C2：合法的末尾摘要（role=system）不能被误拒。"""
        def compact(msgs):
            return msgs[:2] + msgs[-2:] + [{"role": "system", "content": "[摘要]"}] \
                if len(msgs) > 4 else msgs
        _, logs = self._compacted(compact, steps=4)
        self.assertTrue(any(d.get("ok") and d.get("how") == "prune+append" for d in logs))


class TestBrokenHistory(unittest.TestCase):
    def test_tool_calls_not_list(self):
        """D：tool_calls 是 dict 的坏历史，不许把 heal / verify 炸掉。"""
        msgs = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": None, "tool_calls": {"a": 1}},
        ]
        heal_orphan_tool_calls(msgs)
        self.assertEqual(len(msgs), 3)
        self.assertIn("不是 list", str(verify_pairing(msgs)))

    def test_resume_with_broken_history_does_not_crash(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                rec.append("message", 0, {"role": "system", "content": "s"})
                rec.append("message", 0, {"role": "user", "content": "u"})
                rec.append("message", 1, {"role": "assistant", "content": "答"})
                rec.append("message", 1, {"role": "assistant", "content": None,
                                          "tool_calls": {"a": 1}})
            k, _ = make([answer("继续")])
            r = k.resume(path)
            self.assertIn(r.reason, ("answer", "steps", "budget"))
            k.close()


class TestRecordFailure(unittest.TestCase):
    def test_run_after_close_still_finishes(self):
        """E：close() 后再 run，记录失败只发 record_error，不让 run 崩。"""
        k, _ = make([answer("好")])
        with tempfile.TemporaryDirectory() as d:
            k.recorder = Recorder(Path(d) / "r.jsonl")
        k.close()
        events = []
        k.on_event = events.append
        r = k.run(Task(instruction="x", budget=Budget(steps=2)))
        self.assertEqual(r.reason, "answer")
        self.assertTrue(any(e.kind == "record_error" for e in events))


if __name__ == "__main__":
    unittest.main()
