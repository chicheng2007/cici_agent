"""技能工具：一个 `skill` 工具（不带 name = 列技能；带 name = 取正文）。

正文按需返回——不塞 prompt（misc5–8 的实验证明静态提示收益为零）。
"""
from __future__ import annotations

from .registry import BuildContext, Registry, render_text

SKILL_SPEC = {
    "type": "function",
    "function": {
        "name": "skill",
        "description": (
            "解题技能。不带 name：列出可用技能（只给名字和适用场景 when，不含正文）。"
            "带 name：取该技能的完整步骤 —— 只在当前任务确实匹配它的 when 时调用，"
            "不匹配就别取（技能里写着具体工具名和顺序，乱用反而绕远）。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "技能名；不传 = 列出全部技能"},
            },
            "required": [],
        },
    },
}


SNIPPET = "现成解题套路（skill）"
GUIDELINES: list[str] = []

def register(reg: Registry, ctx: BuildContext) -> None:
    book = ctx.extras.get("skills")
    if not book:
        return

    def handler(args: dict) -> str:
        try:
            book.reload()          # 技能没几个文件（毫秒级）：agent 刚写的也能立刻看到
        except Exception:
            pass
        name = str((args or {}).get("name") or "").strip()
        if not name:
            return render_text("skill", book.listing())
        return render_text("skill", book.get(name), call=name)

    reg.add("skill", SKILL_SPEC, handler)
