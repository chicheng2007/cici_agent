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
    stdin  <- {"type":"resume","tag":"chat-…"} → 切到 runs/<tag> 续跑（tag 是 runs/ 下目录名，不带路径）；
                                          被切走的会话不 emit finished，改发 loaded status。
                                          /resume <tag> = 用那条历史接着跑（kernel.resume 会立刻调
                                          一次模型，同 CLI cici resume）；想只看历史在 TUI 外看
                                          transcript / cici resume
    stdout -> {"kind":"ready","run":"chat-20261209-150000","workspace":"...","model":"...",
               "engine":"cici","engine_version":"0.40.0",
               "settings":{"self_tools":false},"tools":["py","elf_evidence","skills"]}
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
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path

from .. import __version__ as cici_version
from ..core import Budget, Kernel, OpenAILLM, Recorder, Task, load_state
from ..drivers import annotate_tool_result, compact, make_check, system_prompt
from ..skills import MAX_BODY, SkillBook, load_skills
from ..tools import build
from . import multi, runner

ALL_TOOLS = ["files", "py", "elf_evidence", "disasm", "http", "pty", "skills"]
TOOL_NAMES = {
    "files": {"read_file", "write_file", "list_dir"},
    "pty": {"session"},
    "skills": {"skill"},
    "py": {"py"},
    "elf_evidence": {"elf_evidence"},
    "disasm": {"disasm"},
    "http": {"http"},
}
SPEC_UPDATE_TOOLS = {"type": "function", "function": {
    "name": "update_tools",
    "description": "给自己增/减本会话可用的工具（能力）：传入新的工具开关列表，会替换当前列表。"
                   "可选：" + ", ".join(ALL_TOOLS) + "；exec 永远在。",
    "parameters": {"type": "object",
                   "properties": {"tools": {"type": "array", "items": {"type": "string"}}},
                   "required": ["tools"]}}}


SPEC_SAVE_SKILL = {"type": "function", "function": {
    "name": "save_skill",
    "description": "给自己新增/覆盖一条技能（写入 ~/.cici/skills/<name>.md，立即生效并留给以后的会话）。",
    "parameters": {"type": "object", "required": ["name", "body"],
                   "properties": {"name": {"type": "string"},
                                  "when": {"type": "string"},
                                  "tags": {"type": "array", "items": {"type": "string"}},
                                  "body": {"type": "string"}}}}}


def _clean_tools(sel) -> list[str]:
    if isinstance(sel, str):
        sel = sel.split(",")
    out: list[str] = []
    try:
        for x in (sel or []):
            n = str(x).strip()
            if n in ALL_TOOLS and n not in out:
                out.append(n)
    except TypeError:
        return []
    return out


class _ToolRuntime:
    """工具开关的唯一入口：按当前选择过滤全量 specs，维护 kernel.tools/tool_names 与 state。"""

    def __init__(self, specs_all, dispatch_all, state: dict, emit=None,
                 skill_book=None, skill_dir=None):
        self.specs_all = specs_all or []
        self.dispatch_all = dispatch_all
        self.state = state
        self.emit = emit or _emit
        self.skill_book = skill_book
        self.skill_dir = skill_dir

    def specs_for(self, sel):
        clean = _clean_tools(sel)
        names = {"exec"}
        for n in clean:
            names |= TOOL_NAMES.get(n, set())
        specs = [s for s in self.specs_all
                 if (s.get("function") or {}).get("name") in names]
        if self.state.get("settings", {}).get("self_tools"):
            specs = specs + [SPEC_UPDATE_TOOLS]
            if "skills" in clean:
                specs = specs + [SPEC_SAVE_SKILL]
        return clean, specs

    def apply(self, sel, kernel, notify: bool = True) -> str:
        clean, specs = self.specs_for(sel)
        if kernel is not None:
            tools_list = getattr(kernel, "tools", None)
            if isinstance(tools_list, list):
                tools_list[:] = specs
            else:
                kernel.tools = specs
            kernel.tool_names = {(s.get("function") or {}).get("name") for s in specs}
        self.state["tools"] = clean
        if notify:
            self.emit({"kind": "tools", "data": {"tools": clean}})
        return ("工具已切换：exec" + (", " + ", ".join(clean) if clean else "")
                + f"（{len(specs)} 个）")

    def dispatch(self, name, args):
        if name == "save_skill":
            return self._save_skill(args)
        if name == "update_tools":
            want = (args or {}).get("tools")
            if not isinstance(want, list) or not all(isinstance(x, str) for x in want):
                return "update_tools: tools 必须是字符串数组（会替换当前工具列表）"
            k = self.state.get("kernel")
            if k is None:
                return "update_tools: 当前会话未就绪"
            msg = self.apply(want, k)
            self.emit({"kind": "status", "data": {"text": msg}})
            return msg
        return self.dispatch_all(name, args)

    def _save_skill(self, args) -> str:
        args = args if isinstance(args, dict) else {}
        name = str(args.get("name") or "").strip()
        body = args.get("body")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name):
            return "save_skill: name 必须匹配 ^[A-Za-z0-9_-]{1,40}$（不能含路径分隔符）"
        if not isinstance(body, str) or not body.strip():
            return "save_skill: body 不能为空"
        if len(body.encode("utf-8")) > MAX_BODY:
            return f"save_skill: body 超过 {MAX_BODY // 1024}KB 上限"
        when = args.get("when")
        when = " ".join(str(when).splitlines()).strip() if when else ""
        raw_tags = args.get("tags")
        if isinstance(raw_tags, str):
            raw_tags = re.split(r"[,，]", raw_tags)
        tags: list[str] = []
        if isinstance(raw_tags, (list, tuple)):
            for t in raw_tags:
                t2 = " ".join(str(t).splitlines()).strip()
                if t2:
                    tags.append(t2)
        base = Path(self.skill_dir) if self.skill_dir else runner.user_skills_dir()
        lines = ["---", f"name: {name}"]
        if when:
            lines.append(f"when: {when}")
        if tags:
            lines.append("tags: " + ", ".join(tags))
        lines.append("---")
        text = "\n".join(lines) + "\n" + body.strip() + "\n"
        try:
            base.mkdir(parents=True, exist_ok=True)
            path = base / f"{name}.md"
            tmp = base / f".{name}.md.tmp"
            try:
                tmp.write_text(text, encoding="utf-8")
                os.replace(tmp, path)
            finally:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
        except OSError as e:
            return f"save_skill: 写入失败：{type(e).__name__}: {e}"
        if self.skill_book is not None:
            try:
                self.skill_book.reload()
            except Exception:
                pass
        return f"已保存并生效：{path}（用 skill({name}) 可读）"


def _handle_setting(state: dict, key: str, on: bool, apply_tools, emit=None) -> bool:
    if key not in ("self_tools",):
        return False                     # 未知键忽略（向前兼容）
    state["settings"][key] = bool(on)
    k = state.get("kernel")
    if k is not None:
        msg = apply_tools(state["tools"], k)
        if emit is not None:
            emit({"kind": "status", "data": {
                "text": f"{key} = {'开' if on else '关'} · {msg}"}})
    return True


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
                  on_model=None) -> None:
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


def _load_resume(tag: str):
    """读 runs/<tag>：返回 {ws, transcript, model, system, expect, hint, n_msgs} 或 None（并 emit fatal）。"""
    rd_ = runner.ROOT / "runs" / tag
    tp = rd_ / "transcript.jsonl"
    if not tp.exists():
        _emit({"kind": "fatal", "data": {"error": f"没有 runs/{tag}/transcript.jsonl"}})
        return None
    summary_path = rd_ / "summary.json"
    try:
        summary = (json.loads(summary_path.read_text(encoding="utf-8"))
                   if summary_path.exists() else {})
    except (OSError, json.JSONDecodeError):
        summary = {}
    try:
        st = load_state(tp)
    except Exception as e:
        _emit({"kind": "fatal",
               "data": {"error": f"读取 runs/{tag}/transcript.jsonl 失败：{type(e).__name__}: {e}"}})
        return None
    msgs, meta = st["messages"], st["meta"]
    if not msgs:
        _emit({"kind": "fatal", "data": {"error": f"runs/{tag}/transcript.jsonl 没有消息"}})
        return None
    ws = rd_ / "workspace" if (rd_ / "workspace").exists() else Path(summary.get("workdir") or rd_)
    model = summary.get("model") or meta.get("model") or None
    # 老 transcript 首条是 system → 原样复用（chat 会话没有 summary/hint 也能保真）
    system = (msgs[0].get("content")
              if msgs[0].get("role") == "system" else None)
    return {"ws": ws, "transcript": tp, "model": model, "system": system,
            "expect": summary.get("expect") or "", "hint": summary.get("hint"),
            "n_msgs": len(msgs)}


def bridge(args) -> int:
    src = Path(args.workdir).resolve()                  # 用户给的模板目录
    if not src.exists():
        _emit({"kind": "fatal", "data": {"error": f"工作目录不存在：{src}"}})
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
    if getattr(args, "in_place", False):
        ws = src                                          # 旧行为：直接在 --workdir 里干活
    else:
        ws = run_dir / "workspace"                        # 默认：每次会话一份新工作区
        try:
            runner.prepare_workspace(src, ws)             # 拷一份（排除项沿用默认）
        except Exception as e:
            _emit({"kind": "fatal",
                   "data": {"error": f"复制工作区失败：{type(e).__name__}: {e}"}})
            return 1

    user_skills = runner.user_skills_dir()
    skill_dirs = [runner.skills_dir(), user_skills]
    skill_book = SkillBook(load_skills(skill_dirs), dirs=skill_dirs)
    specs_all, dispatch_all = build(
        ws, run_dir / "artifacts", tools=ALL_TOOLS,
        skills=skill_book if len(skill_book) else None)
    llm = OpenAILLM(base_url=runner.base_url_for(provider, env), api_key=key,
                    model=model, timeout=300, thinking=runner.thinking_supported(provider),
                    reasoning_effort=getattr(args, "reasoning_effort", None))
    inbox: queue.Queue[str | None] = queue.Queue()
    budget = Budget(steps=(args.steps if (args.steps or 0) > 0 else None),
                    cost=args.cost, seconds=args.seconds,
                    **runner.MODEL_PRICES.get(model, runner.FALLBACK_PRICE))
    state = {"multi": max(0, int(getattr(args, "multi", 0) or 0)),
             "cancel": threading.Event(), "kernel": None, "pending_resume": None,
             "tools": [], "settings": {"self_tools": False}, "model": model}
    raw_tools = getattr(args, "tools", None)
    if raw_tools is None:
        raw_tools = "py,elf_evidence,skills"
    initial_sel = _clean_tools(raw_tools)
    tool_rt = _ToolRuntime(specs_all, dispatch_all, state, _emit,
                           skill_book=skill_book, skill_dir=user_skills)
    _apply_tools = tool_rt.apply
    _dispatch = tool_rt.dispatch

    def _facts(step: int) -> dict:
        return compact.state_facts_of(state.get("kernel"), step, str(ws))

    def _forward_event(e) -> None:
        kind = getattr(e, "kind", "")
        step = getattr(e, "step", 0)
        data = getattr(e, "data", None)
        if state.get("pending_resume") and kind == "done":
            return                      # 被 /resume 切走：旧会话的 done 不往 TUI 发
        if kind == "compacted":
            d = data or {}
            if d.get("ok"):
                text = f"上下文已压缩：{d.get('before')} → {d.get('after')} 条"
            else:
                text = "压缩未生效"
            _emit({"kind": "status", "step": step, "data": {"text": text}})
            return
        _emit({"kind": kind, "step": step, "data": data})

    def _make_kernel(sel=None):
        if sel is None:
            sel = state["tools"]
        rec = Recorder(run_dir / "transcript.jsonl", model=model)
        _, prompt_specs = tool_rt.specs_for(sel)
        compactor = compact.Compactor(
            llm, context_tokens=runner.CONTEXT_TOKENS.get(model, 128_000))
        k = Kernel(
            llm=llm, dispatch=_dispatch, tools=[],
            system=system_prompt(ws, has_skills=bool(len(skill_book)),
                                 tools=prompt_specs, model=model, provider=provider,
                                 wsl=(os.name == "nt")),
            after_dispatch=annotate_tool_result,
            before_call=compactor,
            state_facts=_facts,
            replay_reasoning=False,
            recorder=rec,
            on_event=_forward_event,
            inbox=inbox,
            interactive=True,
        )
        compactor.on_usage = getattr(k, "report_external_usage", None)
        state["compactor"] = compactor
        return k, rec

    def _on_budget(d: dict) -> None:
        for k in ("steps", "cost", "seconds", "tokens"):
            if k in d:
                v = d[k]
                setattr(budget, k, None if v in (None, 0) else v)

    def _stop_single() -> None:
        k = state.get("kernel")
        if k is not None:
            try:
                k.request_stop()
            except Exception:
                pass

    def _on_cancel() -> None:
        state["cancel"].set()
        _stop_single()

    def _on_multi(n: int) -> None:
        state["multi"] = max(0, int(n or 0))
        if state["multi"] >= 2:
            _stop_single()          # 让当前单 agent 交互回合收尾，转到 multi 循环

    def _on_resume(tag: str) -> None:
        tag = str(tag or "").strip()
        if not tag:
            return
        state["pending_resume"] = tag
        state["cancel"].set()       # multi 模式：先停当前 fan-out
        _stop_single()              # 单 agent：软停当前会话（_await_user 0.5s 内返回）

    def _on_setting(key: str, on: bool) -> None:
        _handle_setting(state, key, on, _apply_tools, _emit)

    def _on_tools(names: list[str]) -> None:
        k = state.get("kernel")
        if k is not None:
            msg = _apply_tools(names, k)
            _emit({"kind": "status", "data": {"text": msg}})

    def _on_model(name: str) -> None:
        nonlocal model, provider, key, llm
        name = str(name or "").strip()
        if not name:
            return
        prov = runner.provider_of(name, env)
        nkey = runner.key_for(prov, env)
        if not nkey:
            _emit({"kind": "status", "data": {
                "text": f"切换失败：{prov} 没有 key（在 /login 里配）"}})
            return
        state["model"] = name
        model = name
        llm.model = name
        if prov != provider or nkey != key:
            llm = OpenAILLM(
                base_url=runner.base_url_for(prov, env), api_key=nkey, model=name,
                timeout=300, thinking=runner.thinking_supported(prov),
                reasoning_effort=getattr(args, "reasoning_effort", None))
            provider = prov
            key = nkey
        k = state.get("kernel") or kernel
        if k is not None:
            k.llm = llm
        c = state.get("compactor")
        if c is not None:
            c.llm = llm
            c.context_tokens = runner.CONTEXT_TOKENS.get(name, 128_000)
        _emit({"kind": "status", "data": {"text": f"模型已切换：{name}（{prov}）"}})

    def _take_inbox():
        """等一条用户消息/None；期间收到 /resume 优先返回 ("resume", None)。"""
        while True:
            if state["pending_resume"]:
                return "resume", None
            try:
                item = inbox.get(timeout=0.1)
            except queue.Empty:
                continue
            if state["pending_resume"]:
                if item is not None:
                    inbox.put(item)     # 留给续跑后的会话
                return "resume", None
            return "item", item

    kernel, rec = _make_kernel(initial_sel)
    state["kernel"] = kernel
    # 初始工具集随 ready 下发（不先发 tools 事件，避免把 TUI 本地保存的工具集冲掉）
    tool_rt.apply(initial_sel, kernel, notify=False)
    single_used = False

    _emit({"kind": "ready", "run": tag, "workspace": str(ws), "model": state["model"],
           "engine": "cici", "engine_version": cici_version,
           "settings": dict(state["settings"]), "tools": list(state["tools"]),
           "transcript": str(run_dir / "transcript.jsonl")})

    threading.Thread(target=_stdin_reader,
                     args=(inbox, _on_cancel, _on_budget, _on_multi, _on_resume,
                           _on_setting, _on_tools, _on_model),
                     daemon=True).start()

    before = _snapshot(ws)      # 跑之前有哪些文件（用来算交付物）
    instruction = (args.task or "").strip()
    k_multi = 0

    def _finished_interrupted() -> int:
        _emit({"kind": "finished", "data": {
            "reason": "interrupted", "steps": 0, "cost": 0.0,
            "answer": None, "usage": {}, "run": tag,
        }})
        return 0

    try:
        while True:
            if state["pending_resume"]:
                state_tag = state["pending_resume"]
                state["pending_resume"] = None
                if kernel is not None:
                    try:
                        kernel.close()
                    except Exception:
                        pass
                    kernel = None
                    rec = None
                    state["kernel"] = None
                r = _load_resume(state_tag)
                if r is None:
                    continue
                ws = r["ws"]
                model = r["model"] or state.get("model") or model
                state["model"] = model
                provider = runner.provider_of(model, env)
                key = runner.key_for(provider, env) or key
                specs_all, dispatch_all = build(
                    ws, r["transcript"].parent / "artifacts", tools=ALL_TOOLS,
                    skills=skill_book if len(skill_book) else None)
                tool_rt.specs_all = specs_all
                tool_rt.dispatch_all = dispatch_all
                llm = OpenAILLM(base_url=runner.base_url_for(provider, env), api_key=key,
                                model=model, timeout=300,
                                thinking=runner.thinking_supported(provider))
                compactor = compact.Compactor(
                    llm, context_tokens=runner.CONTEXT_TOKENS.get(model, 128_000))
                rec = Recorder(r["transcript"], model=model)
                _, prompt_specs = tool_rt.specs_for(state["tools"])
                kernel = Kernel(
                    llm=llm, dispatch=_dispatch, tools=[],
                    system=r["system"] or system_prompt(
                        ws, r["hint"], model=model, provider=provider,
                        wsl=(os.name == "nt"), tools=prompt_specs),
                    after_dispatch=annotate_tool_result,
                    before_call=compactor,
                    state_facts=_facts,
                    replay_reasoning=False,
                    recorder=rec, inbox=inbox,
                    interactive=True, on_event=_forward_event,
                )
                compactor.on_usage = getattr(kernel, "report_external_usage", None)
                state["compactor"] = compactor
                state["kernel"] = kernel
                _apply_tools(state["tools"], kernel)
                single_used = True
                before = _snapshot(ws)
                _emit({"kind": "status", "data": {
                    "text": f"已载入 runs/{state_tag}（{r['n_msgs']} 条历史），继续。"}})
                try:
                    result = kernel.resume(
                        r["transcript"],
                        Task(instruction="", success=make_check(r["expect"] or None)))
                except Exception as e:
                    _emit({"kind": "fatal", "data": {
                        "error": f"{type(e).__name__}: {e}"}})
                    return 1
                finally:
                    state["kernel"] = None
                    kernel.close()
                    kernel = None
                    rec = None
                instruction = ""
                if state["pending_resume"]:
                    continue
                if state["multi"] >= 2:
                    continue
                _emit({"kind": "finished", "data": {
                    "reason": result.reason, "steps": result.steps,
                    "cost": result.cost, "answer": result.answer,
                    "usage": result.usage, "run": state_tag,
                    "files": _deliverables(ws, before),
                }})
                return 0

            if state["multi"] >= 2:
                # multi：每条用户消息 = 一次独立 fan-out，无跨轮对话记忆
                if kernel is not None and not single_used:
                    try:
                        kernel.close()
                    except Exception:
                        pass
                    kernel = None
                    rec = None
                    state["kernel"] = None
                text = instruction or None
                instruction = ""
                if text is None:
                    kind, text = _take_inbox()
                    if kind == "resume":
                        continue
                    if text is None:
                        return _finished_interrupted()
                if state["pending_resume"]:
                    if text:
                        inbox.put(text)
                    continue
                if state["multi"] < 2:
                    instruction = text
                    continue
                state["cancel"].clear()
                base_tag = f"{tag}-m{k_multi}"
                res = multi.run_multi(runner.RunSpec(
                    challenge_dir=ws, instruction=text, expect="", expect_sha256="",
                    flag="", model=model, tag=base_tag,
                    tools=["py", "elf_evidence", "skills"],
                    steps=(args.steps if (args.steps or 0) > 0 else None),
                    cost=args.cost, seconds=args.seconds,
                    reasoning_effort=getattr(args, "reasoning_effort", None),
                    temperature=getattr(args, "temperature", None),
                    budget_wrapup=True,
                ), n=state["multi"], on_event=_forward_event, stop_flag=state["cancel"])
                k_multi += 1
                if state["pending_resume"]:
                    continue
                _emit({"kind": "assistant", "data": {
                    "text": str(res["winner_row"].get("answer") or "")}})
                _emit({"kind": "status", "data": {"text": "multi: " + " | ".join(
                    f"s{s['i']} {s['reason']} {s['steps']}步 ¥{s['cost']:.4f}"
                    for s in res["solvers"])}})
                _emit({"kind": "ask", "data": {"text": ""}})      # 等下一句
                continue

            # 单 agent 交互模式（multi 关闭时与原路径一致）
            if kernel is None or single_used:
                kernel, rec = _make_kernel(state["tools"])
                single_used = False
                state["kernel"] = kernel
                _apply_tools(state["tools"], kernel)
            state["kernel"] = kernel          # 等首句期间 cancel / multi / resume 也能软停
            if not instruction:
                kind, first = _take_inbox()
                if kind == "resume":
                    continue
                if first is None:
                    return _finished_interrupted()
                instruction = first
            if state["pending_resume"]:
                if instruction:
                    inbox.put(instruction)
                    instruction = ""
                continue
            if state["multi"] >= 2:
                continue                      # 刚切到 multi：这句留给 multi 循环
            single_used = True
            try:
                result = kernel.run(Task(
                    instruction=instruction,
                    workspace=ws,
                    success=make_check(args.check) if args.check else None,
                    budget=budget,
                ))
            except Exception as e:            # 桥不能把 traceback 甩给前端
                _emit({"kind": "fatal", "data": {"error": f"{type(e).__name__}: {e}"}})
                return 1
            finally:
                state["kernel"] = None
                kernel.close()
                kernel = None
                rec = None
            instruction = ""
            if state["pending_resume"]:
                continue                      # 被 /resume 打断：不 emit finished，直接切
            if state["multi"] >= 2:
                continue                      # 被 /multi 切走：不结束会话，进入多 solver
            # 内核自己会 emit done；这里用 finished 带汇总，避免同名冲突
            _emit({"kind": "finished", "data": {
                "reason": result.reason, "steps": result.steps,
                "cost": result.cost, "answer": result.answer,
                "usage": result.usage, "run": tag,
                "files": _deliverables(ws, before),
            }})
            return 0
    finally:
        if kernel is not None:
            try:
                kernel.close()
            except Exception:
                pass
