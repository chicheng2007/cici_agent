"""内置压缩策略：长题跑到上下文装不下时，把中段压成一段摘要。

内核只提供钩子与护栏（`before_call` / `check_rewrite` / `keep_last_units` / checkpoint），
策略在外面——这就是那个默认策略：

    保留  system + 首条 user（题面与锚点，永不删）
    保留  最近 keep_last_units 个单元（近期线索 + 缓存红利）
    中段  喂给摘要模型压成一段 system 摘要，追加在末尾

它输出的一定是 `check_rewrite` 能接受的最小改写：**只删整单元 + 末尾追加一条全新 system**。
摘要失败就退化成「只删不追加」——宁可丢细节，也不能把 run 弄崩。

用法：

    comp = Compressor(summary_llm, keep_last_units=4, trigger_units=12).attach(kernel)
    kernel.run(Task(...))        # 之后每步自动判断要不要压

`summary_llm` 建议用便宜模型（压缩本身也花钱，会通过 `report_external_usage` 计入预算）。
同一个 `OpenAILLM` 也能用：摘要请求不带 tools，与主循环互不干扰。
"""
from __future__ import annotations

from typing import Any, Callable

from .core.invariants import units_of
from .core.llm import LLMError

#: 摘要请求的 system prompt。写死在这里，driver 想换就自己实现 ``before_call``。
SUMMARY_SYSTEM = (
    "你是上下文压缩器。把下面的对话片段压成一段简报，只保留："
    "当前目标、已确认的事实与证据（路径、命令输出里的关键行、flag 片段、凭据）、"
    "已经失败的尝试及原因。不要编造，不要复述过程，不要输出 Markdown 标题。"
)

#: 单个单元喂给摘要模型时的字符上限（工具输出可能很大）
MAX_UNIT_CHARS = 2000
#: 整个摘要请求的字符上限（防止压缩本身把上下文再撑爆一次）
MAX_INPUT_CHARS = 24000
#: 摘要头部带轮次：第二次压缩时新摘要必须与「上一版摘要」不同，
#: 否则 check_rewrite 会判成「复制旧单元」而整次回滚。
def summary_header(n: int) -> str:
    return f"[前情摘要 {n}] "


class Compressor:
    """`before_call` 的默认实现：头部 + 最近 K 单元 + 末尾摘要。"""

    def __init__(
        self,
        llm,
        *,
        keep_last_units: int = 4,
        trigger_units: int = 12,
        max_summary_chars: int = 2000,
        source: str = "compress",
        on_usage: Callable[[str, dict], None] | None = None,
        render_unit: Callable[[dict], str] | None = None,
    ) -> None:
        self.llm = llm
        self.keep_last_units = max(0, keep_last_units)
        self.trigger_units = max(0, trigger_units)
        self.max_summary_chars = max(64, max_summary_chars)
        self.source = source
        self.on_usage = on_usage
        self.render_unit = render_unit or _default_render
        self._n = 0          # 已压缩次数，用作摘要头部（保证每次摘要唯一）
        #: 供内核读取：消息数不超过它时不必调用（省掉每步一次的整条历史快照）
        self.trigger_msgs = self.trigger_units

    # ---------- 装配
    def attach(self, kernel) -> "Compressor":
        """挂到内核上：接管 `before_call`，并让内核的 keep_last 与服务端一致。"""
        kernel.set_before_call(self)
        kernel.keep_last_units = max(kernel.keep_last_units, self.keep_last_units)
        self.on_usage = kernel.report_external_usage
        return self

    # ---------- 钩子
    def __call__(self, msgs: list[dict]) -> list[dict]:
        # 单元数 <= 消息数：消息数都没到阈值就一定不该压，O(1) 快速路径。
        # 内核每步都会调这里（含快照 deepcopy），noop 必须便宜。
        if self.trigger_units and len(msgs) <= self.trigger_units:
            return msgs
        units = units_of(msgs)
        if self.trigger_units and len(units) <= self.trigger_units:
            return msgs                      # 不够长：原样返回（noop，缓存不丢）
        head = units[:2]
        tail = units[-self.keep_last_units:] if self.keep_last_units else []
        middle = units[len(head): len(units) - len(tail)]
        if not middle:
            return msgs

        self._n += 1
        summary = self._summarize(middle, self._n)
        out = [m for unit in head + tail for m in unit]
        if summary:
            out.append({"role": "system", "content": summary})
        return out

    # ---------- 摘要
    def _summarize(self, units: list[list[dict]], seq: int) -> str | None:
        prompt = [
            {"role": "system", "content": SUMMARY_SYSTEM},
            {"role": "user", "content": self._render(units)},
        ]
        try:
            msg = self.llm.chat(prompt, [])
        except LLMError:
            return None                      # 摘要失败：退化为「只删不追加」
        except Exception:
            return None
        usage = msg.get("_usage") if isinstance(msg, dict) else None
        if isinstance(usage, dict) and usage and self.on_usage is not None:
            try:
                self.on_usage(self.source, usage)
            except Exception:
                pass
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, str) or not content.strip():
            return None
        text = content.strip()[: self.max_summary_chars]
        return summary_header(seq) + text

    def _render(self, units: list[list[dict]]) -> str:
        parts: list[str] = []
        used = 0
        for unit in units:
            for m in unit:
                line = self.render_unit(m)
                if used + len(line) > MAX_INPUT_CHARS:
                    return "\n".join(parts) + "\n…（更早的内容已省略）"
                parts.append(line)
                used += len(line) + 1
        return "\n".join(parts)


def _default_render(m: dict) -> str:
    """把一条消息渲染成「[role] 内容」，工具调用只留名字。"""
    role = m.get("role") or "?"
    content = m.get("content")
    if content is None and m.get("tool_calls"):
        names = []
        for c in m.get("tool_calls") or []:
            if isinstance(c, dict):
                fn = c.get("function")
                if isinstance(fn, dict) and isinstance(fn.get("name"), str):
                    names.append(fn["name"])
        content = "调用: " + ", ".join(names) if names else None
    text = str(content) if content is not None else ""
    if len(text) > MAX_UNIT_CHARS:
        text = text[:MAX_UNIT_CHARS] + "…"
    return f"[{role}] {text}"


__all__ = ["Compressor", "SUMMARY_SYSTEM", "summary_header", "MAX_UNIT_CHARS", "MAX_INPUT_CHARS"]
