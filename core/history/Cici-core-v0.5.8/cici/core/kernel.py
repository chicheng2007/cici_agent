"""Cici 内核：一个循环、一份消息历史、一次模型调用。

内核只做四件事：维护历史、调模型、分派、判断停。
它不知道任何具体工具，不知道 CTF，不知道 flag —— 那些都在外面。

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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from .events import Event
from .llm import LLMError, extract_usage, sanitize, tool_calls_of
from .record import FORMAT_VERSION, FormatError, Recorder, load_state

ORPHAN_TEXT = "[未执行：run 已中止，此调用没有结果]"


class LLM(Protocol):
    def chat(self, messages: list[dict], tools: list[dict]) -> dict: ...


# ---------------------------------------------------------------- 数据结构
@dataclass
class Budget:
    """预算：步数 / token / 秒 / 钱，任一超限即收尾。

    price_* 单位是「元 / 百万 token」。cache_hit 单价单独给，
    因为 DeepSeek 缓存命中比未命中便宜约 50 倍。

    meter_blind_limit / meter_blind_ratio：缺 usage 的两种止损。
    缺 usage 时按估算值计费（不是 0）——记 0 只会低估真实成本，
    让预算被静默击穿，恰好反了「防超支」的初衷。
    """

    steps: int = 40
    tokens: int | None = None
    seconds: float | None = None
    cost: float | None = None
    price_in: float = 0.0
    price_out: float = 0.0
    price_in_cached: float | None = None   # None = 与 price_in 相同（保守）
    meter_blind_limit: int = 3             # 连续缺 usage 的止损阈值，0 = 不限
    meter_blind_ratio: float = 0.3         # 估算成本占比超过它 → metering unreliable

    def charge(self, usage: dict) -> float:
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        cache_hit = int(usage.get("cache_hit_tokens") or 0)
        cache_hit = max(0, min(cache_hit, prompt))
        cached_price = self.price_in if self.price_in_cached is None else self.price_in_cached
        return (
            (prompt - cache_hit) * self.price_in
            + cache_hit * cached_price
            + completion * self.price_out
        ) / 1_000_000


@dataclass
class Task:
    instruction: str
    workspace: Path = field(default_factory=lambda: Path("."))
    # 成功判据：内核把「本次 run 新增的消息」交给它，与压缩无关。
    success: Callable[[list[dict]], bool] | None = None
    budget: Budget = field(default_factory=Budget)
    resume_from: Path | None = None
    # 续跑时判据要不要连旧历史一起看。默认关（行为与 0.5.7 一致）；
    # 打开后 success 会看到 system / 首条 user，因此 system prompt 里不能写 flag 字样。
    judge_history: bool = False


@dataclass
class Result:
    reason: str            # answer | success | steps | budget | interrupted | fatal
    answer: str | None
    messages: list[dict] = field(default_factory=list)
    steps: int = 0
    usage: dict = field(default_factory=dict)
    cost: float = 0.0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.reason in ("answer", "success")

    @property
    def reasoning_tokens(self) -> int:
        return int(self.usage.get("reasoning_tokens") or 0)

    @property
    def cache_hit_tokens(self) -> int:
        return int(self.usage.get("cache_hit_tokens") or 0)

    @property
    def cache_miss_tokens(self) -> int:
        return int(self.usage.get("cache_miss_tokens") or 0)

    @property
    def last_text(self) -> str | None:
        """非 answer/success 终态时，最后一段有用正文在这里，不在 answer。"""
        for m in reversed(self.messages):
            if m.get("role") == "assistant" and m.get("content"):
                return m["content"]
        return None

    @property
    def cache_hit_rate(self) -> float:
        """只统计有用量测的步：盲区步不进分母。"""
        total = self.cache_hit_tokens + self.cache_miss_tokens
        return round(self.cache_hit_tokens / total, 4) if total else 0.0


# ---------------------------------------------------------------- 不变量工具
def _deadline(start: float, seconds: float | None) -> float | None:
    """把「起跑时刻 + 预算秒数」换成绝对截止时刻（monotonic）。"""
    return start + seconds if seconds else None


def heal_orphan_tool_calls(msgs: list[dict]) -> list[dict]:
    """给所有没有应答的 tool_calls 补哨兵 tool 消息。

    从后往前扫每一个 assistant-with-tool_calls（不是只补最后一个），
    插在该 assistant 的 tool 块末尾，保持顺序与 id 一致。
    """
    inserts: list[tuple[int, int, dict]] = []
    for i in range(len(msgs) - 1, -1, -1):
        m = msgs[i]
        if m.get("role") != "assistant" or not m.get("tool_calls"):
            continue
        j = i + 1
        while j < len(msgs) and msgs[j].get("role") == "tool":
            j += 1
        answered = {msgs[k].get("tool_call_id") for k in range(i + 1, j)}
        for c in m["tool_calls"]:
            cid = c.get("id") or ""
            if cid in answered:
                continue
            inserts.append((j, len(inserts), {
                "role": "tool",
                "tool_call_id": cid,
                "name": (c.get("function") or {}).get("name", ""),
                "content": ORPHAN_TEXT,
            }))
    added: list[dict] = []
    # 同一位置有多个哨兵时，按原顺序倒着插，插完才是正序（insert 会右推）
    for pos, order, msg in sorted(inserts, key=lambda x: (-x[0], -x[1])):
        msgs.insert(pos, msg)
        added.append(msg)
    if len(added) > 1:
        # added 是「插入顺序」（与历史方向相反），而调用方拿它落盘 / 进判据视图 ——
        # 必须是历史里的先后顺序，否则 JSONL 重建出的消息顺序与内存相反，
        # resume 时模型看到的对话与中断前不一致。
        wanted = {id(m) for m in added}
        added = [m for m in msgs if id(m) in wanted]
    return added


def _unit_sig(unit: list[dict]) -> str:
    """单元的内容指纹：用于判断「追加的单元是不是旧单元的副本」。

    非 JSON 类型的字段退化到 repr（含 id），宁可漏判也不误拒合法压缩。
    """
    try:
        return json.dumps(unit, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(unit)


def verify_pairing(msgs: list[dict]) -> str | None:
    """检查 tool_call 与 tool 消息是否自洽。返回问题描述或 None。"""
    open_calls: list[str] = []
    for i, m in enumerate(msgs):
        role = m.get("role")
        if role == "assistant":
            for c in m.get("tool_calls") or []:
                open_calls.append(c.get("id") or f"?{i}")
        elif role == "tool":
            cid = m.get("tool_call_id")
            if cid in open_calls:
                open_calls.remove(cid)
            else:
                return f"第 {i} 条 tool 消息引用了不存在的 tool_call_id={cid}"
    if open_calls:
        return f"{len(open_calls)} 个 tool_call 没有对应 tool 消息: {open_calls[:3]}"
    return None


def units_of(msgs: list[dict]) -> list[list[dict]]:
    """把历史切成不可分割的单元：一个 assistant turn + 它的全部 tool 消息。"""
    units: list[list[dict]] = []
    i = 0
    while i < len(msgs):
        m = msgs[i]
        if m.get("role") == "assistant" and m.get("tool_calls"):
            unit = [m]
            j = i + 1
            while j < len(msgs) and msgs[j].get("role") == "tool":
                unit.append(msgs[j])
                j += 1
            units.append(unit)
            i = j
        else:
            units.append([m])
            i += 1
    return units


def _is_subsequence(kept: list[list[dict]], old: list[list[dict]]) -> bool:
    """kept 是否按顺序、逐字节相等地出现在 old 里。"""
    pos = 0
    for unit in kept:
        found = False
        while pos < len(old):
            if old[pos] == unit:
                pos += 1
                found = True
                break
            pos += 1
        if not found:
            return False
    return True


def _unit_ids(unit: list[dict]) -> set[str]:
    ids: set[str] = set()
    for m in unit:
        if m.get("tool_call_id"):
            ids.add(str(m["tool_call_id"]))
        for c in m.get("tool_calls") or []:
            if c.get("id"):
                ids.add(str(c["id"]))
    return ids


def check_rewrite(
    old_msgs: list[dict], new_msgs: list[dict], keep_last_units: int = 0
) -> tuple[bool, str]:
    """压缩钩子的合法性检查。返回 (是否接受, how)。

    how ∈ noop / prune / append / prune+append / 拒绝原因。

    允许：保留一段旧单元（逐字节相等、可跳着删整单元）+ 末尾追加若干全新单元。
    拒绝：中间插入、原地改保留字节、同时删改、追加复用旧 id、删头、破坏 keep_last。

    keep_last_units 比对的是**保留段（kept）的尾部**，不是整条新历史的尾部：
    否则「保留旧单元 + 追加摘要」这种标准压缩会被追加单元顶掉位置、必然违规。
    """
    if new_msgs == old_msgs:
        return True, "noop"

    old_units = units_of(old_msgs)
    new_units = units_of(new_msgs)
    if not new_units:
        return False, "新历史为空"

    # 头部保护：system 与首条 user 删掉 = 模型失锚或丢掉题面
    head_len = min(2, len(old_units))
    if new_units[:head_len] != old_units[:head_len]:
        return False, "头部单元（system / 首条 user）不可删除或修改"

    old_ids: set[str] = set()
    for m in old_msgs:
        old_ids |= _unit_ids([m])
    old_sigs = {_unit_sig(u) for u in old_units}

    reasons: list[str] = []
    for split in range(len(new_units), -1, -1):
        kept, added = new_units[:split], new_units[split:]
        if any(_unit_ids(unit) & old_ids for unit in added):
            reasons.append("追加单元复用了旧的 tool_call id")
            continue
        # 追加的必须是「全新」单元：把旧单元搬到末尾（重排）或贴一份副本（重复）
        # 同样破坏「永不重排」——带 tool_call id 的搬运会被上一条拦住，
        # 纯文本消息则会从这条漏过去。
        if any(_unit_sig(unit) in old_sigs for unit in added):
            reasons.append("追加单元是旧单元的副本（重排或重复）")
            continue
        if not _is_subsequence(kept, old_units):
            reasons.append("保留部分不是旧单元的按序子集（可能原地改了字节）")
            continue
        if keep_last_units:
            k = min(keep_last_units, len(old_units), len(kept))
            if kept[-k:] != old_units[-k:]:
                reasons.append(f"最近 {keep_last_units} 个旧单元必须原样保留")
                continue
        if not added:
            return True, "prune"
        if kept == old_units:
            return True, "append"
        return True, "prune+append"

    uniq = list(dict.fromkeys(reasons))
    return False, "；".join(uniq) or "既不是删除整单元，也不是合法的末尾追加"


# ---------------------------------------------------------------- 内核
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
        self.max_calls_per_step = max_calls_per_step
        self.stagnation_window = stagnation_window
        self.strict_resume = strict_resume
        self.keep_last_units = keep_last_units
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
        if self.recorder:
            self.recorder.append(kind, step, data)

    # ---------- 主循环
    def run(self, task: Task) -> Result:
        budget = task.budget
        # 上一次 run 的软停标志由 _finish 清除；这里只清「打转」观测窗口
        self._recent.clear()
        self._last_step_cost = 0.0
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
            run_tail = [copy.deepcopy(m) for m in msgs]
        else:
            run_tail = [copy.deepcopy(m) for m in healed]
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
                clean["tool_calls"] = [self._as_tool_call(c) for c in calls]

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
                        tmsg = self._sentinel(rest)
                        self._record("message", step, tmsg)
                        msgs.append(tmsg)
                        run_tail.append(copy.deepcopy(tmsg))
                    break
                self._emit("tool_start", step, name=c["name"], arguments=c["arguments"])
                result = self._safe_dispatch(c)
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
                self.recorder = Recorder(path, model=getattr(self.llm, "model", None))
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
        if task.resume_from:
            msgs = load_state(task.resume_from)["messages"]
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

    def _as_tool_call(self, c: dict) -> dict:
        """把合成调用规范成 assistant.tool_calls 的形状。

        arguments 用**已经解析过的对象**，不用 raw：
        `<tool_call>` 的 raw 是外层 envelope、`Action:` 的 raw 带前导换行，
        直接抄会把 envelope 当成工具参数（R1 的 400 故障换个入口复发）。
        """
        args = c.get("arguments")
        raw = args if isinstance(args, str) else json.dumps(args or {}, ensure_ascii=False)
        return {"id": c["id"], "type": "function",
                "function": {"name": c["name"], "arguments": raw}}

    def _apply_before_call(self, msgs: list[dict], step: int) -> list[dict]:
        """压缩钩子：策略外挂，返回的自洽性与前缀稳定性由内核强制校验。"""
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
            epoch = self.recorder.checkpoint(new_msgs, step)   # 快照 + 开新 epoch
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
        last: LLMError | None = None
        attempts = max(1, self.max_retries)   # 0 表示「不重试」，但仍要试一次
        for attempt in range(attempts):
            if deadline is not None and time.monotonic() > deadline:
                raise last or LLMError("budget.seconds 已耗尽，放弃重试")
            try:
                return self.llm.chat(msgs, self.tools)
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

    def _safe_dispatch(self, c: dict) -> str:
        """工具异常一律变成字符串回填；参数解析失败则不执行，让模型重来。"""
        if c.get("parse_error"):
            return (
                f"工具未执行：参数不是合法 JSON（{c['parse_error']}）。"
                f"请重新调用 {c['name']}，arguments 必须是单个 JSON 对象。原始参数：{str(c.get('raw'))[:400]}"
            )
        try:
            out = self.dispatch(c["name"], c.get("arguments") or {})
        except Exception as e:
            return f"工具执行失败: {type(e).__name__}: {e}"
        if isinstance(out, str):
            return out
        try:
            return json.dumps(out, ensure_ascii=False)
        except (TypeError, ValueError):
            return str(out)

    def _sentinel(self, c: dict) -> dict:
        return {"role": "tool", "tool_call_id": c["id"], "name": c["name"], "content": ORPHAN_TEXT}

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
