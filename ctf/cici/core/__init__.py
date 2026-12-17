"""Cici 内核（core）：循环、模型客户端、记录、事件。

内核只做四件事：维护历史、调模型、分派、判断停。
它不知道任何具体工具，不知道 CTF，不知道 flag —— 那些在 cici/tools 与 cici/drivers。
"""
from .events import Event
from .kernel import (
    Budget,
    Kernel,
    Result,
    Task,
    check_rewrite,
    heal_orphan_tool_calls,
    units_of,
    verify_pairing,
)
from .llm import (
    USAGE_FIELD_HINTS,
    LLMError,
    MockLLM,
    OpenAILLM,
    answer,
    call,
    extract_usage,
    loose_json,
    parse_text_calls,
    sanitize,
    tool_calls_of,
)
from .record import (
    FORMAT_VERSION,
    FormatError,
    Recorder,
    load_messages,
    load_meta,
    load_state,
    read_events,
)

__all__ = [
    "Kernel", "Task", "Budget", "Result", "Event",
    "OpenAILLM", "MockLLM", "LLMError", "call", "answer",
    "Recorder", "load_messages", "load_state", "read_events",
    "FORMAT_VERSION", "FormatError",
    "tool_calls_of", "extract_usage", "USAGE_FIELD_HINTS",
    "loose_json", "parse_text_calls", "sanitize", "load_meta",
    "heal_orphan_tool_calls", "verify_pairing", "units_of", "check_rewrite",
]
