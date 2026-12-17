"""工具协议与注册表：把「四个写死的工具」变成「任意工具包」。

内核只认两样东西：`tools=[schema]` 和 `dispatch(name, args) -> str`。
这层就是这两样的可插拔实现：

    reg = Registry([Tool("look", "看一眼", {"type": "object"}, run=look)])
    kernel = Kernel(llm, reg.dispatch, tools=reg.specs())

三条边界：
  - `dispatch` 永远返回字符串、永远不抛（异常回填给模型）；
  - `specs()` 只列启用中的工具（禁用 = 模型看不见）；
  - `requires_approval` 只是标记，真正的审批回调由上层（runtime / 前端）注入。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from .output import render

#: 工具执行函数的形状：参数已经解析成 dict，返回给模型看的字符串
ToolRun = Callable[[dict[str, Any]], str]
#: 审批回调：返回 False 就拒绝执行（不调用 run）
Approval = Callable[["Tool", dict[str, Any]], bool]


@dataclass
class Tool:
    """一个工具 = 名字 + 描述 + JSON schema + 执行函数 + 两条策略位。"""

    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    run: ToolRun = field(default=lambda args: "")
    requires_approval: bool = False
    enabled: bool = True

    def spec(self) -> dict:
        """OpenAI 的 function schema。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters or {"type": "object", "properties": {}},
            },
        }


class Registry:
    """工具集合：注册、启停、转 schema、分派。"""

    def __init__(self, tools: Iterable[Tool] = (), *,
                 approval: Approval | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        self.approval = approval
        for tool in tools:
            self.register(tool)

    # ---------- 注册
    def register(self, tool: Tool, *, replace: bool = False) -> "Registry":
        if not isinstance(tool, Tool):
            raise TypeError(f"只能注册 Tool，收到 {type(tool).__name__}")
        if not tool.name:
            raise ValueError("工具必须有 name")
        if tool.name in self._tools and not replace:
            raise ValueError(f"工具已存在：{tool.name}（要覆盖用 replace=True）")
        self._tools[tool.name] = tool
        return self

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)

    def enable(self, name: str, on: bool = True) -> None:
        tool = self._tools.get(name)
        if tool is not None:
            tool.enabled = bool(on)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._tools)

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)

    # ---------- 给内核的两个面
    def specs(self, enabled_only: bool = True) -> list[dict]:
        return [t.spec() for t in self._tools.values() if t.enabled or not enabled_only]

    def dispatch(self, name: str, args: dict[str, Any] | None = None) -> str:
        """永远返回字符串，永远不抛异常。"""
        tool = self._tools.get(str(name))
        if tool is None or not tool.enabled:
            return render(tool=str(name), call="", exit_code=1,
                          data=f"未知工具：{name}".encode())
        if not isinstance(args, dict):
            return render(tool=str(name), call="", exit_code=1,
                          data="参数必须是 JSON 对象".encode())
        if tool.requires_approval and self.approval is not None:
            try:
                allowed = bool(self.approval(tool, args))
            except Exception:
                allowed = False
            if not allowed:
                return f"用户拒绝执行 {name}（未批准）"
        try:
            out = tool.run(args)
        except Exception as e:
            return f"工具执行失败: {type(e).__name__}: {e}"
        if isinstance(out, str):
            return out
        try:
            return json.dumps(out, ensure_ascii=False)
        except (TypeError, ValueError):
            return str(out)


__all__ = ["Tool", "Registry", "ToolRun", "Approval"]
