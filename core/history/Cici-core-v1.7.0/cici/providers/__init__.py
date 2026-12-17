"""模型适配器：OpenAI 兼容客户端 + Mock + 注册表。

    from cici.providers import OpenAILLM, ProviderRegistry
"""
from .llm import LLM, LLMError, MockLLM, OpenAILLM, answer, call
from .registry import ProviderRegistry

__all__ = [
    "OpenAILLM", "MockLLM", "LLM", "LLMError", "call", "answer",
    "ProviderRegistry",
]
