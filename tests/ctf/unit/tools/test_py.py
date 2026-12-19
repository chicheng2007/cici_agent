"""py 常驻解释器工具：状态持久、报错不死、超时自动重启、环境脱敏、清理。"""
from __future__ import annotations

import os
import unittest
from pathlib import Path

from cici.tools import build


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
