"""会话元数据：`<id>.meta.json`。

只存「列表页需要」的东西：标题、轮数、时间、最后一条消息。真正的历史在 JSONL 里。
读不到 / 坏掉都返回默认值——元数据坏了不能让会话打不开。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from ..engine import load_state

#: 标题最长多少字
TITLE_LIMIT = 40


def read(meta_path: str | Path) -> dict:
    p = Path(meta_path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def write(meta_path: str | Path, meta: dict) -> None:
    p = Path(meta_path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass                                # 元数据写不进去不影响对话


def title_of(text: str) -> str:
    return (text or "").strip()[:TITLE_LIMIT]


def count_rounds(meta_path: str | Path, history_path: str | Path) -> int:
    """优先读 meta；没有就从历史里数 user 消息（首条是 instruction）。"""
    rounds = read(meta_path).get("rounds")
    if isinstance(rounds, int):
        return max(0, rounds)
    try:
        users = sum(1 for m in load_state(history_path)["messages"] if m.get("role") == "user")
    except Exception:
        users = 0
    return max(0, users - 1)


def touch(meta: dict, **patch) -> dict:
    """合并补丁并刷新 `updated_at`。"""
    meta = dict(meta)
    meta.update(patch)
    meta["updated_at"] = time.time()
    return meta


__all__ = ["TITLE_LIMIT", "read", "write", "title_of", "count_rounds", "touch"]
