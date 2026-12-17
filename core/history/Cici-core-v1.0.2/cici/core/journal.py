"""JSONL 的读取与重建。

只做「把文件变成消息历史」这一件事：
  - 坏行跳过（`errors="replace"`：一个坏字节只丢一行，不丢整份日志）
  - 只收权威 `run_id` 的行（拼接日志 / 外部插入的行不会混进历史）
  - 从末尾最近的 checkpoint 起算（压缩过的历史不会被「压缩前 + 压缩后」拼成双份）

写入侧在 `record.py`。
"""
from __future__ import annotations

import json
from pathlib import Path

FORMAT_VERSION = 1


class FormatError(ValueError):
    """记录的格式版本比当前内核新，拒绝静默错误重建。"""


def read_events(path: str | Path) -> list[dict]:
    """读全部记录行（坏行跳过）。

    用 errors="replace" 而不是严格解码：进程在写多字节字符（中文）中途被杀时，
    文件尾会留下半截 UTF-8。“一个坏字节 = 整个日志永远读不了”比丢一行严重得多。
    """
    p = Path(path)
    if not p.exists():
        return []
    out: list[dict] = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def meta_of(rows: list[dict]) -> dict:
    for r in rows:
        if r.get("run_id"):
            return {
                "v": r.get("v"),
                "run_id": r.get("run_id"),
                "model": r.get("model"),
                "epoch": r.get("epoch", 0),
            }
    return {}


def load_meta(path: str | Path) -> dict:
    return meta_of(read_events(path))


def check_version(rows: list[dict]) -> None:
    for row in rows:
        v = row.get("v")
        if isinstance(v, int) and v > FORMAT_VERSION:
            raise FormatError(f"记录格式 v{v} 比内核支持的 v{FORMAT_VERSION} 新，拒绝重建")


def _rebuild(rows: list[dict]) -> list[dict]:
    """从末尾最近的 checkpoint 起重建；没有 checkpoint 就退回全部 message 行。

    只收「权威 run_id」的行：日志被拼接 / 外部工具往里插了一行 `{"kind":"message"}`
    时，不过滤就会把不属于这次 run 的消息拼进历史（配对直接坏掉）。
    """
    rid = meta_of(rows).get("run_id")
    if rid:
        rows = [r for r in rows if r.get("run_id") == rid]
    ckpt_idx = None
    for i in range(len(rows) - 1, -1, -1):
        if rows[i].get("kind") == "checkpoint":
            ckpt_idx = i
            break
    if ckpt_idx is None:
        return [r["data"] for r in rows
                if r.get("kind") == "message" and isinstance(r.get("data"), dict)]

    ckpt = rows[ckpt_idx]
    base = list((ckpt.get("data") or {}).get("msgs") or [])
    ckpt_seq = int(ckpt.get("seq") or 0)
    for r in rows[ckpt_idx + 1:]:
        if r.get("kind") == "message" and isinstance(r.get("data"), dict):
            if int(r.get("seq") or 0) > ckpt_seq:
                base.append(r["data"])
    return base


def load_messages(path: str | Path) -> list[dict]:
    """重建消息历史：最近 checkpoint 的快照 + 其后的 message 行。"""
    rows = read_events(path)
    check_version(rows)
    return _rebuild(rows)


def load_state(path: str | Path) -> dict:
    """resume 需要的全部状态：历史 + 身份 + seq 水位。"""
    rows = read_events(path)
    check_version(rows)
    last_ckpt = None
    for r in reversed(rows):
        if r.get("kind") == "checkpoint":
            last_ckpt = r
            break
    return {
        "messages": _rebuild(rows),
        "meta": meta_of(rows),
        "seq_high": max((int(r.get("seq") or 0) for r in rows), default=0),
        "last_checkpoint_seq": int((last_ckpt or {}).get("seq") or 0),
        "epoch": int((last_ckpt or {}).get("epoch") or (meta_of(rows).get("epoch") or 0)),
        # 仅当写 checkpoint 时开了 judge_history 才有；用于续跑时精确恢复判据视图
        "run_tail": (last_ckpt.get("data") or {}).get("run_tail") if last_ckpt else None,
    }

__all__ = [
    "FORMAT_VERSION", "FormatError", "check_version", "meta_of",
    "load_meta", "load_messages", "load_state", "read_events",
]
