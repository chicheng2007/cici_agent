#!/usr/bin/env python3
"""兼容入口：等价于 python3 -m cici probe。

    python3 scripts/probe.py                 # 探全部已配置的 provider
    python3 scripts/probe.py deepseek bailian
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "ctf"))

from cici.cli import probe

if __name__ == "__main__":
    argv = [a for a in sys.argv[1:] if a != "--help"]
    if len(argv) != len(sys.argv) - 1:
        print("用法: python3 -m cici probe [provider ...]")
        raise SystemExit(0)
    raise SystemExit(probe.run(argv or None))
