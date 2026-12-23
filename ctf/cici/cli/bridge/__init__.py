"""cici bridge 包（JSONL over stdio）：协议见 protocol.py，工具开关见 tools.py。

兼容层：旧的 `from cici.cli.bridge import bridge/_emit/_stdin_reader/_load_resume/
_ToolRuntime/_handle_setting/_snapshot/_deliverables` 与
`bridge_mod.runner/providers/assemble/compact` 全部照旧可用。
"""
from ... import providers              # cici.providers（测试 patch bridge_mod.providers.load_env）
from .. import multi, runner           # cici.cli.multi / cici.cli.runner（patch bridge_mod.runner.ROOT）
from ...drivers import assemble, compact
from . import protocol, session, tools, workspace
from .protocol import _emit, _stdin_reader
from .session import Session, bridge
from .tools import (ALL_TOOLS, SPEC_SAVE_SKILL, SPEC_UPDATE_TOOLS, TOOL_NAMES,
                    _ToolRuntime, _clean_tools, _handle_setting)
from .workspace import _deliverables, _load_resume, _snapshot

__all__ = ["bridge", "Session", "_emit", "_stdin_reader", "_load_resume", "_ToolRuntime",
           "_handle_setting", "_clean_tools", "_snapshot", "_deliverables",
           "ALL_TOOLS", "TOOL_NAMES", "SPEC_UPDATE_TOOLS", "SPEC_SAVE_SKILL",
           "protocol", "session", "tools", "workspace"]
