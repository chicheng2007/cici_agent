from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
@dataclass
class Budget:
    steps: int = 40
    tokens: int | None = None
    seconds: float | None = None
    cost: float | None = None
    price_in: float = 0.0
    price_out: float = 0.0
    price_in_cached: float | None = None
    meter_blind_limit: int = 3
    meter_blind_ratio: float = 0.3
    def charge(self, usage: dict) -> float: prompt = int(usage.get('prompt_tokens') or 0); completion = int(usage.get('completion_tokens') or 0); cache_hit = int(usage.get('cache_hit_tokens') or 0); cache_hit = max(0, min(cache_hit, prompt)); cached_price = self.price_in if self.price_in_cached is None else self.price_in_cached; return ((prompt - cache_hit) * self.price_in + cache_hit * cached_price + completion * self.price_out) / 1000000
@dataclass
class Task:
    instruction: str
    workspace: Path = field(default_factory=lambda: Path('.'))
    success: Callable[[list[dict]], bool] | None = None
    budget: Budget = field(default_factory=Budget)
    resume_from: Path | None = None
    history: list[dict] | None = None
    judge_history: bool = False
@dataclass
class Result:
    reason: str
    answer: str | None
    messages: list[dict] = field(default_factory=list)
    steps: int = 0
    usage: dict = field(default_factory=dict)
    cost: float = 0.0
    error: str | None = None
    @property
    def ok(self) -> bool: return self.reason in ('answer', 'success')
    @property
    def reasoning_tokens(self) -> int: return int(self.usage.get('reasoning_tokens') or 0)
    @property
    def cache_hit_tokens(self) -> int: return int(self.usage.get('cache_hit_tokens') or 0)
    @property
    def cache_miss_tokens(self) -> int: return int(self.usage.get('cache_miss_tokens') or 0)
    @property
    def last_text(self) -> str | None:
        for m in reversed(self.messages):
            if m.get('role') == 'assistant' and m.get('content'):
                c = m['content']
                return c if isinstance(c, str) else str(c)
        return None
    @property
    def cache_hit_rate(self) -> float: total = self.cache_hit_tokens + self.cache_miss_tokens; return round(self.cache_hit_tokens / total, 4) if total else 0.0
def estimate_step_cost(budget: Budget, cost_so_far: float, step: int, last_step_cost: float=0.0, msgs: list[dict] | None=None) -> float:
    if step > 1 and cost_so_far > 0:
        return max(cost_so_far / (step - 1), last_step_cost)
    if budget.cost and budget.steps:
        return budget.cost / max(budget.steps, 1)
    if msgs and (budget.price_in or budget.price_out):
        chars = sum((len(str(m.get('content') or '')) for m in msgs))
        return chars / 4 * (budget.price_in + budget.price_out) / 1000000
    return 0.0
__all__ = ['Budget', 'Task', 'Result', 'estimate_step_cost']
