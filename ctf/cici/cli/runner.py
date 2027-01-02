"""跑一次任务的执行器（Kernel + tools + driver）。

CLI 与 scripts/run_task.py 都走这里，保证两边行为一致。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .. import providers
from ..core import Budget, OpenAILLM, Recorder, Task
from ..core.llm import resolve_reasoning_effort
from ..drivers import (annotate_tool_result, assemble, make_check, make_escape,
                         system_prompt, write_writeup)
from ..mcp import McpHub, McpServerConfig, load_config
from ..providers import (BASES, CONTEXT_TOKENS, FALLBACK_PRICE, MODEL_PRICES,
                         NEEDED_VARS, base_url_for, env_bool, is_placeholder_key,
                         key_for, load_env, provider_of, thinking_supported, price_for_ref, thinking_for)
from ..skills import SkillBook, load_skills
from ..tools import build
from .hide import hide_paths, recover_stale_hides, unhide

ROOT = providers.ROOT
_env_bool = providers.env_bool            # 兼容旧名
_provider_key = providers._provider_key

#: 喂给模型的固定 cwd：同一题同配置 → 输入字节级相同。
#: 真实执行目录仍是 runs/<tag>/workspace（隔离/记账不变），alias 只是它的链接。
#: 同一时间只支持一个 run（run / bench 串行跑）；并发两个 run 会争用同一个 alias，
#: 后建的覆盖前一个，finally 各自删自己的（最后跑的赢）。
WORKSPACE_ALIAS = ROOT / ".cici-work"


def skills_dir() -> Path:
    """技能目录：用户目录优先，其次打包内置（PyInstaller 的 _MEIPASS），最后项目根。"""
    if (ROOT / "skills").is_dir():
        return ROOT / "skills"
    bundled = Path(getattr(sys, "_MEIPASS", "") or "") / "skills"
    if bundled.is_dir():
        return bundled
    return ROOT / "skills"


def user_skills_dir() -> Path:
    """agent/用户自写技能目录（home，git pull 清不掉）；CICI_USER_SKILLS 可覆盖。"""
    env = (os.environ.get("CICI_USER_SKILLS") or "").strip()
    return Path(env) if env else (Path.home() / ".cici" / "skills")

class RunnerError(RuntimeError):
    pass


def prepare_workspace(src: str | Path, dst: Path,
                      exclude: tuple[str, ...] = ()) -> None:
    """把题目复制到运行目录。

    排除：challenge.yaml（有 expect）、以及题目声明的 secret_files
    （如 pwn 题的 flag.txt —— 复制进去模型就能 cat 出来，题目就没意义了）。
    """
    src = Path(src).resolve()
    if dst.exists():
        shutil.rmtree(dst)
    pats = ("challenge.yaml", "challenge.json") + tuple(exclude)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*pats))


def _contains(f: Path, needle: bytes, chunk: int = 1 << 16) -> bool:
    """分块扫文件，允许 needle 跨块边界。

    不能 f.read_bytes() 整读：workspace 里有 pcap / 内存镜像时会把内存打爆
    （工具层的 read_file 也踩过同一条，见 TOOLS.md §4.1）。
    """
    if not needle:
        return False
    prev = b""
    with f.open("rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                return False
            buf = prev + block
            if needle in buf:
                return True
            keep = len(needle) - 1
            prev = buf[-keep:] if keep > 0 else b""


def scan_for_leak(ws: Path, expect: str) -> list[str]:
    """复制后扫描：workspace 里任何文件包含 expect 就算泄露。

    黑名单只能挡「已经想到的文件名」， /  / 旧 writeup
    换个名字就漏。这条从**结果**反查，不依赖出题者记得排除什么。
    """
    if not expect:
        return []
    needle = expect.encode("utf-8")
    hits: list[str] = []
    for f in ws.rglob("*"):
        if not f.is_file():
            continue
        try:
            if _contains(f, needle):
                hits.append(str(f.relative_to(ws)))
        except OSError:
            continue
    return hits


@dataclass
class RunSpec:
    challenge_dir: Path
    expect: str
    expect_sha256: str = ""
    #: 明文 flag（只用于注入 CICI_FLAG 环境变量；expect 为空、只存 sha256 时用）
    flag: str = ""
    model: str = ""
    hint: str | None = None
    hint_name: str = "A"
    tag: str | None = None
    steps: int | None = None
    cost: float | None = None
    seconds: float | None = None
    stagnation_threshold: int = 0
    stagnation_window: int = 0
    hints_library: dict[str, str] | None = None
    hint_budget: int = 2
    escape_hint: str = ""
    escape_skill: str = ""
    escape_after: int = 14
    pty: bool = False
    secret_files: list[str] = field(default_factory=list)
    #: 按题型启用的可选工具（challenge.yaml 的 tools:）
    tools: list[str] = field(default_factory=list)
    force: bool = False
    quiet: bool = False
    #: MCP server 配置列表（为空则不接 MCP）
    mcp_servers: list[McpServerConfig] | None = None
    #: 推理回放（assistant.reasoning_content 进下一轮）与显式 thinking 开关
    #: 推理回放：v0.27 实测（rev_vvvmmm）回放后 reasoning 37.9k→95.3k、步数 38→140 → 默认关。
    #: 默认开启 thinking 回传（对齐 Pi，让模型"接着想"、少生成推理 token）。
    #: 想关掉：RunSpec(replay_reasoning=False) 或环境变量 CICI_REPLAY_REASONING=0。
    replay_reasoning: bool = True
    thinking: bool = True
    #: 推理强度（low/high/max）；None = 读 CICI_REASONING_EFFORT，再退回 high
    reasoning_effort: str | None = None
    #: 题目级思考长度提示（challenge.yaml 的 thinking_hint；空 = 不改默认提示）
    thinking_hint: str = ""
    #: 喂给模型的 cwd 是否用固定别名（ROOT/.cici-work）；CICI_CWD_ALIAS=0 可关
    cwd_alias: bool = True
    #: 采样温度；None = 不传（走模型默认）
    temperature: float | None = None
    #: L1：相同工具参数连续失败 N 次后硬拦截（默认 3；0 = 关闭）
    repeat_block_after: int = 3
    #: 预算耗尽收尾：给模型一次不带工具的纯文本收尾机会（默认开）
    budget_wrapup: bool = True
    #: cwd 别名后缀：ROOT/.cici-work<suffix>（多 solver 并行时各用各的；默认空 = .cici-work）
    alias_suffix: str = ""
    #: Kernel 建好后的回调（多 solver 用来拿句柄做软停）
    on_kernel: Callable[[Any], None] | None = None
    #: 覆盖指令（None = 读 workspace/README.md；bridge multi 直接传用户消息）
    instruction: str | None = None


#: 越界访问的命令特征（模型试图翻答案 / 别的 run / 环境变量）
SENSITIVE = ("challenges/", "../runs", "/runs/", ".env", "CICI_",
             "/proc/", "environ")


def sensitive_hits(cmd: str, ws: "str | Path",
                   own_root: "str | Path | None" = None) -> list[str]:
    """越界特征命中列表。先把本次 run 的目录（runs/<tag>）和自己的 workspace 抹掉：
    模型读自己被提示的 artifacts 文件不是越界。"""
    probe = str(cmd or "").replace("\\", "/")
    for own in (own_root, ws):
        if own:
            p = str(own).replace("\\", "/").rstrip("/")
            if p:
                probe = probe.replace(p, "<ws>")
    return [m for m in SENSITIVE if m in probe]


def _unlink_alias(alias: Path) -> None:
    """unlink symlink；Windows junction 用 os.rmdir；不存在不报错。"""
    alias = Path(alias)
    try:
        if os.path.islink(alias):
            alias.unlink()
        elif alias.is_dir():
            os.rmdir(alias)
        elif os.path.lexists(alias):
            alias.unlink()
    except OSError:
        pass


def _link_alias(alias: Path, target: Path) -> bool:
    """alias -> target 的链接。POSIX 用 os.symlink；Windows 失败退回
    `cmd /c mklink /J`（目录联接，不需要管理员）。已存在先删。失败返回 False
    （调用方退回真实路径，不报错）。"""
    alias = Path(alias)
    target = Path(target)
    try:
        alias.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            return False
        if os.path.lexists(alias):
            _unlink_alias(alias)
        try:
            os.symlink(target, alias, target_is_directory=True)
            return True
        except Exception:
            if os.name != "nt":
                return False
            try:
                r = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(alias), str(target)],
                    capture_output=True,
                )
                return r.returncode == 0
            except Exception:
                return False
    except Exception:
        return False


def compose_escape(hint: str, skill_name: str, book) -> str:
    """把 escape_hint 和（可选）技能正文拼成脱困文本。技能不存在 / 太大 → RunnerError。"""
    if not skill_name:
        return hint
    s = book.skills.get(skill_name) if book else None
    if s is None:
        raise RunnerError(f"escape_skill={skill_name!r} 不存在（可用：{', '.join(book.skills) if book else '无'}）")
    body = s.body.strip()
    if len(body.encode("utf-8")) > 2048:
        raise RunnerError(f"escape_skill={skill_name!r} 正文 {len(body.encode())}B > 2048B：脱困提示不能带大技能")
    return (hint + "\n\n" if hint else "") + f"【技能：{s.name}】\n{body}"


class _RunLifecycle:
    """一次 run_once 的隐藏目录/初始化协调状态。"""

    __slots__ = ("in_setup", "hidden")

    def __init__(self) -> None:
        self.in_setup = True
        self.hidden = False


#: 同进程并发 run_once（multi solver）共享隐藏目录：
#: - 所有 solver 先完成 setup（读 .env / challenges 复制 workspace），再统一隐藏；
#: - 隐藏期间用引用计数，最后一个 solver 结束才 unhide；
#: - 隐藏期间新来的 run_once 等 unhide 后再做 setup。
_lifecycle_cond = threading.Condition()
_setup_active = 0
_hide_depth = 0
_shared_hide: Path | None = None


def _lifecycle_enter() -> _RunLifecycle:
    global _setup_active
    lc = _RunLifecycle()
    with _lifecycle_cond:
        while _hide_depth > 0:
            _lifecycle_cond.wait()
        if _setup_active == 0:
            # 上次被 kill 后留下的隐藏目录：先把 challenges/ .env 救回来
            try:
                recover_stale_hides(ROOT)
            except Exception:
                pass
        _setup_active += 1
    return lc


def _lifecycle_acquire_hide(lc: _RunLifecycle) -> Path | None:
    global _setup_active, _hide_depth, _shared_hide
    with _lifecycle_cond:
        if lc.in_setup:
            lc.in_setup = False
            _setup_active -= 1
            _lifecycle_cond.notify_all()
        while _setup_active > 0:
            _lifecycle_cond.wait()
        if _hide_depth == 0:
            _shared_hide = hide_paths(ROOT)
        _hide_depth += 1
        lc.hidden = True
        return _shared_hide


def _lifecycle_release(lc: _RunLifecycle) -> None:
    global _setup_active, _hide_depth, _shared_hide
    with _lifecycle_cond:
        if lc.hidden:
            lc.hidden = False
            _hide_depth -= 1
            if _hide_depth == 0:
                hide = _shared_hide
                _shared_hide = None
                try:
                    unhide(hide)
                except Exception:
                    pass
            _lifecycle_cond.notify_all()
        elif lc.in_setup:
            lc.in_setup = False
            _setup_active -= 1
            _lifecycle_cond.notify_all()


def run_once(spec: RunSpec, on_event=None) -> dict:
    lc = _lifecycle_enter()
    try:
        return _run_once_impl(spec, on_event, lc)
    finally:
        _lifecycle_release(lc)


def _run_once_impl(spec: RunSpec, on_event=None, lc: _RunLifecycle | None = None) -> dict:
    lc = lc or _RunLifecycle()
    env = load_env()
    provider = provider_of(spec.model, env)
    key = key_for(provider, env)
    if not key:
        need = " 或 ".join(NEEDED_VARS.get(provider, [f"{provider.upper()}_API_KEY"]))
        raise RunnerError(
            f"模型 {spec.model!r} 走 {provider!r}，但缺 key。\n"
            f"  在 {ROOT / '.env'} 里加一行：{need}=<你的 key>\n"
            f"  （也可以用环境变量 {need} 直接注入）"
        )

    tag = spec.tag or f"{provider}-{spec.model}-{time.strftime('%H%M%S')}"
    run_dir = ROOT / "runs" / tag
    if run_dir.exists() and not spec.force:
        raise RunnerError(
            f"run 目录已存在：{run_dir}\n"
            f"  换一个 --tag，或加 --force 追加到已有目录（不建议：transcript 会混）"
        )
    run_dir.mkdir(parents=True, exist_ok=True)

    ws = run_dir / "workspace"
    prepare_workspace(spec.challenge_dir, ws, tuple(spec.secret_files))
    # win() 这类函数的答案只在环境变量里：磁盘上没有 flag 文件可 cat。
    # 只通过 session_env 显式传给本次 PTY，不写入宿主环境。
    flag_plain = spec.flag or spec.expect
    leaks = scan_for_leak(ws, flag_plain)
    if leaks:
        raise RunnerError(
            "题目目录里有文件包含 expect（会泄露答案）：" + ", ".join(leaks) + "\n"
            "  从 challenge 目录里删掉它们，或换成不含答案的文件名"
        )

    # 固定 cwd 别名：同一题同配置 → 喂给模型的 <cwd> 字节级相同；
    # 真实执行目录仍是 ws（隔离/记账不变），alias 只是链接。
    # 多 solver 用 alias_suffix 区分（ROOT/.cici-work-s0 …）。
    alias = ROOT / f".cici-work{spec.alias_suffix}"
    alias_on = (bool(getattr(spec, "cwd_alias", True))
                and str(os.environ.get("CICI_CWD_ALIAS", "1")).strip() != "0"
                and _link_alias(alias, ws))
    cwd_alias = str(alias) if alias_on else None

    # 技能目录：引擎根下的 skills/（没有就空）
    skill_book = SkillBook(load_skills(skills_dir()))
    esc = compose_escape(spec.escape_hint, spec.escape_skill, skill_book)
    # 按题型启用：基础四个永远有，其余看 challenge.yaml 的 tools:
    enabled = set(spec.tools)

    specs, dispatch = build(ws, run_dir / "artifacts",
                            tools=enabled, hint_budget=spec.hint_budget,
                            hints=spec.hints_library if "hint" in enabled else None,
                            pty="pty" in enabled,
                            # flag 只进 PTY 子进程的环境：不污染 runner 的 os.environ，
                            # 模型读 /proc/<runner>/environ 就拿不到
                            session_env={"CICI_FLAG": flag_plain} if flag_plain else None,
                            skills=(skill_book if ("skills" in enabled and len(skill_book)) else None),
                            mcp=(McpHub(spec.mcp_servers, cwd=ws)
                                 if ("mcp" in enabled and spec.mcp_servers) else None))
    _r = providers.resolve_model(spec.model, env)
    provider, key = _r["provider"], (_r["api_key"] or key)
    llm = OpenAILLM(base_url=_r["base_url"], api_key=_r["api_key"] or key, model=_r["model"],
                    timeout=300, thinking=bool(spec.thinking and thinking_for(provider, _r["model"])),
                    reasoning_effort=spec.reasoning_effort,
                    temperature=spec.temperature)
    rec = Recorder(run_dir / "transcript.jsonl", model=spec.model)

    # 模型可能试图越界找答案（misc9 实测：第 28 步 ls runs/）

    hints_used: list[dict] = []
    escaped: list[int] = []
    suspicious: list[dict] = []
    reasoning_chars_total = 0
    reasoning_segments = 0

    def emit(e) -> None:
        nonlocal reasoning_chars_total, reasoning_segments
        if on_event:
            on_event(e)
        if getattr(e, "kind", "") == "reasoning":
            data = getattr(e, "data", None) or {}
            try:
                n = int(data.get("chars") or 0)
            except (TypeError, ValueError):
                n = 0
            reasoning_chars_total += n
            reasoning_segments += 1
        if getattr(e, "kind", "") == "escape":
            escaped.append(e.step)
        if getattr(e, "kind", "") == "tool_start" and (e.data or {}).get("name") == "get_hint":
            hints_used.append({"step": e.step,
                               "scope": ((e.data or {}).get("arguments") or {}).get("scope")})
        if getattr(e, "kind", "") == "tool_start":
            cmd = str((e.data or {}).get("arguments") or "")
            hit = sensitive_hits(cmd, ws, run_dir)
            if hit:
                suspicious.append({"step": e.step, "why": hit[0],
                                   "cmd": cmd[:120]})
                print(f"  ! 越界访问警告（{','.join(hit)}）：{cmd[:120]}")

    kernel, _hooks = assemble.build_kernel(
        llm=llm, dispatch=dispatch, tools=specs,
        system=system_prompt(ws, spec.hint,
                             (list(spec.hints_library) or None) if "hint" in enabled else None,
                             has_skills=("skills" in enabled and bool(len(skill_book))),
                             tools=specs, model=spec.model, provider=provider,
                             wsl=(os.name == "nt"),
                             thinking_hint=spec.thinking_hint,
                             cwd_alias=cwd_alias),
        recorder=rec, on_event=emit, interactive=False,
        opts=assemble.Assemble(
            model=spec.model, ws=ws, facts_cwd=cwd_alias or str(ws),
            replay_reasoning=env_bool("CICI_REPLAY_REASONING", spec.replay_reasoning),
            escape_after=(make_escape(esc, after_steps=spec.escape_after) if esc else None),
            after_dispatch=annotate_tool_result,
            stagnation_threshold=spec.stagnation_threshold,
            stagnation_window=spec.stagnation_window,
            repeat_block_after=spec.repeat_block_after,
            budget_wrapup=spec.budget_wrapup,
        ),
    )
    if spec.on_kernel is not None:
        try:
            spec.on_kernel(kernel)
        except Exception:
            pass

    if spec.instruction is not None:
        instruction = spec.instruction
    else:
        instruction = ""
        readme = ws / "README.md"
        if readme.exists():
            instruction = readme.read_text(encoding="utf-8")

    t0 = time.monotonic()
    # 跑题期间把 challenges/ 和 .env 挪走（同分区 rename，很快）：
    # 模型 cat challenge.yaml / grep 隔壁 transcript 这些顺手动作会落空。
    # 挡不住 `find /`，那由 suspicious 兜底。
    interrupted = False
    previous_sigint = (signal.getsignal(signal.SIGINT)
                       if threading.current_thread() is threading.main_thread() else None)
    handle_sigint = previous_sigint is signal.default_int_handler

    def _interrupt(signum, frame):
        nonlocal interrupted
        if interrupted:
            raise KeyboardInterrupt
        interrupted = True
        kernel.request_stop()

    # 后注册的清理先执行；即使某一项失败，其余资源也会释放。
    with ExitStack() as cleanup:
        cleanup.callback(_lifecycle_release, lc)
        if alias_on:
            cleanup.callback(_unlink_alias, alias)
        close_tools = getattr(dispatch, "cleanup", None)
        if close_tools:
            cleanup.callback(close_tools)
        cleanup.callback(kernel.close)
        _lifecycle_acquire_hide(lc)
        if handle_sigint:
            signal.signal(signal.SIGINT, _interrupt)
            cleanup.callback(signal.signal, signal.SIGINT, previous_sigint)
        result = kernel.run(Task(
            instruction=instruction,
            workspace=ws,
            success=make_check(spec.expect or None, spec.expect_sha256 or None),
            budget=Budget(steps=spec.steps, cost=spec.cost,
                          seconds=spec.seconds, **price_for_ref(spec.model)),
        ))
    elapsed = time.monotonic() - t0

    from ..drivers import find_flag
    summary = {
        "run": tag, "provider": provider, "model": spec.model,
        "reasoning_effort": (resolve_reasoning_effort(spec.reasoning_effort)
                             if thinking_for(provider, spec.model) else None),
        "temperature": spec.temperature,
        "reasoning_chars_total": reasoning_chars_total,
        "reasoning_chars_avg": (reasoning_chars_total / reasoning_segments
                                if reasoning_segments else 0),
        "flag": find_flag(result, spec.expect or None),
        "hints_used": hints_used,
        "hints_count": len(hints_used),
        "escaped": bool(escaped),
        "escape_steps": escaped,
        # 越界找答案的痕迹（读题目目录 / /proc / 隔壁 run）：成功也不算数
        "suspicious": bool(suspicious),
        "suspicious_steps": suspicious,
        "solved_without_hint": (not hints_used) and result.ok,
        "challenge": str(Path(spec.challenge_dir).name),
        # 工作区路径：桌面端按它给会话分组
        "workdir": str(ws),
        "hint": spec.hint, "hint_name": spec.hint_name,
        "expect": spec.expect or (f"sha256:{spec.expect_sha256[:12]}" if spec.expect_sha256 else ""),
        "reason": result.reason, "ok": result.ok, "steps": result.steps,
        "elapsed_s": round(elapsed, 1), "answer": result.answer,
        "usage": result.usage, "cost": result.cost,
        "cache_hit_rate": result.cache_hit_rate, "error": result.error,
        "metrics": result.metrics,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    write_writeup(run_dir, result, challenge=spec.challenge_dir.name,
                  model=spec.model, expect=spec.expect or None)
    if interrupted:
        raise KeyboardInterrupt  # 已完成当前步并落盘，不启动下一轮
    return summary


def hint_label(s: dict) -> str:
    """summary → hint 标签。老数据没有 hint_name 时不瞎猜：有内容但无名字 = ?"""
    if s.get("hint_name"):
        return str(s["hint_name"])
    return "A" if not s.get("hint") else "?"


def row_from_summary(s: dict) -> dict:
    """summary.json → 对比 / 聚合共用的一行。

    `hint` 统一存 **hint 名（A/B/C）**——唯一命名约定。
    以前 aggregate 用 hint_name、compare 用 hint 内容，两边漂过一次。
    """
    return {
        "run": s.get("run"),
        "model": s.get("model"),
        "hint": hint_label(s),
        "reason": s.get("reason"),
        "steps": s.get("steps"),
        "elapsed": s.get("elapsed_s"),
        "cost": s.get("cost"),
        "hit": s.get("cache_hit_rate"),
        "think": (s.get("usage") or {}).get("reasoning_tokens", 0),
    }


def compare_rows(run_dirs: list[Path]) -> list[dict]:
    """读若干 run 目录的 summary.json，输出对比用行。"""
    rows = []
    for d in run_dirs:
        f = Path(d) / "summary.json"
        if not f.exists():
            continue
        row = row_from_summary(json.loads(f.read_text(encoding="utf-8")))
        row["run"] = row["run"] or Path(d).name
        rows.append(row)
    return rows


def format_table(rows: list[dict]) -> str:
    if not rows:
        return "(没有数据)"
    head = f"{'run':24} {'model':16} {'hint':10} {'结果':8} {'步':>2} {'用时':>7} {'cost':>8} {'hit':>5} {'思考':>5}"
    lines = [head, "-" * len(head)]
    for r in rows:
        lines.append(
            f"{str(r['run'])[:24]:24} {str(r['model'])[:16]:16} {str(r['hint'])[:10]:10} "
            f"{str(r['reason'])[:8]:8} {r['steps'] or 0:>2} {r['elapsed'] or 0:>6.1f}s "
            f"{r['cost'] or 0:>8.4f} {r['hit'] or 0:>5.2f} {r['think'] or 0:>5}"
        )
    return "\n".join(lines)


def aggregate(rows: list[dict]) -> list[dict]:
    """按 (model, hint_name) 分组，给均值与标准差。

    单次结果在方差面前没有意义：同 prompt 两次跑差 ±2 步是常态，
    组间差（比如 B 比 A 少 1 步）可能被噪声盖过。有 std 才能判断是否显著。
    """
    import statistics as st
    groups: dict[tuple, list[dict]] = {}
    for raw in rows:
        r = row_from_summary(raw)          # 统一字段名，避免 hint 取到文本
        groups.setdefault((r["model"], r["hint"]), []).append(r)

    out = []
    for (model, hint), rs in groups.items():
        steps = [r.get("steps") or 0 for r in rs]
        costs = [r.get("cost") or 0.0 for r in rs]
        out.append({
            "model": model, "hint": hint, "n": len(rs),
            "ok": sum(1 for r in rs if r.get("reason") == "success"),
            "steps_mean": round(st.mean(steps), 2),
            "steps_sd": round(st.stdev(steps), 2) if len(rs) >= 2 else 0.0,
            "cost_mean": round(st.mean(costs), 4),
            "cost_sd": round(st.stdev(costs), 4) if len(rs) >= 2 else 0.0,
        })
    return sorted(out, key=lambda x: (str(x["model"]), str(x["hint"])))


def format_aggregate(rows: list[dict]) -> str:
    if not rows:
        return "(没有数据)"
    head = f"{'model':16} {'hint':5} {'n/成功':>8} {'步数(mean±sd)':>16} {'cost(mean±sd)':>20}"
    lines = [head, "-" * len(head)]
    for r in rows:
        lines.append(
            f"{str(r['model'])[:16]:16} {str(r['hint']):5} {r['n']:>3}/{r['ok']:<4} "
            f"{r['steps_mean']:>7.1f}±{r['steps_sd']:<7.1f} "
            f"{r['cost_mean']:>10.4f}±{r['cost_sd']:<8.4f}"
        )
    return "\n".join(lines)


def flag_of(summary: dict) -> str | None:
    """从 summary 取 flag。新 run 直接读 summary['flag']，老 run 才反查 writeup。"""
    if summary.get("flag"):
        return str(summary["flag"])
    if summary.get("answer"):
        return str(summary["answer"])
    expect = summary.get("expect")
    run_dir = ROOT / "runs" / str(summary.get("run"))
    wp = run_dir / "writeup.md"
    if wp.exists():
        text = wp.read_text(encoding="utf-8")
        m = re.search(r"```\n(flag\{[^}\n]*\})\n```", text)
        if m:
            return m.group(1)
    return expect
