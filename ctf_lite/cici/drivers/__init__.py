"""场景驱动：CTF 的判据、prompt、writeup。"""
from .ctf import (
    FLAG_RE,
    SYSTEM_PROMPT,
    annotate_tool_result,
    find_flag,
    make_check,
    system_prompt,
    write_writeup,
)

__all__ = ["make_check", "system_prompt", "write_writeup",
           "find_flag", "FLAG_RE", "SYSTEM_PROMPT", "annotate_tool_result"]
