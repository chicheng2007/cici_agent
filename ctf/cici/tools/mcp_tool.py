"""MCP 工具：把外部 server 的工具挂进注册表。

工具名统一 `mcp__<server>__<tool>`，和内置工具不会撞。
"""
from __future__ import annotations

from .registry import BuildContext, Registry, render_text

SNIPPET = "外部 MCP 工具（名字以 mcp__ 开头）"
GUIDELINES = ["mcp__ 工具可直接用。"]


def register(reg: Registry, ctx: BuildContext) -> None:
    hub = ctx.extras.get("mcp")
    if not hub:
        return

    for tool in hub.tools():
        spec = {
            "type": "function",
            "function": {
                "name": tool.full_name,
                "description": (tool.description or f"MCP 工具 {tool.name}（来自 {tool.server}）")[:900],
                "parameters": tool.schema or {"type": "object", "properties": {}},
            },
        }
        reg.add(tool.full_name, spec, hub.handler_for(tool))

    # server 起不来也要让人看见（不然模型以为没有这些工具）
    for err in getattr(hub, "errors", []):
        ctx.extras.setdefault("mcp_errors", []).append(err)


def describe(hub) -> str:
    """给 list_mcp_tools 之类用（将来加）。"""
    if not hub:
        return "（没有接 MCP server）"
    lines = []
    for s in hub.servers:
        info = s.server_info or {}
        lines.append(f"- {s.cfg.name}: {info.get('name') or '?'} "
                     f"v{info.get('version') or '?'} · {len(s.tools)} 个工具")
    for err in getattr(hub, "errors", []):
        lines.append(f"- ✗ {err}")
    return "\n".join(lines) or "（没有可用的 MCP 工具）"
