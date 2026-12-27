"""JSONL 运行记录：每步一条，可回放、可断点续跑。

行格式（v1）：

    {"v":1,"run_id":"a1b2c3","model":"deepseek-flash","epoch":0,
     "seq":37,"step":3,"t":1764720000.123,"kind":"message","data":{...}}

- `seq` 全局单调，跨 resume 递增，是重放排序的权威
- `step` 只是本次 run 的循环局部计数，resume 后从 1 重新开始
- `run_id` / `model` 用来发现"把 A 题历史接进 B 题"
- `epoch` 在上下文压缩时 +1

为什么需要 `checkpoint`：日志是只追加的，而压缩会把历史变短。
只按 `message` 行重建会得到「压缩前 + 压缩后新写的」，等于压缩白做。
所以每次开新 epoch 时写一行完整快照，重建时从末尾最近的 checkpoint 起算。
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

FORMAT_VERSION = 1


class FormatError(ValueError):
    """记录的格式版本比当前内核新，拒绝静默错误重建。"""


class Recorder:
    def __init__(
        self,
        path: str | Path,
        run_id: str | None = None,
        model: str | None = None,
        epoch: int | None = None,
        fmt_version: int = FORMAT_VERSION,
    ) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fmt = fmt_version
        self.model = model

        # Only the metadata and high-water marks are needed while opening a
        # recorder.  Reading every event here made startup scale with the
        # complete transcript and temporarily duplicated its memory usage.
        meta, max_epoch, max_seq = _scan_metadata(self.path)
        # 续写同一个文件时继承 run_id，避免把同一次运行拆成两段
        self.run_id = run_id or meta.get("run_id") or uuid.uuid4().hex[:12]
        if self.model is None:
            self.model = meta.get("model")
        # epoch 也要从文件播种，否则续写会让 epoch 从 1 掉回 0 再涨回去
        self.epoch = epoch if epoch is not None else max(max_epoch, _safe_int(meta.get("epoch")))
        self.seq = max_seq + 1
        self._fh = self.path.open("a", encoding="utf-8")

    # ---------- 写
    def append(self, kind: str, step: int, data: Any) -> None:
        row = {
            "v": self.fmt,
            "run_id": self.run_id,
            "model": self.model,
            "epoch": self.epoch,
            "seq": self.seq,
            "step": step,
            "t": round(time.time(), 3),
            "kind": kind,
            "data": data,
        }
        self.seq += 1
        self._fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        self._fh.flush()

    def checkpoint(self, msgs: list[dict], step: int) -> int:
        """压缩后写完整历史快照，并开新 epoch。返回新 epoch。"""
        self.epoch += 1
        self.append("checkpoint", step, {"msgs": msgs, "epoch": self.epoch})
        return self.epoch

    def next_epoch(self) -> int:
        """只开 epoch 不写快照（留给不需要快照的场景）。"""
        self.epoch += 1
        return self.epoch

    def close(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass

    def __enter__(self) -> "Recorder":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def __del__(self) -> None:  # fd 兜底：忘了 with / 忘了 close 也不泄漏
        try:
            self._fh.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 读
def read_events(path: str | Path) -> list[dict]:
    """读全部记录行（坏行跳过）。"""
    p = Path(path)
    if not p.exists():
        return []
    out: list[dict] = []
    # Iterate over the file instead of materialising the complete text first.
    # This keeps the public function's result unchanged while avoiding a
    # second large temporary string for long transcripts.
    with p.open("r", encoding="utf-8") as fh:
        for line in fh:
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


def _safe_int(value: Any, default: int = 0) -> int:
    """Convert record counters without allowing one malformed row to abort startup."""
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return default


def _scan_metadata(path: Path) -> tuple[dict, int, int]:
    """Read only recorder metadata and sequence high-water marks.

    Recorder construction does not need the event payloads.  Keeping this
    scan separate from ``read_events`` also means resume and inspection retain
    their existing full-history behaviour.
    """
    if not path.exists():
        return {}, 0, 0
    meta: dict = {}
    max_epoch = 0
    max_seq = 0
    try:
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(row, dict):
                    continue
                if not meta and row.get("run_id"):
                    meta = {
                        "v": row.get("v"),
                        "run_id": row.get("run_id"),
                        "model": row.get("model"),
                        "epoch": row.get("epoch", 0),
                    }
                max_epoch = max(max_epoch, _safe_int(row.get("epoch")))
                max_seq = max(max_seq, _safe_int(row.get("seq")))
    except OSError:
        # Preserve the previous best-effort behaviour for files that disappear
        # or become unreadable between the existence check and open().
        return {}, 0, 0
    return meta, max_epoch, max_seq


def _meta_of(rows: list[dict]) -> dict:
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
    return _meta_of(read_events(path))


def _check_version(rows: list[dict]) -> None:
    for row in rows:
        v = row.get("v")
        if isinstance(v, int) and v > FORMAT_VERSION:
            raise FormatError(f"记录格式 v{v} 比内核支持的 v{FORMAT_VERSION} 新，拒绝重建")


def _rebuild(rows: list[dict]) -> list[dict]:
    """从末尾最近的 checkpoint 起重建；没有 checkpoint 就退回全部 message 行。"""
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
    _check_version(rows)
    return _rebuild(rows)


def load_state(path: str | Path) -> dict:
    """resume 需要的全部状态：历史 + 身份 + seq 水位。"""
    rows = read_events(path)
    _check_version(rows)
    last_ckpt = None
    for r in reversed(rows):
        if r.get("kind") == "checkpoint":
            last_ckpt = r
            break
    meta = _meta_of(rows)
    return {
        "messages": _rebuild(rows),
        "meta": meta,
        "seq_high": max((int(r.get("seq") or 0) for r in rows), default=0),
        "last_checkpoint_seq": int((last_ckpt or {}).get("seq") or 0),
        "epoch": int((last_ckpt or {}).get("epoch") or (meta.get("epoch") or 0)),
    }
