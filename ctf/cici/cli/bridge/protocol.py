"""cici bridge：给桌面端做 JSONL over stdio 的桥。

协议（每行一个 JSON）：

    stdin  <- {"type":"user","text":"帮我看看 data.csv"}
    stdin  <- {"type":"exit"}
    stdin  <- {"type":"cancel"}      → kernel.request_stop()：软停当前回合（当前步收尾后
                                       内核 reason="interrupted"，桥发 finished 并退出）
    stdin  <- {"type":"budget","steps":60}  → 运行时改预算（字段可省：steps/cost/seconds/tokens；
                                            0/null = 不限）；下一步生效（不打断当前步）
    stdin  <- {"type":"multi","n":3}   → 设多 solver 并行（N>=2 启用；0/1 关，默认关）；
                                          multi 模式每条用户消息独立 fan-out，不保留跨轮对话记忆
    stdin  <- {"type":"setting","key":"self_tools","on":true} → 开关「Agent 自己改工具」（挂/撤 update_tools）
    stdin  <- {"type":"tools","list":["py","disasm"]} → 替换当前单 agent 会话的工具集
    stdin  <- {"type":"model","name":"qwen4-max"} → 运行中切换当前会话模型（缺 key 时 status 报错不改；
                                          同 provider 只改 llm.model；换 provider 重建 llm 并更新 kernel.llm）
    stdin  <- {"type":"mcp"} → 查询 MCP 状态（回一条 status：配置文件 / server / 工具 / 是否已挂出 / 错误）
    stdin  <- {"type":"team","action":"spawn","role":"recon","task":"…"}   → 派队友（回 status：已派出 / 结果）
    stdin  <- {"type":"team","action":"status"} | {"type":"team","action":"off"}
    stdin  <- {"type":"ctf","on":true|false} → 切换 CTF 模式（CTF 提示词 + 工具 py/elf_evidence/skills；
                                          回一条 status；默认通用模式）
    stdin  <- {"type":"resume","tag":"chat-…"} → 切到 runs/<tag> 续跑（tag 是 runs/ 下目录名，不带路径）；
                                          被切走的会话不 emit finished，改发 loaded status。
                                          /resume <tag> = 用那条历史接着跑（kernel.resume 会立刻调
                                          一次模型，同 CLI cici resume）；想只看历史在 TUI 外看
                                          transcript / cici resume
    stdout -> {"kind":"ready","run":"chat-20261209-150000","workspace":"...","model":"...",
               "engine":"cici","engine_version":"0.40.0",
               "settings":{"self_tools":false},"tools":["files","py"]}
    stdout -> {"kind":"tools","data":{"tools":["py","disasm"]}}
    stdout -> {"kind":"tool_start","step":1,"data":{...}}
    stdout -> {"kind":"assistant","step":1,"data":{"content":"..."}}
    stdout -> {"kind":"awaiting_input","step":1,"data":{...}}
    stdout -> {"kind":"done","data":{"reason":"answer"}}        ← 内核发的
    stdout -> {"kind":"finished","data":{...steps,cost,usage}}     ← 桥发的汇总

cancel 语义：软停。正在跑的模型调用/工具会跑完当前这一步 → done(reason="interrupted")
→ finished → 进程退出；本次 bridge 会话随之结束（要继续聊需重连新会话）。
「中断后保持会话」需要内核的 turn 级中断原语，留二期。

为什么单独做一个命令：桌面端（Rust）只需要「spawn + 逐行读写」，
不用解析终端里的自然语言输出，也不用 PTY。

    python3 -m cici bridge --workdir ./work --model deepseek-flash [--multi 3]

--workdir 是模板目录：默认每次会话把模板拷到 runs/<tag>/workspace 作为本次工作区
（会话内多轮共用，模型写的脚本下一轮仍在；--in-place 回到直接在 --workdir 里干活的旧行为）。
multi 模式：每条用户消息 = 一次独立 multi 跑（每个 solver 再拿一份 workspace 拷贝
runs/<tag>-m{k}-s{i}/workspace），无跨轮对话记忆；要连续对话用 TUI /multi off。
"""
from __future__ import annotations

import json
import queue
import sys
import threading

# Windows 上 Python 的 stdin/stdout 走管道时默认是 cp936（GBK），
# 不是 UTF-8。桌面端发的是 UTF-8 JSON，不显式改就会变成「浣犲ソ」这种乱码。
for _stream in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")   # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass

_out_lock = threading.Lock()


def _emit(obj: dict) -> None:
    """线程安全地写一行 JSON（内核事件从主线程来，ready/done 也从主线程）。"""
    with _out_lock:
        try:
            sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
            sys.stdout.flush()
        except (BrokenPipeError, OSError):
            pass          # 前端关了，不用闹


def _stdin_reader(inbox: "queue.Queue[str | None]", on_cancel=None, on_budget=None,
                  on_multi=None, on_resume=None, on_setting=None, on_tools=None,
                  on_model=None, on_mcp=None, on_team=None, on_ctf=None,
                  on_reload_model=None) -> None:
    """把 stdin 的 JSON 行翻译成 inbox 消息。"""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = obj.get("type")
        if kind == "exit":
            inbox.put(None)
            return
        if kind == "cancel":
            if on_cancel is not None:
                on_cancel()
            continue
        if kind == "budget":
            if on_budget is not None:
                on_budget(obj)
            continue
        if kind == "multi":
            if on_multi is not None:
                try:
                    n = int(obj.get("n") or 0)
                except (TypeError, ValueError):
                    n = 0
                on_multi(n)
            continue
        if kind == "resume":
            tag = str(obj.get("tag") or "").strip()
            if tag and on_resume is not None:
                on_resume(tag)
            continue
        if kind == "model":
            if on_model is not None:
                on_model(str(obj.get("name") or "").strip())
            continue
        if kind == "reload_model":
            if on_reload_model is not None:
                on_reload_model()
            continue
        if kind == "mcp":
            if on_mcp is not None:
                on_mcp()
            continue
        if kind == "team":
            if on_team is not None:
                on_team(obj)
            continue
        if kind == "ctf":
            if on_ctf is not None:
                on_ctf(bool(obj.get("on", True)))
            continue
        if kind == "setting":
            if on_setting is not None:
                on_setting(str(obj.get("key") or ""), bool(obj.get("on")))
            continue
        if kind == "tools":
            if on_tools is not None:
                raw = obj.get("list") or []
                try:
                    names = [str(x) for x in raw]
                except TypeError:
                    names = []
                on_tools(names)
            continue
        if kind == "user":
            text = obj.get("text")
            if isinstance(text, str) and text.strip():
                inbox.put(text)
    inbox.put(None)          # stdin EOF = 结束
