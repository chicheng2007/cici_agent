"""演示适配器：回显式假后端，仅用于 UI 演示与冒烟测试，不是真实 agent。

核心永不默认使用它；仅 ``--demo`` 显式选择。真实使用请用
SubprocessJsonlBackend 或自写适配器。
"""
from __future__ import annotations

import threading
import time
from typing import Optional

from .. import protocol
from ..backend import Backend, EventHandler


class DemoBackend(Backend):
    """把用户输入原样"流式"回显，附一条假工具行，验证 UI 渲染与交互。"""

    label = "demo"

    def __init__(self, delay: float = 0.005):
        self._delay = delay
        self._on_event: Optional[EventHandler] = None
        self._cancel = threading.Event()

    def start(self, on_event: EventHandler) -> None:
        self._on_event = on_event
        self._emit({"kind": protocol.READY, "data": {"label": self.label}})

    def send(self, text: str) -> None:
        self._cancel.clear()
        threading.Thread(target=self._echo, args=(text,), daemon=True).start()

    def _echo(self, text: str) -> None:
        time.sleep(0.02)
        if self._cancel.is_set():
            return
        self._emit({"kind": protocol.TOOL, "data": {"name": "demo.echo", "brief": text[:60]}})
        reply = (
            f"回显（demo 适配器）：你说 ——\n\n> {text}\n\n"
            "这是本地回显，用于验证流式渲染。用 --backend \"<命令>\" 接入真实后端。"
        )
        i, step = 0, max(1, len(reply) // 20)
        while i < len(reply):
            if self._cancel.is_set():
                self._emit({"kind": protocol.DONE, "data": {"reason": "cancelled"}})
                return
            time.sleep(self._delay)
            j = min(i + step, len(reply))
            self._emit({"kind": protocol.ASSISTANT, "data": {"text": reply[i:j]}})
            i = j
        self._emit({"kind": protocol.DONE, "data": {"reason": "done"}})

    def cancel(self) -> None:
        self._cancel.set()

    def set_budget(self, steps=None, cost=None, seconds=None) -> None:
        self._emit({"kind": protocol.STATUS,
                    "data": {"text": "demo 适配器不支持设置预算"}})

    def shutdown(self) -> None:
        self._cancel.set()

    def _emit(self, evt: dict) -> None:
        cb = self._on_event
        if cb is not None:
            cb(evt)
