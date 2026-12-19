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

_WSL_RULE = (
    "你在 Windows 上，但这台机器有 WSL(Ubuntu)。要跑 Linux 工具链（objdump / gdb / llvm-objdump / strings 等）"
    "就调 exec 并带参数 wsl=true —— 命令里写 Linux 路径，工作区会映射成 /mnt/<盘符>/…。"
    "注意：py 工具仍跑在 Windows 的 Python 里；需要 Linux 环境用 exec(wsl=true)。"
)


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


def system_prompt(workspace: Path, hint: str | None = None,
                  hint_scopes: list[str] | None = None,
                  has_skills: bool = False,
                  mcp_tools: list[str] | None = None,
                  tools: list[dict] | None = None,
                  model: str | None = None,
                  provider: str | None = None,
                  wsl: bool = False,
                  thinking_hint: str | None = None,
                  cwd_alias: str | None = None) -> str:
    """系统提示：分段结构（<tools>/<rules>/<model>/<cwd>），规则只来自工具自带的 guideline。

    ctf 特有：hint / hint_scopes / has_skills / mcp_tools 只有在对应能力开启时才追加。
    """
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
    if hint:
        sections.append(hint.strip())
    if hint_scopes:
        sections.append(
            "如果卡在某个具体步骤，可以调用 get_hint(scope) 查提示。"
            f"可用的 scope：{', '.join(hint_scopes)}。"
            "提示是分步线索、不是答案，用了会被记录。"
        )
    if has_skills:
        sections.append(
            "有一些现成的解题套路（技能）。开工前先 skill() 看一眼，"
            "有 when 描述匹配当前任务的，就用 skill(name) 取它的步骤照做。"
            "不匹配就别取——技能里写着具体工具名和顺序，乱用反而绕远。"
        )
    if mcp_tools:
        shown = ", ".join(mcp_tools[:8])
        more = f" 等 {len(mcp_tools)} 个" if len(mcp_tools) > 8 else ""
        sections.append(
            f"另外接了一些外部工具（名字以 mcp__ 开头）：{shown}{more}。"
            "它们背后是专门的服务，能直接用就直接用，比自己拼 shell 命令可靠。"
        )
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


def make_escape(hint_text: str, *, after_steps: int = 14, stuck_after: int = 3,
                cost_ratio: float = 0.6, max_times: int = 3, cooldown: int = 8) -> Callable[[dict], str | None]:
    """脱困钩子（自适应版）。

    - 三条信号命中之一 → 注入；两次至少隔 cooldown 步；最多 max_times 次
    - 每次文案不同（内核 _escape_texts 按文本去重）：
        【提示】… / 【第 2 次提醒：还在原地打转（还在用 py）？】… / 【第 3 次提醒（最后一次）…】
    - 行为反馈：上次提醒之后 state["last_tool"] 变了（模型换工具了）→ 认为是听进去了，静默收工
    """
    st = {"n": 0, "last": -10 ** 9, "tool": ""}

    def hook(state: dict) -> str | None:
        if st["n"] >= max_times:
            return None
        step = state.get("step", 0)
        tool = str(state.get("last_tool") or "")
        if st["n"] and st["tool"] and tool and tool != st["tool"]:
            st["n"] = max_times            # 换工具了 → 别再催
            return None
        if step - st["last"] < cooldown:
            return None
        hit = (
            state.get("stuck", 0) >= stuck_after
            or step >= after_steps
            or (state.get("budget_cost") and state.get("cost", 0) > state["budget_cost"] * cost_ratio
                and step > 8)
        )
        if not hit:
            return None
        st["n"] += 1
        st["last"] = step
        st["tool"] = tool
        who = f"（还在用 {tool}）" if (st["n"] > 1 and tool) else ""
        if st["n"] == 1:
            return f"【提示】{hint_text}"
        if st["n"] < max_times:
            return f"【第 {st['n']} 次提醒：还在原地打转{who}？】{hint_text}"
        return f"【第 {st['n']} 次提醒（最后一次）：再不变就要被记{who}】{hint_text}"

    return hook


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
