"""工具层：四个工具 + 统一的输出处理。

用法（不与 core 耦合）：

    from cici.tools import build
    specs, dispatch = build(workspace=Path("challenge"), artifacts_dir=Path("runs/r1/artifacts"))
    dispatch("exec", {"command": "ls -la"})     # -> 模型可读的字符串

威胁模型（重要）：
    `exec` 以工作区为 cwd、**宿主进程权限**执行——不是沙箱，没有 chroot / namespace /
    权限降级。它能读整个文件系统、能联网。Cici 假定你信任这台机器、并且只跑自己
    选的题目；**不要**把它当多租户服务。`read_file` / `write_file` 的路径限制只防
    模型手滑，不防恶意代码。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from . import files, shell
from .output import render

SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "exec",
            "description": (
                "在工作区为 cwd 执行 shell 命令（宿主权限，不是沙箱）。"
                "适合跑 nmap/sqlmap/binwalk/strings/grep/python 等。"
                "读大文件原文请用 read_file，不要用 cat。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的命令"},
                    "timeout": {"type": "integer",
                                "description": "超时秒数，默认 120，上限 600"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "带行号读取工作区内的文本文件。大文件用 start_line/limit 分段读。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对工作区根目录的路径"},
                    "start_line": {"type": "integer", "description": "起始行，1 起，默认 1"},
                    "limit": {"type": "integer",
                              "description": "最多读多少行，默认 200，上限 2000"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "写入工作区内的文件，自动创建父目录。mode=w 覆盖，mode=a 追加。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "mode": {"type": "string", "enum": ["w", "a"],
                             "description": "默认 w"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "列出目录内容，标记文件/目录与大小。",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "默认 ."}},
                "required": [],
            },
        },
    },
]


def _next_seq(artifacts_dir: Path) -> int:
    """从已有 artifact 续号：同一个 workspace 第二次 build 不覆盖旧文件。"""
    best = 0
    if artifacts_dir.exists():
        for f in artifacts_dir.iterdir():
            m = re.match(r"^(\d+)-", f.name)
            if m:
                best = max(best, int(m.group(1)))
    return best + 1


def build(
    workspace: str | Path,
    artifacts_dir: str | Path | None = None,
    *,
    deny: tuple[str, ...] = files.DEFAULT_DENY,
) -> tuple[list[dict], Callable[[str, dict], str]]:
    """绑定工作区，返回 (specs, dispatch)。dispatch 永远返回字符串，不抛异常。"""
    ws = Path(workspace).resolve()
    art = Path(artifacts_dir).resolve() if artifacts_dir else ws / ".cici-artifacts"
    state = {"seq": _next_seq(art)}

    def _dump(label: str, body: bytes) -> str:
        """落盘并返回**相对 workspace 的显示路径**（绝对路径会泄漏主机目录结构）。"""
        art.mkdir(parents=True, exist_ok=True)
        # 序号在内存里，两个 build() 绑同一个 artifacts_dir 时会从同一个号起跑 →
        # 后写的覆盖先写的。落地前再探一次盘。
        n = state["seq"]
        p = art / f"{n:04d}-{label}.txt"
        while p.exists():
            n += 1
            p = art / f"{n:04d}-{label}.txt"
        state["seq"] = n + 1
        p.write_bytes(body)
        try:
            return str(p.relative_to(ws))
        except ValueError:
            # artifacts 在 workspace 外：read_file 拿不回，只能 exec cat。
            # 与其拼一个不可达的伪相对路径，不如说清楚怎么读。
            return f"{p}（工作区外，用 exec: cat 读取）"

    def dispatch(name: str, args: dict[str, Any] | None = None) -> str:
        args = args or {}
        if not isinstance(args, dict):
            return render(tool=str(name), call="", data="参数必须是 JSON 对象".encode(), exit_code=1)
        try:
            if name == "exec":
                return shell.run_command(
                    str(args.get("command") or ""),
                    workspace=ws,
                    timeout=args.get("timeout") or shell.DEFAULT_TIMEOUT,
                    art_sink=_dump,
                )
            if name == "read_file":
                return files.read_file(
                    str(args.get("path") or ""),
                    start_line=args.get("start_line") or 1,
                    limit=args.get("limit") or files.DEFAULT_READ_LINES,
                    workspace=ws,
                    art_sink=_dump,
                    deny=deny,
                )
            if name == "write_file":
                return files.write_file(
                    str(args.get("path") or ""),
                    str(args.get("content") or ""),
                    mode=str(args.get("mode") or "w"),
                    workspace=ws,
                    deny=deny,
                )
            if name == "list_dir":
                return files.list_dir(str(args.get("path") or "."), workspace=ws,
                                      art_sink=_dump, deny=deny)
            return render(tool=str(name), call="", data=f"未知工具：{name}".encode(), exit_code=1)
        except files.PathError as e:
            return render(tool=str(name), call=str(args.get("path") or ""),
                          data=f"拒绝：{e}".encode(), exit_code=1)
        except Exception as e:  # 工具层自身出错也不往上抛（内核还有一层兜底）
            return render(tool=str(name), call="",
                          data=f"工具内部错误: {type(e).__name__}: {e}".encode(), exit_code=1)

    return list(SPECS), dispatch


TOOL_NAMES = tuple(s["function"]["name"] for s in SPECS)

__all__ = ["build", "SPECS", "TOOL_NAMES", "files", "shell"]
