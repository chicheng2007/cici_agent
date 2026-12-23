"""工具层：注册表 + 各工具模块。

用法（不与 core 耦合）：

    from cici.tools import build
    specs, dispatch = build(workspace=Path("challenge"),
                            artifacts_dir=Path("runs/r1/artifacts"),
                            tools=["py", "elf_evidence", "skills"])
    dispatch("exec", {"command": "ls -la"})     # -> 模型可读的字符串

分层：

    基础（永远挂）      exec
    按题型启用（可选）  files（挂 read_file / write_file / list_dir）/ py / elf_evidence /
                        disasm / http / pty（session）/ skills（skill）/ hint（get_hint）/ mcp /
                        window（Computer Use，仅 Windows，build(computer_use=True) + 上层 settings 门控）
                        —— 由 challenge.yaml 的 `tools:` 决定（build(tools=[...])），
                        没写就只挂 exec。工具越少，模型选错的概率越低；
                        想保留文件三件套就写 tools: [..., files]。

结构：

    registry.py    Tool / Registry / BuildContext —— 组装机制
    shell.py       exec
    files.py       read_file / write_file / list_dir（tools 含 files 时才挂）
    py_session.py  py（常驻 Python 解释器，跨平台）
    http_tool.py   http（HTTP 请求，cookie 持久）
    pty_session.py session（action=start/send/recv/close，仅 POSIX）
    skills_tool.py skill（不带 name=列技能，带 name=取正文）
    output.py      统一渲染（截断、hexdump、artifact 路径）

加一个工具 = 写一个 `register(reg, ctx)` 的模块 + 在 build() 里加一行。

威胁模型（重要）：
    `exec` 以工作区为 cwd、**宿主进程权限**执行——不是沙箱，没有 chroot / namespace /
    权限降级。它能读整个文件系统、能联网。Cici 假定你信任这台机器、并且只跑自己
    选的题目；**不要**把它当多租户服务。
"""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, Callable, Iterable

from . import disasm, evidence, files, py_session, shell
from .registry import BuildContext, Registry

#: 基础：永远挂（对齐 Pi 的 bash——读写文件用 exec 就够）
BASE_TOOL_NAMES = ("exec",)

#: challenge.yaml `tools:` 里可写的可选开关
OPTIONAL_TOOLS = ("files", "py", "elf_evidence", "disasm", "http", "pty", "skills", "hint", "mcp")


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
    tools: Iterable[str] | None = None,
    pty: bool = False,
    session_env: dict[str, str] | None = None,
    skills: object | None = None,
    hints: dict[str, str] | None = None,
    hint_budget: int = 2,
    mcp: object | None = None,
    computer_use: bool = False,
) -> tuple[list[dict], Callable[[str, dict], str]]:
    """绑定工作区，返回 (specs, dispatch)。dispatch 永远返回字符串，不抛异常。

    tools: 可选开关列表（challenge.yaml 的 `tools:`）。基础只有 ``exec``；
           ``files``（或旧的 ``read_file`` / ``write_file`` / ``list_dir`` 任一个）
           才挂文件三件套；``py`` / ``elf_evidence`` / ``pty`` 看这个名字开，
           ``skills`` / ``hint`` / ``mcp`` 看对应对象传没传（传了才挂）。
           ``pty=True`` 是旧写法，等价于 tools 里带 ``pty``。
    computer_use: 为 True 时挂 ``window`` 工具（仅 Windows；实际授权由上层
           settings.computer_use 控制，bridge 只把 spec 放进 specs_all）。
    """
    ws = Path(workspace).resolve()
    art = Path(artifacts_dir).resolve() if artifacts_dir else ws / ".cici-artifacts"
    art.mkdir(parents=True, exist_ok=True)
    state = {"seq": _next_seq(art)}
    dump_lock = threading.Lock()   # 并行工具会同时落盘：seq 读改写要上锁

    enabled = {str(t).strip() for t in (tools or ()) if str(t).strip()}
    if pty:
        enabled.add("pty")            # 兼容旧参数

    def _dump(label: str, body: bytes) -> str:
        """落盘并返回**相对 workspace 的显示路径**（绝对路径会泄漏主机目录结构）。"""
        with dump_lock:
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

    # ---- 基础：exec 永远挂；文件三件套按需（tools 含 files 或旧名字）----
    shell.register(reg, ctx)
    if enabled & {"files", "read_file", "write_file", "list_dir"}:
        files.register(reg, ctx)

    # ---- 按题型启用（tools=[...]）----
    if "py" in enabled:
        py_session.register(reg, ctx)
    if "elf_evidence" in enabled:
        evidence.register(reg, ctx)
    if "disasm" in enabled:
        disasm.register(reg, ctx)
    if "http" in enabled:
        from . import http_tool
        http_tool.register(reg, ctx)
    if "pty" in enabled:
        from . import pty_session
        pty_session.register(reg, ctx)

    # ---- 传了对象才挂（runner 按 tools 决定传不传）----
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

    if computer_use:
        from . import window_tool
        window_tool.register(reg, ctx)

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
        h = ctx.extras.get("win_host")
        if h is not None:
            try:
                h.close()
            except Exception:
                pass

    def dispatch(name: str, args: dict | None = None) -> str:
        return reg.dispatch(name, args)

    dispatch.cleanup = cleanup       # type: ignore[attr-defined]
    dispatch.registry = reg          # type: ignore[attr-defined]
    return reg.specs(), dispatch


TOOL_NAMES = BASE_TOOL_NAMES


def tool_meta(names: Iterable[str] | None = None) -> list[dict]:
    """按工具名返回 [{name, snippet, guidelines}]（读各工具模块的 SNIPPET/GUIDELINES）。

    没传 names 就返回全部内置工具；未知名字返回空 snippet/guidelines（由 prompt 兜底）。
    """
    if names is None:
        names = ["exec", "read_file", "write_file", "list_dir",
                 "py", "elf_evidence", "disasm", "http", "session", "skill", "get_hint"]
    elif isinstance(names, str):
        names = [names]
    out: list[dict] = []
    for raw in names:
        name = str(raw)
        snippet = ""
        guidelines: list[str] = []
        if name in files.TOOL_META:
            entry = files.TOOL_META[name]
            snippet = str(entry.get("snippet") or "")
            guidelines = list(entry.get("guidelines") or [])
        else:
            mod = None
            if name == "exec":
                mod = shell
            elif name == "py":
                mod = py_session
            elif name == "disasm":
                mod = disasm
            elif name == "elf_evidence":
                mod = evidence
            elif name == "http":
                from . import http_tool as mod
            elif name in ("session", "pty", "pty_session"):
                from . import pty_session as mod
            elif name in ("skill", "skills"):
                from . import skills_tool as mod
            elif name == "get_hint":
                from . import hint_tool as mod
            elif name == "window":
                from . import window_tool as mod
            elif name.startswith("mcp__"):
                from . import mcp_tool as mod
            if mod is not None:
                snippet = str(getattr(mod, "SNIPPET", "") or "")
                guidelines = list(getattr(mod, "GUIDELINES", []) or [])
        out.append({"name": name, "snippet": snippet, "guidelines": guidelines})
    return out


__all__ = ["build", "TOOL_NAMES", "BASE_TOOL_NAMES", "OPTIONAL_TOOLS", "tool_meta",
           "files", "shell"]
