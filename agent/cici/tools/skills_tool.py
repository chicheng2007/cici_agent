"""技能工具：list_skills / use_skill。

正文按需返回——不塞 prompt（misc5–8 的实验证明静态提示收益为零）。
"""
from __future__ import annotations

from .registry import BuildContext, Registry, render_text

LIST_SPEC = {
    "type": "function",
    "function": {
        "name": "list_skills",
        "description": "列出可用的技能（只给名字和适用场景，不含正文）。",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}

USE_SPEC = {
    "type": "function",
    "function": {
        "name": "use_skill",
        "description": (
            "取一个技能的完整步骤。先 list_skills 看有哪些，"
            "只在当前任务确实匹配它的 when 时调用。"
        ),
        "parameters": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "技能名"}},
            "required": ["name"],
        },
    },
}


def register(reg: Registry, ctx: BuildContext) -> None:
    book = ctx.extras.get("skills")
    if not book:
        return

    reg.add("list_skills", LIST_SPEC,
            lambda _args: render_text("list_skills", book.listing()))
    reg.add("use_skill", USE_SPEC,
            lambda args: render_text("use_skill", book.get(str(args.get("name") or "")),
                                     call=str(args.get("name") or "")))
