"""工具层：默认工具包 + 可插拔的工具注册表。

用法（不与 core 耦合）：

    from cici.tools import build
    specs, dispatch = build(workspace=Path("challenge"), artifacts_dir=Path("runs/r1/artifacts"))
    dispatch("exec", {"command": "ls -la"})     # -> 模型可读的字符串

想要可插拔的工具集：

    from cici.tools import Registry, Tool, builtin_tools
    reg = Registry(builtin_tools(Path("challenge")))
    reg.register(Tool("nmap", "扫端口", {"type": "object", "properties": {}},
                      run=lambda a: "...", requires_approval=True))
    kernel = Kernel(llm, reg.dispatch, tools=reg.specs())

模块划分：
    specs.py     四个工具的 schema（纯数据）
    files.py     read_file / write_file / list_dir
    shell.py     exec（进程组、超时、溢出即杀）
    env.py       子进程环境白名单
    output.py    输出截断 / hexdump / 落盘提示
    artifacts.py 超限输出落盘
    tool.py      Tool 协议 + Registry
    builtin.py   四个内置工具 → Tool 对象

威胁模型（重要）：
    `exec` 以工作区为 cwd、**宿主进程权限**执行——不是沙箱，没有 chroot / namespace /
    权限降级。它能读整个文件系统、能联网。Cici 假定你信任这台机器、并且只跑自己
    选的题目；**不要**把它当多租户服务。`read_file` / `write_file` 的路径限制只防
    模型手滑，不防恶意代码。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from . import files, shell
from .builtin import builtin_tools
from .prompt import system_prompt, build_rules, PREAMBLE  # [PI-ALIGN]
from .specs import SPECS, TOOL_NAMES, TOOL_PROMPT  # [PI-ALIGN] TOOL_PROMPT
from .tool import Approval, Registry, Tool, ToolRun

__all__ = [
    "build", "make_registry", "Registry", "Tool", "ToolRun", "Approval",
    "builtin_tools", "SPECS", "TOOL_NAMES", "TOOL_PROMPT", "files", "shell",
    "system_prompt", "build_rules", "PREAMBLE",
]


def make_registry(
    workspace: str | Path,
    artifacts_dir: str | Path | None = None,
    *,
    deny: tuple[str, ...] = files.DEFAULT_DENY,
    approval: Approval | None = None,
) -> Registry:
    """装配一个注册表（四个内置工具 + 可选审批回调）。"""
    return Registry(builtin_tools(workspace, artifacts_dir, deny=deny), approval=approval)


def build(
    workspace: str | Path,
    artifacts_dir: str | Path | None = None,
    *,
    deny: tuple[str, ...] = files.DEFAULT_DENY,
) -> tuple[list[dict], Callable[[str, dict], str]]:
    """绑定工作区，返回 (specs, dispatch)。dispatch 永远返回字符串，不抛异常。"""
    reg = make_registry(workspace, artifacts_dir, deny=deny)
    return reg.specs(), reg.dispatch
