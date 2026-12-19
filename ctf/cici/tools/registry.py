"""工具注册表：每个工具模块自己声明 spec + handler，build() 只负责组装。

为什么要有这一层：

- `tools/__init__.py` 里原来是一长串 `if name == "exec": ... elif ...`，
  加一个新工具要改三处（spec 列表、dispatch 分支、参数传递）。
- 现在每个工具模块提供一个 `register(reg, ctx)`，加工具 = 写一个函数 + 在 build 里调一行。

    # shell.py
    def register(reg: Registry, ctx: BuildContext) -> None:
        reg.add("exec", SPEC, lambda args: run_command(...))

约定：
- `handler(args) -> str`，**永远返回字符串，不抛异常**（由 Registry 兜底）。
- spec 是 OpenAI tools 格式的 dict，名字要和注册名一致。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

Handler = Callable[[dict], str]


@dataclass
class BuildContext:
    """组装时各工具共享的东西（工作区、artifact 落盘、路径规则…）。"""

    workspace: Path
    artifacts_dir: Path
    deny: tuple[str, ...]
    #: 把长输出落盘，返回可读路径
    dump: Callable[[str, bytes], str]
    #: 其它可选能力（技能书、MCP 客户端…），模块自己按需取
    extras: dict[str, Any]


@dataclass
class Tool:
    name: str
    spec: dict
    handler: Handler


class Registry:
    """工具集合。名字重复直接报错——静默覆盖是 bug 温床。"""

    def __init__(self, ctx: BuildContext):
        self.ctx = ctx
        self._tools: dict[str, Tool] = {}
        #: 每个工具被调了几次（观测用）
        self.calls: dict[str, int] = {}

    def add(self, name: str, spec: dict, handler: Handler) -> None:
        if name in self._tools:
            raise ValueError(f"工具重名：{name}")
        declared = (spec.get("function") or {}).get("name")
        if declared != name:
            raise ValueError(f"注册名 {name} 与 spec 名 {declared} 不一致")
        self._tools[name] = Tool(name=name, spec=spec, handler=handler)

    def has(self, name: str) -> bool:
        return name in self._tools

    def specs(self) -> list[dict]:
        return [t.spec for t in self._tools.values()]

    def dispatch(self, name: str, args: dict | None = None) -> str:
        """永远返回字符串：未知工具、参数错误、handler 抛异常都在这里兜住。"""
        from .output import render

        args = args if isinstance(args, dict) else {}
        tool = self._tools.get(name)
        if tool is None:
            return render(tool=name, call="", exit_code=1,
                          data=f"未知工具：{name}".encode())
        self.calls[name] = self.calls.get(name, 0) + 1
        try:
            return tool.handler(args)
        except Exception as e:      # 工具层自身出错也不往上抛（内核还有一层兜底）
            return render(tool=name, call="", exit_code=1,
                          data=f"工具内部错误: {type(e).__name__}: {e}".encode())


def render_text(tool: str, text: str, *, call: str = "", exit_code: int = 0,
                art_sink=None) -> str:
    """小工具：按统一格式渲染一段文本。"""
    from .output import render

    return render(tool=tool, call=call, data=text.encode(), exit_code=exit_code,
                  art_sink=art_sink)
