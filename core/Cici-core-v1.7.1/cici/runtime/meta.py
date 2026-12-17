"""会话元数据的纯逻辑：标题截断、轮数统计、时间戳刷新。

真正的存取在存储层（`store.meta` / `store.set_meta`）——JSONL 写 `.meta.json`，SQLite 写表。
"""
from __future__ import annotations

import time

#: 标题最长多少字
TITLE_LIMIT = 40


def title_of(text: str) -> str:
    return (text or "").strip()[:TITLE_LIMIT]


def count_rounds(meta: dict, messages: list[dict]) -> int:
    """优先用存下来的轮数；没有就从历史数 user 消息（首条是 instruction）。"""
    rounds = (meta or {}).get("rounds")
    if isinstance(rounds, int):
        return max(0, rounds)
    users = sum(1 for m in messages if m.get("role") == "user")
    return max(0, users - 1)


def touch(meta: dict, **patch) -> dict:
    """合并补丁并刷新 `updated_at`。"""
    out = dict(meta)
    out.update(patch)
    out["updated_at"] = time.time()
    return out


__all__ = ["TITLE_LIMIT", "title_of", "count_rounds", "touch"]
