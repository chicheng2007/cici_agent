"""模型注册表：按名字取适配器。

    reg = ProviderRegistry(default="deepseek")
    reg.register("deepseek", OpenAILLM(base_url="https://api.deepseek.com", ...))
    reg.register("glm", OpenAILLM(base_url="https://open.bigmodel.cn/api/paas/v4", ...))
    rt = Runtime(reg.get("glm"), ...)

不做的事：不做路由/降级/限流——那是上层策略，注册表只负责「名字 → 适配器」。
"""
from __future__ import annotations


class ProviderRegistry:
    def __init__(self, default: str | None = None) -> None:
        self._providers: dict[str, object] = {}
        self.default = default

    def register(self, name: str, llm, *, replace: bool = False) -> "ProviderRegistry":
        if not name:
            raise ValueError("provider 必须有名字")
        if name in self._providers and not replace:
            raise ValueError(f"provider 已存在：{name}（要覆盖用 replace=True）")
        self._providers[name] = llm
        if self.default is None:
            self.default = name
        return self

    def get(self, name: str | None = None):
        key = name or self.default
        if key is None:
            raise KeyError("没有默认 provider")
        try:
            return self._providers[key]
        except KeyError:
            raise KeyError(f"未注册的 provider：{key}（已注册：{sorted(self._providers)}）") from None

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._providers)

    def __contains__(self, name: object) -> bool:
        return name in self._providers

    def __len__(self) -> int:
        return len(self._providers)

    def __repr__(self) -> str:
        return f"<ProviderRegistry {sorted(self._providers)} default={self.default!r}>"


__all__ = ["ProviderRegistry"]
