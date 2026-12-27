"""场景驱动：通用工作区会话与 CTF 专项驱动。"""
from .ctf import (
    FLAG_RE,
    SYSTEM_PROMPT,
    annotate_tool_result,
    find_flag,
    make_check,
    make_escape,
    system_prompt,
    write_writeup,
)
from .assemble import Assemble, build_kernel, swap_llm
from .general import system_prompt as general_system_prompt

__all__ = ["make_check", "make_escape", "system_prompt", "write_writeup",
           "find_flag", "FLAG_RE", "SYSTEM_PROMPT", "annotate_tool_result",
           "Assemble", "build_kernel", "swap_llm", "general_system_prompt"]
