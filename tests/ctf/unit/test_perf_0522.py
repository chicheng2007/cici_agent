"""v0.52.2 性能/稳健性改动的锁定测试：

- SIGINT 软停（主线程装处理器 → kernel.request_stop；跑完当前步落盘后抛 KeyboardInterrupt；finally 还原处理器）
- run_once 不再把 CICI_FLAG 写进宿主 os.environ
- load_state(include_internal=True) 的 _max_epoch 供 Recorder / initial_messages / Kernel.resume 复用（不再二次扫文件）
- mcp 子进程 env 剔除 CICI_FLAG
"""
from __future__ import annotations

import json
import os
import signal
import tempfile
import unittest
from pathlib import Path

from cici import MockLLM, Task
from cici.core import context as ctxmod
from cici.core import record
from cici.core.kernel import Kernel
from cici.core.record import Recorder


class _InterruptLLM:
    """第一次 chat 时手动触发已安装的 SIGINT 处理器（模拟 Ctrl+C），然后正常作答。"""

    def __init__(self, **kw):
        self.model = kw.get("model") or "fake"
        self.handlers = []

    def chat(self, messages, tools):
        h = signal.getsignal(signal.SIGINT)
        self.handlers.append(h)
        if callable(h) and h is not signal.default_int_handler:
            h(signal.SIGINT, None)
        return {"role": "assistant", "content": "not-a-flag",
                "_usage": {"prompt_tokens": 10, "completion_tokens": 5}}


class TestSigintSoftStop(unittest.TestCase):
    def test_run_once_soft_stops_restores_handler_and_writes_summary(self):
        from cici.cli import runner
        orig_root, orig_llm, orig_env = runner.ROOT, runner.OpenAILLM, runner.load_env
        orig_handler = signal.getsignal(signal.SIGINT)
        os.environ.pop("CICI_FLAG", None)
        made = {}
        try:
            with tempfile.TemporaryDirectory() as d:
                root = Path(d) / "root"
                root.mkdir()
                ch = Path(d) / "ch"
                ch.mkdir()
                (ch / "README.md").write_text("题目", encoding="utf-8")

                def _factory(**kw):
                    llm = _InterruptLLM(**kw)
                    made["llm"] = llm
                    return llm

                runner.ROOT = root
                runner.OpenAILLM = _factory
                runner.load_env = lambda: {"DEEPSEEK_API_KEY": "fake"}
                with self.assertRaises(KeyboardInterrupt):
                    runner.run_once(runner.RunSpec(
                        challenge_dir=ch, expect="flag{abcd}", model="deepseek-flash",
                        hint_name="A", tag="t-sigint"))
                summary = json.loads((root / "runs" / "t-sigint" / "summary.json")
                                     .read_text(encoding="utf-8"))
        finally:
            runner.ROOT, runner.OpenAILLM, runner.load_env = orig_root, orig_llm, orig_env
            signal.signal(signal.SIGINT, orig_handler)

        # 处理器确实装过（chat 里拿到的不是默认处理器），跑完已还原
        self.assertTrue(made["llm"].handlers)
        self.assertIsNot(made["llm"].handlers[0], signal.default_int_handler)
        self.assertIs(signal.getsignal(signal.SIGINT), orig_handler)
        # 跑完当前步已落盘（有 summary），然后才抛 KeyboardInterrupt 交给 CLI 转 130
        self.assertIn("reason", summary)
        # 仓库级环境变量泄漏已修：CICI_FLAG 不再写进宿主环境
        self.assertNotIn("CICI_FLAG", os.environ)
        self.assertNotIn("CICI_FLAG", {**os.environ})

    def test_second_sigint_raises_keyboardinterrupt_immediately(self):
        """已软停再按一次 Ctrl+C → 立即 KeyboardInterrupt（不强等当前步）。"""
        from cici.cli import runner
        orig_root, orig_llm, orig_env = runner.ROOT, runner.OpenAILLM, runner.load_env
        state = {"calls": 0}

        class DoubleSigintLLM:
            def __init__(self, **kw):
                self.model = kw.get("model") or "fake"

            def chat(self, messages, tools):
                h = signal.getsignal(signal.SIGINT)
                h(signal.SIGINT, None)          # 第一次：软停
                state["handler"] = h
                return {"role": "assistant", "content": "x",
                        "_usage": {"prompt_tokens": 1, "completion_tokens": 1}}

        try:
            with tempfile.TemporaryDirectory() as d:
                root = Path(d) / "root"
                root.mkdir()
                ch = Path(d) / "ch"
                ch.mkdir()
                (ch / "README.md").write_text("题", encoding="utf-8")
                runner.ROOT = root
                runner.OpenAILLM = DoubleSigintLLM
                runner.load_env = lambda: {"DEEPSEEK_API_KEY": "fake"}
                with self.assertRaises(KeyboardInterrupt):
                    runner.run_once(runner.RunSpec(
                        challenge_dir=ch, expect="flag{x}", model="deepseek-flash",
                        tag="t-sigint2"))
        finally:
            runner.ROOT, runner.OpenAILLM, runner.load_env = orig_root, orig_llm, orig_env

        # 第二次调用同一个处理器会立刻抛 KeyboardInterrupt（而不是只再置一次标志）
        h = state.get("handler")
        self.assertTrue(callable(h))
        self.assertIsNot(h, signal.default_int_handler)
        with self.assertRaises(KeyboardInterrupt):
            h(signal.SIGINT, None)


class TestResumeStateReuse(unittest.TestCase):
    def _make(self, tmpdir: str) -> Path:
        p = Path(tmpdir) / "t.jsonl"
        with Recorder(p, model="m1") as rec:
            rec.append("message", 0, {"role": "system", "content": "SYS"})
            rec.append("message", 1, {"role": "user", "content": "hi"})
            rec.append("message", 1, {"role": "assistant", "content": "yo"})
        return p

    def test_load_state_public_fields_unchanged_and_internal_marker(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._make(d)
            pub = record.load_state(p)
            inner = record.load_state(p, include_internal=True)
            self.assertEqual(set(pub), {"messages", "meta", "seq_high",
                                        "last_checkpoint_seq", "epoch"})
            self.assertIn("_max_epoch", inner)
            self.assertEqual(set(inner) - {"_max_epoch"}, set(pub))

    def test_recorder_with_state_skips_rescan(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._make(d)
            st = record.load_state(p, include_internal=True)
            orig = record._scan_metadata

            def _boom(_path):
                raise AssertionError("Recorder 不该再扫文件")

            record._scan_metadata = _boom
            try:
                with Recorder(p, state=st) as rec2:
                    self.assertEqual(rec2.run_id, st["meta"]["run_id"])
                    self.assertEqual(rec2.model, "m1")
                    self.assertEqual(rec2.seq, st["seq_high"] + 1)
                    rec2.append("message", 2, {"role": "user", "content": "again"})
            finally:
                record._scan_metadata = orig

    def test_initial_messages_uses_resume_state_without_load_state(self):
        with tempfile.TemporaryDirectory() as d:
            p = self._make(d)
            st = record.load_state(p, include_internal=True)
            orig = ctxmod.load_state

            def _boom(*a, **k):
                raise AssertionError("initial_messages 不该再 load_state")

            ctxmod.load_state = _boom
            try:
                msgs = ctxmod.initial_messages("SYS", "hi", resume_from=p, resume_state=st)
            finally:
                ctxmod.load_state = orig
            self.assertEqual(msgs, st["messages"])

    def test_kernel_resume_accepts_resume_state(self):
        import cici.core.kernel as kmod
        with tempfile.TemporaryDirectory() as d:
            p = self._make(d)
            st = record.load_state(p, include_internal=True)
            orig = kmod.load_state

            def _boom(*a, **k):
                raise AssertionError("Kernel.resume 不该再 load_state")

            kmod.load_state = _boom
            try:
                k = Kernel(llm=MockLLM([{"role": "assistant", "content": "done",
                                         "_usage": {"prompt_tokens": 1,
                                                    "completion_tokens": 1}}]),
                           dispatch=lambda n, a: "", tools=[], system="SYS",
                           retry_base=0)
                res = k.resume(p, Task(instruction="", resume_from=p, workspace=d),
                               resume_state=st)
            finally:
                kmod.load_state = orig
            self.assertNotEqual(res.reason, "fatal")
            self.assertEqual(res.reason, "answer")


class TestMcpEnvScrubbing(unittest.TestCase):
    def test_mcp_child_env_drops_cici_flag(self):
        from cici import mcp
        os.environ["CICI_FLAG"] = "flag{secret}"
        captured = {}

        class _FakePopen:
            def __init__(self, argv, **kw):
                captured.update(kw.get("env") or {})
                raise FileNotFoundError("no-binary")

        orig = mcp.subprocess.Popen
        try:
            mcp.subprocess.Popen = _FakePopen
            with self.assertRaises(mcp.McpError):
                mcp.McpServer(mcp.McpServerConfig(name="x", command="nope")).start()
        finally:
            mcp.subprocess.Popen = orig
            os.environ.pop("CICI_FLAG", None)
        self.assertNotIn("CICI_FLAG", captured)


if __name__ == "__main__":
    unittest.main(verbosity=2)
