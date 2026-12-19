"""提示工具：get_hint(scope)。

题目可以在 challenge.yaml 里给一组分类提示（hint_library），
模型卡住时按 scope 取一条。有预算（hint_budget），防止一句一句要穿。
"""
from __future__ import annotations

from .registry import BuildContext, Registry, render_text

GET_HINT_SPEC = {
    "type": "function",
    "function": {
        "name": "get_hint",
        "description": (
            "卡在某个具体步骤时查提示。scope 必须是题目提供的分类之一；"
            "提示是分步的线索、不是最终答案。调用会被记录在结果里。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "scope": {"type": "string", "description": "提示分类，如 cipher / format / key_loc"},
            },
            "required": ["scope"],
        },
    },
}


SNIPPET = "分步提示（get_hint）"
GUIDELINES: list[str] = []

def register(reg: Registry, ctx: BuildContext, *, hints: dict[str, str], budget: int = 2) -> None:
    if not hints:
        return

    used: list[str] = []

    def handler(args: dict) -> str:
        scope = str(args.get("scope") or "").strip()
        if scope not in hints:
            avail = ", ".join(sorted(hints))
            return render_text("get_hint", f"未知 scope：{scope}。可用的有：{avail}",
                               call=scope, exit_code=1)
        if len(used) >= budget:
            return render_text("get_hint", f"提示预算已用完（{budget} 次）",
                               call=scope, exit_code=1)
        used.append(scope)
        return render_text("get_hint", hints[scope], call=scope)

    reg.add("get_hint", GET_HINT_SPEC, handler)
    ctx.extras["hints_used"] = used
