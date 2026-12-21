"""宽松解析：把国模五花八门的输出收拾成内核认识的结构。

国模的 tool_calls 五花八门：arguments 常被 ``` 包裹、前后带解释文字、甚至用文本假装调用。
所有容错都收敛在这一层，内核只吃干净结果。这里全是纯函数，不认识 HTTP、不认识内核。
"""
from __future__ import annotations

import itertools
import json
import re
from typing import Any

_ROLES = ("system", "user", "assistant", "tool")
_SYNTH_SEQ = itertools.count(1)


def _synth_id(prefix: str) -> str:
    """合成调用的 id 必须全局唯一：同一次 run 里多次伪调用撞名会让配对错乱。"""
    return f"{prefix}_{next(_SYNTH_SEQ)}"


_FENCE = re.compile(r"^\s*```(?:json|JSON)?\s*(.*?)\s*```\s*$", re.S)


_TEXT_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)


#: 只定位「name + arguments 起点」；arguments 的完整边界交给 _scan_object 做括号平衡。
#: 用非贪婪 `\{.*?\}` 会在嵌套对象（{"a":{"b":1}}）的第一个 `}` 处截断，
#: 参数就永远解析失败 —— 工具不执行、模型反复重试。
_FAKE_CALL = re.compile(
    r'\{\s*"name"\s*:\s*"([A-Za-z_][\w.-]*)"\s*,\s*"arguments"\s*:\s*(?=\{)', re.S
)


_ACTION_LINE = re.compile(r"^\s*(?:Action|action|工具)\s*[:：]\s*([A-Za-z_][\w.-]*)\s*$", re.M)


def _scan_object(text: str, start: int) -> str | None:
    """从 text[start]（必须是 `{`）起，做带字符串感知的括号平衡扫描。"""
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def _unwrap(text: str) -> str:
    """剥掉 ``` 包裹与首尾噪声，尽量留出 JSON 本体。"""
    s = text.strip()
    m = _FENCE.match(s)
    if m:
        s = m.group(1).strip()
    if s.startswith("{") and s.endswith("}"):
        return s
    i, j = s.find("{"), s.rfind("}")
    if i != -1 and j > i:
        return s[i : j + 1]
    return s


def loose_json(raw: Any) -> tuple[dict, str | None]:
    """把模型给的 arguments 变成 dict，失败时返回 (空 dict, 错误说明)。"""
    if raw is None:
        return {}, "arguments 为空"
    if isinstance(raw, dict):
        return raw, None
    if not isinstance(raw, str):
        return {}, f"arguments 类型异常: {type(raw).__name__}"

    candidates = [raw.strip(), _unwrap(raw), _unwrap(raw).replace("'", '"')]
    err = ""
    for cand in candidates:
        if not cand:
            continue
        try:
            val = json.loads(cand)
        except json.JSONDecodeError as e:
            err = f"{e.msg} (pos {e.pos})"
            continue
        if isinstance(val, dict):
            return val, None
        err = f"JSON 顶层不是对象: {type(val).__name__}"
    return {}, f"JSON 解析失败: {err or '空内容'}"


def _is_pure_call(content: str) -> bool:
    """整条 content 就是一个调用体（没有夹带自然语言）。

    这条判断是必要的：CTF 里目标 API 常返回 {"name":..,"arguments":..}，
    模型会把它摘录进正文，若无条件当成伪调用就会死循环。
    """
    if not isinstance(content, str):
        return False   # provider 返回分段 content（list）时不能当文本处理
    s = content.strip()
    if not s:
        return False
    if re.fullmatch(r"<tool_call>.*</tool_call>", s, re.S):
        return True
    if s.startswith("{") and s.endswith("}"):
        try:
            json.loads(s)
            return True
        except json.JSONDecodeError:
            pass
    m = _FENCE.match(s)
    if m:
        inner = m.group(1).strip()
        if inner.startswith("{") and inner.endswith("}"):
            try:
                json.loads(inner)
                return True
            except json.JSONDecodeError:
                return False
    if re.fullmatch(r"(?:Action|action|工具)\s*[:：]\s*[A-Za-z_][\w.-]*\s*\n?\s*\{.*\}", s, re.S):
        return True
    return False


def parse_text_calls(
    content: str, valid_names: set[str] | None = None, require_pure: bool = True
) -> list[dict]:
    """模型没有 tool_calls 字段，而是把调用写在文本里时的兜底。

    require_pure=True 时，正文夹带的 JSON 一律不认（只认整条纯调用体）。
    valid_names 给了就只认名单内的工具名——内核仍然是盲调，这只是护栏。
    """
    if not isinstance(content, str) or not content:
        return []
    if require_pure and not _is_pure_call(content):
        return []
    found: list[dict] = []
    for m in _TEXT_CALL.finditer(content):
        obj, err = loose_json(m.group(1))
        name = obj.get("name") or obj.get("tool") or obj.get("tool_name")
        inner = obj.get("arguments", obj.get("args", obj.get("parameters", {})))
        args, err2 = loose_json(inner) if not isinstance(inner, dict) else (inner, None)
        if name and (valid_names is None or name in valid_names):
            found.append({"id": _synth_id("text"), "name": name, "arguments": args,
                          "raw": m.group(1), "parse_error": err or err2, "synthetic": True})
    if found:
        return found
    for m in _FAKE_CALL.finditer(content):
        if valid_names is not None and m.group(1) not in valid_names:
            continue
        blob = _scan_object(content, m.end()) or ""
        args, err = loose_json(blob) if blob else ({}, "arguments 不是完整 JSON 对象")
        found.append({"id": _synth_id("fake"), "name": m.group(1), "arguments": args,
                      "raw": blob, "parse_error": err, "synthetic": True})
    if found:
        return found
    # 最后一招：Action: 行 + 后面的 JSON 块
    actions = list(_ACTION_LINE.finditer(content))
    for idx, m in enumerate(actions):
        if valid_names is not None and m.group(1) not in valid_names:
            continue
        # 截止到下一个 Action 行：否则第一条的 tail 会把后面的 Action 全吞进来，
        # loose_json 取「第一个 { 到最后一个 }」→ 必然解析失败（多步 ReAct 全废）。
        end = actions[idx + 1].start() if idx + 1 < len(actions) else len(content)
        tail = content[m.end() : end]
        args, err = loose_json(tail)
        found.append({"id": _synth_id("act"), "name": m.group(1), "arguments": args,
                      "raw": tail[:200], "parse_error": err, "synthetic": True})
    return found


def tool_calls_of(msg: dict, valid_names: set[str] | None = None) -> list[dict]:
    """统一出口：正规 tool_calls 全留；文本伪调用额外过滤。"""
    out: list[dict] = []
    calls_raw = msg.get("tool_calls")
    for i, c in enumerate(calls_raw if isinstance(calls_raw, list) else []):
        fn = c.get("function") or {}
        args, err = loose_json(fn.get("arguments"))
        out.append({
            "id": c.get("id") or f"call_{i}",
            "name": fn.get("name") or "",
            "arguments": args,
            "raw": fn.get("arguments"),
            "parse_error": err,
            "synthetic": False,
        })
    if out:
        return out
    return parse_text_calls(msg.get("content") or "", valid_names=valid_names)


def _content_text(content):
    """把 provider 的分段 content（list）归并成字符串。

    多模态 provider 会回 `[{"type": "text", "text": "..."}]`；历史里留 list 会让
    `Result.answer` / `last_text` 违反 `str | None` 契约，调用方一个 re.search 就炸。
    """
    if content is None or isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "".join(parts)
    return str(content)


def sanitize(msg: dict, salt: str = "") -> dict:
    """进历史前的清洗：丢内部字段，保留 tool_calls 结构。

    [PI-ALIGN] 保留 reasoning_content 回传：Pi 每轮把 assistant 的 thinking 塞回
    历史的 reasoning_content 字段（openai-completions.js:941/988），让模型"接着想"。
    core 原版在此处丢推理 → 模型每步失忆重想。对齐 Pi 后保留该字段。
    salt：provider 没给 id 时拿来拆开「同一个 call_0」。
    """
    role = msg.get("role")
    if role not in _ROLES:
        role = "assistant"   # 非法 role 进历史 = 下一次 request 直接 400
    content = _content_text(msg.get("content"))     # 分段 content → 字符串
    calls = msg.get("tool_calls")
    if not isinstance(calls, list):
        calls = []          # 坏历史（tool_calls 不是 list）不能把清洗带走
    calls = [c for c in calls if isinstance(c, dict)]
    clean: dict[str, Any] = {"role": role}
    clean["content"] = content if content is not None else (None if calls else "")
    # [PI-ALIGN] reasoning 回传：assistant 消息把 thinking 带回历史（DeepSeek 读 reasoning_content）
    if role == "assistant":
        rc = msg.get("reasoning_content")
        if isinstance(rc, str) and rc:
            clean["reasoning_content"] = rc
    if calls:
        out_calls = []
        for i, c in enumerate(calls):
            fn = c.get("function")
            if not isinstance(fn, dict):
                fn = {}      # 坏 provider：function 是字符串/None
            out_calls.append({
                "id": c.get("id") or f"call_{salt}{i}",
                "type": "function",
                "function": {
                    "name": fn.get("name") if isinstance(fn.get("name"), str) else "",
                    "arguments": fn.get("arguments") or "{}",
                },
            })
        clean["tool_calls"] = out_calls
    return clean

__all__ = [
    "loose_json",
    "parse_text_calls",
    "tool_calls_of",
    "sanitize",
]
