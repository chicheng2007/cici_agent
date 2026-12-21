"""[PI-ALIGN] Pi 风格 system prompt 构造。

照抄 Pi 1.10.0 system-prompt.js 的结构：preamble + <tools> + <rules> + <model> + <cwd>。
关键差异（vs core 原版）：
- Pi 的 preamble 是"coding assistant harness"自述，不是解题策略句——不诱导过度思考。
- tools 用 snippet（一句话），rules 用 guideline（工具自带），末尾两条固定规则。
- model 段带 provider（Cici 审计发现稳定前缀对缓存命中重要）。
"""
from __future__ import annotations

from pathlib import Path

from .specs import TOOL_PROMPT, TOOL_NAMES

PREAMBLE = (
    "You are a coding assistant running inside pi, a coding agent harness. "
    "Help users inspect files, run commands, and modify code."
)


def build_rules(tool_names: list[str] | tuple[str, ...]) -> str:
    """照抄 Pi buildRules：bash 文件操作规则 + 各工具 guideline + 两条固定规则。"""
    rules: list[str] = []
    seen: set[str] = set()

    def add(rule: str) -> None:
        r = rule.strip()
        if r and r not in seen:
            seen.add(r)
            rules.append(r)

    has_bash = "bash" in tool_names
    has_grep = "grep" in tool_names
    has_find = "find" in tool_names
    has_ls = "ls" in tool_names
    if has_bash and not has_grep and not has_find and not has_ls:
        add("Use bash for file operations like ls, rg, find")

    for name in tool_names:
        for rule in TOOL_PROMPT.get(name, {}).get("guidelines", []):
            add(rule)
    add("Be concise in your responses")
    add("Show file paths clearly when working with files")
    return "\n".join(f"- {r}" for r in rules)


def system_prompt(workspace: Path | str, *, tool_names=TOOL_NAMES,
                  model: str = "deepseek-flash", provider: str = "deepseek") -> str:
    """构造 Pi 风格 system prompt。"""
    visible = [n for n in tool_names if n in TOOL_PROMPT]
    tools = "\n".join(f"- {n}: {TOOL_PROMPT[n]['snippet']}" for n in visible)
    tools_block = f"{tools}\n\nAdditional tools may be available."
    rules = build_rules(visible)
    cwd = str(workspace).replace("\\", "/")
    sections = [
        PREAMBLE,
        f"<tools>\n{tools_block}\n</tools>",
        f"<rules>\n{rules}\n</rules>",
        f"<model>\nYou are powered by the model {model} (provider: {provider}).\n</model>",
        f"<cwd>\n{cwd}\n</cwd>",
    ]
    return "\n\n".join(sections)


__all__ = ["system_prompt", "build_rules", "PREAMBLE"]
