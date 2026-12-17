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
import os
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

        existing = read_events(self.path)
        # 先校验格式版本：向更新的格式追加 v1 行 = 把一个本来只是「读不了」的文件
        # 变成「永远读不了」，原记录再也没法被旧内核完整重建。
        _check_version(existing)
        meta = _meta_of(existing)
        # 续写同一个文件时继承 run_id，避免把同一次运行拆成两段
        self.run_id = run_id or meta.get("run_id") or uuid.uuid4().hex[:12]
        if self.model is None:
            self.model = meta.get("model")
        # epoch 也要从文件播种，否则续写会让 epoch 从 1 掉回 0 再涨回去
        self.epoch = epoch if epoch is not None else max(
            (int(x.get("epoch") or 0) for x in existing), default=int(meta.get("epoch") or 0))
        self.seq = max((int(r.get("seq") or 0) for r in existing), default=0) + 1
        self._fh = self.path.open("a", encoding="utf-8")
        self._size = self.path.stat().st_size
        # 跨进程锁（可选）：拿不到就退化为无锁，不因环境差异把记录写死
        self._lock_fh = None
        try:
            self._lock_fh = self.path.with_name(self.path.name + ".lock").open("a+b")
        except OSError:
            self._lock_fh = None

    # ---------- 写
    def _last_seq(self) -> int:
        """取文件里最后一条能解析的行的 seq（只看尾部，不整读）。"""
        try:
            with self.path.open("rb") as fh:
                fh.seek(0, 2)
                size = fh.tell()
                if size == 0:
                    return 0
                fh.seek(max(0, size - 1_048_576))
                tail = fh.read()
        except OSError:
            return 0
        for raw in reversed(tail.split(b"\n")):
            raw = raw.strip()
            if not raw:
                continue
            try:
                row = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                continue
            if isinstance(row, dict) and isinstance(row.get("seq"), int):
                return row["seq"]
        # 尾部 1MB 里没有完整行（超大行被窗口切开）→ 全量兑底
        return max((int(r.get("seq") or 0) for r in read_events(self.path)), default=0)

    def _sync_from_file(self) -> None:
        """文件被另一个 Recorder 写过了 → 重新对齐 seq 水位。

        不加文件锁也能保证 seq 不撞：每次写前比一下文件大小，
        变了就从尾部取权威水位。代价是每次写多一次 stat（微秒级）。
        """
        try:
            size = self.path.stat().st_size
        except OSError:
            return
        if size == self._size:
            return
        self.seq = max(self.seq, self._last_seq() + 1)
        self._size = size

    def _lock(self) -> None:
        if self._lock_fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self._lock_fh.seek(0)
                msvcrt.locking(self._lock_fh.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock_fh.fileno(), fcntl.LOCK_EX)
        except Exception:
            pass

    def _unlock(self) -> None:
        if self._lock_fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self._lock_fh.seek(0)
                msvcrt.locking(self._lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock_fh.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass

    def append(self, kind: str, step: int, data: Any) -> None:
        self._lock()
        try:
            self._sync_from_file()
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
            # default=str：策略/工具往消息里塞了 datetime / Path 这类对象时，
            # 不能把整个 run 带走（不变量 4：任何时刻 messages 可序列化）。
            line = json.dumps(row, ensure_ascii=False, default=str) + "\n"
            self._fh.write(line)
            self._fh.flush()
            self._size += len(line.encode("utf-8"))
        finally:
            self._unlock()

    def checkpoint(self, msgs: list[dict], step: int,
                   run_tail: list[dict] | None = None) -> int:
        """压缩后写完整历史快照，并开新 epoch。返回新 epoch。

        run_tail：判据视图（可能含已被 prune 掉的早期消息）。只在
        `Task.judge_history=True` 时传，否则历史体积会白涨一倍。
        """
        self.epoch += 1
        data: dict[str, Any] = {"msgs": msgs, "epoch": self.epoch}
        if run_tail is not None:
            data["run_tail"] = run_tail
        self.append("checkpoint", step, data)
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
        try:
            if self._lock_fh is not None:
                self._lock_fh.close()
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
        try:
            if getattr(self, "_lock_fh", None) is not None:
                self._lock_fh.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 读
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
    """从末尾最近的 checkpoint 起重建；没有 checkpoint 就退回全部 message 行。

    只收「权威 run_id」的行：日志被拼接 / 外部工具往里插了一行 `{"kind":"message"}`
    时，不过滤就会把不属于这次 run 的消息拼进历史（配对直接坏掉）。
    """
    rid = _meta_of(rows).get("run_id")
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
    return {
        "messages": _rebuild(rows),
        "meta": _meta_of(rows),
        "seq_high": max((int(r.get("seq") or 0) for r in rows), default=0),
        "last_checkpoint_seq": int((last_ckpt or {}).get("seq") or 0),
        "epoch": int((last_ckpt or {}).get("epoch") or (_meta_of(rows).get("epoch") or 0)),
        # 仅当写 checkpoint 时开了 judge_history 才有；用于续跑时精确恢复判据视图
        "run_tail": (last_ckpt.get("data") or {}).get("run_tail") if last_ckpt else None,
    }
