"""Cici：模块化的 agent 引擎。

按层分目录（单向依赖）：

    cici.engine     循环（Kernel）、数据类、历史不变量、解析、分派、事件、用量、压缩策略
    cici.providers  模型客户端（OpenAI 兼容 + Mock）
    cici.storage    JSONL 写入器与读取重建
    cici.tools      工具层（Tool 协议 + Registry + 内置 exec/read/write/list）
    cici.runtime    运行时（Session / Runtime：多轮、事件、审批、取消）

`cici.core` 是兼容层：老的 `cici.core.*` 导入全部转发到新位置。

顶层只做便利导出：`from cici import Kernel, Task, Budget` 照常可用。
"""
from .engine.compress import Compressor
from .providers import ProviderRegistry
from .runtime import Runtime, Session
from .core import (
    FORMAT_VERSION,
    USAGE_FIELD_HINTS,
    Budget,
    Event,
    FormatError,
    Kernel,
    LLMError,
    MockLLM,
    OpenAILLM,
    Recorder,
    Result,
    Task,
    answer,
    call,
    check_rewrite,
    extract_usage,
    heal_orphan_tool_calls,
    load_messages,
    load_state,
    read_events,
    tool_calls_of,
    units_of,
    verify_pairing,
)

__all__ = [
    "Kernel", "Task", "Budget", "Result", "Event", "Compressor", "Runtime", "Session", "ProviderRegistry",
    "OpenAILLM", "MockLLM", "LLMError", "call", "answer",
    "Recorder", "load_messages", "load_state", "read_events",
    "FORMAT_VERSION", "FormatError",
    "tool_calls_of", "extract_usage", "USAGE_FIELD_HINTS",
    "heal_orphan_tool_calls", "verify_pairing", "units_of", "check_rewrite",
]
__version__ = "2.0.0"
