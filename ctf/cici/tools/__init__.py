"""工具层：注册表 + 各工具模块。

用法（不与 core 耦合）：

    from cici.tools import build
    specs, dispatch = build(workspace=Path("challenge"),
                            artifacts_dir=Path("runs/r1/artifacts"),
                            skills=SkillBook(...))
    dispatch("exec", {"command": "ls -la"})     # -> 模型可读的字符串

结构：

    registry.py    Tool / Registry / BuildContext —— 组装机制
    shell.py       exec
    files.py       read_file / write_file / list_dir
    py_session.py  py（常驻 Python 解释器，跨平台）
    pty_session.py session_start / send / recv / close（仅 POSIX）
    skills_tool.py list_skills / use_skill
    output.py      统一渲染（截断、hexdump、artifact 路径）

加一个工具 = 写一个 `register(reg, ctx)` 的模块 + 在 build() 里加一行。

威胁模型（重要）：
    `exec` 以工作区为 cwd、**宿主进程权限**执行——不是沙箱，没有 chroot / namespace /
    权限降级。它能读整个文件系统、能联网。Cici 假定你信任这台机器、并且只跑自己
    选的题目；**不要**把它当多租户服务。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from . import evidence, files, py_session, shell
from .registry import BuildContext, Registry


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
    pty: bool = False,
    session_env: dict[str, str] | None = None,
    skills: object | None = None,
    hints: dict[str, str] | None = None,
    hint_budget: int = 2,
    mcp: object | None = None,
) -> tuple[list[dict], Callable[[str, dict], str]]:
    """绑定工作区，返回 (specs, dispatch)。dispatch 永远返回字符串，不抛异常。"""
    ws = Path(workspace).resolve()
    art = Path(artifacts_dir).resolve() if artifacts_dir else ws / ".cici-artifacts"
    art.mkdir(parents=True, exist_ok=True)
    state = {"seq": _next_seq(art)}

    def _dump(label: str, body: bytes) -> str:
        """落盘并返回**相对 workspace 的显示路径**（绝对路径会泄漏主机目录结构）。"""
        n = state["seq"]
        state["seq"] += 1
        p = art / f"{n:04d}-{label}.txt"
        p.write_bytes(body)
        try:
            return str(p.relative_to(ws))
        except ValueError:
            # artifacts 在 workspace 外：read_file 拿不回，只能 exec cat。
            return f"{p}（工作区外，用 exec: cat 读取）"

    ctx = BuildContext(
        workspace=ws,
        artifacts_dir=art,
        deny=deny,
        dump=_dump,
        extras={
            "skills": skills if getattr(skills, "skills", None) else None,
            "session_env": session_env,
            "mcp": mcp if getattr(mcp, "tools", None) else None,
        },
    )

    reg = Registry(ctx)

    # ---- 常驻工具 ----
    shell.register(reg, ctx)
    files.register(reg, ctx)
    py_session.register(reg, ctx)
    evidence.register(reg, ctx)

    # ---- 可选工具 ----
    if pty:
        from . import pty_session
        pty_session.register(reg, ctx)

    if ctx.extras.get("skills"):
        from . import skills_tool
        skills_tool.register(reg, ctx)

    if hints:
        from . import hint_tool
        hint_tool.register(reg, ctx, hints={str(k): str(v) for k, v in hints.items()},
                           budget=hint_budget)

    if ctx.extras.get("mcp"):
        from . import mcp_tool
        mcp_tool.register(reg, ctx)

    # ---- 收尾钩子 ----
    def cleanup() -> None:
        mgr = ctx.extras.get("pty_manager")
        if mgr is not None:
            mgr.close_all()
        py = ctx.extras.get("py_session")
        if py is not None:
            py.close()
        hub = ctx.extras.get("mcp")
        if hub is not None:
            hub.close_all()

    def dispatch(name: str, args: dict | None = None) -> str:
        return reg.dispatch(name, args)

    dispatch.cleanup = cleanup       # type: ignore[attr-defined]
    dispatch.registry = reg          # type: ignore[attr-defined]
    return reg.specs(), dispatch


TOOL_NAMES = ("exec", "read_file", "write_file", "list_dir")

__all__ = ["build", "TOOL_NAMES", "files", "shell"]
