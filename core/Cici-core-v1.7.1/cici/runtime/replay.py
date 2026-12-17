"""把记录行映射成前端帧（断线重连用）。

与**实时帧**的区别：实时帧是内核事件（`assistant` / `tool_start` / `budget` / ...），
回放帧是记录行（`message` / `compacted` / `retry` / ...），`done` 行转成 `result`。
两者都带 `seq`，前端按它合并。
"""
from __future__ import annotations

from typing import Iterable, Iterator

#: 只用于重建历史、不该出现在前端帧里的记录行
SKIP_KINDS = {"checkpoint"}


def frames_from_rows(rows: Iterable[dict], since_seq: int = 0) -> Iterator[dict]:
    """`rows` 是存储层的记录行（`{"seq","kind","step","data"}`）。"""
    for row in rows:
        seq = int(row.get("seq") or 0)
        if seq <= since_seq:
            continue
        kind = row.get("kind")
        if not kind or kind in SKIP_KINDS:
            continue
        data = dict(row.get("data") or {})
        if kind == "done":
            yield {"type": "result", "seq": seq,
                   "reason": data.get("reason"), "answer": data.get("answer"),
                   "error": data.get("error")}
            continue
        frame = {"type": kind, "seq": seq, "step": row.get("step", 0)}
        frame.update(data)
        yield frame


__all__ = ["frames_from_rows", "SKIP_KINDS"]
