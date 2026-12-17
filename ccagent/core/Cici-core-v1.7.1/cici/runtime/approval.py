"""审批通道：`requires_approval` 的工具执行前，问一句谁。

两种用法：
  - 注入 `external` 回调（前端直接问 / 无头测试）→ 同步拿结果；
  - 不注入 → 发 `approval_request` 事件，等 `decide(call_id, ok)`；超时按拒绝。

`release_all()` 用于会话取消：把还在等的审批全部按拒绝释放，避免卡住 run。
"""
from __future__ import annotations

import itertools
import threading
from typing import Callable

from ..tools import Tool

#: 发一帧事件（Session 的队列）
Emit = Callable[[dict], None]
#: 外部裁决：返回 True 才执行
External = Callable[[Tool, dict], bool]


class ApprovalChannel:
    def __init__(self, emit: Emit, *, timeout: float = 600.0,
                 external: External | None = None) -> None:
        self._emit = emit
        self.timeout = timeout
        self.external = external
        self._seq = itertools.count(1)
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[threading.Event, str]] = {}
        self._decisions: dict[str, bool] = {}

    def ask(self, tool: Tool, args: dict) -> bool:
        if self.external is not None:
            try:
                return bool(self.external(tool, args))
            except Exception:
                return False
        cid = f"ap_{next(self._seq)}"
        evt = threading.Event()
        with self._lock:
            self._pending[cid] = (evt, tool.name)
        self._emit({"type": "approval_request", "call_id": cid,
                    "name": tool.name, "arguments": args})
        if not evt.wait(self.timeout):
            with self._lock:
                self._decisions.setdefault(cid, False)
        with self._lock:
            allowed = self._decisions.pop(cid, False)
        with self._lock:
            self._pending.pop(cid, None)
        return allowed

    def decide(self, call_id: str, allowed: bool) -> str | None:
        """裁决一次审批；返回被裁决的工具名（未知 call_id 返回 None）。"""
        with self._lock:
            item = self._pending.get(call_id)
            if item is None:
                return None              # 过期/未知的裁决：忽略，不报错
            evt, name = item
            self._decisions[call_id] = bool(allowed)
        evt.set()                        # 在锁外唤醒，避免持有锁做调度
        return name

    def release_all(self) -> None:
        """会话被取消：等待中的审批按拒绝释放。"""
        with self._lock:
            for cid, (evt, _name) in list(self._pending.items()):
                self._decisions[cid] = False
        for cid, (evt, _name) in list(self._pending.items()):
            evt.set()


__all__ = ["ApprovalChannel"]
