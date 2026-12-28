"""cici_hub 专用控制台 TUI（独立目录 `cici_agentui/hub_tui/`，不改动 agentui）。

- 运行：`python -m hub_tui --hub http://127.0.0.1:8787 [--hub-token T]`（在 `cici_agentui/` 下），
  或 `scripts/start-hub.ps1`（Windows 一站式：起 daemon + 开控制台）。
- 分工：agentui = 一个会话的聊天窗口；hub_tui = hub 驾驶舱（会话/任务总览、批量跑题、新建会话、
  Enter 接入聊天）。接入聊天时复用 agentui 现有的 `--adapter hub --session <id>`。
"""
from __future__ import annotations

from .app import (HubConsoleApp, parse_batch_args, parse_new_args,
                  run_hub_console)
from .client import HubClient

__all__ = ["HubClient", "HubConsoleApp", "parse_batch_args", "parse_new_args",
           "run_hub_console", "main"]


def main(argv=None) -> int:
    from .__main__ import main as _main
    return _main(argv)
