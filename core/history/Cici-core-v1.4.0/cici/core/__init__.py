"""Cici 内核（core）：兼容层。

按层拆开之后的**真实位置**：

    cici.engine      循环 / 数据类 / 不变量 / 解析 / 分派 / 事件 / 用量 / 压缩策略
    cici.providers   模型客户端（OpenAI 兼容 + Mock）
    cici.storage     JSONL 写入器与读取重建

`cici.core.*` 与 `cici.core` 的老导入全部保留（转发到新位置），新代码请直接用新位置。
"""
from ..engine.events import Event
from ..engine.invariants import check_rewrite, heal_orphan_tool_calls, units_of, verify_pairing
from ..engine.kernel import Kernel
from ..engine.models import Budget, Result, Task
from ..engine.parsing import tool_calls_of
from ..engine.usage import USAGE_FIELD_HINTS, extract_usage
from ..providers.llm import LLMError, MockLLM, OpenAILLM, answer, call
from ..storage.journal import FORMAT_VERSION, FormatError, load_messages, load_state, read_events
from ..storage.record import Recorder

__all__ = [
    "Kernel", "Task", "Budget", "Result", "Event",
    "OpenAILLM", "MockLLM", "LLMError", "call", "answer",
    "Recorder", "load_messages", "load_state", "read_events",
    "FORMAT_VERSION", "FormatError",
    "tool_calls_of", "extract_usage", "USAGE_FIELD_HINTS",
    "heal_orphan_tool_calls", "verify_pairing", "units_of", "check_rewrite",
]
