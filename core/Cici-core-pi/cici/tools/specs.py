"""[PI-ALIGN] 工具 schema 对齐 Pi 1.10.0 默认工具集：read / bash / edit / write。

Pi 默认 selectedTools = ["read", "bash", "edit", "write"]（system-prompt.js:11）。
描述/snippet/guidelines 照抄 Pi 的 tool 定义，让模型看到和 Pi 一样的工具面。
保留 list_dir 作保底（Pi 用 bash ls，但 core 的 read 需要目录探索的替代）。
"""
from __future__ import annotations

SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": (
                "Execute bash commands (ls, grep, find, etc.). "
                "Runs in the workspace directory with /bin/bash. "
                "For long output, only the tail is shown (results/errors are at the end); "
                "full output is saved to a file when truncated."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The bash command to execute"},
                    "timeout": {"type": "integer",
                                "description": "Timeout in seconds (optional, default 120, max 600)"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": (
                "Read the contents of a file. Output is truncated to 2000 lines or 50KB "
                "(whichever is hit first). Use offset/limit for large files. "
                "When you need the full file, continue with offset until complete."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file to read (relative or absolute)"},
                    "offset": {"type": "integer", "description": "Line number to start reading from (1-indexed)"},
                    "limit": {"type": "integer", "description": "Maximum number of lines to read"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit",
            "description": (
                "Make precise file edits with exact text replacement, including multiple "
                "disjoint edits in one call. Use edit for targeted changes; batch changes "
                "to one file in a single call."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file to edit"},
                    "edits": {
                        "type": "array",
                        "description": "List of exact text replacements to apply",
                        "items": {
                            "type": "object",
                            "properties": {
                                "old": {"type": "string", "description": "Exact text to find and replace"},
                                "new": {"type": "string", "description": "Replacement text"},
                            },
                            "required": ["old", "new"],
                        },
                    },
                },
                "required": ["path", "edits"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": (
                "Create or overwrite files. Use write only for new files or complete rewrites."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file to write"},
                    "content": {"type": "string", "description": "Content to write"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List directory contents (fallback; bash ls also works).",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Directory path, default ."}},
                "required": [],
            },
        },
    },
]


TOOL_NAMES = tuple(s["function"]["name"] for s in SPECS)

# [PI-ALIGN] 工具在 system prompt 里的 snippet / guidelines（Pi 的 toolSystemPromptContribution）
TOOL_PROMPT = {
    "bash": {
        "snippet": "Execute bash commands (ls, grep, find, etc.)",
        "guidelines": ["Use bash for file operations like ls, rg, find"],
    },
    "read": {
        "snippet": "Read file contents",
        "guidelines": ["Use read to examine files instead of cat or sed."],
    },
    "edit": {
        "snippet": "Make precise file edits with exact text replacement, including multiple disjoint edits in one call",
        "guidelines": ["Use edit for targeted changes. Batch changes to one file in a single call."],
    },
    "write": {
        "snippet": "Create or overwrite files",
        "guidelines": ["Use write only for new files or complete rewrites."],
    },
    "list_dir": {"snippet": "List directory contents", "guidelines": []},
}

__all__ = ["SPECS", "TOOL_NAMES", "TOOL_PROMPT"]
