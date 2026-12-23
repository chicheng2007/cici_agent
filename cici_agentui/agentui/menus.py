"""通用选择菜单：窗口化渲染 + ↑↓ / 数字 / Enter / q 输入协议。

/resume、/model、/settings 以前各写一套 _start/_render/move/_input/_close（约 290 行，
结构一模一样）。现在 Menu 管共性，各菜单只提供行渲染 label + 选中回调 on_pick。
/login 是多阶段向导（选平台 → 配 key → 设默认），不在 Menu 里。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

SUGGEST_VISIBLE = 6


def suggest_window(n: int, idx: int, vis: int = SUGGEST_VISIBLE) -> tuple[int, int]:
    """候选列表滚动窗口：返回 (start, vis)；让高亮项尽量留在窗口内。"""
    if n <= 0 or vis <= 0:
        return 0, 0
    v = min(vis, n)
    start = max(0, min(idx - v // 2, n - v))
    return start, v


@dataclass
class Menu:
    name: str                                        # "resume" | "model" | "settings"
    items: list                                      # 业务值：run dict / (model, ready) / setting key
    label: Callable[[int, Any, bool], str]           # (序号 i, item, 是否高亮) -> 一行 Rich markup
    on_pick: Optional[Callable[[Any], None]] = None
    on_cancel: Optional[Callable[[], None]] = None
    hint: str = "↑↓ 移动 · Enter/数字 选择 · q/Esc 取消"
    raw_fallback: bool = False                       # 非数字文本直接当值（resume tag / model 名）
    close_on_pick: bool = True                       # settings 切换后菜单不关
    idx: int = 0
    visible: int = SUGGEST_VISIBLE

    def move(self, delta: int) -> None:
        if self.items:
            self.idx = (self.idx + delta) % len(self.items)

    def render(self) -> str:
        n = len(self.items)
        if not n:
            return ""
        idx = self.idx % n
        start, vis = suggest_window(n, idx, self.visible)
        lines: list[str] = []
        if start > 0:
            lines.append(f"[dim]  ↑ 还有 {start} 条[/]")
        for i in range(start, start + vis):
            lines.append(self.label(i, self.items[i], i == idx))
        tail = n - (start + vis)
        if tail > 0:
            lines.append(f"[dim]  ↓ 还有 {tail} 条[/]")
        lines.append(self.hint)
        return "\n".join(lines)

    def handle(self, raw: str) -> str:
        """纯判定，不碰 UI。返回 'cancel' | 'pick' | 'raw' | 'bad' | 'none'。"""
        text = (raw or "").strip()
        if text.lower() in ("q", "quit", "cancel", "取消"):
            if self.on_cancel:
                self.on_cancel()
            return "cancel"
        if not self.items:
            return "none"
        if text == "":
            return "pick"
        if text.isdigit():
            n = int(text)
            if 1 <= n <= len(self.items):
                self.idx = n - 1
                return "pick"
            return "bad"
        if self.raw_fallback:
            return "raw"
        return "none"
