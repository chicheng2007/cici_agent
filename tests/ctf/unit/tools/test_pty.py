"""PTY 会话工具：action=start/send/recv/close，以及边界。"""
from __future__ import annotations

import unittest
from pathlib import Path

from cici.tools import build
from cici.tools.pty_session import HAS_PTY


def S(action: str, **kw) -> dict:
    return {"action": action, **kw}


@unittest.skipUnless(HAS_PTY, "PTY 需要 POSIX（Linux/macOS/WSL）；Windows 上工具组降级为不可用")
class TestPtySession(unittest.TestCase):
    def setUp(self):
        self.specs, self.dispatch = build(Path("."), tools=["pty"])

    def tearDown(self):
        cleanup = getattr(self.dispatch, "cleanup", None)
        if cleanup:
            cleanup()

    def test_tool_registered(self):
        names = [s["function"]["name"] for s in self.specs]
        self.assertIn("session", names)
        self.assertNotIn("session_start", names)      # 四个旧工具已并成一个

    def test_roundtrip(self):
        """start → send → recv → close，全链路可用。"""
        out = self.dispatch("session", S("start", command="cat"))
        self.assertIn("s1", out)
        self.dispatch("session", S("send", sid="s1", text="hello\n"))
        got = self.dispatch("session", S("recv", sid="s1", timeout=0.5))
        self.assertIn("hello", got)
        self.assertIn("已结束", self.dispatch("session", S("close", sid="s1")))

    def test_hex_payload_binary(self):
        """hex 能送 \\x00 这类字节（cat 会原样回显）。"""
        self.dispatch("session", S("start", command="cat"))
        self.dispatch("session", S("send", sid="s1", hex="00ff00"))
        got = self.dispatch("session", S("recv", sid="s1", timeout=0.5))
        self.assertTrue("00 ff 00" in got or "00ff00" in got.lower())

    def test_wait_returns_early(self):
        """wait= 子串出现就返回。"""
        self.dispatch("session", S("start", command="printf 'ready\\n'"))
        got = self.dispatch("session", S("recv", sid="s1", timeout=2, wait="ready"))
        self.assertIn("ready", got)

    def test_unknown_sid(self):
        out = self.dispatch("session", S("send", sid="nope", text="x"))
        self.assertIn("没有会话", out)

    def test_max_sessions(self):
        for _ in range(4):
            self.assertIn("s", self.dispatch("session", S("start", command="cat")))
        out = self.dispatch("session", S("start", command="cat"))
        self.assertIn("上限", out)

    def test_bad_hex(self):
        self.dispatch("session", S("start", command="cat"))
        out = self.dispatch("session", S("send", sid="s1", hex="zz"))
        self.assertIn("hex 解析失败", out)

    def test_unknown_action(self):
        out = self.dispatch("session", {"action": "rewind"})
        self.assertIn("未知 action", out)


class TestPtyDisabledByDefault(unittest.TestCase):
    def test_pty_disabled_by_default(self):
        """不给 tools=["pty"] 就没有 session 工具（任何平台都成立）。"""
        specs, _ = build(Path("."))
        names = [s["function"]["name"] for s in specs]
        self.assertNotIn("session", names)


if __name__ == "__main__":
    unittest.main()
