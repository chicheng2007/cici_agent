"""CTF driver：把「判据 / prompt / writeup」从 runner 里抽出来。

内核不知道 flag，driver 负责：
1. 判据：默认精确匹配（`--expect`），正则只作探索模式的兜底
2. system prompt：告诉模型工作区在哪、一次做一件事
3. writeup：把 JSONL 变成人可读的解题记录
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

from cici.core import Result
from cici.core.record import read_events

#: 兜底用的宽松判据。**不要**当默认——workspace 里任何文件都可能含这种串
#: （题目 README 的示例、干扰 flag），工具一读就假阳性。
FLAG_RE = re.compile(r"flag\{[0-9A-Za-z_!?@#$%^&*+\-]{4,}\}")


def _extract(tail: list[dict], expect: str | None) -> str | None:
    """唯一的「从历史里找 flag」逻辑。判据和 writeup 共用它，避免两套正则跑偏。

    有 expect 就精确匹配；没有才用严格正则兜底（占位符写法不匹配）。
    """
    for m in reversed(tail):
        c = m.get("content")
        if not isinstance(c, str):
            continue
        if expect:
            if expect in c:
                return expect
        else:
            hit = FLAG_RE.search(c)
            if hit:
                return hit.group(0)
    return None


def make_check(expect: str | None = None, expect_sha256: str | None = None):
    """返回 success 判据。

    `expect` 给了就做**精确子串匹配**——这是默认、也是唯一可靠的做法：
    判据看到的是 run_tail，**包含所有工具读入的文件内容**，
    题面/附件里出现的任何 flag 格式串都会命中宽松匹配。

    `expect_sha256` 是另一条路：题目文件里只存哈希（模型 cat 配置也拿不到明文），
    判据把提取出的 flag 算 sha256 再比。两者可同时给（任一命中即可）。
    """
    import hashlib

    def check(tail: list[dict]) -> bool:
        if expect_sha256:
            text = " ".join(str(m.get("content") or "") for m in tail)
            for m in FLAG_RE.finditer(text):
                if hashlib.sha256(m.group(0).encode()).hexdigest() == expect_sha256:
                    return True
            return expect is not None and _extract(tail, expect) is not None
        return _extract(tail, expect) is not None

    return check


SYSTEM_PROMPT = "你是 Cici，一个解题 agent。目标：找到使程序输出 flag 的输入，并实跑验证。"

_WSL_RULE = "这台机器有 WSL：要跑 objdump/gdb/llvm-objdump 就用 exec 带 wsl=true。"


def _tool_lines(specs: list[dict] | None,
                meta_by_name: dict[str, dict] | None = None) -> str:
    """工具清单：优先用工具模块自带的 snippet，没有再从 description 切第一句兜底。"""
    if not specs:
        return "- exec（外加按需挂载的工具）"
    meta_by_name = meta_by_name or {}
    lines: list[str] = []
    for spec in specs:
        fn = spec.get("function") or {}
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        snippet = str((meta_by_name.get(name) or {}).get("snippet") or "").strip()
        if snippet:
            lines.append(f"- {name}: {snippet}")
            continue
        desc = str(fn.get("description") or "").strip()
        # 只取第一句，控制在 ~70 字，太长会把 prompt 撑爆
        head = desc.split("。")[0][:70] if desc else ""
        lines.append(f"- {name}：{head}" if head else f"- {name}")
    return chr(10).join(lines)


def system_prompt(workspace: Path, *, tools: list[dict] | None = None,
                  model: str | None = None, provider: str | None = None,
                  wsl: bool = False, thinking_hint: str | None = None,
                  cwd_alias: str | None = None) -> str:
    specs = tools or []
    names: list[str] = []
    for spec in specs:
        fn = spec.get("function") if isinstance(spec, dict) else None
        name = str((fn or {}).get("name") or "").strip()
        if name:
            names.append(name)
    metas: list[dict] = []
    if names:
        from ..tools import tool_meta
        metas = tool_meta(names)
    by_name = {m["name"]: m for m in metas}
    tool_lines = _tool_lines(specs, by_name)

    guidelines: list[str] = []
    for m in metas:
        for g in m.get("guidelines") or []:
            if g and g not in guidelines:
                guidelines.append(g)

    rules: list[str] = [_WSL_RULE] if wsl else []
    for g in guidelines:
        if g not in rules:
            rules.append(g)
    th = str(thinking_hint or "").strip()
    if th and th not in rules:
        rules.append(th)          # 题目级开关：只在 yaml 给了才追加为 <rules> 最后一条

    model_name = str(model).strip() if model else "unknown"
    provider_name = str(provider).strip() if provider else "unknown"
    cwd_shown = str(cwd_alias).strip() if cwd_alias else str(workspace)
    sections = [
        SYSTEM_PROMPT,
        "<tools>\n" + tool_lines + "\n</tools>",
    ]
    if rules:
        sections.append("<rules>\n" + "\n".join(f"- {r}" for r in rules) + "\n</rules>")
    sections += [
        f"<model>\nYou are powered by the model {model_name} (provider: {provider_name}).\n</model>",
        f"<cwd>\n{cwd_shown}\n</cwd>",
    ]
    return "\n\n".join(sections) + "\n"


def _clip(text: str, n: int = 200) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n] + "…"


def find_flag(result: Result, expect: str | None = None) -> str | None:
    """从最终答复或历史里捞 flag 原文。与 make_check 共用 _extract，保证判定与展示一致。"""
    found = _extract(result.messages, expect)
    if found:
        return found
    if result.answer:
        if expect and expect in result.answer:
            return expect
        hit = FLAG_RE.search(result.answer)
        if hit:
            return hit.group(0)
        return result.answer.strip()
    return result.last_text


_TOOL_HINT_RULES = [
    (re.compile(r"Misaligned|Capstone\s+returned\s+0|capstone.*(?:Traceback|error)|import capstone", re.I),
     "【系统】capstone 反复失败 —— 别再调对齐参数：用 disasm 工具（自动在 capstone→llvm-mc→llvm-objdump 间降级）"
     "，或 llvm-mc --disassemble --triple=riscv64。"),
]


def annotate_tool_result(name: str, args: dict, result: str) -> str:
    """工具结果里出现「卡住特征」→ 尾部追加一行系统注记（写在 tool 结果里，模型必读）。
    幂等：已经有这条注记就不重复加。"""
    if not result:
        return result
    for rx, note in _TOOL_HINT_RULES:
        if rx.search(result) and note not in result:
            return result.rstrip() + "\n" + note
    return result



def write_writeup(
    run_dir: Path,
    result: Result,
    *,
    challenge: str,
    model: str,
    expect: str | None = None,
) -> Path:
    """把 transcript.jsonl 变成一份可读的解题记录。"""
    rows = read_events(run_dir / "transcript.jsonl")
    calls: list[dict] = []
    for row in rows:
        if row.get("kind") != "message":
            continue
        d = row.get("data") or {}
        if d.get("role") == "assistant":
            for c in d.get("tool_calls") or []:
                calls.append({
                    "step": row.get("step"),
                    "tool": (c.get("function") or {}).get("name"),
                    "args": (c.get("function") or {}).get("arguments"),
                    "out": None,
                })
        elif d.get("role") == "tool" and calls:
            calls[-1]["out"] = d.get("content")

    lines = [
        f"# {challenge}",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| 模型 | `{model}` |",
        f"| 结果 | `{result.reason}` |",
        f"| 步数 | {result.steps} |",
        f"| 用时 | {result.metrics.get('elapsed_s', '?')} s |",
        f"| 成本（折算） | {result.cost:.4f} 元 |",
        f"| 缓存命中率 | {result.cache_hit_rate} |",
        f"| 思考 token | {result.reasoning_tokens} |",
        "",
        "## flag",
        "",
        "```",
        find_flag(result, expect) or "(未在输出中找到)",
        "```",
        "",
        "## 过程",
        "",
    ]
    for c in calls:
        lines.append(f"### 第 {c['step']} 步 · `{c['tool']}`")
        lines.append("")
        lines.append("```text")
        lines.append(_clip(str(c.get("args") or ""), 400))
        lines.append("```")
        if c.get("out"):
            lines.append("")
            lines.append("```text")
            lines.append(_clip(str(c["out"]), 600))
            lines.append("```")
        lines.append("")

    if result.metrics:
        lines += ["## 指标", "", "```json",
                  json.dumps(result.metrics, ensure_ascii=False, indent=2), "```", ""]

    p = run_dir / "writeup.md"
    p.write_text("\n".join(lines), encoding="utf-8")
    return p
