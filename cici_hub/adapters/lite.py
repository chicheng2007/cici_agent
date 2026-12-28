"""cici_lite 适配器。

v0.1：只读（cici_lite/runs 的 JSONL 产物由 runs.py 扫描）；v0.2 再接 `cici_lite --jsonl` 子进程。
"""
from __future__ import annotations

from .. import runs


class LiteAdapter:
    """v0.1 占位：v0.2 接 `cici_lite --jsonl` 后再实现子进程驱动。"""

    def __init__(self, sess, *, registry=None, **options):
        self.sess = sess
        self.registry = registry
        self.options = options

    def pid(self):
        return None

    def poll(self):
        return 0

    def kill(self):
        return None

    def exit(self):
        return None


def list_runs() -> list[dict]:
    return runs.list_runs("lite")
