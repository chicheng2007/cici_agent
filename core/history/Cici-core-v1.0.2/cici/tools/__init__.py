"""工具层：四个工具 + 统一的输出处理。

用法（不与 core 耦合）：

    from cici.tools import build
    specs, dispatch = build(workspace=Path("challenge"), artifacts_dir=Path("runs/r1/artifacts"))
    dispatch("exec", {"command": "ls -la"})     # -> 模型可读的字符串

模块划分：
    specs.py     四个工具的 schema（纯数据）
    files.py     read_file / write_file / list_dir
    shell.py     exec（进程组、超时、溢出即杀）
    env.py       子进程环境白名单
    output.py    输出截断 / hexdump / 落盘提示
    artifacts.py 超限输出落盘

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
from .artifacts import ArtifactSink
from .output import render
from .specs import SPECS, TOOL_NAMES

__all__ = ["build", "SPECS", "TOOL_NAMES", "files", "shell"]


def build(
    workspace: str | Path,
    artifacts_dir: str | Path | None = None,
    *,
    deny: tuple[str, ...] = files.DEFAULT_DENY,
) -> tuple[list[dict], Callable[[str, dict], str]]:
    """绑定工作区，返回 (specs, dispatch)。dispatch 永远返回字符串，不抛异常。"""
    ws = Path(workspace).resolve()
    art = Path(artifacts_dir).resolve() if artifacts_dir else ws / ".cici-artifacts"
    sink = ArtifactSink(art, ws)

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
                    art_sink=sink.dump,
                )
            if name == "read_file":
                return files.read_file(
                    str(args.get("path") or ""),
                    start_line=args.get("start_line") or 1,
                    limit=args.get("limit") or files.DEFAULT_READ_LINES,
                    workspace=ws,
                    art_sink=sink.dump,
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
                                      art_sink=sink.dump, deny=deny)
            return render(tool=str(name), call="", data=f"未知工具：{name}".encode(), exit_code=1)
        except files.PathError as e:
            return render(tool=str(name), call=str(args.get("path") or ""),
                          data=f"拒绝：{e}".encode(), exit_code=1)
        except Exception as e:  # 工具层自身出错也不往上抛（内核还有一层兜底）
            return render(tool=str(name), call="",
                          data=f"工具内部错误: {type(e).__name__}: {e}".encode(), exit_code=1)

    return list(SPECS), dispatch
