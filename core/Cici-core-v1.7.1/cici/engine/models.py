"""内核的数据结构：预算、任务、结果。

这三个类不依赖任何其它内核模块，单独放一个文件，方便被 driver / CLI 直接 import，
也让 `kernel.py` 只剩「循环 + 钩子 + 收尾」。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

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
    # 外部直接给一份历史（存储层在 SQLite 之类的实现里读不出来时用）。
    # 与 resume_from 二选一；给了 history 就不读文件。
    history: list[dict] | None = None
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
        """非 answer/success 终态时，最后一段有用正文在这里，不在 answer。

        历史里的 content 已由 `sanitize` 归一成字符串；这里再兜一层，
        保证出口永远是 `str | None`（老记录 / 手写历史可能带 list）。
        """
        for m in reversed(self.messages):
            if m.get("role") == "assistant" and m.get("content"):
                c = m["content"]
                return c if isinstance(c, str) else str(c)
        return None

    @property
    def cache_hit_rate(self) -> float:
        """只统计有用量测的步：盲区步不进分母。"""
        total = self.cache_hit_tokens + self.cache_miss_tokens
        return round(self.cache_hit_tokens / total, 4) if total else 0.0


def estimate_step_cost(budget: Budget, cost_so_far: float, step: int,
                       last_step_cost: float = 0.0,
                       msgs: list[dict] | None = None) -> float:
    """缺 usage 时的保守估算：历史均值 / 上一步成本取大 → 预算均分 → 字符数粗估。

    只用均值会系统性低估：上下文单调变长，真实成本在涨，均值永远追不上。
    上一步的实际成本是更好的下界。
    """
    if step > 1 and cost_so_far > 0:
        return max(cost_so_far / (step - 1), last_step_cost)
    if budget.cost and budget.steps:
        return budget.cost / max(budget.steps, 1)
    if msgs and (budget.price_in or budget.price_out):
        chars = sum(len(str(m.get("content") or "")) for m in msgs)
        return (chars / 4) * (budget.price_in + budget.price_out) / 1_000_000
    return 0.0

__all__ = [
    "Budget",
    "Task",
    "Result",
    "estimate_step_cost",
]
