"""多 solver 并行下注（v0.36.0）：run_multi 编排 + cmd_run --multi 接线。"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from cici.cli import multi, runner

main = importlib.import_module("cici.cli.main")


def _summary(**kw) -> dict:
    s = {
        "reason": "answer", "answer": "未解出", "flag": None,
        "steps": 2, "cost": 0.01, "elapsed_s": 0.1, "cache_hit_rate": 0.0,
        "model": "m", "hint_name": "A", "usage": {}, "expect": "flag{x}",
    }
    s.update(kw)
    return s


class TestRunMulti(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._orig_root = runner.ROOT
        runner.ROOT = self.root

    def tearDown(self):
        runner.ROOT = self._orig_root
        self._tmp.cleanup()

    def _base(self, **kw) -> runner.RunSpec:
        base = dict(challenge_dir=self.root / "ch", expect="flag{x}", model="m",
                    tag="t", thinking_hint="基础提示", instruction="原样指令",
                    cost=0.9, steps=5, seconds=30)
        base.update(kw)
        return runner.RunSpec(**base)

    def test_three_solver_specs(self):
        """N=3 起 3 个 spec：tag/alias_suffix/三条 angle/cost=C/3/instruction 透传。"""
        seen = []

        def fake(spec, on_event=None):
            seen.append(spec)
            return _summary()

        with mock.patch.object(runner, "run_once", fake):
            res = multi.run_multi(self._base(), 3)
        self.assertEqual(len(seen), 3)
        by_i = {int(s.tag.rsplit("-s", 1)[1]): s for s in seen}
        self.assertEqual(sorted(by_i), [0, 1, 2])
        for i in range(3):
            s = by_i[i]
            self.assertEqual(s.tag, f"t-s{i}")
            self.assertEqual(s.alias_suffix, f"-s{i}")
            self.assertTrue(s.force)
            self.assertEqual(s.instruction, "原样指令")
            self.assertAlmostEqual(s.cost, 0.3)
            self.assertEqual(s.steps, 5)
            self.assertEqual(s.seconds, 30)
            self.assertIsNotNone(s.on_kernel)
            self.assertIn("基础提示", s.thinking_hint)
        for _name, text in multi.ANGLES:
            self.assertTrue(any(text in by_i[i].thinking_hint for i in range(3)))
        self.assertEqual(set(res), {"winner", "solvers", "winner_row"})

        # cost=None 仍不限；steps/seconds 原样；第 4 个 solver 方向卡回到 static
        seen2 = []

        def fake2(spec, on_event=None):
            seen2.append(spec)
            return _summary()

        with mock.patch.object(runner, "run_once", fake2):
            multi.run_multi(self._base(cost=None, steps=7, seconds=11), 4)
        by_i2 = {int(s.tag.rsplit("-s", 1)[1]): s for s in seen2}
        for i in range(4):
            self.assertIsNone(by_i2[i].cost)
            self.assertEqual(by_i2[i].steps, 7)
            self.assertEqual(by_i2[i].seconds, 11)
        self.assertEqual(by_i2[3].thinking_hint, by_i2[0].thinking_hint)

    def test_first_success_soft_stops_others(self):
        """假 solver 立刻 success → 其余 fake kernel 的 request_stop 被调。"""
        barrier = threading.Barrier(3)
        stopped = []

        class FakeKernel:
            def __init__(self, i):
                self.i = i
                self.ev = threading.Event()

            def request_stop(self):
                stopped.append(self.i)
                self.ev.set()

        kernels = {}

        def fake(spec, on_event=None):
            i = int(spec.tag.rsplit("-s", 1)[1])
            k = FakeKernel(i)
            kernels[i] = k
            spec.on_kernel(k)
            barrier.wait(timeout=3)
            if i == 0:
                return _summary(reason="success", flag="flag{x}", answer="flag{x}")
            k.ev.wait(timeout=3)
            return _summary(reason="interrupted", answer=None)

        with mock.patch.object(runner, "run_once", fake):
            res = multi.run_multi(self._base(), 3)
        self.assertEqual(res["winner"], "s0")
        self.assertEqual(set(stopped), {1, 2})
        self.assertEqual(res["winner_row"].get("answer"), "flag{x}")
        by_i = {s["i"]: s for s in res["solvers"]}
        self.assertTrue(by_i[0]["ok"])

    def test_all_answer_falls_back_to_first_answer_and_writes_json(self):
        """全失败（answer）→ winner 取第一个 answer；runs/multi-<tag>.json 字段齐。"""

        def fake(spec, on_event=None):
            i = int(spec.tag.rsplit("-s", 1)[1])
            if i == 1:
                return _summary(answer="first")
            time.sleep(0.15)
            return _summary(answer=f"late-{i}")

        with mock.patch.object(runner, "run_once", fake):
            res = multi.run_multi(self._base(), 3)
        self.assertEqual(res["winner"], "s1")
        self.assertEqual(res["winner_row"].get("answer"), "first")
        out = self.root / "runs" / "multi-t.json"
        self.assertTrue(out.exists())
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["winner"], "s1")
        self.assertEqual(len(data["solvers"]), 3)
        for s in data["solvers"]:
            self.assertEqual(set(s), {"i", "angle", "reason", "steps", "cost", "flag", "ok"})
            self.assertFalse(s["ok"])
        self.assertEqual({s["angle"] for s in data["solvers"]},
                         {"static", "dynamic", "structure"})

    def test_stop_flag_prevents_submission(self):
        """stop_flag 已 set → 不再提交新 solver。"""
        calls = []

        def fake(spec, on_event=None):
            calls.append(spec.tag)
            return _summary()

        stop = threading.Event()
        stop.set()
        with mock.patch.object(runner, "run_once", fake):
            res = multi.run_multi(self._base(), 3, stop_flag=stop)
        self.assertEqual(calls, [])
        self.assertIsNone(res["winner"])
        self.assertEqual(res["solvers"], [])
        self.assertEqual(res["winner_row"], {})


class TestCmdRunMulti(unittest.TestCase):
    def _challenge(self, td: str) -> Path:
        ch = Path(td) / "ch"
        ch.mkdir()
        (ch / "challenge.yaml").write_text(
            "name: ch\nexpect: flag{x}\nhints:\n  A: null\nmodels: [m]\n",
            encoding="utf-8")
        return ch

    def test_multi_off_keeps_single_path(self):
        """multi=0/1 时 cmd_run 走原路径，不产生 -s0 tag。"""
        with tempfile.TemporaryDirectory() as td:
            ch = self._challenge(td)
            captured = []

            def fake_run_once(spec, on_event=None):
                captured.append(spec)
                return {"run": spec.tag, "model": spec.model, "hint_name": spec.hint_name,
                        "reason": "answer", "steps": 1, "elapsed_s": 0.1,
                        "cost": 0.01, "cache_hit_rate": 0.0, "usage": {}}

            with mock.patch.object(main.runner, "run_once", fake_run_once), \
                 mock.patch.object(main, "_load_mcp", lambda _p: None), \
                 mock.patch.object(main.multi, "run_multi",
                                   side_effect=AssertionError("不该走 multi")):
                for n in (0, 1):
                    argv = ["run", str(ch), "--model", "m", "--tag", f"b{n}", "--quiet"]
                    if n == 1:
                        argv += ["--multi", "1"]
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(main.main(argv), 0)
            self.assertEqual(len(captured), 2)
            self.assertEqual(captured[0].tag, "b0-m-A")
            self.assertEqual(captured[1].tag, "b1-m-A")
            self.assertTrue(all("-s0" not in s.tag and s.alias_suffix == ""
                                for s in captured))

    def test_multi_on_calls_run_multi_and_keeps_winner_row(self):
        """--multi 3 调 multi.run_multi 并只把 winner_row 收进汇总。"""
        with tempfile.TemporaryDirectory() as td:
            ch = self._challenge(td)
            calls = []
            winner = {"run": "base-m-A-s1", "model": "m", "hint_name": "A",
                      "reason": "success", "steps": 3, "elapsed_s": 1.0,
                      "cost": 0.05, "cache_hit_rate": 0.5, "usage": {}}

            def fake_multi(spec, n, on_event=None, stop_flag=None):
                calls.append((spec, n))
                return {"winner": "s1", "winner_row": winner,
                        "solvers": [{"i": 0, "angle": "static", "reason": "steps",
                                     "steps": 5, "cost": 0.05, "flag": None, "ok": False},
                                    {"i": 1, "angle": "dynamic", "reason": "success",
                                     "steps": 3, "cost": 0.05, "flag": "flag{x}", "ok": True}]}

            with mock.patch.object(main.multi, "run_multi", fake_multi), \
                 mock.patch.object(main, "_load_mcp", lambda _p: None), \
                 mock.patch.object(main.runner, "run_once",
                                   side_effect=AssertionError("不该走单 solver")):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = main.main(["run", str(ch), "--model", "m", "--tag", "base",
                                    "--multi", "3", "--quiet"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(calls), 1)
            spec, n = calls[0]
            self.assertEqual(n, 3)
            self.assertEqual(spec.tag, "base-m-A")
            self.assertEqual(spec.expect, "flag{x}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
