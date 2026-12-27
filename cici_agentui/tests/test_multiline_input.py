"""多行输入 ChatInput + 登录遮蔽输入 #secret（pilot 冒烟）。"""
from __future__ import annotations

import asyncio

from agentui import protocol
from agentui.app import AgentUI
from agentui.backend import Backend
from agentui.widgets import ChatInput, HistoryInput, MAX_LINES


class ScriptedBackend(Backend):
    label = "scripted"

    def __init__(self) -> None:
        self._on_event = None
        self.sent: list[str] = []

    def start(self, on_event) -> None:
        self._on_event = on_event

    def send(self, text: str) -> None:
        self.sent.append(text)
        self._emit({"kind": protocol.ASSISTANT, "data": {"text": "收到:" + text}})
        self._emit({"kind": protocol.DONE, "data": {"reason": "done"}})

    def cancel(self) -> None:
        pass

    def shutdown(self) -> None:
        pass

    def _emit(self, evt: dict) -> None:
        cb = self._on_event
        if cb is not None:
            cb(evt)


def test_multiline_value_height_and_max_lines():
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "a\nb"
            await pilot.pause()
            assert entry.text == "a\nb"
            assert entry.styles.height.value == 2
            entry.value = "\n".join(str(i) for i in range(10))
            await pilot.pause()
            assert entry.styles.height.value == MAX_LINES

    asyncio.run(run())


def test_shift_enter_newline_then_enter_sends_multiline():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.focus()
            entry.value = ""
            await pilot.press("h", "i")
            await pilot.press("shift+enter")
            await pilot.press("t", "h", "e", "r", "e")
            assert entry.text == "hi\nthere"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.sent == ["hi\nthere"]
            assert entry.value == ""

    asyncio.run(run())


def test_ctrl_j_no_longer_inserts_newline():
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.focus()
            entry.value = ""
            await pilot.press("h", "i")
            await pilot.press("ctrl+j")
            await pilot.pause()
            # 不再插换行（按实测行为断言：要么没反应、要么同 Enter 提交，但绝不是 "hi\n"）
            assert "\n" not in entry.text

    asyncio.run(run())


def test_trailing_backslash_enter_continues_line():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.focus()
            entry.value = "abc\\"
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            assert backend.sent == []
            assert entry.text == "abc\n"

    asyncio.run(run())


def test_up_moves_cursor_before_history_in_multiline():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.push("old")
            entry.value = "line1\nline2"
            entry.focus()
            await pilot.pause()
            assert entry.cursor_location[0] == 1
            await pilot.press("up")
            await pilot.pause()
            assert entry.text == "line1\nline2"
            assert entry.cursor_location[0] == 0
            await pilot.press("up")
            await pilot.pause()
            assert entry.value == "old"

    asyncio.run(run())


def test_login_switches_to_secret_input_and_back(monkeypatch, tmp_path):
    from agentui import envfile
    p = tmp_path / ".env"
    monkeypatch.setattr(envfile, "env_path", lambda: p)
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            secret = app.query_one("#secret", HistoryInput)
            assert secret.display is False
            entry.value = "/login"
            await pilot.press("enter")
            await pilot.pause()
            entry.value = "1"
            await pilot.press("enter")
            await pilot.pause()
            assert app._login["stage"] == "key"
            assert secret.display is True
            assert entry.display is False
            secret.value = "sk-secretkey123"
            await pilot.press("enter")
            await pilot.pause()
            assert app._login is None
            assert secret.display is False
            assert entry.display is True
            assert "DEEPSEEK_API_KEY=sk-secretkey123" in p.read_text(encoding="utf-8")

    asyncio.run(run())
