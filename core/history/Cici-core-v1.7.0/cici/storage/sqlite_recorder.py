"""SQLite 写入器：满足内核的 `Recorder` 契约。

内核只认这几个面：`append(kind, step, data)` / `checkpoint(msgs, step, run_tail=None)` /
`seq` / `epoch` / `close()`。数据落到 `SqliteStore` 的 `events` 表。
"""
from __future__ import annotations


class SqliteRecorder:
    def __init__(self, store, session_id: str) -> None:
        self.store = store
        self.session_id = session_id
        row = store._conn.execute(
            "SELECT COALESCE(MAX(seq), 0), COALESCE(MAX(epoch), 0) FROM events WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        self.seq = int(row[0]) + 1
        self.epoch = int(row[1])

    def append(self, kind: str, step: int, data) -> int:
        seq = self.seq
        self.seq += 1
        self.store._insert(self.session_id, seq, self.epoch, kind, step, data)
        return seq

    def checkpoint(self, msgs: list[dict], step: int,
                   run_tail: list[dict] | None = None) -> int:
        self.epoch += 1
        data: dict = {"msgs": msgs, "epoch": self.epoch}
        if run_tail is not None:
            data["run_tail"] = run_tail
        self.append("checkpoint", step, data)
        return self.epoch

    def close(self) -> None:
        pass


__all__ = ["SqliteRecorder"]
