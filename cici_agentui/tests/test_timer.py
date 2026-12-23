"""顶栏右上角计时：思考 → 输出 → 结束清空。"""
from __future__ import annotations

import asyncio
import time

from textual.widgets import Static

from agentui.app import AgentUI
from agentui.backend import Backend


class _Backend(Backend):
    label = "timer-test"

    def start(self, on_event) -> None:
        self._on_event = on_event

    def send(self, text: str) -> None:
        pass

    def cancel(self) -> None:
        pass

    def shutdown(self) -> None:
        pass


def _content(app: AgentUI) -> str:
    return str(app.query_one("#timer", Static).content)


def test_timer_shows_thinking_seconds():
    app = AgentUI(backend=_Backend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app._start_turn()
            app._t0 = time.monotonic() - 7
            app._spin()
            content = _content(app)
            assert "思考" in content
            assert "7s" in content

    asyncio.run(run())


def test_timer_switches_to_output_after_first_chunk():
    app = AgentUI(backend=_Backend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app._start_turn()
            app._t0 = time.monotonic() - 7
            app._drop_thinking()
            app._spin()
            content = _content(app)
            assert "输出" in content
            assert "7s" in content

    asyncio.run(run())


def test_timer_clears_on_finish_turn():
    app = AgentUI(backend=_Backend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app._start_turn()
            app._t0 = time.monotonic() - 7
            app._spin()
            assert _content(app) != ""
            app._finish_turn("done")
            assert _content(app) == ""

    asyncio.run(run())
