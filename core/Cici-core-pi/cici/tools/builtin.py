"""[PI-ALIGN] 内置工具包：read / bash / edit / write（对齐 Pi 默认工具集）。

schema 来自 specs.py；这里把工作区、artifact 落盘、deny 名单绑到执行函数。
list_dir 保留作探索保底。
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
    """按给定工作区造 Pi 风格工具。artifact 目录默认 `<ws>/.cici-artifacts`。"""
    ws = Path(workspace).resolve()
    art = Path(artifacts_dir).resolve() if artifacts_dir else ws / ".cici-artifacts"
    sink = ArtifactSink(art, ws)

    def bash_run(args: dict) -> str:
        return shell.run_command(
            str(args.get("command") or ""),
            workspace=ws,
            timeout=args.get("timeout") or shell.DEFAULT_TIMEOUT,
            art_sink=sink.dump,
        )

    def read_run(args: dict) -> str:
        # Pi: offset 1-indexed；core files.read_file: start_line 1-indexed
        return files.read_file(
            str(args.get("path") or ""),
            start_line=args.get("offset") or 1,
            limit=args.get("limit") or files.DEFAULT_READ_LINES,
            workspace=ws,
            art_sink=sink.dump,
            deny=deny,
        )

    def write_run(args: dict) -> str:
        return files.write_file(
            str(args.get("path") or ""),
            str(args.get("content") or ""),
            mode="w",  # Pi write = 覆盖；追加可用 edit
            workspace=ws,
            deny=deny,
        )

    def edit_run(args: dict) -> str:
        """[PI-ALIGN] edit：精确文本替换，一次调用可做多处 disjoint edits。"""
        path = str(args.get("path") or "")
        edits = args.get("edits")
        if not isinstance(edits, list) or not edits:
            return render(tool="edit", call=path, data=b"edits must be a non-empty list",
                          exit_code=1)
        try:
            target = files.resolve(ws, path, deny=deny)
        except Exception as e:
            return render(tool="edit", call=path, data=f"resolve failed: {e}".encode(), exit_code=1)
        if not target.exists():
            return render(tool="edit", call=path, data=f"文件不存在：{path}".encode(), exit_code=1)
        try:
            text = target.read_text(encoding="utf-8")
        except Exception as e:
            return render(tool="edit", call=path, data=f"read failed: {e}".encode(), exit_code=1)
        applied = 0
        failures = []
        for ed in edits:
            if not isinstance(ed, dict):
                failures.append("non-dict edit")
                continue
            old = ed.get("old")
            new = ed.get("new")
            if not isinstance(old, str) or not isinstance(new, str):
                failures.append("old/new must be strings")
                continue
            cnt = text.count(old)
            if cnt == 0:
                failures.append(f"not found: {old[:40]!r}")
                continue
            text = text.replace(old, new)
            applied += 1
        if applied:
            try:
                target.write_text(text, encoding="utf-8")
            except Exception as e:
                return render(tool="edit", call=path, data=f"write failed: {e}".encode(), exit_code=1)
        summary = f"applied {applied}/{len(edits)} edits"
        if failures:
            summary += "\n" + "\n".join(f"  - {f}" for f in failures)
        return render(tool="edit", call=path, data=summary.encode(), exit_code=0 if not failures else 1)

    def list_run(args: dict) -> str:
        return files.list_dir(str(args.get("path") or "."), workspace=ws,
                              art_sink=sink.dump, deny=deny)

    return [
        _make("bash", bash_run, requires_approval=True),
        _make("read", read_run),
        _make("edit", edit_run),
        _make("write", write_run),
        _make("list_dir", list_run),
    ]


__all__ = ["builtin_tools"]
