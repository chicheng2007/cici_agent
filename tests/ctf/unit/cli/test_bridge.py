"""bridge 的 stdin 行翻译 + 每会话新建工作区。"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import queue
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from cici import __version__ as cici_version
from cici.cli import bridge as bridge_mod
from cici.cli.bridge import _load_resume, _stdin_reader
from cici.core import Recorder


class TestStdinReader(unittest.TestCase):
    def _feed(self, text, on_cancel=None, on_budget=None, on_multi=None,
              on_resume=None):
        q: queue.Queue = queue.Queue()
        orig = sys.stdin
        sys.stdin = io.StringIO(text)
        try:
            _stdin_reader(q, on_cancel, on_budget, on_multi, on_resume)
        finally:
            sys.stdin = orig
        items = []
        while not q.empty():
            items.append(q.get_nowait())
        return items

    def test_user_then_exit(self):
        self.assertEqual(self._feed('{"type":"user","text":"hi"}\n{"type":"exit"}\n'),
                         ["hi", None])

    def test_cancel_calls_callback_and_keeps_reading(self):
        called = []
        items = self._feed('{"type":"cancel"}\n{"type":"user","text":"next"}\n',
                           on_cancel=lambda: called.append(1))
        self.assertEqual(called, [1])
        self.assertEqual(items, ["next", None])

    def test_cancel_without_callback_is_tolerated(self):
        self.assertEqual(self._feed('{"type":"cancel"}\n'), [None])

    def test_budget_calls_callback_and_keeps_reading(self):
        got = []
        items = self._feed('{"type":"budget","steps":60}\n{"type":"user","text":"hi"}\n',
                           on_budget=got.append)
        self.assertEqual(got, [{"type": "budget", "steps": 60}])
        self.assertEqual(items, ["hi", None])

    def test_multi_calls_callback_and_keeps_reading(self):
        got = []
        items = self._feed(
            '{"type":"multi","n":3}\n{"type":"multi","n":0}\n{"type":"user","text":"hi"}\n',
            on_multi=got.append)
        self.assertEqual(got, [3, 0])
        self.assertEqual(items, ["hi", None])

    def test_resume_calls_callback_and_ignores_empty(self):
        got = []
        items = self._feed(
            '{"type":"resume","tag":"chat-x"}\n'
            '{"type":"resume","tag":""}\n'
            '{"type":"user","text":"hi"}\n',
            on_resume=got.append)
        self.assertEqual(got, ["chat-x"])
        self.assertEqual(items, ["hi", None])


class TestLoadResume(unittest.TestCase):
    def _make_run(self, root, tag="t1"):
        rd = root / "runs" / tag
        (rd / "workspace").mkdir(parents=True)
        tp = rd / "transcript.jsonl"
        with Recorder(tp, model="m") as rec:
            rec.append("message", 0, {"role": "system", "content": "SYS"})
            rec.append("message", 0, {"role": "user", "content": "hi"})
        (rd / "summary.json").write_text(json.dumps({
            "model": "m", "expect": "flag{x}", "hint": "H",
        }, ensure_ascii=False), encoding="utf-8")
        return rd, tp

    def test_load_resume_reads_state_and_summary(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rd, tp = self._make_run(root)
            events = []
            with mock.patch.object(bridge_mod.runner, "ROOT", root), \
                 mock.patch.object(bridge_mod, "_emit", events.append):
                r = _load_resume("t1")
        self.assertIsNotNone(r)
        self.assertEqual(r["ws"], rd / "workspace")
        self.assertEqual(r["transcript"], tp)
        self.assertEqual(r["model"], "m")
        self.assertEqual(r["system"], "SYS")
        self.assertEqual(r["expect"], "flag{x}")
        self.assertEqual(r["hint"], "H")
        self.assertEqual(r["n_msgs"], 2)
        self.assertEqual(events, [])

    def test_load_resume_missing_emits_fatal(self):
        events = []
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(bridge_mod.runner, "ROOT", Path(td)), \
                 mock.patch.object(bridge_mod, "_emit", events.append):
                r = _load_resume("nope")
        self.assertIsNone(r)
        self.assertEqual(events[0]["kind"], "fatal")
        self.assertIn("没有 runs/nope/transcript.jsonl",
                      events[0]["data"]["error"])


class _FakeLLM:
    def __init__(self, **kw):
        self.kw = kw


class _FakeKernel:
    def __init__(self, **kw):
        self.rec = kw.get("recorder")

    def run(self, task):
        self.task = task
        return SimpleNamespace(reason="answer", steps=1, cost=0.0,
                               answer="ok", usage={})

    def request_stop(self):
        pass

    def close(self):
        if self.rec is not None:
            self.rec.close()


class TestBridgeWorkspace(unittest.TestCase):
    def _run(self, extra_args=()):
        main_mod = importlib.import_module("cici.cli.main")
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        base = Path(td.name)
        root = base / "root"
        root.mkdir()
        template = base / "template"
        template.mkdir()
        (template / "note.txt").write_text("hello", encoding="utf-8")
        tag = "t-ws"
        args = main_mod.build_parser().parse_args(
            ["bridge", "--workdir", str(template), "--tag", tag, *extra_args])
        built_ws = []
        out = io.StringIO()
        with mock.patch.object(bridge_mod.runner, "ROOT", root), \
             mock.patch.object(bridge_mod.runner, "load_env",
                               lambda: {"DEEPSEEK_API_KEY": "fake"}), \
             mock.patch.object(bridge_mod, "OpenAILLM", _FakeLLM), \
             mock.patch.object(bridge_mod, "Kernel", _FakeKernel), \
             mock.patch.object(bridge_mod, "load_skills", lambda *a: []), \
             mock.patch.object(bridge_mod, "system_prompt", lambda *a, **k: "SYS"), \
             mock.patch.object(bridge_mod, "build",
                               lambda ws, artifacts=None, **kw: (
                                   built_ws.append(ws) or [], lambda n, a: "")), \
             mock.patch.object(sys, "stdin",
                               io.StringIO('{"type":"user","text":"hi"}\n'
                                           '{"type":"exit"}\n')), \
             mock.patch.object(sys, "stdout", out):
            with contextlib.redirect_stdout(out):
                rc = bridge_mod.bridge(args)
        events = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        ready = next(e for e in events if e.get("kind") == "ready")
        return rc, ready, built_ws, template, root / "runs" / tag

    def test_default_copies_template_to_session_workspace(self):
        rc, ready, built_ws, template, run_dir = self._run()
        ws = run_dir / "workspace"
        self.assertEqual(rc, 0)
        self.assertEqual(ready["workspace"], str(ws))
        self.assertEqual(ready.get("engine"), "cici")
        self.assertEqual(ready.get("engine_version"), cici_version)
        self.assertEqual((ws / "note.txt").read_text(encoding="utf-8"), "hello")
        self.assertEqual(built_ws[0], ws)
        # 模板目录保持原样（没被改）
        self.assertEqual((template / "note.txt").read_text(encoding="utf-8"), "hello")
        self.assertEqual({p.name for p in template.iterdir()}, {"note.txt"})

    def test_in_place_works_directly_in_workdir(self):
        rc, ready, built_ws, template, run_dir = self._run(("--in-place",))
        self.assertEqual(rc, 0)
        self.assertEqual(ready["workspace"], str(template.resolve()))
        self.assertEqual(built_ws[0], template.resolve())
        self.assertFalse((run_dir / "workspace").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
