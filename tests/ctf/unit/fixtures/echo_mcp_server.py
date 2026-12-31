#!/usr/bin/env python3
"""一个极简的 MCP server（stdio JSON-RPC），只提供三个工具：

    echo(text)      原样返回
    add(a, b)       返回和
    env_names()     返回进程环境变量名（逗号分隔，不含值）——测 env 隔离用

用来给 cici/mcp.py 做端到端测试，不依赖任何外部包。
"""
import json
import os
import sys

TOOLS = [
    {
        "name": "echo",
        "description": "原样返回文本",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "add",
        "description": "两个数相加",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
    },
    {
        "name": "env_names",
        "description": "返回进程环境变量名",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def handle(method, params):
    if method == "initialize":
        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "echo-server", "version": "0.1.0"},
        }
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "echo":
            return {"content": [{"type": "text", "text": str(args.get("text", ""))}]}
        if name == "add":
            try:
                total = float(args.get("a", 0)) + float(args.get("b", 0))
            except (TypeError, ValueError):
                return {"content": [{"type": "text", "text": "参数不是数字"}], "isError": True}
            if total == int(total):
                total = int(total)
            return {"content": [{"type": "text", "text": str(total)}]}
        if name == "env_names":
            return {"content": [{"type": "text", "text": ",".join(sorted(os.environ))}]}
        return {"content": [{"type": "text", "text": f"未知工具 {name}"}], "isError": True}
    return None


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "id" not in msg:
            continue           # 通知，不回
        result = handle(msg.get("method"), msg.get("params") or {})
        out = {"jsonrpc": "2.0", "id": msg["id"]}
        if result is None:
            out["error"] = {"code": -32601, "message": "method not found"}
        else:
            out["result"] = result
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
