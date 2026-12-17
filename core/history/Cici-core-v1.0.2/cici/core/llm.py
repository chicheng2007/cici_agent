"""LLM 后端：OpenAI 兼容客户端（零依赖）+ 离线 Mock。

宽松解析在 `parsing.py`，用量解析在 `usage.py`；这里只留「发请求」「造消息」。
"""
from __future__ import annotations

import gzip
import json
import os
import urllib.error
import urllib.request
from typing import Any, Protocol

from .parsing import (  # noqa: F401  (re-export：老代码从 llm 导入)
    loose_json,
    parse_text_calls,
    sanitize,
    tool_calls_of,
)
from .usage import USAGE_FIELD_HINTS, extract_usage  # noqa: F401

__all__ = [
    "LLMError", "LLM", "OpenAILLM", "MockLLM", "call", "answer",
    "sanitize", "tool_calls_of", "parse_text_calls", "loose_json",
    "extract_usage", "USAGE_FIELD_HINTS",
]

class LLMError(Exception):
    """模型调用失败（网络、429、5xx、超长）。内核据此决定重试。

    retryable=False 表示重试也不会好（400 参数错、401 鉴权、404 路由）——
    重试只会白等，还会把 budget.seconds 吃掉。
    """

    def __init__(self, message: str = "", *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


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
    ) -> None:
        self.base_url = (base_url or os.environ.get("CICI_BASE_URL", "https://api.deepseek.com")).rstrip("/")
        self.api_key = api_key or os.environ.get("CICI_API_KEY", "")
        self.model = model or os.environ.get("CICI_MODEL", "deepseek-flash")
        self.extra_body = extra_body or {}
        self.temperature = temperature
        self.timeout = timeout

    def chat(self, messages: list[dict], tools: list[dict]) -> dict:
        payload: dict[str, Any] = {"model": self.model, "messages": messages}
        if self.temperature is not None:
            payload["temperature"] = self.temperature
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
                raw = r.read()
                encoding = (r.headers.get("Content-Encoding") or "").lower()
        except urllib.error.HTTPError as e:
            # HTTPError 自己持有一个 response 对象：不 close 就每次报错泄漏一个连接
            try:
                body = e.read().decode("utf-8", "replace")[:800]
            finally:
                try:
                    e.close()
                except Exception:
                    pass
            # 4xx 里只有 408/409/425/429 是「等一会儿会好」；其余重试无意义
            retryable = e.code in (408, 409, 425, 429) or e.code >= 500
            raise LLMError(f"HTTP {e.code}: {body}", retryable=retryable) from e
        except Exception as e:
            # 网络层的一切：URLError / TimeoutError / ConnectionResetError /
            # http.client.IncompleteRead（Content-Length 没读满）/ OSError。
            # 一个都不能漏——内核的「重试后降级」完全建立在 LLMError 上。
            raise LLMError(f"{type(e).__name__}: {e}") from e

        if "gzip" in encoding:
            # 有些网关不看请求头就无条件 gzip：不主动解压的话下游只会得到乱码
            try:
                raw = gzip.decompress(raw)
            except Exception as e:
                raise LLMError(f"gzip 解压失败: {type(e).__name__}: {e}") from e
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise LLMError(f"响应不是 UTF-8 JSON: {type(e).__name__}: {str(e)[:200]}") from e

        # 结构逐层校验：网关返回 null / 顶层数组 / choices 为空 / message 为字符串
        # 都不是“模型说错话”，而是“这个响应读不了”
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise LLMError(f"响应结构异常: {str(data)[:300]}")
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(msg, dict):
            raise LLMError(f"响应结构异常: {str(choices[0])[:300]}")
        usage = data.get("usage")
        msg["_usage"] = usage if isinstance(usage, dict) else {}
        msg["_finish_reason"] = choices[0].get("finish_reason")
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
