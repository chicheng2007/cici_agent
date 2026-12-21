"""审批策略：哪些工具要问、批准后记不记。

两层是分开的：
  - `Tool.requires_approval` 决定「这个工具要不要走审批通道」；
  - `ApprovalPolicy.require` 决定「走通道时要不要真的打扰前端」。
    不在名单里的（比如只读工具）直接放行。

`remember=True` 时，一次批准会把该工具从名单里拿掉——本会话后续同类调用不再问。
每个 `Session` 拿的是策略的一份拷贝，所以「记住」不会串到别的会话。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ApprovalPolicy:
    #: 需要人工裁决的工具名（[PI-ALIGN] exec → bash）
    require: set[str] = field(default_factory=lambda: {"bash"})
    #: 批准一次后，本会话内不再问同类工具
    remember: bool = False

    def needs(self, name: str) -> bool:
        return name in self.require

    def allow(self, name: str) -> None:
        self.require.discard(name)

    def copy(self) -> "ApprovalPolicy":
        return ApprovalPolicy(require=set(self.require), remember=self.remember)


__all__ = ["ApprovalPolicy"]
