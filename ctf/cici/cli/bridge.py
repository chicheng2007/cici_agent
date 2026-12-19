"""cici bridge：给桌面端做 JSONL over stdio 的桥。

协议（每行一个 JSON）：

    stdin  <- {"type":"user","text":"帮我看看 data.csv"}
    stdin  <- {"type":"exit"}
    stdin  <- {"type":"cancel"}      → kernel.request_stop()：软停当前回合（当前步收尾后
                                       内核 reason="interrupted"，桥发 finished 并退出）
    stdin  <- {"type":"budget","steps":60}  → 运行时改预算（字段可省：steps/cost/seconds/tokens；
                                            0/null = 不限）；下一步生效（不打断当前步）
    stdout -> {"kind":"ready","run":"chat-20261209-150000","workspace":"..."}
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

    python3 -m cici bridge --workdir ./work --model deepseek-flash
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
from pathlib import Path

from ..core import Budget, Kernel, OpenAILLM, Recorder, Task
from ..drivers import annotate_tool_result, make_check, system_prompt
from ..skills import SkillBook, load_skills
from ..tools import build
from . import runner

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


def _stdin_reader(inbox: "queue.Queue[str | None]", on_cancel=None, on_budget=None) -> None:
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
        if kind == "user":
            text = obj.get("text")
            if isinstance(text, str) and text.strip():
                inbox.put(text)
    inbox.put(None)          # stdin EOF = 结束


def _snapshot(ws: Path) -> dict[str, float]:
    """工作区里的普通文件 -> mtime。用来判断这次改了什么。"""
    out: dict[str, float] = {}
    try:
        for p in ws.iterdir():
            if p.is_file() and not p.name.startswith("."):
                try:
                    out[p.name] = p.stat().st_mtime
                except OSError:
                    pass
    except OSError:
        pass
    return out


def _deliverables(ws: Path, before: dict[str, float]) -> list[dict]:
    """这次新增或改过的文件。按大小倒序，最多 20 个。"""
    after = _snapshot(ws)
    changed = []
    for name, mtime in after.items():
        if before.get(name) == mtime:
            continue
        try:
            size = (ws / name).stat().st_size
        except OSError:
            continue
        changed.append({"name": name, "path": str(ws / name), "size": size,
                        "created": name not in before})
    changed.sort(key=lambda x: (-x["size"], x["name"]))
    return changed[:20]


def bridge(args) -> int:
    ws = Path(args.workdir).resolve()
    if not ws.exists():
        _emit({"kind": "fatal", "data": {"error": f"工作目录不存在：{ws}"}})
        return 1

    env = runner.load_env()
    model = (args.model or env.get("CICI_MODEL") or "deepseek-flash").strip()
    provider = runner.provider_of(model, env)
    key = runner.key_for(provider, env)
    if not key:
        _emit({"kind": "fatal",
               "data": {"error": f"模型 {model} 走 {provider}，但缺 key（.env 里加 "
                                 f"{provider.upper()}_API_KEY）"}})
        return 1

    tag = args.tag or f"chat-{time.strftime('%Y%m%d-%H%M%S')}"
    run_dir = runner.ROOT / "runs" / tag
    run_dir.mkdir(parents=True, exist_ok=True)

    skill_book = SkillBook(load_skills(runner.skills_dir()))
    specs, dispatch = build(ws, run_dir / "artifacts",
                            tools=["py", "elf_evidence", "skills"],
                            skills=skill_book if len(skill_book) else None)
    llm = OpenAILLM(base_url=runner.base_url_for(provider, env), api_key=key,
                    model=model, timeout=300, thinking=runner.thinking_supported(provider),
                    reasoning_effort=getattr(args, "reasoning_effort", None))
    rec = Recorder(run_dir / "transcript.jsonl", model=model)
    inbox: queue.Queue[str | None] = queue.Queue()
    budget = Budget(steps=(args.steps if (args.steps or 0) > 0 else None),
                    cost=args.cost, seconds=args.seconds,
                    **runner.MODEL_PRICES.get(model, runner.FALLBACK_PRICE))

    def _on_budget(d: dict) -> None:
        for k in ("steps", "cost", "seconds", "tokens"):
            if k in d:
                v = d[k]
                setattr(budget, k, None if v in (None, 0) else v)

    kernel = Kernel(
        llm=llm, dispatch=dispatch, tools=specs,
        system=system_prompt(ws, has_skills=bool(len(skill_book)),
                             tools=specs, model=model, provider=provider,
                             wsl=(os.name == "nt")),
        after_dispatch=annotate_tool_result,
        replay_reasoning=False,
        recorder=rec,
        on_event=lambda e: _emit({"kind": e.kind, "step": e.step,
                                  "data": getattr(e, "data", None)}),
        inbox=inbox,
        interactive=True,
    )

    _emit({"kind": "ready", "run": tag, "workspace": str(ws),
           "model": model, "transcript": str(run_dir / "transcript.jsonl")})

    threading.Thread(target=_stdin_reader,
                     args=(inbox, kernel.request_stop, _on_budget), daemon=True).start()

    before = _snapshot(ws)      # 跑之前有哪些文件（用来算交付物）

    # 没有开场白时，等用户的第一条消息当 instruction。
    # 不能给个默认值（比如 "你好"）——那样用户自己再说一句，历史里就有两条了。
    instruction = (args.task or "").strip()
    if not instruction:
        first = inbox.get()
        if first is None:
            _emit({"kind": "finished", "data": {
                "reason": "interrupted", "steps": 0, "cost": 0.0,
                "answer": None, "usage": {}, "run": tag,
            }})
            return 0
        instruction = first

    try:
        result = kernel.run(Task(
            instruction=instruction,
            workspace=ws,
            success=make_check(args.check) if args.check else None,
            budget=budget,
        ))
    except Exception as e:              # 桥不能把 traceback 甩给前端
        _emit({"kind": "fatal", "data": {"error": f"{type(e).__name__}: {e}"}})
        return 1
    finally:
        kernel.close()

    # 内核自己会 emit done；这里用 finished 带汇总，避免同名冲突
    _emit({"kind": "finished", "data": {
        "reason": result.reason, "steps": result.steps,
        "cost": result.cost, "answer": result.answer,
        "usage": result.usage, "run": tag,
        "files": _deliverables(ws, before),
    }})
    return 0
