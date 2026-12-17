"""Cici：本地运行的 CTF agent。

模块划分：
    cici.core     内核（循环 / 模型客户端 / 记录 / 事件）—— 已实现
    cici.tools    工具层（exec / read / write / list）—— 下一步
    cici.cli      命令行入口
    cici.drivers  场景驱动（CTF 的 flag 判据、writeup）

顶层只做便利导出：`from cici import Kernel, Task, Budget` 照常可用。
"""
from .compress import Compressor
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
    "Kernel", "Task", "Budget", "Result", "Event", "Compressor",
    "OpenAILLM", "MockLLM", "LLMError", "call", "answer",
    "Recorder", "load_messages", "load_state", "read_events",
    "FORMAT_VERSION", "FormatError",
    "tool_calls_of", "extract_usage", "USAGE_FIELD_HINTS",
    "heal_orphan_tool_calls", "verify_pairing", "units_of", "check_rewrite",
]
__version__ = "1.1.0"
