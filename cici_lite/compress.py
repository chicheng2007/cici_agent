from __future__ import annotations
from typing import Any, Callable
from .invariants import units_of
from .llm import LLMError
SUMMARY_SYSTEM = '你是上下文压缩器。把下面的对话片段压成一段简报，只保留：当前目标、已确认的事实与证据（路径、命令输出里的关键行、flag 片段、凭据）、已经失败的尝试及原因。不要编造，不要复述过程，不要输出 Markdown 标题。'
MAX_UNIT_CHARS = 2000
MAX_INPUT_CHARS = 24000
def summary_header(n: int) -> str: return f'[前情摘要 {n}] '
class Compressor:
    def __init__(self, llm, *, keep_last_units: int=4, trigger_units: int=12, max_summary_chars: int=2000, source: str='compress', on_usage: Callable[[str, dict], None] | None=None, render_unit: Callable[[dict], str] | None=None) -> None: self.llm = llm; self.keep_last_units = max(0, keep_last_units); self.trigger_units = max(0, trigger_units); self.max_summary_chars = max(64, max_summary_chars); self.source = source; self.on_usage = on_usage; self.render_unit = render_unit or _default_render; self._n = 0; self.trigger_msgs = self.trigger_units
    def attach(self, kernel) -> 'Compressor': kernel.set_before_call(self); kernel.keep_last_units = max(kernel.keep_last_units, self.keep_last_units); self.on_usage = kernel.report_external_usage; return self
    def __call__(self, msgs: list[dict]) -> list[dict]:
        if self.trigger_units and len(msgs) <= self.trigger_units:
            return msgs
        units = units_of(msgs)
        if self.trigger_units and len(units) <= self.trigger_units:
            return msgs
        head = units[:2]
        tail = units[-self.keep_last_units:] if self.keep_last_units else []
        middle = units[len(head):len(units) - len(tail)]
        if not middle:
            return msgs
        self._n += 1
        summary = self._summarize(middle, self._n)
        out = [m for unit in head + tail for m in unit]
        if summary:
            out.append({'role': 'system', 'content': summary})
        return out
    def _summarize(self, units: list[list[dict]], seq: int) -> str | None:
        prompt = [{'role': 'system', 'content': SUMMARY_SYSTEM}, {'role': 'user', 'content': self._render(units)}]
        try:
            msg = self.llm.chat(prompt, [])
        except LLMError:
            return None
        except Exception:
            return None
        usage = msg.get('_usage') if isinstance(msg, dict) else None
        if isinstance(usage, dict) and usage and (self.on_usage is not None):
            try:
                self.on_usage(self.source, usage)
            except Exception:
                pass
        content = msg.get('content') if isinstance(msg, dict) else None
        if not isinstance(content, str) or not content.strip():
            return None
        text = content.strip()[:self.max_summary_chars]
        return summary_header(seq) + text
    def _render(self, units: list[list[dict]]) -> str:
        parts: list[str] = []
        used = 0
        for unit in units:
            for m in unit:
                line = self.render_unit(m)
                if used + len(line) > MAX_INPUT_CHARS:
                    return '\n'.join(parts) + '\n…（更早的内容已省略）'
                parts.append(line)
                used += len(line) + 1
        return '\n'.join(parts)
def _default_render(m: dict) -> str:
    role = m.get('role') or '?'
    content = m.get('content')
    if content is None and m.get('tool_calls'):
        names = []
        for c in m.get('tool_calls') or []:
            if isinstance(c, dict):
                fn = c.get('function')
                if isinstance(fn, dict) and isinstance(fn.get('name'), str):
                    names.append(fn['name'])
        content = '调用: ' + ', '.join(names) if names else None
    text = str(content) if content is not None else ''
    if len(text) > MAX_UNIT_CHARS:
        text = text[:MAX_UNIT_CHARS] + '…'
    return f'[{role}] {text}'
__all__ = ['Compressor', 'SUMMARY_SYSTEM', 'summary_header', 'MAX_UNIT_CHARS', 'MAX_INPUT_CHARS']
