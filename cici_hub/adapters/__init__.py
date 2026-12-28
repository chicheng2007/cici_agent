"""适配器工厂：把不同 kind 的 agent 子进程接到同一个 Registry 事件总线上。"""
from __future__ import annotations

from pathlib import Path

from ..runs import CTF_DIR, ROOT
from .bridge import BridgeAdapter
from .lite import LiteAdapter

__all__ = ["BridgeAdapter", "LiteAdapter", "make_adapter"]


def make_adapter(kind: str, sess, *, registry, ctf_dir=CTF_DIR, **options):
    kind = str(kind or "ctf").strip().lower()
    if kind == "ctf":
        return BridgeAdapter(sess, registry=registry, ctf_dir=ctf_dir, **options)
    if kind == "lite":
        root = Path(ctf_dir).parent if ctf_dir is not None else ROOT
        return LiteAdapter(sess, registry=registry, root=root, **options)
    raise ValueError(f"未知 adapter kind: {kind}")
