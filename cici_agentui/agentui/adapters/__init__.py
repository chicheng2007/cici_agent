"""后端适配器：把具体后端的输出翻译成 protocol 规范化事件。

核心不知道这里任何一个模块的存在；接入新后端 = 新写一个适配器。
"""
from .subprocess_jsonl import SubprocessJsonlBackend
from .demo import DemoBackend
from .cici_bridge import CiciBridgeBackend
from .hub import HubBackend

__all__ = ["SubprocessJsonlBackend", "DemoBackend", "CiciBridgeBackend", "HubBackend"]
