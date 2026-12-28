"""入口：python -m agentui [--demo | --backend "命令 [参数...]" | --adapter hub]"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from pathlib import Path

from . import __version__, protocol
from .adapters import CiciBridgeBackend, DemoBackend, HubBackend, SubprocessJsonlBackend
from .app import AgentUI

RELOAD_ENV = "AGENTUI_RELOAD_ARGS"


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
    p.add_argument("--adapter", choices=("jsonl", "cici", "hub"), default="jsonl",
                   help="后端适配器：jsonl=通用协议（默认），cici=cici bridge 协议，"
                        "hub=连 cici_hub daemon（HTTP+SSE）")
    p.add_argument("--hub", default="http://127.0.0.1:8787",
                   help="hub 地址（--adapter hub，默认 http://127.0.0.1:8787）")
    p.add_argument("--hub-token", default=os.environ.get("CICI_HUB_TOKEN"),
                   help="hub 访问 token（--adapter hub，默认环境 CICI_HUB_TOKEN）")
    p.add_argument("--session", default=None,
                   help="复用指定 hub 会话 id（--adapter hub；缺省自动选/新建）")
    p.add_argument("--workspace", default=".",
                   help="新建 hub 会话时的模板工作区（--adapter hub，默认 .）")
    p.add_argument("--hub-kind", default="ctf",
                   help="新建 hub 会话的 kind（--adapter hub，默认 ctf）")
    p.add_argument("--cwd", default=None, help="后端工作目录（默认当前目录）")
    p.add_argument("--title", default=None, help="顶栏标题")
    p.add_argument("--print-protocol", action="store_true", help="打印协议文档后退出")
    p.add_argument("--version", action="version", version=f"agentui {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    if argv is None:                                 # 只认「命令行没给 argv」
        raw = os.environ.pop(RELOAD_ENV, None)       # 取出即清，避免再被读到
        if raw:
            try:
                loaded = json.loads(raw)
            except (json.JSONDecodeError, ValueError):
                loaded = None
            if isinstance(loaded, list):
                argv = [str(x) for x in loaded]
    args = build_parser().parse_args(argv)
    if args.print_protocol:
        print(protocol.protocol_document())
        return 0

    if args.adapter == "cici" and not args.backend:
        print("[agentui] --adapter cici 需要配合 --backend 使用", file=sys.stderr)
        return 2

    if args.adapter == "hub":
        backend = HubBackend(
            args.hub,
            token=args.hub_token,
            session=args.session,
            kind=args.hub_kind,
            workspace=args.workspace,
        )
    elif args.backend:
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


def _reload_args(argv: list[str] | None = None) -> list[str]:
    return list(sys.argv[1:] if argv is None else argv)


def _reexec_argv(argv: list[str] | None = None) -> list[str]:
    """完整命令行（POSIX 直接可用；保留给旧测试/旧调用）。"""
    return [sys.executable, "-m", "agentui", *_reload_args(argv)]


def _reexec() -> int:
    """原地重启 TUI。

    exec 的 argv 固定为 `python -m agentui`（无空格无引号）；原参数 JSON 放环境变量
    AGENTUI_RELOAD_ARGS 传过去 —— Windows 的 os.execv 走 CRT 拼命令行，会把含空格+引号
    的参数（如 --backend "D:\\py.exe" -m cici bridge …）拆坏。
    """
    args = _reload_args()
    if args:
        os.environ[RELOAD_ENV] = json.dumps(args, ensure_ascii=False)
    else:
        os.environ.pop(RELOAD_ENV, None)
    try:
        os.execv(sys.executable, [sys.executable, "-m", "agentui"])
    except OSError as exc:
        print(f"[agentui] 重启失败（{exc}），请手动重新打开", file=sys.stderr)
        return 1
    return 0   # 不会到这（execv 替换了进程）


if __name__ == "__main__":
    raise SystemExit(main())
