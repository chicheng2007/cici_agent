"""Runtime：会话的创建、查找、列举。

一个 Runtime 管一个目录（默认 `runs/`），一个会话一个 JSONL：

    rt = Runtime(llm=OpenAILLM(...), root="runs", budget=Budget(steps=40))
    s = rt.create()                 # 新会话，id 自动生成
    s = rt.get("abc123")            # 已有会话（从磁盘恢复历史）
    rt.list()                       # ["abc123", ...]
    rt.close()

`Runtime` 不共享事件总线：每个 `Session` 自己一条队列，前端按会话订阅即可。
并发：不同会话可以同时跑（内核无全局状态）；同一个会话同时只跑一轮。
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Callable

from ..engine import Budget
from ..tools import Tool
from .session import Session


class Runtime:
    def __init__(
        self,
        llm,
        root: str | Path = "runs",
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
        self.llm = llm
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.workspace = Path(workspace)
        self.system = system
        self.budget = budget or Budget()
        self.extra_tools = list(extra_tools or [])
        self.approval = approval
        self.approval_timeout = approval_timeout
        self.judge_history = judge_history
        self.keep_last_units = keep_last_units
        self._sessions: dict[str, Session] = {}

    # ---------- 会话管理
    def create(self, session_id: str | None = None, *,
               system: str | None = None,
               budget: Budget | None = None,
               extra_tools: list[Tool] | None = None) -> Session:
        sid = session_id or uuid.uuid4().hex[:12]
        if sid in self._sessions:
            raise ValueError(f"会话已存在：{sid}")
        path = self.root / f"{sid}.jsonl"
        if path.exists():
            raise ValueError(f"已有同名记录：{path}（用 get() 打开）")
        session = Session(
            sid, self.llm, path,
            workspace=self.workspace,
            system=system if system is not None else self.system,
            budget=budget or self.budget,
            extra_tools=self.extra_tools + list(extra_tools or []),
            approval=self.approval,
            approval_timeout=self.approval_timeout,
            judge_history=self.judge_history,
            keep_last_units=self.keep_last_units,
        )
        self._sessions[sid] = session
        return session

    def get(self, session_id: str) -> Session:
        """打开已有会话（内存里没有就从磁盘恢复历史）。"""
        if session_id in self._sessions:
            return self._sessions[session_id]
        path = self.root / f"{session_id}.jsonl"
        if not path.exists():
            raise KeyError(f"没有这个会话：{session_id}")
        session = Session(
            session_id, self.llm, path,
            workspace=self.workspace,
            system=self.system,
            budget=self.budget,
            extra_tools=self.extra_tools,
            approval=self.approval,
            approval_timeout=self.approval_timeout,
            judge_history=self.judge_history,
            keep_last_units=self.keep_last_units,
        )
        self._sessions[session_id] = session
        return session

    def list(self) -> list[str]:
        return sorted(p.stem for p in self.root.glob("*.jsonl"))

    def info(self) -> list[dict]:
        """会话列表（带元数据），最近更新的在前。

        读 `<id>.meta.json`；没有 meta（老会话）就给默认值；meta 坏了也照样列出来。
        """
        out: list[dict] = []
        for path in self.root.glob("*.jsonl"):
            sid = path.stem
            item = {"id": sid, "title": "", "rounds": 0, "status": "idle", "updated_at": 0.0}
            meta_path = path.with_suffix(".meta.json")
            if meta_path.exists():
                try:
                    data = json.loads(meta_path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        for key in ("title", "rounds", "updated_at", "last_message"):
                            if key in data:
                                item[key] = data[key]
                except Exception:
                    pass
            session = self._sessions.get(sid)
            if session is not None:
                item["status"] = "running" if session.running else "idle"
                item["rounds"] = session.meta["rounds"]
            out.append(item)
        out.sort(key=lambda x: x.get("updated_at") or 0, reverse=True)
        return out

    def close(self, session_id: str | None = None) -> None:
        if session_id is None:
            for s in list(self._sessions.values()):
                s.close()
            self._sessions.clear()
            return
        session = self._sessions.pop(session_id, None)
        if session is not None:
            session.close()

    def __contains__(self, session_id: object) -> bool:
        return (self.root / f"{session_id}.jsonl").exists()

    def __repr__(self) -> str:
        return f"<Runtime root={self.root} sessions={len(self._sessions)}>"


__all__ = ["Runtime"]
