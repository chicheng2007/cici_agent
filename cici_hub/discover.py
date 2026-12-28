"""外部会话发现：不在 hub 登记表里、但磁盘上有产物的会话（ctf bridge/TUI、cici_lite 自己起的）。

hub 只知道自己起的会话（registry）；直接在 TUI / CLI 里开的 ctf 会话、lite 对话，
hub 通过只读扫描 `ctf/runs`、`cici_lite/runs` 发现它们，以 `ext:<kind>:<tag>` 形式列出：
可看摘要 / 产物文件，不能接入聊天、不能删除（不是 hub 的子进程）。
"""
from __future__ import annotations

import time

from . import runs

EXTERNAL_PREFIX = "ext:"
BUSY_WINDOW = 120.0        # transcript 120 秒内还在长 + 没 summary → 视为正在跑


def external_id(kind: str, tag: str) -> str:
    return f"{EXTERNAL_PREFIX}{kind}:{tag}"


def parse_external_id(sid: str) -> tuple[str, str] | None:
    sid = str(sid or "")
    if not sid.startswith(EXTERNAL_PREFIX):
        return None
    rest = sid[len(EXTERNAL_PREFIX):]
    kind, sep, tag = rest.partition(":")
    if not sep or not kind or not tag:
        return None
    return kind, tag


def discover(known_tags=None, *, limit: int = 50, busy_window: float = BUSY_WINDOW,
             now: float | None = None) -> list[dict]:
    """只读发现外部会话（按更新时间倒序；`known_tags` 里的 tag 视为 hub 自己管的，跳过）。"""
    known = {str(t) for t in (known_tags or set())}
    now_ts = time.time() if now is None else float(now)
    out: list[dict] = []
    for row in runs.list_runs(None):
        kind = str(row.get("kind") or "")
        tag = str(row.get("tag") or "")
        if not tag or tag in known:
            continue
        try:
            mtime = float(row.get("mtime") or 0.0)
        except (TypeError, ValueError):
            mtime = 0.0
        has_ok = row.get("ok") is not None
        running = (not has_ok) and mtime > 0 and (now_ts - mtime) <= busy_window
        if running:
            state = "running"
        elif has_ok:
            state = "done"
        else:
            state = "idle"
        out.append({
            "id": external_id(kind, tag),
            "external": True,
            "kind": kind,
            "tag": tag,
            "challenge": row.get("challenge"),
            "model": row.get("model") or "",
            "workspace": "",
            "state": state,
            "ok": row.get("ok"),
            "reason": row.get("reason"),
            "steps": row.get("steps") or 0,
            "cost": row.get("cost") or 0.0,
            "created_at": mtime,
            "updated_at": mtime,
            "mtime": mtime,
            "files": list(row.get("files") or []),
            "seq": 0,
            "subscribers": 0,
            "buffered": 0,
        })
    out.sort(key=lambda r: r["updated_at"], reverse=True)
    if limit is not None and limit >= 0:
        out = out[:int(limit)]
    return out


def find(kind: str, tag: str, known_tags=None) -> dict | None:
    for row in discover(known_tags=known_tags, limit=None):
        if row["kind"] == kind and row["tag"] == tag:
            return row
    return None
