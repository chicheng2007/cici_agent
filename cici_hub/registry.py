"""会话登记表：会话对象、事件序号、环形缓冲、SSE 订阅与状态机。"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

RING_SIZE = 500
STATE_DIR = Path(__file__).resolve().parent / "state"
SESSIONS_FILE = STATE_DIR / "sessions.json"


@dataclass
class HubSession:
    id: str                          # "s" + 8 hex
    kind: str                        # "ctf"（v0.2 起 "lite"）
    tag: str                         # runs/<tag>
    workspace: str
    model: str
    state: str = "idle"              # idle | busy | dead
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    steps: int = 0
    cost: float = 0.0
    seq: int = 0
    events: deque = field(default_factory=lambda: deque(maxlen=RING_SIZE))  # [(seq, obj)]
    subs: list[queue.Queue] = field(default_factory=list)                    # SSE 订阅者
    proc: Any = None                                                         # 适配器句柄
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "tag": self.tag,
            "workspace": self.workspace,
            "model": self.model,
            "state": self.state,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "steps": self.steps,
            "cost": self.cost,
            "seq": self.seq,
            "subscribers": len(self.subs),
        }


def pid_alive(pid: Any) -> bool:
    """跨平台判断 pid 是否仍在运行（不发送信号）。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return code.value == 259  # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class Registry:
    """全局会话表（id → HubSession）+ 事件发布/订阅 + 持久化。"""

    def __init__(self, state_path: str | Path | None = None):
        self.sessions: dict[str, HubSession] = {}
        self.lock = threading.RLock()
        self.state_path = Path(state_path) if state_path is not None else None
        self.on_publish = None      # 可选回调 fn(sess, obj)，server 用来做通知 / 治理
        if self.state_path is not None:
            self._load()

    # ---------- 会话生命周期 ----------
    def new_id(self) -> str:
        for _ in range(100):
            sid = "s" + uuid.uuid4().hex[:8]
            if sid not in self.sessions:
                return sid
        return "s" + uuid.uuid4().hex[:16]

    def create(self, *, kind: str, tag: str, workspace: str, model: str) -> HubSession:
        sess = HubSession(id=self.new_id(), kind=kind, tag=tag,
                          workspace=workspace, model=model)
        with self.lock:
            self.sessions[sess.id] = sess
        self.save()
        return sess

    def add(self, sess: HubSession) -> HubSession:
        with self.lock:
            self.sessions[sess.id] = sess
        return sess

    def get(self, sid: str) -> HubSession | None:
        with self.lock:
            return self.sessions.get(sid)

    def remove(self, sid: str) -> bool:
        with self.lock:
            removed = self.sessions.pop(sid, None)
        self.save()
        return removed is not None

    def count_alive(self) -> int:
        with self.lock:
            return sum(1 for s in self.sessions.values() if s.state != "dead")

    def prune_dead(self) -> int:
        """移除已死会话（daemon 启动时对账用）。返回移除数量。"""
        with self.lock:
            dead = [sid for sid, s in self.sessions.items() if s.state == "dead"]
            for sid in dead:
                self.sessions.pop(sid, None)
        if dead:
            self.save()
        return len(dead)

    def list(self) -> list[HubSession]:
        with self.lock:
            items = list(self.sessions.values())
        items.sort(key=lambda s: s.updated_at, reverse=True)
        return items

    def mark_dead(self, sess: HubSession) -> None:
        with sess.lock:
            sess.state = "dead"
            sess.updated_at = time.time()
        self.save()

    # ---------- 事件总线 ----------
    @staticmethod
    def _update_state(sess: HubSession, obj: Any) -> None:
        """按事件更新会话状态 / 累计数据。"""
        if not isinstance(obj, dict):
            return
        kind = str(obj.get("kind") or obj.get("type") or "").strip().lower()
        data = obj.get("data")
        if not isinstance(data, dict):
            data = {}
        reason = str(data.get("reason") or "").strip().lower()
        steps = data.get("steps", obj.get("steps"))
        if isinstance(steps, int) and steps >= 0:
            sess.steps = steps
        cost = data.get("cost", obj.get("cost"))
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            sess.cost = float(cost)

        if kind in ("process_exit", "process-exit", "exit") or (
                kind in ("done", "finished") and reason == "process-exit"):
            sess.state = "dead"
        elif kind in ("awaiting_input", "ask", "done", "finished"):
            sess.state = "idle"
        elif kind in ("user", "user_input"):
            sess.state = "busy"

    def publish(self, sess: HubSession, obj: Any) -> int:
        """发布一条事件：seq 单调 + 环形缓冲 + 广播给 SSE 订阅者 + 更新状态。"""
        with sess.lock:
            sess.seq += 1
            seq = sess.seq
            sess.events.append((seq, obj))
            sess.updated_at = time.time()
            self._update_state(sess, obj)
            subs = list(sess.subs)
        for q in subs:
            try:
                q.put_nowait((seq, obj))
            except queue.Full:
                pass
        hook = self.on_publish
        if hook is not None:
            try:
                hook(sess, obj)
            except Exception:  # noqa: BLE001
                pass
        return seq

    def subscribe(self, sess: HubSession, since: int, q: queue.Queue) -> queue.Queue:
        """先补发缓冲里 seq > since 的事件，再加入实时订阅（同一把锁，不漏不重）。"""
        since = int(since or 0)
        with sess.lock:
            for seq, obj in sess.events:
                if seq > since:
                    q.put((seq, obj))
            sess.subs.append(q)
        return q

    def unsubscribe(self, sess: HubSession, q: queue.Queue) -> None:
        with sess.lock:
            try:
                sess.subs.remove(q)
            except ValueError:
                pass

    # ---------- 持久化 ----------
    def _pid_of(self, sess: HubSession) -> int | None:
        proc = sess.proc
        pid = getattr(proc, "pid", None) or getattr(proc, "pid_", None)
        if callable(pid):
            try:
                pid = pid()
            except Exception:
                pid = None
        try:
            return int(pid) if pid else None
        except (TypeError, ValueError):
            return None

    def save(self) -> None:
        if self.state_path is None:
            return
        rows = []
        for sess in self.list():
            rows.append({
                "id": sess.id,
                "kind": sess.kind,
                "tag": sess.tag,
                "workspace": sess.workspace,
                "model": sess.model,
                "created_at": sess.created_at,
                "pid": self._pid_of(sess),
            })
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(self.state_path.suffix + ".tmp")
            tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
            os.replace(tmp, self.state_path)
        except OSError:
            pass

    def _load(self) -> None:
        path = self.state_path
        if path is None or not path.is_file():
            return
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(rows, list):
            return
        for row in rows:
            if not isinstance(row, dict):
                continue
            sid = str(row.get("id") or "").strip()
            if not sid:
                continue
            sess = HubSession(
                id=sid,
                kind=str(row.get("kind") or "ctf"),
                tag=str(row.get("tag") or sid),
                workspace=str(row.get("workspace") or "."),
                model=str(row.get("model") or ""),
                state="idle" if pid_alive(row.get("pid")) else "dead",
                created_at=float(row.get("created_at") or time.time()),
                updated_at=float(row.get("created_at") or time.time()),
            )
            self.sessions[sid] = sess
