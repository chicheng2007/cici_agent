#!/usr/bin/env python3
"""PyInstaller 入口：把 `cici` 打成单文件 exe。

打包后：
- 引擎本身在 exe 里（含 Python 解释器）
- `skills/` 也打进去（`_MEIPASS/skills`），用户目录没覆盖时用它
- 用户数据（runs / .env / mcp_servers.yaml）由 `CICI_ROOT` 指过去

    pyinstaller --onefile --name cici-engine --add-data "skills;skills" \
                --hidden-import yaml engine_entry.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# PyInstaller 下 __file__ 在解压目录，把它的父目录塞进 sys.path 才能 import cici
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from cici.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
