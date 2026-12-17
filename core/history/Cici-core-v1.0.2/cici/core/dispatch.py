"""分派：把一次 tool_call 变成字符串结果。

两条边界：
  - 工具异常一律回填成字符串（不变量 6：异常不逃逸）
  - 参数解析失败则不执行，让模型重来（不要拿着半截参数去调工具）
"""
from __future__ import annotations

import json
from typing import Any, Callable

from .invariants import ORPHAN_TEXT


def as_tool_call(c: dict) -> dict:
    """把合成调用规范成 assistant.tool_calls 的形状。

    arguments 用**已经解析过的对象**，不用 raw：
    `<tool_call>` 的 raw 是外层 envelope、`Action:` 的 raw 带前导换行，
    直接抄会把 envelope 当成工具参数（R1 的 400 故障换个入口复发）。
    """
    args = c.get("arguments")
    raw = args if isinstance(args, str) else json.dumps(args or {}, ensure_ascii=False)
    return {"id": c["id"], "type": "function",
            "function": {"name": c["name"], "arguments": raw}}


def dispatch_tool(dispatch: Callable[[str, dict], Any], c: dict) -> str:
    """工具异常一律变成字符串回填；参数解析失败则不执行，让模型重来。"""
    if c.get("parse_error"):
        return (
            f"工具未执行：参数不是合法 JSON（{c['parse_error']}）。"
            f"请重新调用 {c['name']}，arguments 必须是单个 JSON 对象。原始参数：{str(c.get('raw'))[:400]}"
        )
    try:
        out = dispatch(c["name"], c.get("arguments") or {})
    except Exception as e:
        return f"工具执行失败: {type(e).__name__}: {e}"
    if isinstance(out, str):
        return out
    try:
        return json.dumps(out, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(out)


def sentinel(c: dict) -> dict:
    return {"role": "tool", "tool_call_id": c["id"], "name": c["name"], "content": ORPHAN_TEXT}

__all__ = [
    "as_tool_call",
    "sentinel",
    "dispatch_tool",
]
