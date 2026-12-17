"""内置工具包：exec / read_file / write_file / list_dir，包装成 `Tool` 对象。

schema 仍来自 `specs.py`（纯数据）；这里只负责把工作区、artifact 落盘、deny 名单
绑到四个执行函数上。`cici.tools.build()` 就是这个注册表的一次性装配。
"""
from __future__ import annotations

from pathlib import Path

from . import files, shell
from .artifacts import ArtifactSink
from .output import render
from .specs import SPECS
from .tool import Tool


def _spec_of(name: str) -> dict:
    for spec in SPECS:
        if spec["function"]["name"] == name:
            return spec["function"]
    raise KeyError(name)


def _make(name: str, run, *, requires_approval: bool = False,
          description: str | None = None, parameters: dict | None = None) -> Tool:
    fn = _spec_of(name)
    return Tool(
        name=name,
        description=description or fn["description"],
        parameters=parameters or fn["parameters"],
        run=run,
        requires_approval=requires_approval,
    )


def builtin_tools(
    workspace: str | Path,
    artifacts_dir: str | Path | None = None,
    *,
    deny: tuple[str, ...] = files.DEFAULT_DENY,
) -> list[Tool]:
    """按给定工作区造四个工具。artifact 目录默认是 `<ws>/.cici-artifacts`。"""
    ws = Path(workspace).resolve()
    art = Path(artifacts_dir).resolve() if artifacts_dir else ws / ".cici-artifacts"
    sink = ArtifactSink(art, ws)

    def exec_run(args: dict) -> str:
        return shell.run_command(
            str(args.get("command") or ""),
            workspace=ws,
            timeout=args.get("timeout") or shell.DEFAULT_TIMEOUT,
            art_sink=sink.dump,
        )

    def read_run(args: dict) -> str:
        return files.read_file(
            str(args.get("path") or ""),
            start_line=args.get("start_line") or 1,
            limit=args.get("limit") or files.DEFAULT_READ_LINES,
            workspace=ws,
            art_sink=sink.dump,
            deny=deny,
        )

    def write_run(args: dict) -> str:
        return files.write_file(
            str(args.get("path") or ""),
            str(args.get("content") or ""),
            mode=str(args.get("mode") or "w"),
            workspace=ws,
            deny=deny,
        )

    def list_run(args: dict) -> str:
        return files.list_dir(str(args.get("path") or "."), workspace=ws,
                              art_sink=sink.dump, deny=deny)

    return [
        _make("exec", exec_run, requires_approval=True),
        _make("read_file", read_run),
        _make("write_file", write_run),
        _make("list_dir", list_run),
    ]


__all__ = ["builtin_tools"]
