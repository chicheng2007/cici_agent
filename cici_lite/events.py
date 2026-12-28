from __future__ import annotations
from dataclasses import dataclass, field
KINDS = ('step_start', 'assistant', 'assistant_delta', 'tool_start', 'tool_end', 'retry', 'budget', 'metering_gap', 'success_error', 'healed', 'compacted', 'llm_truncated', 'record_error', 'external_usage', 'resume_mismatch', 'done', 'fatal')
RECORD_ONLY_KINDS = ('checkpoint',)
@dataclass
class Event:
    kind: str
    step: int
    data: dict = field(default_factory=dict)
    def __str__(self) -> str: extra = ' '.join((f'{k}={v!r}' for k, v in self.data.items() if k != 'content')); return f'[{self.step:02d}] {self.kind} {extra}'.strip()
__all__ = ['KINDS', 'RECORD_ONLY_KINDS', 'Event']
