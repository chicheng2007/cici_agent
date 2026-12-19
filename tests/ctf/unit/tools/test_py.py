"""py 常驻解释器工具：状态持久、报错不死、超时自动重启、环境脱敏、清理。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from cici.tools import build
from cici.tools import py_session


class TestPySession(unittest.TestCase):
    def setUp(self):
        self.specs, self.dispatch = build(Path("."), tools=["py"])

    def tearDown(self):
        cleanup = getattr(self.dispatch, "cleanup", None)
        if cleanup:
            cleanup()

    def out(self, code: str, **kw) -> str:
        return self.dispatch("py", {"code": code, **kw})

    # -- 接线 --------------------------------------------------------------
    def test_registered(self):
        names = [s["function"]["name"] for s in self.specs]
        self.assertIn("py", names)

    def test_dispatch_never_raises(self):
        for args in ({}, None, {"code": 123}, {"code": "   "}):
            out = self.dispatch("py", args)
            self.assertIsInstance(out, str)
        self.assertIn("参数错误", self.dispatch("py", {}))

    # -- 核心语义：跨调用保状态 ----------------------------------------------
    def test_state_persists(self):
        self.out("x = 21")
        self.assertIn("42", self.out("print(x * 2)"))

    def test_defs_and_imports_persist(self):
        self.out("def f(n):\n    return n * n\nimport json")
        self.assertIn("36", self.out("print(f(6))"))
        self.assertIn('{"a": 1}', self.out("print(json.dumps({'a': 1}))"))

    def test_multiline_block(self):
        code = "nums = [1, 2, 3]\n\ntotal = 0\nfor n in nums:\n    total += n\nprint(total)"
        self.assertIn("6", self.out(code))

    # -- 报错不弄死解释器 ------------------------------------------------------
    def test_error_keeps_alive(self):
        out = self.out("raise ValueError('boom-marker')")
        self.assertIn("boom-marker", out)
        self.assertIn("ValueError", out)
        self.assertIn("alive", self.out("print('alive')"))

    def test_syntax_error_keeps_alive(self):
        out = self.out("def broken(:")
        self.assertIn("SyntaxError", out)
        self.assertIn("ok", self.out("print('ok')"))

    # -- reset ---------------------------------------------------------------
    def test_reset_clears_state(self):
        self.out("x = 1")
        out = self.out("print(x)", reset=True)
        self.assertIn("已重置", out)
        out2 = self.out("print(x)")
        self.assertIn("NameError", out2)

    # -- 超时：杀掉 + 自动重启 ---------------------------------------------------
    def test_timeout_kills_and_restarts(self):
        out = self.out("import time; time.sleep(30)", timeout=1)
        self.assertIn("超时", out)
        # 状态随进程一起没；下一次调用自动重启并可用
        self.assertIn("NameError", self.out("print(x)"))
        self.assertIn("7", self.out("x = 7; print(x)"))

    # -- 环境脱敏（同 exec 的白名单） -------------------------------------------
    def test_env_sanitized(self):
        os.environ["CICI_FAKE_KEY"] = "cici-secret"
        os.environ["FAKE_PASSWORD"] = "pw-secret"
        try:
            out = self.out("import os; "
                           "print('CICI_FAKE_KEY' in os.environ, "
                           "'FAKE_PASSWORD' in os.environ)")
            self.assertIn("False False", out)
        finally:
            os.environ.pop("CICI_FAKE_KEY", None)
            os.environ.pop("FAKE_PASSWORD", None)

    # -- 大输出：丢但不断，带提示 --------------------------------------------------
    def test_large_output_capped(self):
        code = "line = 'a' * 999 + chr(10)\nfor _ in range(1600):\n    print(line, end='')"
        out = self.out(code)
        self.assertIn("丢弃", out)
        # 丢归丢，解释器还活着
        self.assertIn("still-here", self.out("print('still-here')"))

    # -- 清理 ---------------------------------------------------------------------
    def test_cleanup_idempotent(self):
        self.out("x = 1")
        cleanup = self.dispatch.cleanup
        cleanup()
        cleanup()          # 二次调用不炸


class TestResolvePython(unittest.TestCase):
    """改法 1：py 解释器解析顺序与探活（mock，不真起进程）。"""

    def _env(self, **overrides):
        env = dict(os.environ)
        env.pop("CICI_PY", None)
        env.update(overrides)
        return mock.patch.dict(os.environ, env, clear=True)

    def test_prefers_which_python3(self):
        which = lambda name: "/usr/bin/python3" if name == "python3" else "/usr/bin/python"
        with self._env(), \
             mock.patch.object(py_session.shutil, "which", side_effect=which), \
             mock.patch.object(py_session.subprocess, "run",
                               return_value=mock.Mock(returncode=0)) as run:
            self.assertEqual(py_session._resolve_python(), "/usr/bin/python3")
        self.assertEqual(run.call_args[0][0], ["/usr/bin/python3", "-c", "import sys"])
        self.assertEqual(run.call_args[1].get("timeout"), 5)

    def test_cici_py_override_skips_probe(self):
        with self._env(CICI_PY="/opt/python/bin/python3"), \
             mock.patch.object(py_session.subprocess, "run") as run, \
             mock.patch.object(py_session.shutil, "which") as which:
            self.assertEqual(py_session._resolve_python(), "/opt/python/bin/python3")
        run.assert_not_called()
        which.assert_not_called()

    def test_which_none_falls_back_to_sys_executable(self):
        with self._env(), \
             mock.patch.object(py_session.shutil, "which", return_value=None), \
             mock.patch.object(py_session.subprocess, "run",
                               return_value=mock.Mock(returncode=0)):
            self.assertEqual(py_session._resolve_python(), sys.executable)

    def test_probe_failure_moves_to_next_candidate(self):
        which = lambda name: {"python3": "/usr/bin/python3",
                              "python": "/usr/bin/python"}[name]
        with self._env(), \
             mock.patch.object(py_session.shutil, "which", side_effect=which), \
             mock.patch.object(py_session.subprocess, "run",
                               side_effect=[mock.Mock(returncode=9009),
                                            mock.Mock(returncode=0)]) as run:
            self.assertEqual(py_session._resolve_python(), "/usr/bin/python")
        self.assertEqual(run.call_count, 2)

    def test_all_probes_fail_falls_back_to_sys_executable(self):
        which = lambda name: {"python3": "/bad/python3",
                              "python": "/bad/python"}[name]
        with self._env(), \
             mock.patch.object(py_session.shutil, "which", side_effect=which), \
             mock.patch.object(py_session.subprocess, "run",
                               return_value=mock.Mock(returncode=1)):
            self.assertEqual(py_session._resolve_python(), sys.executable)

    def test_spec_mentions_interpreter(self):
        desc = py_session.SPEC["function"]["description"]
        self.assertIn("解释器 = PATH 里的 python3（CICI_PY 可指定）", desc)
