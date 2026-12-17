"""SQLite 存储：一张 `events` 表 + 一张 `sessions` 表。

同一条 `SessionStore` 契约的第二个实现，用来支撑「几百个会话要查询 / 分页 / 按时间排序」。
写入器在 `sqlite_recorder.py`；消息重建复用 `journal._rebuild`（checkpoint 起算 + 其后增量）。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from .journal import _rebuild
from .sqlite_recorder import SqliteRecorder

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    session_id TEXT NOT NULL,
    seq        INTEGER NOT NULL,
    epoch      INTEGER NOT NULL DEFAULT 0,
    kind       TEXT NOT NULL,
    step       INTEGER NOT NULL DEFAULT 0,
    t          REAL NOT NULL DEFAULT 0,
    data       TEXT NOT NULL,
    PRIMARY KEY (session_id, seq)
);
CREATE TABLE IF NOT EXISTS sessions (
    id           TEXT PRIMARY KEY,
    title        TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL DEFAULT 0,
    updated_at   REAL NOT NULL DEFAULT 0,
    rounds       INTEGER NOT NULL DEFAULT 0,
    last_message TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'idle'
);
"""


class SqliteStore:
    def __init__(self, path: str | Path = "runs.db") -> None:
        self.path = Path(path)
        if str(self.path.parent):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    # ---------- 写
    def _insert(self, session_id: str, seq: int, epoch: int, kind: str,
                step: int, data) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO events (session_id, seq, epoch, kind, step, t, data) "
                "VALUES (?,?,?,?,?,?,?)",
                (session_id, seq, epoch, kind, int(step), time.time(),
                 json.dumps(data, ensure_ascii=False, default=str)),
            )
            self._conn.commit()

    def recorder(self, session_id: str, model: str | None = None):
        return SqliteRecorder(self, session_id)

    # ---------- 读
    def rows(self, session_id: str, since_seq: int = 0) -> list[dict]:
        with self._lock:
            cur = self._conn.execute(
                "SELECT seq, epoch, kind, step, t, data FROM events "
                "WHERE session_id = ? AND seq > ? ORDER BY seq",
                (session_id, int(since_seq)),
            )
            out = []
            for seq, epoch, kind, step, t, data in cur.fetchall():
                try:
                    payload = json.loads(data)
                except Exception:
                    payload = {}
                out.append({"seq": seq, "epoch": epoch, "kind": kind,
                            "step": step, "t": t, "data": payload})
            return out

    def messages(self, session_id: str) -> list[dict]:
        rows = [{"seq": r["seq"], "kind": r["kind"], "data": r["data"]}
                for r in self.rows(session_id)]
        try:
            return _rebuild(rows)
        except Exception:
            return []

    def meta(self, session_id: str) -> dict:
        with self._lock:
            row = self._conn.execute(
                "SELECT title, created_at, updated_at, rounds, last_message, status "
                "FROM sessions WHERE id = ?", (session_id,),
            ).fetchone()
        if row is None:
            return {}
        title, created_at, updated_at, rounds, last_message, status = row
        return {"id": session_id, "title": title, "created_at": created_at,
                "updated_at": updated_at, "rounds": rounds,
                "last_message": last_message, "status": status}

    def set_meta(self, session_id: str, meta: dict) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO sessions "
                "(id, title, created_at, updated_at, rounds, last_message, status) "
                "VALUES (?,?,?,?,?,?,?)",
                (session_id,
                 str(meta.get("title") or ""),
                 float(meta.get("created_at") or 0),
                 float(meta.get("updated_at") or 0),
                 int(meta.get("rounds") or 0),
                 str(meta.get("last_message") or ""),
                 str(meta.get("status") or "idle")),
            )
            self._conn.commit()

    def sessions(self) -> list[dict]:
        with self._lock:
            cur = self._conn.execute(
                "SELECT id, title, rounds, updated_at, status, last_message FROM sessions "
                "ORDER BY updated_at DESC"
            )
            return [{"id": r[0], "title": r[1], "rounds": r[2],
                     "updated_at": r[3], "status": r[4], "last_message": r[5]}
                    for r in cur.fetchall()]

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass


__all__ = ["SqliteStore"]
