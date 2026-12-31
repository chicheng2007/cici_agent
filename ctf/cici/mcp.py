"""MCP 客户端：把外部 MCP server 的工具接进来。

传输用 stdio + JSON-RPC 2.0（换行分隔），这是 MCP 最基础也最常见的形态。

    cici/mcp.py       ← 本文件：协议 + 进程管理
    cici/tools/mcp_tool.py  ← 包成 Cici 的工具

为什么不改 core：内核只认 `tools + dispatch`，MCP 只是又一批工具。
注册进 Registry 之后，模型调用和内置工具没有任何区别。

配置（引擎根下 `mcp_servers.yaml`，也接受同结构的 `.json`）：

    servers:
      - name: filesystem
        command: npx
        args: ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"]
        env: { DEBUG: "0" }
        enabled: true

配置里的 `env:` 是**追加**：server 子进程默认只继承 `tools/output.py` 的
`clean_env` 白名单（PATH / HOME / LANG 这类），`CICI_*` 与 API key / token 不会传进去；
确实需要密钥的 server 请在 `env:` 里显式写。

工具命名：`mcp__<server>__<tool>`——避免和 `exec`、`read_file` 这些撞名。
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .tools.output import clean_env

#: 单次请求等多久（秒）
DEFAULT_TIMEOUT = 30.0
#: 启动时 initialize 等多久
STARTUP_TIMEOUT = 20.0
#: 单条 response 最多这么大（防止 server 吐一堆东西打爆内存）
MAX_LINE = 4 * 1024 * 1024


class McpError(RuntimeError):
    pass


@dataclass
class McpServerConfig:
    name: str
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    enabled: bool = True

    @classmethod
    def from_dict(cls, raw: dict) -> "McpServerConfig | None":
        if not isinstance(raw, dict):
            return None
        name = str(raw.get("name") or "").strip()
        command = str(raw.get("command") or "").strip()
        if not name or not command:
            return None
        args = [str(a) for a in (raw.get("args") or [])]
        env = {str(k): str(v) for k, v in (raw.get("env") or {}).items()}
        return cls(name=name, command=command, args=args, env=env,
                   enabled=raw.get("enabled", True) is not False)


@dataclass
class McpTool:
    server: str
    name: str
    description: str
    schema: dict

    @property
    def full_name(self) -> str:
        """Cici 里用的工具名。"""
        safe = "".join(c if c.isalnum() or c in "_-" else "_" for c in self.name)
        return f"mcp__{self.server}__{safe}"


class McpServer:
    """一个 MCP server 进程 + JSON-RPC 通道。"""

    def __init__(self, cfg: McpServerConfig, cwd: Path | None = None):
        self.cfg = cfg
        self.cwd = cwd
        self.proc: subprocess.Popen | None = None
        self._next_id = 0
        self._lock = threading.Lock()
        self._stderr: list[str] = []
        self.server_info: dict = {}
        self.tools: list[McpTool] = []

    # -- 生命周期 -------------------------------------------------------
    def start(self) -> None:
        # 子进程 env 与 exec / py / session 共用同一套白名单（tools/output.clean_env）：
        # 只透传 PATH / HOME 这类必要变量，CICI_* 与 API key / token 一律不进。
        # server 自己需要的变量请在 mcp_servers.yaml 的 `env:` 里显式列出。
        env = clean_env(dict(os.environ))
        env.pop("CICI_FLAG", None)
        env.update(self.cfg.env)
        try:
            self.proc = subprocess.Popen(
                [self.cfg.command, *self.cfg.args],
                cwd=str(self.cwd) if self.cwd else None,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except (OSError, subprocess.SubprocessError) as e:
            raise McpError(f"起不来 {self.cfg.name}：{e}") from e

        try:
            threading.Thread(target=self._drain_stderr, args=(self.proc.stderr,), daemon=True).start()
            init = self._request("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "cici", "version": "1.0"},
            }, timeout=STARTUP_TIMEOUT)
            self.server_info = init.get("serverInfo") or {}

            # 握手完成，按协议发一条通知（不需要回复）
            self._notify("notifications/initialized", {})

            listed = self._request("tools/list", {})
            for t in listed.get("tools") or []:
                name = str(t.get("name") or "")
                if not name:
                    continue
                self.tools.append(McpTool(
                    server=self.cfg.name,
                    name=name,
                    description=str(t.get("description") or ""),
                    schema=t.get("inputSchema") or {"type": "object", "properties": {}},
                ))
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if not self.proc:
            return
        try:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    try:
                        self.proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
        except (OSError, ProcessLookupError):
            pass
        proc = self.proc
        self.proc = None
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass

    def alive(self) -> bool:
        return bool(self.proc) and self.proc.poll() is None

    # -- 调用 -----------------------------------------------------------
    def call(self, tool: str, args: dict) -> str:
        """调一个工具，返回纯文本结果（多段 content 拼起来）。"""
        result = self._request("tools/call", {"name": tool, "arguments": args})
        parts: list[str] = []
        for item in result.get("content") or []:
            kind = item.get("type")
            if kind == "text":
                parts.append(str(item.get("text") or ""))
            elif kind == "resource":
                res = item.get("resource") or {}
                parts.append(str(res.get("text") or res.get("uri") or ""))
            else:
                parts.append(f"[{kind}]")
        text = "\n".join(p for p in parts if p)
        if result.get("isError"):
            return "MCP 返回错误：" + (text or "（无内容）")
        return text or "（MCP 没有返回内容）"

    # -- 协议底层 -------------------------------------------------------
    def _drain_stderr(self, pipe) -> None:
        # 绑定启动时的管道，旧线程不会读到重启后的进程。
        try:
            for line in pipe:
                self._stderr.append(line.rstrip())
                if len(self._stderr) > 200:
                    del self._stderr[:100]
        except (OSError, ValueError):
            return  # close() 可能与读取同时发生

    def _notify(self, method: str, params: dict) -> None:
        self._write({"jsonrpc": "2.0", "method": method, "params": params})

    def _write(self, obj: dict) -> None:
        if not self.proc or not self.proc.stdin:
            raise McpError(f"{self.cfg.name} 没在跑")
        try:
            self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as e:
            raise McpError(f"{self.cfg.name} 管道断了：{e}") from e

    def _request(self, method: str, params: dict, timeout: float = DEFAULT_TIMEOUT) -> dict:
        with self._lock:
            if not self.alive():
                raise McpError(f"{self.cfg.name} 已退出"
                               + (f"：{self._stderr[-1]}" if self._stderr else ""))
            self._next_id += 1
            req_id = self._next_id
            self._write({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})

            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise McpError(f"{self.cfg.name} 超时（{method}，{timeout:.0f}s）")
                line = self._read_line(left)
                if line is None:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue        # 不是 JSON 的行（server 的日志）跳过
                if msg.get("id") != req_id:
                    continue        # 别的请求的回复 / 通知
                if "error" in msg:
                    err = msg["error"] or {}
                    raise McpError(f"MCP 错误：{err.get('message') or err}")
                return msg.get("result") or {}

    def _read_line(self, timeout: float) -> str | None:
        """读一行；超时返回 None。用 select 做超时（Windows 上 select 不支持管道，
        所以退化成阻塞读 + 调用方超时）。"""
        if not self.proc or not self.proc.stdout:
            return None
        if os.name == "nt":
            # Windows：直接阻塞读（server 不回复时只能靠外部超时）
            line = self.proc.stdout.readline(MAX_LINE)
            return line if line else None
        import select
        ready, _, _ = select.select([self.proc.stdout], [], [], max(0.05, timeout))
        if not ready:
            return None
        line = self.proc.stdout.readline(MAX_LINE)
        return line if line else None


class McpHub:
    """所有 MCP server 的集合。"""

    def __init__(self, configs: list[McpServerConfig], cwd: Path | None = None):
        self.servers: list[McpServer] = []
        self.errors: list[str] = []
        for cfg in configs:
            if not cfg.enabled:
                continue
            try:
                srv = McpServer(cfg, cwd=cwd)
                srv.start()
                self.servers.append(srv)
            except McpError as e:
                self.errors.append(str(e))

    def __bool__(self) -> bool:
        return any(s.tools for s in self.servers)

    def tools(self) -> list[McpTool]:
        return [t for s in self.servers for t in s.tools]

    def handler_for(self, tool: McpTool):
        """返回一个符合 Registry 约定的 handler。"""
        from .tools.registry import render_text

        def handler(args: dict) -> str:
            server = next((s for s in self.servers if s.cfg.name == tool.server), None)
            if server is None:
                return render_text(tool.full_name, f"没有 MCP server：{tool.server}",
                                   call=tool.name, exit_code=1)
            try:
                text = server.call(tool.name, args or {})
            except McpError as e:
                return render_text(tool.full_name, str(e), call=tool.name, exit_code=1)
            return render_text(tool.full_name, text, call=tool.name)

        return handler

    def close_all(self) -> None:
        for s in self.servers:
            s.close()
        self.servers.clear()


def load_config(path: Path | str | None) -> list[McpServerConfig]:
    """读 MCP 服务器配置：.json 用 json.loads，其余（.yaml/.yml/无后缀）用 yaml.safe_load。
    JSON 是 YAML 子集，两种写法都认；没有文件就返回空（不报错）。"""
    if not path:
        return []
    p = Path(path)
    if not p.is_file():
        return []
    try:
        text = p.read_text(encoding="utf-8")
        if p.suffix.lower() == ".json":
            raw = json.loads(text) or {}
        else:
            import yaml
            raw = yaml.safe_load(text) or {}
    except Exception:
        return []
    out: list[McpServerConfig] = []
    for item in (raw.get("servers") if isinstance(raw, dict) else None) or []:
        cfg = McpServerConfig.from_dict(item)
        if cfg:
            out.append(cfg)
    return out
