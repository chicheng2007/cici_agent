"""四个工具的 OpenAI schema：纯数据，改这里就是改模型的工具清单。"""
from __future__ import annotations

SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "exec",
            "description": (
                "在工作区为 cwd 执行 shell 命令（宿主权限，不是沙箱）。"
                "适合跑 nmap/sqlmap/binwalk/strings/grep/python 等。"
                "读大文件原文请用 read_file，不要用 cat。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的命令"},
                    "timeout": {"type": "integer",
                                "description": "超时秒数，默认 120，上限 600"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "带行号读取工作区内的文本文件。大文件用 start_line/limit 分段读。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对工作区根目录的路径"},
                    "start_line": {"type": "integer", "description": "起始行，1 起，默认 1"},
                    "limit": {"type": "integer",
                              "description": "最多读多少行，默认 200，上限 2000"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "写入工作区内的文件，自动创建父目录。mode=w 覆盖，mode=a 追加。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "mode": {"type": "string", "enum": ["w", "a"],
                             "description": "默认 w"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "列出目录内容，标记文件/目录与大小。",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "默认 ."}},
                "required": [],
            },
        },
    },
]


TOOL_NAMES = tuple(s["function"]["name"] for s in SPECS)

__all__ = ["SPECS", "TOOL_NAMES"]
