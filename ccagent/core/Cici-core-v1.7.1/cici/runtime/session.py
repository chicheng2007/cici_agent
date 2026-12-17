"""会话：一个存储条目 + 一个 Kernel + 一条事件队列。

前端只跟 `Session` 打交道：

    s = rt.create()
    s.send("帮我看看工作区")          # 起一轮
    for ev in s.events():             # 实时事件（转成 SSE / WS 帧）
        ...
    for ev in s.events(since_seq=n):  # 断线重连：先回放记录行，再接实时
        ...
    s.send("再看看 .env")             # 多轮：追加 user 消息再续跑
    s.cancel() / s.approve(call_id, True) / s.history() / s.meta

存储通过 `store` 注入（`JsonlStore` / `SqliteStore`，鸭子类型，runtime 不 import storage 包）。
拆开的四块：`meta.py`（元数据纯逻辑）、`replay.py`（记录→帧）、`approval.py`（审批通道）、
本文件（会话生命周期 + 内核装配）。
"""
from __future__ import annotations

import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from ..engine import Kernel
from ..engine.models import Budget, Task
from ..tools import Registry, Tool, builtin_tools
from . import meta as meta_mod
from . import replay
from .approval import ApprovalChannel
from .policy import ApprovalPolicy


class Session:
    def __init__(
        self,
        session_id: str,
        llm,
        store,
        *,
        workspace: str | Path = ".",
        system: str | None = None,
        budget: Budget | None = None,
        extra_tools: list[Tool] | None = None,
        approval: Callable[[Tool, dict], bool] | None = None,
        approval_timeout: float = 600.0,
        policy: ApprovalPolicy | None = None,
        judge_history: bool = True,
        keep_last_units: int = 4,
    ) -> None:
        self.id = session_id
        self.llm = llm
        self.store = store
        self.workspace = Path(workspace)
        self.budget = budget or Budget()
        self.judge_history = judge_history
        # 每个会话一份策略拷贝：会话里「记住批准」不会串到别的会话
        self.policy = (policy or ApprovalPolicy()).copy()
        self._created = time.time()
        self._rounds = meta_mod.count_rounds(store.meta(session_id), store.messages(session_id))

        self.registry = Registry(builtin_tools(self.workspace), approval=self._ask_approval)
        for tool in extra_tools or []:
            self.registry.register(tool, replace=True)

        # SimpleQueue 是 C 实现（put 不拿锁），跨线程 push 比 Queue 便宜
        self._q: queue.SimpleQueue[dict | None] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        self._approvals = ApprovalChannel(self._emit_frame, timeout=approval_timeout,
                                          external=approval)

        self.kernel = Kernel(
            llm=llm,
            dispatch=self.registry.dispatch,
            tools=self.registry.specs(),
            system=system,
            recorder=store.recorder(session_id, model=getattr(llm, "model", None)),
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
        stored = self.store.meta(self.id)
        base.update({k: stored[k] for k in stored if k in base})
        base["id"] = self.id
        base["rounds"] = self._rounds
        base["status"] = "running" if self.running else "idle"
        return base

    def _save_meta(self, **patch: Any) -> None:
        self.store.set_meta(self.id, meta_mod.touch(self.meta, rounds=self._rounds, **patch))

    # ---------- 前端接口
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def send(self, text: str, *, sync: bool = False) -> str:
        """发一条用户消息，起一轮。返回会话 id。

        ：在调用线程里跑（脚本/批量跑题用，省掉跨线程事件分发）；
        默认异步： 立刻返回，事件从  拿。
        """
        if self.running:
            raise RuntimeError("上一轮还在跑：先 cancel() 或等 events() 结束")
        if not text.strip():
            raise ValueError("消息不能为空")
        if self._rounds == 0:
            task = Task(instruction=text, workspace=self.workspace, budget=self.budget,
                        judge_history=self.judge_history)
        else:
            # 多轮：把新消息写进记录，再让内核从历史续跑（instruction 为空 → 跳过题面校验）
            self.kernel.recorder.append("message", 0, {"role": "user", "content": text})
            task = Task(instruction="", workspace=self.workspace, budget=self.budget,
                        history=self.store.messages(self.id),
                        judge_history=self.judge_history)
        self._rounds += 1
        self._save_meta(title=self.meta["title"] or meta_mod.title_of(text),
                        last_message=text.strip())
        if sync:
            self._loop(task)           # 调用线程直接跑：没有线程，也没有跨线程唤醒
            return self.id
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
            yield from replay.frames_from_rows(self.store.rows(self.id, since_seq), since_seq)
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

    def approve(self, call_id: str, allowed: bool, *, remember: bool = False) -> None:
        """裁决一次审批。`remember=True` 时本会话内不再问这个工具。"""
        name = self._approvals.decide(call_id, allowed)
        if allowed and remember and name:
            self.policy.allow(name)

    def history(self) -> list[dict]:
        """从存储重建的消息历史。"""
        try:
            return self.store.messages(self.id)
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
            result = self.kernel.run(task)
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
        if not self.policy.needs(tool.name):
            return True                       # 不在名单（如只读工具）：直接放行
        allowed = self._approvals.ask(tool, args)
        if allowed and self.policy.remember:
            self.policy.allow(tool.name)
        return allowed


__all__ = ["Session"]
