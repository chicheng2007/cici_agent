"""引擎层：循环、数据类、不变量、解析、用量、分派、事件、端口、压缩策略。

对外只暴露这一层的公开面；历史持久化（`Recorder` / `load_state`）由这里转发，
所以上层（runtime）不需要知道 `cici.storage` 的存在。
"""
from __future__ import annotations

from ..storage.journal import load_messages, load_state, read_events
from ..storage.jsonl import JsonlStore
from ..storage.record import Recorder
from ..storage.sqlite import SqliteStore
from ..storage.store import SessionStore
from .compress import Compressor
from .invariants import check_rewrite, heal_orphan_tool_calls, units_of, verify_pairing
from .kernel import Kernel
from .models import Budget, Result, Task, estimate_step_cost
from .ports import LLM, LLMError

__all__ = [
    "Kernel", "Budget", "Task", "Result", "Compressor", "estimate_step_cost",
    "LLM", "LLMError",
    "Recorder", "load_messages", "load_state", "read_events",
    "SessionStore", "JsonlStore", "SqliteStore",
    "check_rewrite", "heal_orphan_tool_calls", "units_of", "verify_pairing",
]
