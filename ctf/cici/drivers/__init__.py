"""场景驱动：CTF 的判据、prompt、writeup、脱困钩子。"""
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

__all__ = ["make_check", "make_escape", "system_prompt", "write_writeup",
           "find_flag", "FLAG_RE", "SYSTEM_PROMPT", "annotate_tool_result",
           "Assemble", "build_kernel", "swap_llm"]
