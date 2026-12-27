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
from typing import Any, Iterable, Iterator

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
        state: dict | None = None,
    ) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fmt = fmt_version
        self.model = model

        # Only the metadata and high-water marks are needed while opening a
        # recorder.  Reading every event here made startup scale with the
        # complete transcript and temporarily duplicated its memory usage.
        if isinstance(state, dict) and "_max_epoch" in state and "seq_high" in state:
            meta = state.get("meta") if isinstance(state.get("meta"), dict) else {}
            max_epoch = max(_safe_int(state.get("_max_epoch")),
                            _safe_int(state.get("epoch")),
                            _safe_int(meta.get("epoch")))
            max_seq = _safe_int(state.get("seq_high"))
        else:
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
def _iter_events(path: str | Path) -> Iterator[dict]:
    """逐行解码；缺文件视为空记录，跳过空行、坏 JSON 与非对象。"""
    try:
        fh = Path(path).open("r", encoding="utf-8")
    except FileNotFoundError:
        return
    with fh:
        for line in fh:
            if line.isspace():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                yield row


def read_events(path: str | Path) -> list[dict]:
    """兼容需要整份记录的调用方。"""
    return list(_iter_events(path))


def _safe_int(value: Any, default: int = 0) -> int:
    """Convert record counters without allowing one malformed row to abort startup."""
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return default


def _scan_metadata(path: Path) -> tuple[dict, int, int]:
    """普通追加只保留身份和计数器，不重建对话。"""
    meta: dict = {}
    max_epoch = max_seq = 0
    try:
        for row in _iter_events(path):
            if not meta and row.get("run_id"):
                meta = _meta_of([row])
            max_epoch = max(max_epoch, _safe_int(row.get("epoch")))
            max_seq = max(max_seq, _safe_int(row.get("seq")))
    except OSError:
        return {}, 0, 0
    return meta, max_epoch, max_seq


def _meta_of(rows: Iterable[dict]) -> dict:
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
    """只扫描身份行，避免为取 model/run_id 载入整份 transcript。"""
    return _meta_of(_iter_events(path))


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


def _scan_state(path: str | Path) -> dict:
    """单遍重建历史。每遇到 checkpoint 就替换消息列表，不保留旧快照和旁路事件。"""
    meta: dict = {}
    messages: list[dict] = []
    seq_high = max_epoch = checkpoint_epoch = 0
    checkpoint_seq: int | None = None
    for row in _iter_events(path):
        version = row.get("v")
        if isinstance(version, int) and version > FORMAT_VERSION:
            raise FormatError(f"记录格式 v{version} 比内核支持的 v{FORMAT_VERSION} 新，拒绝重建")
        if not meta and row.get("run_id"):
            meta = _meta_of([row])
        seq = _safe_int(row.get("seq"))
        epoch = _safe_int(row.get("epoch"))
        seq_high = max(seq_high, seq)
        max_epoch = max(max_epoch, epoch)
        kind, data = row.get("kind"), row.get("data")
        if kind == "checkpoint":
            snapshot = data.get("msgs") if isinstance(data, dict) else None
            if not isinstance(snapshot, list):
                raise FormatError(f"记录中的 checkpoint 缺少消息列表（seq={seq}）")
            # json.loads 新建的列表仅由此处持有，不需要再复制。
            messages = snapshot
            checkpoint_seq, checkpoint_epoch = seq, epoch
        elif kind == "message" and isinstance(data, dict):
            if checkpoint_seq is None or seq > checkpoint_seq:
                messages.append(data)
    return {
        "messages": messages,
        "meta": meta,
        "seq_high": seq_high,
        "last_checkpoint_seq": checkpoint_seq or 0,
        "epoch": checkpoint_epoch or _safe_int(meta.get("epoch")),
        "_max_epoch": max_epoch,
    }


def load_messages(path: str | Path) -> list[dict]:
    """重建消息历史：最近 checkpoint 的快照 + 其后的 message 行。"""
    return _scan_state(path)["messages"]


def load_state(path: str | Path, *, include_internal: bool = False) -> dict:
    """单遍重建 resume 状态，不把完整 event 列表同时装进内存。

    include_internal 仅供内核和 bridge 复用扫描结果，不改变默认公开字段。
    """
    state = _scan_state(path)
    if include_internal:
        return state
    return {key: state[key] for key in
            ("messages", "meta", "seq_high", "last_checkpoint_seq", "epoch")}
