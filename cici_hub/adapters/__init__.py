"""适配器工厂：把不同 kind 的 agent 子进程接到同一个 Registry 事件总线上。"""
from __future__ import annotations

from ..runs import CTF_DIR
from .bridge import BridgeAdapter
from .lite import LiteAdapter

__all__ = ["BridgeAdapter", "LiteAdapter", "make_adapter"]


def make_adapter(kind: str, sess, *, registry, ctf_dir=CTF_DIR, **options):
    kind = str(kind or "ctf").strip().lower()
    if kind == "ctf":
        return BridgeAdapter(sess, registry=registry, ctf_dir=ctf_dir, **options)
    if kind == "lite":
        # v0.1 只读（cici_lite/runs 由 runs.py 扫描）；v0.2 接 `cici_lite --jsonl`
        return LiteAdapter(sess, registry=registry, **options)
    raise ValueError(f"未知 adapter kind: {kind}")
