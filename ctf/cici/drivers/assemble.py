"""Kernel 的唯一装配点。

以前 Kernel 构造手写在 5 处（runner / bridge._make_kernel / bridge resume / chat / main.resume），
每处传一份参数子集 —— 漏传过压缩（TUI/chat）与 state_facts。以后加开关只改这里。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..core import Kernel, Recorder
from ..providers import context_window_for_ref, env_bool
from . import compact as _compact


def _llm_window(llm, model: str) -> int:
    """按模型引用取上下文窗口（逐模型/端点声明 → env → 表 → 探测 → 128K）。"""
    base = getattr(llm, "base_url", "") or ""
    key = getattr(llm, "api_key", "") or ""
    ref = model or str(getattr(llm, "model", "") or "")
    return context_window_for_ref(ref, base_url=base, api_key=key)[0]


@dataclass
class Assemble:
    """build_kernel 的开关；默认值 = 现行 cici run 的行为。"""
    model: str = ""
    ws: Path | str = ""
    compact: bool = True                   # 挂 Compactor + 压缩后 state_facts
    facts_cwd: str = ""                    # 空 → str(ws)
    replay_reasoning: bool | None = None   # None → CICI_REPLAY_REASONING（默认 True）
    escape_after: Callable[[dict], str | None] | None = None
    after_dispatch: Callable[..., str] | None = None
    repeat_block_after: int = 3
    review_every: int = 8
    stagnation_threshold: int = 0
    stagnation_window: int = 0
    budget_wrapup: bool = True
    strict_resume: bool = False
    keep_last_units: int = 0
    general_chat: bool = False  # 仅通用会话启用独立摘要策略


def build_kernel(*, llm, dispatch, system: str, tools: list[dict] | None = None,
                 recorder: Recorder | None = None, on_event=None, inbox=None,
                 interactive: bool = False,
                 opts: Assemble | None = None) -> tuple[Kernel, dict[str, Any]]:
    o = opts or Assemble()
    compactor = None
    if o.compact:
        compactor = _compact.Compactor(
            llm, context_tokens=_llm_window(llm, o.model),
            general_chat=o.general_chat)
    box: dict[str, Any] = {}
    facts_cwd = o.facts_cwd or str(o.ws)

    def _facts(step: int) -> dict:
        return _compact.state_facts_of(box.get("kernel"), step, facts_cwd)

    replay = (env_bool("CICI_REPLAY_REASONING", True)
              if o.replay_reasoning is None else o.replay_reasoning)
    k = Kernel(
        llm=llm, dispatch=dispatch, tools=tools or [], system=system,
        recorder=recorder, on_event=on_event, inbox=inbox, interactive=interactive,
        before_call=compactor,
        state_facts=(_facts if compactor is not None else None),
        replay_reasoning=replay,
        escape_after=o.escape_after, after_dispatch=o.after_dispatch,
        repeat_block_after=o.repeat_block_after, review_every=o.review_every,
        stagnation_threshold=o.stagnation_threshold,
        stagnation_window=o.stagnation_window,
        budget_wrapup=o.budget_wrapup, strict_resume=o.strict_resume,
        keep_last_units=o.keep_last_units,
    )
    box["kernel"] = k
    if compactor is not None:
        compactor.on_usage = k.report_external_usage
        compactor.on_event = getattr(k, "_emit", None)
    return k, {"compactor": compactor, "opts": o}


def swap_llm(kernel: Kernel, hooks: dict | None, llm, model: str) -> None:
    """`/model` 换模型：kernel.llm 与压缩器的 llm / 上下文窗口同步。"""
    kernel.llm = llm
    if not hooks:
        return
    o = hooks.get("opts")
    if isinstance(o, Assemble):
        o.model = model
    c = hooks.get("compactor")
    if c is not None:
        c.llm = llm
        c.context_tokens = _llm_window(llm, model)
