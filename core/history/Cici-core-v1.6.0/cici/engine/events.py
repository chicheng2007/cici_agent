"""事件：内核向外发的一切观测都走这里，UI / 记录 / 测试都只需要消费事件。"""
from __future__ import annotations

from dataclasses import dataclass, field

KINDS = (
    "step_start",      # 一步开始
    "assistant",       # 模型回话（含/不含工具调用）
    "assistant_delta", # 流式增量（Kernel(stream=True) 且适配器实现了 chat_stream）
    "tool_start",      # 工具开始执行
    "tool_end",        # 工具结束（带 repeat_count 时表示在原地打转）
    "retry",           # 模型调用失败，准备重试
    "budget",          # 预算告警/超限
    "metering_gap",    # 供应商没返回 usage，本步无法计费
    "success_error",   # 成功判据自己抛异常了（留痕，不静默）
    "healed",          # 补齐了孤儿 tool_call
    "compacted",       # before_call 改写/压缩了历史
    "llm_truncated",   # 模型输出被 provider 截断（finish_reason=length）
    "record_error",    # 写记录失败（磁盘满 / 已 close），run 继续
    "external_usage",  # 策略内部调 LLM 后回报的用量
    "resume_mismatch",  # 续跑校验不一致
    "done",            # 正常结束
    "fatal",           # 不可恢复错误
)


#: 只由 Recorder 写入、内核不 emit 的 kind
RECORD_ONLY_KINDS = ("checkpoint",)


@dataclass
class Event:
    kind: str
    step: int
    data: dict = field(default_factory=dict)

    def __str__(self) -> str:
        extra = " ".join(f"{k}={v!r}" for k, v in self.data.items() if k != "content")
        return f"[{self.step:02d}] {self.kind} {extra}".strip()

__all__ = [
    "KINDS",
    "RECORD_ONLY_KINDS",
    "Event",
]
