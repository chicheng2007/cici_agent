"""模型端口：引擎只认这两个名字，不认任何具体供应商。

`LLM` 是一个方法的 Protocol；`LLMError` 带 `retryable`（400 不该重试、5xx/429 该重试）。
适配器（`cici.providers.llm`）实现它们。
"""
from __future__ import annotations

from typing import Protocol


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

    # 可选：实现了 `chat_stream(messages, tools)` 的适配器可以逐 token 吐增量。
    # 内核用 `getattr` 检测，只在 `Kernel(stream=True)` 时走流式；没实现就整段返回。
    # 增量协议（我们自己的形状，不是 OpenAI 原样）：
    #   {"delta": "文本增量"}
    #   {"tool_calls": [{"index": 0, "id"?, "function": {"name"?, "arguments"?}}]}
    #   {"usage": {...}} / {"finish_reason": "..."}    # 末端可选


__all__ = ["LLM", "LLMError"]
