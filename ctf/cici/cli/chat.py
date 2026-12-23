"""cici chat：交互式对话（REPL）。

和 `run` 的区别：
    run  —— 一个任务跑到判据满足或预算耗尽
    chat —— 模型答完停下，等你说下一句；随时可以插话纠正方向

用法：
    python3 -m cici chat --workdir ./work
    python3 -m cici chat --task "先看看 data.csv" --workdir ./work

输入 /exit 或 Ctrl-D 结束。
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
from pathlib import Path

from .. import providers
from ..core import Budget, OpenAILLM, Recorder, Task
from ..drivers import annotate_tool_result, assemble, make_check, system_prompt
from ..mcp import McpHub, load_config
from ..skills import SkillBook, load_skills
from ..tools import build
from . import runner


def _event_printer(quiet: bool):
    def emit(e) -> None:
        if quiet:
            return
        kind = getattr(e, "kind", "")
        step = getattr(e, "step", "?")
        d = getattr(e, "data", None) or {}
        if kind == "tool_start":
            args = d.get("arguments") or {}
            brief = args.get("command") or args.get("path") or ""
            print(f"  [{step}] {d.get('name')}: {str(brief)[:110]}")
        elif kind == "assistant":
            text = str(d.get("content") or "").strip()
            if text:
                print(f"\n助手：{text}\n")
        elif kind == "escape":
            print(f"  [{step}] 脱困提示已注入")
        elif kind == "stagnation":
            print(f"  [{step}] 停滞（连续 {d.get('streak')} 步相似）")
        elif kind == "budget":
            print(f"  [{step}] 预算用尽：{d.get('limit')}")
        elif kind == "compacted":
            if d.get("ok"):
                print(f"  [{step}] 上下文已压缩：{d.get('before')} → {d.get('after')} 条")
            else:
                print(f"  [{step}] 压缩未生效")
        elif kind == "fatal":
            print(f"  [{step}] 错误：{d.get('error')}")
    return emit


def _stdin_reader(inbox: "queue.Queue[str | None]", stop: threading.Event) -> None:
    """后台读 stdin，塞进 inbox。空行跳过，/exit 或 EOF 放哨兵。"""
    while not stop.is_set():
        try:
            line = input()
        except EOFError:
            inbox.put(None)
            return
        except KeyboardInterrupt:
            inbox.put(None)
            return
        text = line.strip()
        if not text:
            continue
        if text in ("/exit", "/quit", ":q"):
            inbox.put(None)
            return
        inbox.put(text)


def chat_once(args) -> int:
    ws = Path(args.workdir).resolve()
    if not ws.exists():
        print(f"! 工作目录不存在：{ws}", file=sys.stderr)
        return 1
    if not args.allow_project_dir:
        for bad, why in ((ws / "cici", "含 cici/ 包（像是 Cici 自己的源码）"),
                         (ws / ".git", "含 .git/（像是别人的仓库）")):
            if bad.exists():
                print(f"! --workdir 指向了可疑目录：{ws}", file=sys.stderr)
                print(f"  它{why}", file=sys.stderr)
                print("  换个目录，或加 --allow-project-dir", file=sys.stderr)
                return 1

    env = providers.load_env()
    model = (args.model or env.get("CICI_MODEL") or "deepseek-flash").strip()
    provider = providers.provider_of(model, env)
    key = providers.key_for(provider, env)
    if not key:
        print(f"! 模型 {model!r} 走 {provider!r}，但缺 key", file=sys.stderr)
        print(f"  在 {runner.ROOT / '.env'} 里加一行：{provider.upper()}_API_KEY=<你的 key>",
              file=sys.stderr)
        return 1

    tag = args.tag or f"chat-{time.strftime('%Y%m%d-%H%M%S')}"
    run_dir = runner.ROOT / "runs" / tag
    if run_dir.exists() and not args.force:
        print(f"! run 目录已存在：{run_dir}", file=sys.stderr)
        return 1
    run_dir.mkdir(parents=True, exist_ok=True)

    skill_book = SkillBook(load_skills(runner.skills_dir()))
    cfg_path = (Path(args.mcp_config) if getattr(args, "mcp_config", None)
                else runner.ROOT / "mcp_servers.yaml")
    cfgs = load_config(cfg_path)
    mcp_hub = McpHub(cfgs, cwd=ws) if cfgs else None
    if mcp_hub is not None and getattr(mcp_hub, "errors", None):
        print("! MCP: " + "; ".join(mcp_hub.errors), file=sys.stderr)
    specs, dispatch = build(ws, run_dir / "artifacts",
                            tools=["py", "elf_evidence", "skills"],
                            skills=skill_book if len(skill_book) else None,
                            mcp=mcp_hub)
    llm = OpenAILLM(base_url=providers.base_url_for(provider, env), api_key=key,
                    model=model, timeout=300, thinking=providers.thinking_supported(provider),
                    reasoning_effort=getattr(args, "reasoning_effort", None))
    rec = Recorder(run_dir / "transcript.jsonl", model=model)
    inbox: queue.Queue[str | None] = queue.Queue()
    kernel, _hooks = assemble.build_kernel(
        llm=llm, dispatch=dispatch, tools=specs,
        system=system_prompt(ws, has_skills=bool(len(skill_book)),
                             tools=specs, model=model, provider=provider,
                             wsl=(os.name == "nt")),
        recorder=rec, on_event=_event_printer(args.quiet), inbox=inbox, interactive=True,
        opts=assemble.Assemble(model=model, ws=ws, facts_cwd=str(ws),
                               after_dispatch=annotate_tool_result),
    )

    first = args.task or ""
    if not first.strip():
        print("交互模式：输入问题开始，/exit 结束。")
        try:
            first = input("你> ").strip()
        except (EOFError, KeyboardInterrupt):
            kernel.close()
            if mcp_hub is not None:
                mcp_hub.close_all()
            return 0
        if not first:
            kernel.close()
            if mcp_hub is not None:
                mcp_hub.close_all()
            return 0

    print(f"（记录写入 {run_dir}）\n")
    stop = threading.Event()
    threading.Thread(target=_stdin_reader, args=(inbox, stop), daemon=True).start()

    try:
        result = kernel.run(Task(
            instruction=first,
            workspace=ws,
            success=make_check(args.check or None),
            budget=Budget(
                steps=(args.steps if (args.steps or 0) > 0 else None),
                cost=args.cost, seconds=args.seconds,
                **providers.MODEL_PRICES.get(model, providers.FALLBACK_PRICE),
            ),
        ))
    finally:
        stop.set()
        kernel.close()
        if mcp_hub is not None:
            mcp_hub.close_all()

    print(f"\n== {result.reason} | {result.steps} 步 | {result.cost:.4f} 元 | 记录 {run_dir.name}")
    return 0
