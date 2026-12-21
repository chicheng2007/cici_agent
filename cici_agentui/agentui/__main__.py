"""入口：python -m agentui [--demo | --backend "命令 [参数...]"]"""
from __future__ import annotations

import argparse
import os
import shlex
import sys
from pathlib import Path

from . import __version__, protocol
from .adapters import CiciBridgeBackend, DemoBackend, SubprocessJsonlBackend
from .app import AgentUI


def _default_cwd() -> str | None:
    """cici adapter 的默认 cwd：仓库的 ctf/（让 `python -m cici` 能 import）。"""
    ctf = Path(__file__).resolve().parents[2] / "ctf"
    return str(ctf) if ctf.is_dir() else None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="agentui",
        description="通用终端聊天前端（淡蓝×淡紫）。核心不含后端业务，后端经适配器接入。",
    )
    g = p.add_mutually_exclusive_group()
    g.add_argument("--demo", action="store_true",
                   help="内置回显演示适配器（仅测试/UI 演示，非真实 agent）")
    g.add_argument("--backend", metavar="CMD",
                   help='连接子进程后端：JSONL over stdio 协议命令，如 --backend "my-agent --flag"')
    p.add_argument("--adapter", choices=("jsonl", "cici"), default="jsonl",
                   help="子进程输出翻译器：jsonl=通用协议（默认），cici=cici bridge 协议")
    p.add_argument("--cwd", default=None, help="后端工作目录（默认当前目录）")
    p.add_argument("--title", default=None, help="顶栏标题")
    p.add_argument("--print-protocol", action="store_true", help="打印协议文档后退出")
    p.add_argument("--version", action="version", version=f"agentui {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.print_protocol:
        print(protocol.protocol_document())
        return 0

    if args.adapter != "jsonl" and not args.backend:
        print("[agentui] --adapter 需要配合 --backend 使用", file=sys.stderr)
        return 2

    if args.backend:
        cwd = args.cwd or (_default_cwd() if args.adapter == "cici" else None)
        if args.adapter == "cici":
            backend = CiciBridgeBackend(
                argv=shlex.split(args.backend), cwd=cwd,
            )
        else:
            backend = SubprocessJsonlBackend(
                argv=shlex.split(args.backend), cwd=cwd,
            )
    else:
        if not args.demo:
            print("[agentui] 未指定后端，使用内置演示适配器 --backend 接入真实后端", file=sys.stderr)
        backend = DemoBackend()

    app = AgentUI(backend=backend, title=args.title)
    app.run()
    if getattr(app, "_reload_requested", False):
        return _reexec()
    return 0


def _reexec_argv(argv: list[str] | None = None) -> list[str]:
    """原地重启的命令行：python -m agentui <原来的参数>（可测的纯函数）。"""
    args = list(sys.argv[1:] if argv is None else argv)
    return [sys.executable, "-m", "agentui", *args]


def _reexec() -> int:
    try:
        os.execv(sys.executable, _reexec_argv())
    except OSError as exc:
        print(f"[agentui] 重启失败（{exc}），请手动重新打开", file=sys.stderr)
        return 1
    return 0   # 不会到这（execv 替换了进程）


if __name__ == "__main__":
    raise SystemExit(main())
