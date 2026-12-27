"""开发者模式开关（由 TUI /settings 的 `dev` 驱动；默认关）。

开着时 tools 层一律放行：files 的拒绝名单与工作区边界、子进程 env 白名单。
只影响当前 bridge 进程；run/batch 不受影响（它们不读 TUI 设置）。
"""
from __future__ import annotations

_dev = False


def set_dev(on: bool) -> None:
    global _dev
    _dev = bool(on)


def is_dev() -> bool:
    return _dev
