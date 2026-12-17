"""Cici 内核：一个循环、一份消息历史、一次模型调用。

内核只做四件事：维护历史、调模型、分派、判断停。
数据结构在 `models.py`，历史不变量在 `invariants.py`，这里只有循环本身。

必须守住的不变量：
  1. 每个 tool_call 必有对应的 tool 结果消息（顺序与 id 一致）
  2. 历史只追加，永不重排、永不改写前缀（前缀缓存的前提）
  3. reasoning 内容不进历史
  4. 任何时刻 messages 可序列化（可 resume）
  5. 预算单点计数
  6. 异常不逃逸：工具异常回填给模型；模型异常退避重试后降级

两个视图：
  msgs      模型视图，可被 before_call 压缩（管缓存与上下文长度）
  run_tail  判据视图，本次 run 每条新消息都 append，压缩无权动它
"""
from __future__ import annotations

import copy
import itertools
import json
import time
import uuid
from collections import deque
from functools import partial
from pathlib import Path
from typing import Any, Callable

from .dispatch import as_tool_call, dispatch_tool, sentinel
from .events import Event
from .invariants import check_rewrite, heal_orphan_tool_calls, units_of, verify_pairing
from .ports import LLM, LLMError
from .models import Budget, Result, Task, estimate_step_cost
from .parsing import sanitize, tool_calls_of
from .usage import extract_usage
from ..storage.record import FormatError, Recorder, load_state

__all__ = [
    "Kernel", "LLM", "Budget", "Task", "Result",
    "check_rewrite", "heal_orphan_tool_calls", "units_of", "verify_pairing",
]


# ---------------------------------------------------------------- 内核
def _deadline(start: float, seconds: float | None) -> float | None:
    """把「起跑时刻 + 预算秒数」换成绝对截止时刻（monotonic）。"""
    return start + seconds if seconds else None


class Kernel:
    DEFAULT_SYSTEM = (
        "你是 Cici，一个在本地工作区里干活的 agent。"
        "一次只做一件事：先看清楚，再动手；每次调用工具只解决一个问题。"
    )

    def __init__(
        self,
        llm: LLM,
        dispatch: Callable[[str, dict], str],
        tools: list[dict] | None = None,
        system: str | None = None,
        recorder: Recorder | None = None,
        on_event: Callable[[Event], None] | None = None,
        max_retries: int = 4,
        retry_base: float = 1.0,
        before_call: Callable[[list[dict]], list[dict]] | None = None,
        max_calls_per_step: int | None = None,
        stagnation_window: int = 0,   # <=1 等价关闭（repeat_count 恒 0），建议 >=3
        strict_resume: bool = False,
        keep_last_units: int = 0,
        stream: bool = False,
        recorder_factory: Callable[[Path], Recorder] | None = None,
    ) -> None:
        self.llm = llm
        self.dispatch = dispatch
        self.tools = tools or []
        self.system = system or self.DEFAULT_SYSTEM
        self.recorder = recorder
        self.on_event = on_event
        self.max_retries = max_retries
        self.retry_base = retry_base
        self.before_call = before_call
        self._before_trigger = getattr(before_call, "trigger_msgs", 0) if before_call else 0
        self.max_calls_per_step = max_calls_per_step
        self.stagnation_window = stagnation_window
        self.strict_resume = strict_resume
        self.keep_last_units = keep_last_units
        #: 适配器实现了 `chat_stream` 且这里为 True 时，逐 token 发 `assistant_delta`
        self.stream = bool(stream)
        # 存储端口：默认写 JSONL，想换实现（SQLite / 远端）时替换一个工厂即可。
        # 只在 resume 里调用一次，不在热路径上，不做抽象层。
        # 用 partial 而不是 lambda：lambda 捕获 self 会造出 Kernel ↔ 闭包引用环，
        # 大量构造/丢弃 Kernel 时只能等 GC，基准里能测出 ~12% 的额外开销。
        self.recorder_factory = recorder_factory or partial(
            Recorder, model=getattr(self.llm, "model", None))
        # 只用于校验文本伪调用，不用于分派（分派仍然盲调）
        # tools 是外部组装的数据：function 不是 dict / 元素不是 dict 都不能把构造带走
        self.tool_names: set[str] = set()
        for t in self.tools:
            fn = t.get("function") if isinstance(t, dict) else None
            name = fn.get("name") if isinstance(fn, dict) else None
            if isinstance(name, str) and name:
                self.tool_names.add(name)
        self._stop = False
        self._recent: deque[str] = deque(maxlen=max(1, stagnation_window or 0))
        self._meter_blind = 0
        self._pending_usage: list[tuple[str, dict]] = []
        self._last_step_cost = 0.0
        # 判据视图的现场：压缩时如果要写 checkpoint，就把 run_tail 一起快照下来
        self._judge_history = False
        self._run_tail: list[dict] | None = None
        self._resume_run_tail: list[dict] | None = None

    # ---------- 压缩钩子
    def set_before_call(self, fn) -> None:
        """挂/换压缩钩子，并同步  缓存。

        策略可以声明 ：消息数不超过它时「一定不需要处理」，
        内核据此跳过快照与调用（快照是每步一次整条历史 deepcopy，实测 34µs/步）。
        直接用  赋值不会更新缓存——缓存保持旧值（保守：不跳过）。
        """
        self.before_call = fn
        self._before_trigger = getattr(fn, "trigger_msgs", 0) if fn is not None else 0

    # ---------- 外部控制
    def request_stop(self) -> None:
        """软停：当前步收尾，历史已落盘，可 resume。"""
        self._stop = True

    def close(self) -> None:
        """关闭内核持有的 Recorder（resume 自动建的那个）。"""
        if self.recorder is not None:
            try:
                self.recorder.close()
            except Exception:
                pass

    def report_external_usage(self, source: str, usage: dict) -> None:
        """策略内部自己调 LLM（如 before_call 的压缩器）时，必须把用量回报进来。

        否则内核报告的 cost 是错的，`--budget 2` 变成假预算。
        """
        if usage:
            self._pending_usage.append((source, extract_usage(usage)))

    # ---------- 观测 / 记录
    def _emit(self, kind: str, step: int, **data: Any) -> None:
        if self.on_event:
            try:
                self.on_event(Event(kind, step, data))
            except Exception:
                pass  # 观测端出错不能影响内核

    def _record(self, kind: str, step: int, data: Any) -> None:
        if not self.recorder:
            return
        try:
            self.recorder.append(kind, step, data)
        except Exception as e:
            # 记录失败不能带走 run：close() 后再跑、磁盘满、只读挂载都会走到这里。
            # 内核的职责是「把题做完」，日志尽力而为。
            self._emit("record_error", step, record_kind=kind,
                       error=f"{type(e).__name__}: {e}"[:200])

    # ---------- 主循环
    def run(self, task: Task) -> Result:
        budget = task.budget
        # 上一次 run 的软停标志由 _finish 清除；这里只清「打转」观测窗口
        self._recent.clear()
        self._last_step_cost = 0.0
        self._resume_run_tail = None
        self._judge_history = bool(task.judge_history)
        # 没设价格时「钱」维度根本没法量，但用户以为 --budget 2 在管事。警告一次。
        if budget.cost and not (budget.price_in or budget.price_out):
            self._emit("budget", 0, limit="cost", note="price_in/price_out 均为 0：cost 预算不会生效")
            self._record("budget", 0, {"limit": "cost",
                                       "note": "price_in/price_out are zero; cost budget is inert"})
        try:
            msgs = self._initial_messages(task)
        except FormatError as e:
            self._emit("fatal", 0, error=str(e))
            return Result(reason="fatal", answer=None, messages=[], error=str(e))

        healed = heal_orphan_tool_calls(msgs)
        for m in healed:
            self._record("message", 0, m)
        # 判据视图：默认只装本次 run 新增的消息（压缩无权动）。
        # judge_history=True 时以整段历史为种子（续跑场景：上一次已经拿到的 flag 不在
        # 「本次新增」里，默认语义下判据看不见它）。仍是深拷贝，与 msgs 解绑。
        if task.judge_history:
            # 续跑且 checkpoint 里存过判据视图 → 用它（精确等于中断那一刻，含被 prune 掉的早期证据）；
            # 否则退回当前历史。
            seed = self._resume_run_tail or msgs
            run_tail = [copy.deepcopy(m) for m in seed]
        else:
            run_tail = [copy.deepcopy(m) for m in healed]
        self._run_tail = run_tail
        if healed:
            self._emit("healed", 0, count=len(healed))
            self._record("healed", 0, {"count": len(healed)})

        self._synth_salt = uuid.uuid4().hex[:8]   # 合成 id 跨进程唯一（F1）；8 hex = 4.3B 空间
        self._call_uid = itertools.count(1)       # provider 不给 id 时按消息递增，跨消息也不撞
        start = time.monotonic()
        usage_total = {
            "prompt_tokens": 0, "completion_tokens": 0, "cache_hit_tokens": 0,
            "cache_miss_tokens": 0, "reasoning_tokens": 0, "total_tokens": 0,
        }
        cost = 0.0
        est_cost = 0.0
        step = 0
        self._meter_blind = 0
        # 不在这里清空 _pending_usage：run 与 run 之间策略调模型的用量
        # 属于「下一次 run 之前就花了」的钱，丢掉它等于预算静默漂移。

        try:
            total_steps = max(0, int(budget.steps or 0))
        except (TypeError, ValueError):
            total_steps = 0   # steps=None / "many" 这类误用：不跑，而不是抛 TypeError 逃逸

        for step in range(1, total_steps + 1):
            if self._stop:
                return self._finish("interrupted", None, msgs, step - 1, usage_total, cost)

            # 压缩钩子：策略外挂，内核用快照比对内容身份
            if self.before_call:
                msgs = self._apply_before_call(msgs, step)

            # 策略内部自己调的模型，用量在这里并入
            while self._pending_usage:
                src, u = self._pending_usage.pop(0)
                for k in usage_total:
                    usage_total[k] += u.get(k, 0) or 0
                charged = budget.charge(u)
                cost += charged
                self._emit("external_usage", step, source=src, cost=round(charged, 6),
                           cache_hit_tokens=u.get("cache_hit_tokens", 0),
                           reasoning_tokens=u.get("reasoning_tokens", 0))
                self._record("external_usage", step,
                             {"source": src, "usage": u, "cost": round(charged, 6)})

            # 压缩自己花的钱也要当场拦住：不然下一步模型调用已经按了，等于多付一步
            if budget.cost and cost > budget.cost:
                self._emit("budget", step, limit="cost", used=round(cost, 4), source="compaction")
                return self._finish("budget", None, msgs, step - 1, usage_total, cost,
                                    error="cost exceeded after compaction")

            if budget.seconds and time.monotonic() - start > budget.seconds:
                self._emit("budget", step, limit="seconds")
                return self._finish("budget", None, msgs, step - 1, usage_total, cost)

            self._emit("step_start", step)
            try:
                msg = self._chat_with_retry(msgs, step, deadline=_deadline(start, budget.seconds))
            except LLMError as e:
                self._emit("fatal", step, error=str(e))
                self._record("fatal", step, {"error": str(e)})
                return self._finish("fatal", None, msgs, step - 1, usage_total, cost, error=str(e))

            finish_reason = msg.pop("_finish_reason", None)
            raw_usage = msg.pop("_usage", {}) or {}
            if finish_reason == "length":
                # 不说的话，answer 是半句、判据失败也无痕迹。只留证据，不自动重试：
                # 重试会把已花掉的 token 再花一遍，是否重来交给 driver。
                self._emit("llm_truncated", step, model=getattr(self.llm, "model", None))
                self._record("llm_truncated", step, {"model": getattr(self.llm, "model", None)})
            blind_exceeded = False
            if not raw_usage:
                # 没有 usage 时不能记 0：记 0 = 低估 = 预算静默击穿
                self._meter_blind += 1
                est = self._estimate_step_cost(budget, cost, step, msgs)
                cost += est
                est_cost += est
                self._emit("metering_gap", step, model=getattr(self.llm, "model", None),
                           streak=self._meter_blind, estimated_cost=round(est, 6))
                self._record("metering_gap", step, {
                    "model": getattr(self.llm, "model", None),
                    "streak": self._meter_blind,
                    "estimated_cost": round(est, 6),
                })
                blind_exceeded = bool(budget.meter_blind_limit and self._meter_blind >= budget.meter_blind_limit)
            else:
                self._meter_blind = 0
                usage = extract_usage(raw_usage)
                if usage.get("anomalies"):
                    detail = "; ".join(usage["anomalies"])
                    self._emit("metering_gap", step, reason=detail)
                    self._record("metering_gap", step, {"anomalies": usage["anomalies"]})
                for k in usage_total:
                    usage_total[k] += usage.get(k, 0) or 0
                charged = budget.charge(usage)
                cost += charged
                self._last_step_cost = charged

            # salt 里带递增号：一旦 provider 不给 id，纯 call_0 会在同一对话里到处重名
            # （tool_call_id 必须唯一，否则配对与 resume 都是碰运气）。
            clean = sanitize(msg, salt=f"{self._synth_salt}_{next(self._call_uid)}_")
            calls = tool_calls_of(clean, valid_names=self.tool_names)
            # 文本伪调用：把合成出来的 calls 回填到 assistant 上，
            # 否则历史里会出现「tool 消息引用了一个不存在的 tool_call_id」
            # —— 下一轮真 provider 直接 400，压缩也会永久拒收这段历史。
            if calls and not clean.get("tool_calls"):
                for c in calls:
                    if c.get("synthetic"):
                        c["id"] = f"{c['id']}-{self._synth_salt}"
                clean["tool_calls"] = [as_tool_call(c) for c in calls]

            self._record("message", step, clean)
            msgs.append(clean)
            run_tail.append(copy.deepcopy(clean))

            self._emit("assistant", step, content=clean.get("content"),
                       tool_calls=[c["name"] for c in calls],
                       synthetic=any(c["synthetic"] for c in calls))

            # 计费盲区止损（放在落盘之后，本步模型输出不丢，孤儿由 _finish 自愈）
            if blind_exceeded:
                return self._finish(
                    "budget", None, msgs, step, usage_total, cost,
                    error=f"metering blind: 连续 {self._meter_blind} 步没有 usage，停止以免超支",
                )
            # 闪断绕过连续阈值：看累计估算占比（纯盲区交给上面的连续阈值）
            if usage_total["prompt_tokens"] and cost > 0 and est_cost > budget.meter_blind_ratio * cost:
                return self._finish(
                    "budget", None, msgs, step, usage_total, cost,
                    error=f"metering unreliable: 估算成本占比 {est_cost / cost:.0%} 过高",
                )

            # 模型不再要工具：先判成功判据，再判 answer
            if not calls:
                text = clean.get("content") or ""
                if self._check_success(task, run_tail, step):
                    return self._finish("success", text, msgs, step, usage_total, cost)
                return self._finish("answer", text, msgs, step, usage_total, cost)

            # 执行工具；软停 / 单步上限时，剩余调用补哨兵
            for i, c in enumerate(calls):
                if self._stop or (self.max_calls_per_step and i >= self.max_calls_per_step):
                    for rest in calls[i:]:
                        tmsg = sentinel(rest)
                        self._record("message", step, tmsg)
                        msgs.append(tmsg)
                        run_tail.append(copy.deepcopy(tmsg))
                    break
                self._emit("tool_start", step, name=c["name"], arguments=c["arguments"])
                result = dispatch_tool(self.dispatch, c)
                repeat = self._track_repeat(c, result)
                self._emit("tool_end", step, name=c["name"], chars=len(result),
                           error=c.get("parse_error"), repeat_count=repeat)
                tmsg = {"role": "tool", "tool_call_id": c["id"], "name": c["name"], "content": result}
                self._record("message", step, tmsg)
                msgs.append(tmsg)
                run_tail.append(copy.deepcopy(tmsg))

            # 判据先于预算早退：避免「赢在超支那一步」被记成 budget
            if self._check_success(task, run_tail, step):
                return self._finish("success", None, msgs, step, usage_total, cost)

            total_tokens = usage_total["prompt_tokens"] + usage_total["completion_tokens"]
            if budget.tokens and total_tokens > budget.tokens:
                self._emit("budget", step, limit="tokens", used=total_tokens)
                return self._finish("budget", None, msgs, step, usage_total, cost)
            if budget.cost and cost > budget.cost:
                self._emit("budget", step, limit="cost", used=round(cost, 4))
                return self._finish("budget", None, msgs, step, usage_total, cost)
            # 长工具跑完后再查一次秒，避免「早已超时还再付一次模型调用」
            if budget.seconds and time.monotonic() - start > budget.seconds:
                self._emit("budget", step, limit="seconds", used=round(time.monotonic() - start, 1))
                return self._finish("budget", None, msgs, step, usage_total, cost)

        return self._finish("steps", None, msgs, step, usage_total, cost)

    # ---------- 续跑
    def resume(
        self,
        path: str | Path,
        task: Task | None = None,
        instruction: str | None = None,
        strict: bool | None = None,
    ) -> Result:
        try:
            state = load_state(path)
        except FormatError as e:
            self._emit("fatal", 0, error=str(e))
            return Result(reason="fatal", answer=None, messages=[], error=str(e))

        msgs = state["messages"]
        if not msgs:
            err = f"没有可续跑的历史: {path}"
            self._emit("fatal", 0, error=err)
            self._record("fatal", 0, {"error": err})
            return Result(reason="fatal", answer=None, messages=[], error=err)

        # 没给 Recorder 就自动建一个：打开已有文件会自动播种 run_id / seq / epoch
        if self.recorder is None:
            try:
                self.recorder = self.recorder_factory(path)
            except Exception as e:
                err = f"续跑的记录不可写: {type(e).__name__}: {e}"
                self._emit("fatal", 0, error=err)
                self._record("fatal", 0, {"error": err})
                return Result(reason="fatal", answer=None, messages=msgs, error=err)

        strict = self.strict_resume if strict is None else strict
        problems: list[str] = []
        meta = state["meta"]
        llm_model = getattr(self.llm, "model", None)
        if meta.get("model") and llm_model and meta["model"] != llm_model:
            problems.append(f"model {meta['model']} -> {llm_model}")
        hist_instr = next((m.get("content") for m in msgs if m.get("role") == "user"), None)
        new_instr = (task.instruction if task else instruction) or ""
        if new_instr and hist_instr and str(new_instr).strip() != str(hist_instr).strip():
            problems.append("instruction 与历史不一致（可能接错了题）")
        if problems:
            self._emit("resume_mismatch", 0, problems=problems, strict=strict)
            self._record("resume_mismatch", 0, {"problems": problems, "strict": strict})
            if strict:
                return Result(reason="fatal", answer=None, messages=msgs,
                              error="续跑校验失败: " + "; ".join(problems))

        t = task or Task(instruction="", resume_from=Path(path))
        t.resume_from = Path(path)
        self._emit("step_start", 0, resumed_from=str(path), messages=len(msgs))
        return self.run(t)

    # ---------- 内部
    def _initial_messages(self, task: Task) -> list[dict]:
        if task.history:
            # 存储层已经把历史读出来了（SQLite 等）：直接用，不碰文件
            msgs = [dict(m) for m in task.history]
            if msgs and msgs[0].get("role") != "system":
                msgs.insert(0, {"role": "system", "content": self.system})
            if not msgs:
                msgs = [{"role": "system", "content": self.system}]
            return msgs
        if task.resume_from:
            state = load_state(task.resume_from)
            self._resume_run_tail = state.get("run_tail")
            msgs = state["messages"]
            if msgs:
                # JSONL 即真相：不再重复插 system；只在老格式缺 system 时补一条
                if msgs[0].get("role") != "system":
                    msgs.insert(0, {"role": "system", "content": self.system})
                    self._record("message", 0, msgs[0])
                return msgs
        msgs = [{"role": "system", "content": self.system}]
        if task.instruction:
            msgs.append({"role": "user", "content": task.instruction})
        if self.recorder:
            for m in msgs:
                self._record("message", 0, m)
        return msgs



    def _apply_before_call(self, msgs: list[dict], step: int) -> list[dict]:
        """压缩钩子：策略外挂，返回的自洽性与前缀稳定性由内核强制校验。"""
        # 策略可以声明 trigger_msgs：消息数不超过它时「一定不需要处理」。
        # 内核据此跳过快照与调用——快照是每步一次整条历史 deepcopy，实测 34µs/步，
        # 在「历史还短」的绝大多数步骤里纯属浪费。
        if self._before_trigger and len(msgs) <= self._before_trigger:
            return msgs
        snapshot = copy.deepcopy(msgs)   # 策略可以原地改，判据以快照为准
        try:
            new_msgs = self.before_call(msgs)
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            self._emit("compacted", step, ok=False, error=err)
            self._record("compacted", step, {"ok": False, "error": err})
            return snapshot
        if not isinstance(new_msgs, list) or not new_msgs:
            err = "before_call 必须返回非空 list"
            self._emit("compacted", step, ok=False, error=err)
            self._record("compacted", step, {"ok": False, "error": err})
            return snapshot
        # 元素必须是 dict：否则 check_rewrite 会抛 AttributeError 逃出 run()
        # （违反「异常不逃逸」），且策略的下游 bug 比压缩失败严重得多。
        if not all(isinstance(m, dict) for m in new_msgs):
            err = "before_call 返回的历史含非 dict 元素"
            self._emit("compacted", step, ok=False, error=err)
            self._record("compacted", step, {"ok": False, "error": err})
            return snapshot

        ok, how = check_rewrite(snapshot, new_msgs, self.keep_last_units)
        if not ok:
            self._emit("compacted", step, ok=False, error=how)
            self._record("compacted", step, {"ok": False, "error": how})
            return snapshot

        problem = verify_pairing(new_msgs)
        if problem:
            # 不接受破坏配对的历史：让模型 400 比拒绝更糟
            self._emit("compacted", step, ok=False, error=problem)
            self._record("compacted", step, {"ok": False, "error": problem})
            return snapshot

        if how == "noop":
            self._emit("compacted", step, ok=True, how="noop", before=len(snapshot), after=len(snapshot))
            return snapshot

        epoch = None
        if self.recorder:
            epoch = self.recorder.checkpoint(
                new_msgs, step,
                run_tail=self._run_tail if self._judge_history else None)   # 快照 + 开新 epoch
        self._emit("compacted", step, ok=True, how=how, before=len(snapshot),
                   after=len(new_msgs), epoch=epoch)
        self._record("compacted", step, {"ok": True, "how": how, "before": len(snapshot),
                                         "after": len(new_msgs), "epoch": epoch})
        return new_msgs

    def _chat_with_retry(self, msgs: list[dict], step: int,
                         deadline: float | None = None) -> dict:
        """重试两层止损：不可重试的错误立即抛；重试期间也不许越过 budget.seconds。

        只看步首那次时间检查是不够的：一次 180s 超时 × 4 次重试 = 12 分钟，
        budget.seconds 早就过了，内核却还在重试。
        """
        if self.stream and callable(getattr(self.llm, "chat_stream", None)):
            def call() -> dict:
                return self._collect_stream(msgs, step)
        else:
            def call() -> dict:
                return self.llm.chat(msgs, self.tools)

        last: LLMError | None = None
        attempts = max(1, self.max_retries)   # 0 表示「不重试」，但仍要试一次
        for attempt in range(attempts):
            if deadline is not None and time.monotonic() > deadline:
                raise last or LLMError("budget.seconds 已耗尽，放弃重试")
            try:
                return call()
            except LLMError as e:
                last = e
                if not getattr(e, "retryable", True) or attempt == attempts - 1:
                    raise
                delay = self.retry_base * (2 ** attempt)
                if deadline is not None and time.monotonic() + delay > deadline:
                    self._emit("retry", step, attempt=attempt + 1, delay=0,
                               error="budget.seconds 不足，放弃重试")
                    raise
                self._emit("retry", step, attempt=attempt + 1, delay=delay, error=str(e)[:200])
                self._record("retry", step, {"attempt": attempt + 1, "error": str(e)[:200]})
                if delay:
                    time.sleep(delay)
        raise last or LLMError("no llm attempt configured")





    def _track_repeat(self, c: dict, result: str) -> int:
        """原地打转的观测：最近 stagnation_window 次里，同工具+同参数+同结果出现几次。

        窗口装不下第二次出现时恒为 0 —— 等价于关闭该观测，不报错。
        想真看到重复，至少设 3。
        """
        if not self.stagnation_window:
            return 0
        key = f"{c['name']}:{hash(json.dumps(c.get('arguments'), sort_keys=True, ensure_ascii=False))}:{hash(result)}"
        self._recent.append(key)
        n = sum(1 for k in self._recent if k == key)
        return n if n >= 2 else 0

    def _estimate_step_cost(self, budget: Budget, cost_so_far: float, step: int,
                            msgs: list[dict] | None = None) -> float:
        """缺 usage 时的保守估算：历史均值 / 上一步成本取大 → 预算均分 → 字符数粗估。

        只用均值会系统性低估：上下文单调变长，真实成本在涨，均值永远追不上。
        上一步的实际成本是更好的下界。
        """
        if step > 1 and cost_so_far > 0:
            return max(cost_so_far / (step - 1), self._last_step_cost)
        if budget.cost and budget.steps:
            return budget.cost / max(budget.steps, 1)
        if msgs and (budget.price_in or budget.price_out):
            chars = sum(len(str(m.get("content") or "")) for m in msgs)
            return (chars / 4) * (budget.price_in + budget.price_out) / 1_000_000
        return 0.0

    def _collect_stream(self, msgs: list[dict], step: int) -> dict:
        """把增量聚合成一条 assistant 消息，同时逐段发 `assistant_delta`。

        聚合成与 `chat()` 相同的形状（`content` / `tool_calls` / `_usage` / `_finish_reason`），
        后面的 `sanitize` / 分派 / 记录都不用区分流式与否。
        """
        text: list[str] = []
        calls: dict[int, dict] = {}
        usage: dict = {}
        finish = None
        for chunk in self.llm.chat_stream(msgs, self.tools):
            if not isinstance(chunk, dict):
                continue
            u = chunk.get("usage")
            if isinstance(u, dict) and u:
                usage = u
            fr = chunk.get("finish_reason")
            if fr:
                finish = fr
            delta = chunk.get("delta")
            if isinstance(delta, str) and delta:
                text.append(delta)
                self._emit("assistant_delta", step, delta=delta)
            for tc in chunk.get("tool_calls") or []:
                if not isinstance(tc, dict):
                    continue
                idx = tc.get("index", 0)
                if not isinstance(idx, int):
                    idx = 0
                cur = calls.setdefault(idx, {"id": "", "type": "function",
                                             "function": {"name": "", "arguments": ""}})
                cid = tc.get("id")
                if isinstance(cid, str) and cid:
                    cur["id"] = cid
                fn = tc.get("function")
                if isinstance(fn, dict):
                    name = fn.get("name")
                    if isinstance(name, str) and name:
                        cur["function"]["name"] += name
                    args = fn.get("arguments")
                    if isinstance(args, str) and args:
                        cur["function"]["arguments"] += args
        msg: dict = {"role": "assistant", "content": "".join(text) or None}
        if calls:
            msg["tool_calls"] = [calls[i] for i in sorted(calls)]
        msg["_usage"] = usage
        msg["_finish_reason"] = finish
        return msg

    def _check_success(self, task: Task, run_tail: list[dict], step: int) -> bool:
        if not task.success:
            return False
        try:
            return bool(task.success(run_tail))
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            self._emit("success_error", step, error=err)
            self._record("success_error", step, {"error": err})
            return False

    def _finish(self, reason: str, answer: str | None, msgs: list[dict], step: int,
                usage: dict, cost: float, error: str | None = None) -> Result:
        # 软停是一次性的：只作用于当前 run。在统一出口复位，
        # 否则同一个 Kernel 实例被复用（多题连跑）时会被上次的残留标志秒杀。
        self._stop = False
        # 所有退出路径统一自愈：孤儿 tool_call 补哨兵并落盘
        added = heal_orphan_tool_calls(msgs)
        for m in added:
            self._record("message", step, m)
        if added:
            self._emit("healed", step, count=len(added))
            self._record("healed", step, {"count": len(added)})

        # done 只在这里写一次，caller 不预记（否则 success 会出现两条）
        self._record("done", step, {"reason": reason, "answer": answer, "error": error})
        self._emit("done", step, reason=reason, answer=answer, cost=round(cost, 6))
        return Result(reason=reason, answer=answer, messages=msgs, steps=step,
                      usage=dict(usage), cost=round(cost, 6), error=error)
