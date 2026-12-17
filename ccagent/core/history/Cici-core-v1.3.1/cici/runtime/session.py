"""会话：一个 JSONL + 一个 Kernel + 一条事件队列。

前端只跟 `Session` 打交道：

    s = rt.create("s1")
    s.send("帮我看看工作区")        # 起一轮
    for ev in s.events():           # 阻塞生成器；转成 SSE / WS 帧
        ...
    s.send("再看看 .env")           # 多轮：追加 user 消息再续跑
    s.cancel()                      # 中断（当前步收尾，历史已落盘）
    s.approve(call_id, True)        # 审批（requires_approval 的工具执行前阻塞等这一句）

设计约束：
  - 不改内核契约：多轮 = 「往 JSONL 追加 user 消息 + resume」，审批 = `Registry.approval`；
  - 一个会话同一时刻只跑一轮（`send` 时上一轮没结束会直接报错，不排队）；
  - 事件是 dict，`type` 即内核 `Event.kind`，末尾补一帧 `result`，再以 `None` 收尾。
"""
from __future__ import annotations

import itertools
import queue
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator

from ..engine import Kernel, Recorder, load_state
from ..engine.models import Budget, Task
from ..tools import Registry, Tool, builtin_tools


class Session:
    """一个会话 = 一个 JSONL 文件 + 一个内核 + 一条事件队列。"""

    def __init__(
        self,
        session_id: str,
        llm,
        path: str | Path,
        *,
        workspace: str | Path = ".",
        system: str | None = None,
        budget: Budget | None = None,
        extra_tools: list[Tool] | None = None,
        approval: Callable[[Tool, dict], bool] | None = None,
        approval_timeout: float = 600.0,
        judge_history: bool = True,
        keep_last_units: int = 4,
    ) -> None:
        self.id = session_id
        self.llm = llm
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.workspace = Path(workspace)
        self.budget = budget or Budget()
        self.approval_timeout = approval_timeout
        self.judge_history = judge_history

        self.registry = Registry(builtin_tools(self.workspace), approval=self._approval)
        for tool in extra_tools or []:
            self.registry.register(tool, replace=True)
        self._approval_fn = approval      # 外部裁决回调；None = 一律批准

        self._q: queue.Queue[dict | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._seq = itertools.count(1)
        self._pending: dict[str, threading.Event] = {}
        self._decisions: dict[str, bool] = {}
        self._rounds = 0

        self.kernel = Kernel(
            llm=llm,
            dispatch=self.registry.dispatch,
            tools=self.registry.specs(),
            system=system,
            recorder=Recorder(self.path, model=getattr(llm, "model", None)),
            on_event=self._on_event,
            keep_last_units=keep_last_units,
        )

    # ---------- 前端接口
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def send(self, text: str) -> str:
        """发一条用户消息，起一轮（首轮 run，之后 resume）。返回会话 id。"""
        if self.running:
            raise RuntimeError("上一轮还在跑：先 cancel() 或等 events() 结束")
        if not text.strip():
            raise ValueError("消息不能为空")
        if self._rounds == 0:
            task = Task(instruction=text, workspace=self.workspace, budget=self.budget,
                        judge_history=self.judge_history)
        else:
            # 多轮：把新消息写进历史，再让内核从历史续跑（instruction 为空 → 跳过题面校验）
            with Recorder(self.path) as rec:
                rec.append("message", 0, {"role": "user", "content": text})
            task = Task(instruction="", workspace=self.workspace, budget=self.budget,
                        judge_history=self.judge_history)
        self._rounds += 1
        self._thread = threading.Thread(target=self._loop, args=(task,), daemon=True)
        self._thread.start()
        return self.id

    def events(self) -> Iterator[dict]:
        """阻塞生成器：事件帧 → `result` 帧 → 结束。"""
        while True:
            ev = self._q.get()
            if ev is None:
                return
            yield ev

    def cancel(self) -> None:
        """软停：当前步收尾、历史落盘；等待中的审批按拒绝释放。"""
        self.kernel.request_stop()
        for cid, evt in list(self._pending.items()):
            self._decisions[cid] = False
            evt.set()

    def approve(self, call_id: str, allowed: bool) -> None:
        evt = self._pending.get(call_id)
        if evt is None:
            return
        self._decisions[call_id] = bool(allowed)
        evt.set()

    def history(self) -> list[dict]:
        """从 JSONL 重建的消息历史（磁盘即真相）。"""
        try:
            return load_state(self.path)["messages"]
        except Exception:
            return []

    def wait(self, timeout: float | None = None) -> bool:
        if self._thread is None:
            return True
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def close(self) -> None:
        self.cancel()
        self.wait(5)
        self.kernel.close()

    def __repr__(self) -> str:
        return f"<Session {self.id} rounds={self._rounds} running={self.running}>"

    # ---------- 内部
    def _loop(self, task: Task) -> None:
        try:
            if task.instruction:
                result = self.kernel.run(task)
            else:
                result = self.kernel.resume(self.path, task=task)
            self._q.put({"type": "result", "reason": result.reason, "answer": result.answer,
                         "cost": result.cost, "steps": result.steps,
                         "usage": dict(result.usage), "error": result.error})
        except Exception as e:                      # 内核不抛；这里是兜底
            self._q.put({"type": "fatal", "error": f"{type(e).__name__}: {e}"})
        finally:
            self._q.put(None)

    def _on_event(self, event) -> None:
        data: dict[str, Any] = {"type": event.kind, "step": event.step}
        data.update(event.data or {})
        self._q.put(data)

    def _approval(self, tool: Tool, args: dict) -> bool:
        """Registry 的审批钩子：发事件，等前端裁决（超时 = 拒绝）。"""
        if self._approval_fn is not None:
            try:
                return bool(self._approval_fn(tool, args))
            except Exception:
                return False
        cid = f"ap_{next(self._seq)}"
        evt = threading.Event()
        with self._lock:
            self._pending[cid] = evt
        self._q.put({"type": "approval_request", "call_id": cid,
                     "name": tool.name, "arguments": args})
        if not evt.wait(self.approval_timeout):
            self._decisions[cid] = False
        allowed = self._decisions.pop(cid, False)
        with self._lock:
            self._pending.pop(cid, None)
        return allowed


__all__ = ["Session"]
