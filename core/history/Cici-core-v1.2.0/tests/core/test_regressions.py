"""v0.4.1 代码审核（R1–R7 / N1–N6）的回归测试。"""
import json
import tempfile
import unittest
from pathlib import Path

import cici.engine.kernel as kmod  # 模块已按层拆分：patch 要打在真实实现上
from cici import Budget, Kernel, MockLLM, Recorder, Task, answer, call
from cici.core.kernel import check_rewrite, heal_orphan_tool_calls, verify_pairing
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


# ---------------------------------------------------------------- R1
class TestSyntheticPairing(unittest.TestCase):
    def test_synthetic_call_history_is_pairing_valid(self):
        """R1：文本伪调用必须回填到 assistant.tool_calls，历史才自洽。"""
        k, _ = make([
            {"role": "assistant", "content": '{"name": "echo", "arguments": {"text": "ping"}}'},
            answer("done"),
        ])
        r = k.run(Task(instruction="x"))
        self.assertIsNone(verify_pairing(r.messages))
        asst = [m for m in r.messages if m.get("role") == "assistant"][0]
        self.assertTrue(asst.get("tool_calls"))
        self.assertEqual(asst["tool_calls"][0]["function"]["name"], "echo")
        self.assertEqual(k._seen, [("echo", {"text": "ping"})])

    def test_synthetic_ids_are_unique(self):
        """R1 附带：同一次 run 里多次伪调用不能撞 id。"""
        script = [
            {"role": "assistant", "content": '{"name": "echo", "arguments": {"text": "a"}}'},
            {"role": "assistant", "content": '{"name": "echo", "arguments": {"text": "b"}}'},
            answer("done"),
        ]
        k, _ = make(script)
        r = k.run(Task(instruction="x"))
        ids = [c["id"] for m in r.messages if m.get("tool_calls") for c in m["tool_calls"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIsNone(verify_pairing(r.messages))

    def test_synthetic_call_survives_resume(self):
        """R1：回填过的历史 resume 后仍然自洽。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k1, _ = make([
                    {"role": "assistant", "content": '{"name": "echo", "arguments": {"text": "p"}}'},
                ])
                k1.recorder = rec
                k1.run(Task(instruction="题", budget=Budget(steps=1)))
            k2, _ = make([answer("好")])
            r2 = k2.resume(path)
            k2.close()
        self.assertIsNone(verify_pairing(r2.messages))
        self.assertEqual(r2.reason, "answer")


# ---------------------------------------------------------------- R2
class TestKeepLastCompat(unittest.TestCase):
    def test_keep_last_units_compatible_with_prune_summary(self):
        """R2：keep_last_units>0 时，prune+append（末尾摘要）仍要能通过。"""
        def compact(msgs):
            # 太短就没有可压的；不设这个门槛，msgs[-2:] 会把头部单元再贴一遍，
            # 那是「重排/重复旧单元」（v0.5.5 起会被拒），不是合法的 prune+append。
            if len(msgs) <= 4:
                return msgs
            return msgs[:2] + msgs[-2:] + [{"role": "system", "content": "[摘要]"}]

        k, events = make([call("echo", {"text": "a"}), call("echo", {"text": "b"}), answer("结束")],
                         before_call=compact, keep_last_units=1)
        k.run(Task(instruction="x"))
        hows = [e.data.get("how") for e in events if e.kind == "compacted" and e.data.get("ok")]
        self.assertIn("prune+append", hows)

    def test_keep_last_still_rejects_dropping_tail(self):
        """keep_last 仍要拦住「把保留段尾部也删掉」。"""
        def drop_tail(msgs):
            return msgs[:2] + [{"role": "system", "content": "[摘要]"}]

        k, events = make([call("echo", {"text": "a"}), call("echo", {"text": "b"})],
                         before_call=drop_tail, keep_last_units=1)
        k.run(Task(instruction="x"))
        bad = [e for e in events if e.kind == "compacted" and not e.data.get("ok")]
        self.assertTrue(any("旧单元" in str(e.data.get("error")) for e in bad))

    def test_keep_last_direct(self):
        old = [
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {"role": "assistant", "content": "a1"},
            {"role": "assistant", "content": "a2"},
        ]
        # 保留段必须含 old 的最后 1 个单元，再追加摘要
        ok, how = check_rewrite(old, old[:2] + old[-1:] + [{"role": "system", "content": "[sum]"}], 1)
        self.assertTrue(ok, how)
        self.assertEqual(how, "prune+append")


# ---------------------------------------------------------------- R3 / R5 / R6 / R7
class TestRecordFixes(unittest.TestCase):
    def test_epoch_seeded_from_file(self):
        """R3：新 Recorder 打开已有文件要播种 epoch。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                rec.checkpoint([{"role": "system", "content": "s"}], 1)
                rec.checkpoint([{"role": "system", "content": "s"}], 2)
            fresh = Recorder(path)
            self.assertGreaterEqual(fresh.epoch, 2)
            fresh.close()

    def test_done_recorded_once_on_success(self):
        """R5：success 只能写一条 done。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k, _ = make([call("echo", {"text": "flag{x}"}), answer("x")])
                k.recorder = rec
                r = k.run(Task(instruction="x",
                               success=lambda t: any("flag{" in str(m.get("content", "")) for m in t)))
            dones = [x for x in read_events(path) if x["kind"] == "done"]
        self.assertEqual(r.reason, "success")
        self.assertEqual(len(dones), 1)

    def test_format_error_returns_fatal(self):
        """R6：记录格式过新时返回 Result(fatal)，不是裸异常。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            path.write_text(json.dumps({
                "v": 99, "run_id": "x", "kind": "message", "seq": 1, "step": 0, "t": 0,
                "data": {"role": "system", "content": "s"},
            }) + "\n", encoding="utf-8")
            k, _ = make([answer("x")])
            r = k.resume(path)
        self.assertEqual(r.reason, "fatal")
        self.assertIn("v99", r.error or "")

    def test_max_retries_zero_still_calls_once(self):
        """R7：max_retries=0 是「不重试」，不是「一次都不打」。"""
        k, _ = make([answer("好")], max_retries=0)
        r = k.run(Task(instruction="x"))
        self.assertEqual(r.reason, "answer")
        self.assertEqual(k.llm.calls, 1)


# ---------------------------------------------------------------- R4 / N3 / N6
class TestResumeHardening(unittest.TestCase):
    def test_resume_unwritable_recorder_is_fatal(self):
        """R4：自动建 Recorder 失败不能被静默吞掉。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path) as rec:
                k1, _ = make([call("echo", {"text": "a"})])
                k1.recorder = rec
                k1.run(Task(instruction="题", budget=Budget(steps=1)))

            class Boom(Recorder):
                def __init__(self, *a, **k):
                    raise PermissionError("read-only")

            orig = kmod.Recorder
            kmod.Recorder = Boom
            try:
                k2, _ = make([answer("x")])
                r2 = k2.resume(path)
            finally:
                kmod.Recorder = orig
        self.assertEqual(r2.reason, "fatal")
        self.assertIn("不可写", r2.error or "")

    def test_cross_model_mismatch_detected(self):
        """N3：MockLLM 带 model 后，跨模型检测分支才可测。"""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "r.jsonl"
            with Recorder(path, model="mock-v1") as rec:
                k1, _ = make([call("echo", {"text": "a"})])
                k1.recorder = rec
                k1.run(Task(instruction="题", budget=Budget(steps=1)))
            k2, events = make([answer("x")], strict_resume=True)
            k2.llm.model = "other-v2"
            r2 = k2.resume(path)
            k2.close()
        self.assertEqual(r2.reason, "fatal")
        self.assertIn("model", r2.error or "")

    def test_heal_multiple_orphan_segments(self):
        """N6：不止修最后一段，前面所有孤儿都要补。"""
        msgs = [
            {"role": "system", "content": "s"},
            {"role": "assistant", "tool_calls": [
                {"id": "a", "type": "function", "function": {"name": "x", "arguments": "{}"}}]},
            {"role": "assistant", "tool_calls": [
                {"id": "b", "type": "function", "function": {"name": "y", "arguments": "{}"}}]},
        ]
        added = heal_orphan_tool_calls(msgs)
        self.assertEqual(len(added), 2)
        self.assertIsNone(verify_pairing(msgs))
        self.assertEqual(msgs[2]["tool_call_id"], "a")
        self.assertEqual(msgs[4]["tool_call_id"], "b")


class TestDemoPath(unittest.TestCase):
    def test_demo_hits_success(self):
        """N5：demo 的 flag{demo} 要真能走到 success 分支。"""
        script = [call("look", {"path": "."}), call("boom", {}),
                  call("look", {"path": "sub"}), answer("内核演示结束：flag{demo}")]

        def dispatch(name, args):
            if name == "look":
                return "app.py, notes.txt"
            raise RuntimeError("模拟工具崩溃")

        k = Kernel(MockLLM(script), dispatch, tools=[
            {"type": "function", "function": {"name": "look"}},
            {"type": "function", "function": {"name": "boom"}}],
            retry_base=0)
        r = k.run(Task(instruction="把工作区看一遍",
                       success=lambda t: any("flag{" in str(m.get("content", "")) for m in t)))
        self.assertEqual(r.reason, "success")
        self.assertIn("flag{demo}", r.answer or "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
