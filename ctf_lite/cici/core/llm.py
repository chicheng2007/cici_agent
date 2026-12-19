"""LLM 后端：OpenAI 兼容客户端（零依赖）+ 宽松解析 + 离线 Mock。

国模的 tool_calls 五花八门：arguments 常被 ``` 包裹、前后带解释文字、
甚至用文本假装调用。所有容错都收敛在这一层，内核只吃干净结果。
"""
from __future__ import annotations

import itertools
import json
import math
import os
import re
import threading
import urllib.error
import urllib.request
from typing import Any, Protocol


_SYNTH_SEQ = itertools.count(1)


def _synth_id(prefix: str) -> str:
    """合成调用的 id 必须全局唯一：同一次 run 里多次伪调用撞名会让配对错乱。"""
    return f"{prefix}_{next(_SYNTH_SEQ)}"


class LLMError(Exception):
    """模型调用失败（网络、429、5xx、超长）。内核据此决定重试。"""


# ---------------------------------------------------------------- 宽松解析
_FENCE = re.compile(r"^\s*```(?:json|JSON)?\s*(.*?)\s*```\s*$", re.S)
_TEXT_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
_FAKE_CALL = re.compile(
    r'\{\s*"name"\s*:\s*"([A-Za-z_][\w.-]*)"\s*,\s*"arguments"\s*:\s*(\{.*?\})\s*\}', re.S
)
_ACTION_LINE = re.compile(r"^\s*(?:Action|action|工具)\s*[:：]\s*([A-Za-z_][\w.-]*)\s*$", re.M)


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
    if not isinstance(content, str):
        content = "" if content is None else str(content)
    if not content:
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
        # 正则只能抓到第一个 } —— 参数里嵌套对象时会被截断。
        # 从 arguments 的起点用 raw_decode 完整解析，才能拿到嵌套结构。
        tail = content[m.start(2):]
        try:
            args, _end = json.JSONDecoder().raw_decode(tail)
            err = None
            raw_args = json.dumps(args, ensure_ascii=False)
        except json.JSONDecodeError as e:
            args, err, raw_args = {}, f"JSON 解析失败: {e}", tail
        found.append({"id": _synth_id("fake"), "name": m.group(1), "arguments": args,
                      "raw": raw_args, "parse_error": err, "synthetic": True})
    if found:
        return found
    # 最后一招：Action: 行 + 后面的 JSON 块
    actions = list(_ACTION_LINE.finditer(content))
    for idx, m in enumerate(actions):
        if valid_names is not None and m.group(1) not in valid_names:
            continue
        tail = content[m.end() :]
        args, err = loose_json(tail)
        found.append({"id": _synth_id("act"), "name": m.group(1), "arguments": args,
                      "raw": tail[:200], "parse_error": err, "synthetic": True})
    return found


def tool_calls_of(msg: dict, valid_names: set[str] | None = None) -> list[dict]:
    """统一出口：正规 tool_calls 全留；文本伪调用额外过滤。畸形形状跳过而不是抛。"""
    out: list[dict] = []
    raw_calls = msg.get("tool_calls")
    if not isinstance(raw_calls, list):
        raw_calls = []
    for i, c in enumerate(raw_calls):
        if not isinstance(c, dict):
            continue
        fn = c.get("function")
        if not isinstance(fn, dict):
            fn = {}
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
    content = msg.get("content")
    return parse_text_calls(content if isinstance(content, str) else "", valid_names=valid_names)


def _usage_int(value: object, field: str, anomalies: list[str]) -> int:
    """把任意 usage 字段值安全转成 int。

    provider 返回畸形值时（字符串数字、dict、list、inf、负数）不能抛——
    抛出去会让整个 run 崩在记账这一步。一律降级成 0 并记 anomaly，交给 probe 去查真实 schema。
    """
    if value is None or value == "":
        return 0
    if isinstance(value, bool):          # bool 是 int 子类，单独放行
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            anomalies.append(f"{field} 非有限数 ({value})，按 0 计")
            return 0
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0
        try:
            return int(text, 10)
        except ValueError:
            anomalies.append(f"{field} 不是十进制整数 ({value!r})，按 0 计")
            return 0
    anomalies.append(f"{field} 类型异常 ({type(value).__name__})，按 0 计")
    return 0


def extract_usage(raw: dict | None) -> dict:
    """各家 usage 字段名不同，这里统一成内核认识的形状。

    未 probe 前不能假设字段语义，一律 clamp：
      - cache_hit < 0 或 cache_hit > prompt → 视为字段错配，按 0 计（保守 = 按全价）
      - 异常记到 `anomalies`，由调用方留痕，供 probe.py 抓出真实 schema
    理由：拿错字段比没字段更贵。把“命中”误当 0 只是高估，不会击穿预算；
    把“未命中”误当全命中则会让缓存红利凭空出现，同样失真。
    """
    raw = raw or {}
    prompt = raw.get("prompt_tokens") or raw.get("input_tokens") or 0
    completion = raw.get("completion_tokens") or raw.get("output_tokens") or 0
    details = raw.get("prompt_tokens_details") or raw.get("input_tokens_details") or {}
    if not isinstance(details, dict):
        details = {}
    cache_hit = (
        raw.get("prompt_cache_hit_tokens")
        or details.get("cached_tokens")
        or raw.get("cache_hit_tokens")
        or raw.get("cached_tokens")
        or 0
    )
    rdetails = raw.get("completion_tokens_details") or {}
    if not isinstance(rdetails, dict):
        rdetails = {}
    reasoning = rdetails.get("reasoning_tokens") or raw.get("reasoning_tokens") or 0
    # DeepSeek 实测同时给 hit / miss 两个字段；有 miss 就直接用，别再拿 prompt-hit 推
    cache_miss_raw = raw.get("prompt_cache_miss_tokens") or details.get("uncached_tokens") or 0

    anomalies: list[str] = []
    prompt = _usage_int(prompt, "prompt_tokens", anomalies)
    completion = _usage_int(completion, "completion_tokens", anomalies)
    cache_hit = _usage_int(cache_hit, "cache_hit_tokens", anomalies)
    # 负数一律归零：负 token 会让预算算成负成本，比高估危险得多
    if prompt < 0:
        anomalies.append(f"prompt_tokens<0 ({prompt})")
        prompt = 0
    if completion < 0:
        anomalies.append(f"completion_tokens<0 ({completion})")
        completion = 0
    if cache_hit < 0:
        anomalies.append(f"cache_hit<0 ({cache_hit})")
        cache_hit = 0
    elif cache_hit > prompt:
        anomalies.append(f"cache_hit({cache_hit}) > prompt({prompt})，字段语义可能错配")
        cache_hit = 0

    reasoning_n = _usage_int(reasoning, "reasoning_tokens", anomalies)
    if reasoning_n < 0:
        anomalies.append(f"reasoning_tokens<0 ({reasoning_n})")
        reasoning_n = 0
    total_raw = raw.get("total_tokens")
    total_n = _usage_int(
        total_raw if total_raw is not None else (prompt + completion),
        "total_tokens", anomalies)
    if total_n < 0:
        anomalies.append(f"total_tokens<0 ({total_n})")
        total_n = 0

    miss = _usage_int(cache_miss_raw, "cache_miss_tokens", anomalies)
    if miss <= 0:
        miss = max(prompt - cache_hit, 0)

    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cache_hit_tokens": cache_hit,
        "cache_miss_tokens": miss,
        "reasoning_tokens": reasoning_n,
        "total_tokens": total_n,
        "anomalies": anomalies,
    }


#: 各家 usage 字段候选。
#: deepseek 行已于 2026-12-08 用 scripts/probe.py 实测（profile/usage_matrix.json），非猜测。
USAGE_FIELD_HINTS = {
    "deepseek": {"cache_hit": ["prompt_cache_hit_tokens", "prompt_tokens_details.cached_tokens"],
                 "cache_miss": ["prompt_cache_miss_tokens"],
                 "reasoning": ["completion_tokens_details.reasoning_tokens"]},
    "glm": {"cache_hit": ["prompt_tokens_details.cached_tokens"],
            "reasoning": ["completion_tokens_details.reasoning_tokens"]},
    "qwen": {"cache_hit": ["prompt_tokens_details.cached_tokens"],
             "reasoning": ["completion_tokens_details.reasoning_tokens"]},
    "kimi": {"cache_hit": ["prompt_tokens_details.cached_tokens", "cached_tokens"],
             "reasoning": ["reasoning_tokens"]},
    "minimax": {"cache_hit": ["cache_hit_tokens", "cached_tokens"],
                "reasoning": ["reasoning_tokens"]},
    # 百炼聚合：实测 qwen4-max / glm-5.4 / kimi-k3.1-pro 三家结构完全一致
    "bailian": {"cache_hit": ["prompt_tokens_details.cached_tokens"],
                "reasoning": ["completion_tokens_details.reasoning_tokens"]},
}


def sanitize(msg: dict, *, keep_reasoning: bool = False) -> dict:
    """进历史前的清洗：丢推理内容、丢内部字段，保留 tool_calls 结构。

    provider 可能返回畸形形状（content 是数组、tool_calls 不是 list、元素是 None），
    这里一律降级成内核认识的样子——历史写坏了，后面每一步都会 400。

    keep_reasoning=True 时把 thinking 回放进 assistant 消息的 reasoning_content
    字段（DeepSeek 形态；对齐 Pi openai-completions.ts:1240-1265）。
    只回放非空 reasoning，绝不塞进 content。
    """
    if not isinstance(msg, dict):
        return {"role": "assistant", "content": ""}
    role = msg.get("role")
    clean: dict[str, Any] = {"role": role if isinstance(role, str) else "assistant"}
    content = msg.get("content")
    if content is not None and not isinstance(content, str):
        content = str(content)          # 数组/数字一律转字符串
    raw_calls = msg.get("tool_calls")
    calls = [c for c in raw_calls if isinstance(c, dict)] if isinstance(raw_calls, list) else []
    clean["content"] = content if content is not None else (None if calls else "")
    if calls:
        clean["tool_calls"] = [
            {
                "id": c.get("id") or f"call_{i}",
                "type": "function",
                "function": {
                    "name": c["function"].get("name", "") if isinstance(c.get("function"), dict) else "",
                    "arguments": (c["function"].get("arguments") if isinstance(c.get("function"), dict) else None) or "{}",
                },
            }
            for i, c in enumerate(calls)
        ]
    if keep_reasoning:
        r = msg.get("reasoning_content") or msg.get("reasoning")
        if isinstance(r, str) and r.strip():
            clean["reasoning_content"] = r
    return clean


# ---------------------------------------------------------------- 后端
class LLM(Protocol):
    def chat(self, messages: list[dict], tools: list[dict]) -> dict: ...


class OpenAILLM:
    """OpenAI 兼容 /chat/completions。五家国模 + 百炼聚合都用这一个。"""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        extra_body: dict | None = None,
        temperature: float | None = None,
        timeout: int = 180,
        thinking: bool | None = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("CICI_BASE_URL", "https://api.deepseek.com")).rstrip("/")
        self.api_key = api_key or os.environ.get("CICI_API_KEY", "")
        self.model = model or os.environ.get("CICI_MODEL", "deepseek-flash")
        self.extra_body = extra_body or {}
        self.temperature = temperature
        self.timeout = timeout
        #: None = 不发 thinking 字段（默认，行为不变）；True = 显式开 thinking/effort。
        self.thinking = thinking
        #: 单次请求的**总时长**上限。socket timeout 只管单次 read/write，
        #: 服务端慢慢流数据时 socket 一直有活动、不会触发——实测撞过 608 秒空响应。
        self.hard_timeout = float(os.environ.get("CICI_HARD_TIMEOUT", timeout * 3))

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        """带硬超时的调用：超过 hard_timeout 直接 LLMError，由内核重试。"""
        box: dict = {}

        def _run() -> None:
            try:
                box["msg"] = self._chat_once(messages, tools)
            except BaseException as e:  # 交给主线程重新抛
                box["err"] = e

        t = threading.Thread(target=_run, daemon=True)
        t.start()
        t.join(self.hard_timeout)
        if t.is_alive():
            raise LLMError(
                f"硬超时：超过 {self.hard_timeout:.0f}s 仍未返回"
                f"（socket timeout={self.timeout}s 抓不到慢速流式响应）"
            )
        if "err" in box:
            raise box["err"]
        return box["msg"]

    def _chat_once(self, messages: list[dict], tools: list[dict]) -> dict:
        payload: dict[str, Any] = {"model": self.model, "messages": messages}
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        if self.thinking:
            payload["thinking"] = {"type": "enabled"}
            # 对齐 Pi：deepseek 默认发 reasoning_effort=high（thinkingLevelMap.high = "high"）
            eff = (os.environ.get("CICI_REASONING_EFFORT") or "high").strip()
            if eff:
                payload["reasoning_effort"] = eff
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        payload.update(self.extra_body)

        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:800]
            raise LLMError(f"HTTP {e.code}: {body}") from e
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            raise LLMError(f"{type(e).__name__}: {e}") from e

        try:
            choice = data["choices"][0]
            msg = choice["message"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"响应结构异常: {str(data)[:300]}") from e
        msg["_usage"] = data.get("usage") or {}
        msg["_finish_reason"] = (choice.get("finish_reason") or "") if isinstance(choice, dict) else ""
        return msg


class MockLLM:
    """按脚本返回预设消息，用于离线跑通内核与测试。"""

    def __init__(self, script: list[dict], usage: dict | None = None,
                 model: str = "mock-v1") -> None:
        self.script = list(script)
        self.model = model
        self.usage = usage or {"prompt_tokens": 100, "completion_tokens": 20}
        self.calls = 0
        self.seen: list[list[dict]] = []

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        self.calls += 1
        self.seen.append([dict(m) for m in messages])
        if not self.script:
            raise LLMError("mock 脚本已用尽")
        msg = dict(self.script.pop(0))
        msg["_usage"] = self.usage
        return msg


def call(name: str, arguments: dict | str, id: str = "") -> dict:
    """测试/演示用：造一条带 tool_call 的 assistant 消息。"""
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": id or f"call_{name}",
            "type": "function",
            "function": {
                "name": name,
                "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False),
            },
        }],
    }


def answer(text: str) -> dict:
    return {"role": "assistant", "content": text}
