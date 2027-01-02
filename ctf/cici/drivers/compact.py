"""上下文压缩：按 token 估算触发，把较早的整单元压成结构化摘要追加到尾部。

约束（对齐 kernel.check_rewrite）：
- 头两个单元（system + 首条 user 题面）原样保留；
- 只删完整的 assistant+tool 单元，保留的尾部单元逐字节不变；
- 摘要追加在最后一条 user 消息里（不能插在中间，也不能复用旧 tool_call id）。
"""
from __future__ import annotations

import json

from ..core.context import units_of
from ..core.llm import LLMError

SUMMARY_MARKER = "【更早对话的摘要】"


def state_facts_of(kernel, step: int, cwd: str) -> dict:
    """压缩后注入给模型的宿主状态（runner / bridge / chat 共用）。"""
    k = kernel
    failed = getattr(k, "_fail_counts", {}) if k is not None else {}
    return {"step": step, "cwd": cwd,
            "solved": bool(getattr(k, "_solved", False)) if k is not None else False,
            "failed_routes": [{"tool": n, "args": a[:80], "fails": cnt}
                              for (n, a), cnt in list(failed.items())[:5]]}

_SECTIONS = (
    "## 目标\n"
    "## 约束与偏好\n"
    "## 进展\n### 已完成\n### 进行中\n### 受阻\n"
    "## 关键决策\n## 已失败路线（工具+参数摘要+次数）\n## 下一步\n## 关键上下文"
)

_INITIAL_PROMPT = (
    "请把下面「更早的对话」压缩成结构化摘要。保留精确的文件路径、函数名、命令、"
    "错误信息和 flag 线索；只输出摘要正文，不要调用工具。\n\n"
    f"输出必须使用以下固定段落：\n{_SECTIONS}\n"
)

_UPDATE_PROMPT = (
    "请把「新消息」并入「上一份摘要」：保留旧摘要里的有效信息，更新进展、关键决策、"
    "下一步与关键上下文；保留精确的文件路径、函数名、命令和错误信息。"
    "只输出合并后的摘要正文，不要调用工具。\n\n"
    f"输出必须使用以下固定段落：\n{_SECTIONS}\n"
)


def _json_chars(msgs: list[dict]) -> int:
    return sum(len(json.dumps(m, ensure_ascii=False)) for m in msgs)


def estimate_tokens(msgs: list[dict]) -> float:
    """粗略 token 估算：JSON 字符数 / 3.2。够用来决定是否压缩。"""
    return _json_chars(msgs) / 3.2


def _flatten(msgs: list[dict]) -> str:
    parts: list[str] = []
    for m in msgs:
        role = str(m.get("role") or "?")
        content = m.get("content")
        if not isinstance(content, str):
            content = "" if content is None else json.dumps(content, ensure_ascii=False)
        calls = m.get("tool_calls")
        if isinstance(calls, list) and calls:
            brief = []
            for c in calls:
                if not isinstance(c, dict):
                    continue
                fn = c.get("function") if isinstance(c.get("function"), dict) else {}
                name = fn.get("name") or "?"
                args = str(fn.get("arguments") or "")[:300]
                brief.append(f"{name}({args})")
            if brief:
                content = (content + " " if content else "") + "[tool_calls: " + "; ".join(brief) + "]"
        if role == "tool":
            content = content[:800]
        else:
            content = content[:2000]
        parts.append(f"{role}: {content}")
    return "\n".join(parts)


_FILE_KEYS = ("path", "file", "filename", "target", "dest", "out")
_LEDGER_HEADER = "## 触碰过的文件"


def _paths_from_args(args) -> list[str]:
    """从工具调用的 arguments（dict 或 JSON 字符串）里抠出 path/file 类参数（去重、限长）。"""
    out: list[str] = []
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except (ValueError, TypeError):
            return out
    if not isinstance(args, dict):
        return out
    for k in _FILE_KEYS:
        v = args.get(k)
        if isinstance(v, str) and v.strip():
            out.append(v.strip()[:160])
    return out


def touched_files(old_msgs: list[dict], prev_summary: str = "", *, limit: int = 20) -> list[str]:
    """文件账本（#22）：被压单元里的 tool_calls 参数 + 上一份摘要的 `## 触碰过的文件`（继承、去重、截 20）。"""
    seen: list[str] = []

    def add(p: str) -> None:
        if p and p not in seen and len(seen) < limit:
            seen.append(p)

    if isinstance(prev_summary, str) and _LEDGER_HEADER in prev_summary:
        tail = prev_summary.split(_LEDGER_HEADER, 1)[1]
        for line in tail.splitlines():
            line = line.strip()
            if line.startswith(("- ", "* ")):
                add(line[2:].strip())
            elif line.startswith("##"):
                break
    for m in old_msgs or []:
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        for tc in m.get("tool_calls") or []:
            fn = (tc.get("function") or {}) if isinstance(tc, dict) else {}
            for p in _paths_from_args(fn.get("arguments")):
                add(p)
    return seen


class Compactor:
    """before_call 钩子：超阈值时返回压缩后的新历史，否则原样返回同一个 list。"""

    def __init__(self, llm, *, context_tokens: int = 128_000,
                 reserve: int = 16_384, keep_recent: int = 20_000,
                 general_chat: bool = False) -> None:
        self.llm = llm
        self.general_chat = general_chat
        self.context_tokens = context_tokens
        self.reserve = reserve
        self.keep_recent = keep_recent
        #: runner 建完 kernel 后赋 kernel.report_external_usage
        self.on_usage = None
        #: (len(msgs), 估算 token) 增量缓存；msgs 只在尾部追加
        self._est = (0, 0.0)
        self._chars = (0, 0)
        #: 可选事件回调（assemble 接 kernel._emit）：压缩被拒时发 compact_rejected
        self.on_event = None

    def _reject(self, reason: str) -> list[dict]:
        cb = self.on_event
        if cb is not None:
            try:
                cb("compact_rejected", 0, reason=reason)
            except Exception:
                pass
        return self._last_msgs if hasattr(self, "_last_msgs") else []
    def __call__(self, msgs: list[dict]) -> list[dict]:
        self._last_msgs = msgs
        if not msgs:
            return msgs
        cached_n, _cached_est = self._est
        cached_chars_n, cached_chars = self._chars
        if len(msgs) >= cached_n and cached_chars_n == cached_n:
            chars = cached_chars + _json_chars(msgs[cached_n:])   # 只算新追加的尾巴
        else:
            chars = _json_chars(msgs)                            # 被压缩过 → 重算
        est = chars / 3.2
        self._est = (len(msgs), est)
        self._chars = (len(msgs), chars)
        if est <= self.context_tokens - self.reserve:
            return msgs

        units = units_of(msgs)
        if len(units) <= 2:
            return msgs

        # 从尾部往前累加，保留至少 keep_recent 的最近单元
        total = 0.0
        k = len(units)
        for i in range(len(units) - 1, -1, -1):
            total += estimate_tokens(units[i])
            k = i
            if total >= self.keep_recent:
                break

        protected = min(2, len(units))
        head_count = sum(len(u) for u in units[:protected])
        k = max(k, protected)
        cut = sum(len(u) for u in units[:k])
        if cut <= head_count or cut >= len(msgs):
            return msgs

        old_msgs = msgs[head_count:cut]
        if not old_msgs:
            return msgs

        prev_summary = ""
        for m in msgs:
            if (isinstance(m, dict) and m.get("role") == "user"
                    and isinstance(m.get("content"), str)
                    and SUMMARY_MARKER in m["content"]):
                prev_summary = m["content"]

        transcript = _flatten(old_msgs)
        if self.general_chat:
            from .general import SUMMARY_PROMPT
            prompt = SUMMARY_PROMPT
        else:
            prompt = _UPDATE_PROMPT if prev_summary else _INITIAL_PROMPT
        if prev_summary:
            prompt += f"\n【上一份摘要】\n{prev_summary}\n"
        prompt += f"\n【{'新消息' if prev_summary else '更早的对话'}】\n{transcript}\n"

        try:
            resp = self.llm.chat(
                [
                    {"role": "system", "content": "你是对话压缩器。只输出摘要正文，不要调用工具。"},
                    {"role": "user", "content": prompt},
                ],
                tools=[],
            )
        except LLMError:
            return msgs
        except Exception:
            return msgs

        if not isinstance(resp, dict):
            return msgs
        usage = resp.get("_usage")
        if usage and self.on_usage is not None:
            try:
                self.on_usage("compact", usage)
            except Exception:
                pass
        if resp.get("_finish_reason") == "length" or resp.get("finish_reason") == "length":
            return self._reject("finish_reason=length")
        if resp.get("tool_calls") or resp.get("tool_call"):
            return self._reject("summary has tool_calls")
        content = resp.get("content")
        if not isinstance(content, str) or not content.strip():
            return self._reject("empty summary")

        summary = content.strip()
        files = touched_files(old_msgs, prev_summary)
        if files:
            summary += "\n\n## 触碰过的文件\n" + "\n".join(f"- {f}" for f in files)
        new_msgs = list(msgs[:head_count] + msgs[cut:])
        new_msgs.append({"role": "user", "content": f"{SUMMARY_MARKER}\n{summary}"})
        new_chars = _json_chars(new_msgs)
        self._est = (len(new_msgs), new_chars / 3.2)
        self._chars = (len(new_msgs), new_chars)
        return new_msgs
