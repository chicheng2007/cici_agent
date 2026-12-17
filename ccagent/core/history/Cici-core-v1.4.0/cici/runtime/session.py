"""会话：一个 JSONL + 一个元数据文件 + 一个 Kernel + 一条事件队列。

前端只跟 `Session` 打交道：

    s = rt.create()
    s.send("帮我看看工作区")          # 起一轮
    for ev in s.events():             # 实时事件（转成 SSE / WS 帧）
        ...
    for ev in s.events(since_seq=n):  # 断线重连：先回放记录行，再接实时
        ...
    s.send("再看看 .env")             # 多轮：追加 user 消息再续跑
    s.cancel() / s.approve(call_id, True) / s.history() / s.meta

拆开的四块：`meta.py`（元数据）、`replay.py`（记录→帧）、`approval.py`（审批通道）、
本文件（会话生命周期 + 内核装配）。
"""
from __future__ import annotations

import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from ..engine import Kernel, Recorder, load_state
from ..engine.models import Budget, Task
from ..tools import Registry, Tool, builtin_tools
from . import meta as meta_mod
from . import replay
from .approval import ApprovalChannel


class Session:
    """一个会话 = 一个 JSONL + 一个 `.meta.json` + 一个内核 + 一条事件队列。"""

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
        self.meta_path = self.path.with_suffix(".meta.json")
        self.workspace = Path(workspace)
        self.budget = budget or Budget()
        self.judge_history = judge_history
        self._created = time.time()
        self._rounds = meta_mod.count_rounds(self.meta_path, self.path)

        self.registry = Registry(builtin_tools(self.workspace), approval=self._ask_approval)
        for tool in extra_tools or []:
            self.registry.register(tool, replace=True)

        self._q: queue.Queue[dict | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._approvals = ApprovalChannel(self._emit_frame, timeout=approval_timeout,
                                          external=approval)

        self.kernel = Kernel(
            llm=llm,
            dispatch=self.registry.dispatch,
            tools=self.registry.specs(),
            system=system,
            recorder=Recorder(self.path, model=getattr(llm, "model", None)),
            on_event=self._on_event,
            keep_last_units=keep_last_units,
        )

    # ---------- 元数据
    @property
    def meta(self) -> dict:
        base: dict[str, Any] = {
            "id": self.id,
            "title": "",
            "created_at": self._created,
            "updated_at": self._created,
            "rounds": self._rounds,
            "last_message": "",
            "status": "running" if self.running else "idle",
        }
        stored = meta_mod.read(self.meta_path)
        base.update({k: stored[k] for k in stored if k in base})
        base["id"] = self.id
        base["rounds"] = self._rounds
        base["status"] = "running" if self.running else "idle"
        return base

    def _save_meta(self, **patch: Any) -> None:
        meta_mod.write(self.meta_path, meta_mod.touch(self.meta, rounds=self._rounds, **patch))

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
        self._save_meta(title=self.meta["title"] or meta_mod.title_of(text),
                        last_message=text.strip())
        self._thread = threading.Thread(target=self._loop, args=(task,), daemon=True)
        self._thread.start()
        return self.id

    def events(self, since_seq: int | None = None) -> Iterator[dict]:
        """事件生成器。

        - 不传 `since_seq`：只订阅实时（前端在线时的用法）；
        - 传了（含 0）：先回放记录里 `seq > since_seq` 的行，再（如果正在跑）接实时；
          没有运行中的轮次时，回放完直接返回，不会挂在队列上。
        """
        if since_seq is not None:
            yield from replay.frames(self.path, since_seq)
            if not self.running:
                return
        while True:
            ev = self._q.get()
            if ev is None:
                return
            yield ev

    def cancel(self) -> None:
        """软停：当前步收尾、历史落盘；等待中的审批按拒绝释放。"""
        self.kernel.request_stop()
        self._approvals.release_all()

    def approve(self, call_id: str, allowed: bool) -> None:
        self._approvals.decide(call_id, allowed)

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
            self._emit_frame({"type": "result", "reason": result.reason,
                              "answer": result.answer, "cost": result.cost,
                              "steps": result.steps, "usage": dict(result.usage),
                              "error": result.error})
        except Exception as e:                      # 内核不抛；这里是兜底
            self._emit_frame({"type": "fatal", "error": f"{type(e).__name__}: {e}"})
        finally:
            self._save_meta()
            self._q.put(None)

    def _emit_frame(self, frame: dict) -> None:
        self._q.put(frame)

    def _on_event(self, event) -> None:
        seq = 0
        if self.kernel.recorder is not None:
            seq = max(0, self.kernel.recorder.seq - 1)
        data: dict[str, Any] = {"type": event.kind, "step": event.step, "seq": seq}
        data.update(event.data or {})
        self._q.put(data)

    def _ask_approval(self, tool: Tool, args: dict) -> bool:
        return self._approvals.ask(tool, args)


__all__ = ["Session"]
