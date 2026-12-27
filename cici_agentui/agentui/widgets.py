"""可复用 UI 组件 —— 纯前端积木，不含任何后端逻辑。"""
from __future__ import annotations

from textual import events
from textual.binding import Binding
from textual.message import Message
from textual.widgets import Input, TextArea

MAX_HISTORY = 200
MAX_LINES = 8          # 输入框最多 8 行，再多内部滚动


class HistoryInput(Input):
    """带上翻/下翻历史的输入框（↑/↓）。"""

    BINDINGS = [
        Binding("up", "hist_prev", show=False),
        Binding("down", "hist_next", show=False),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.history: list[str] = []
        self._idx = 0

    def push(self, text: str) -> None:
        text = text.rstrip("\n")
        if text:
            self.history.append(text)
        self._idx = len(self.history)

    def _recall(self, delta: int) -> None:
        if not self.history:
            return
        self._idx = max(0, min(len(self.history), self._idx + delta))
        self.value = "" if self._idx == len(self.history) else self.history[self._idx]
        self.cursor_position = len(self.value)

    def action_hist_prev(self) -> None:
        app = self.app
        if getattr(app, "_login", None) and app._login.get("stage") == "pick":
            app.move_login(-1)
            return
        if getattr(app, "_menu", None):
            app.move_menu(-1)
            return
        if getattr(app, "_suggestions", None):
            app.move_suggestion(-1)
            return
        self._recall(-1)

    def action_hist_next(self) -> None:
        app = self.app
        if getattr(app, "_login", None) and app._login.get("stage") == "pick":
            app.move_login(1)
            return
        if getattr(app, "_menu", None):
            app.move_menu(1)
            return
        if getattr(app, "_suggestions", None):
            app.move_suggestion(1)
            return
        self._recall(1)


class ChatInput(TextArea):
    """多行聊天输入框。

    Enter 发送 · Ctrl+J / Shift+Enter 换行 · 行尾 `\\` + Enter 续行 · 粘贴多行原样保留
    ↑↓：菜单/登录菜单/补全/历史（多行时光标先走，到首/末行才翻历史）
    高度随行数长到 MAX_LINES 行。
    """

    class Submitted(Message):
        """Enter 提交；字段与旧 HistoryInput.Submitted 同形（value / input）。"""

        def __init__(self, value: str, input: "ChatInput") -> None:
            super().__init__()
            self.value = value
            self.input = input

    BINDINGS = [
        Binding("up", "hist_prev", show=False),
        Binding("down", "hist_next", show=False),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(soft_wrap=True, show_line_numbers=False, **kwargs)
        self._input_history: list[str] = []
        self._draft = ""
        self._draft_cursor = (0, 0)
        self._idx = 0

    # ---- 兼容旧 Input 的 .value / .cursor_position / push() ----
    @property
    def value(self) -> str:
        return self.text

    @value.setter
    def value(self, v) -> None:
        self.load_text(v or "")
        doc = self.document
        self.move_cursor((doc.line_count - 1,
                          len(doc.lines[-1]) if doc.lines else 0))
        self._autosize()

    @property
    def cursor_position(self) -> int:
        row, col = self.cursor_location
        return sum(len(line) + 1 for line in self.document.lines[:row]) + col

    @cursor_position.setter
    def cursor_position(self, pos: int) -> None:
        text = self.text
        pos = max(0, min(int(pos), len(text)))
        row = text.count("\n", 0, pos)
        col = pos - (text.rfind("\n", 0, pos) + 1)
        self.move_cursor((row, col))

    def push(self, text: str) -> None:                       # 原 HistoryInput.push
        text = str(text).rstrip("\n")
        if text and (not self._input_history or text != self._input_history[-1]):
            self._input_history.append(text)
            del self._input_history[:-MAX_HISTORY]
        self._idx = len(self._input_history)
        self._draft = ""
        self._draft_cursor = (0, 0)

    def _recall(self, delta: int) -> None:
        end = len(self._input_history)
        target = max(0, min(end, self._idx + delta))
        if target == self._idx:
            return
        if self._idx == end:
            self._draft = self.text
            self._draft_cursor = self.cursor_location
        self._idx = target
        if target == end:
            self.value = self._draft
            self.move_cursor(self._draft_cursor)
        else:
            self.value = self._input_history[target]

    # ---- 高度自适应 ----
    def _autosize(self) -> None:
        self.styles.height = min(max(1, self.document.line_count), MAX_LINES)

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        self._autosize()          # 不 stop：App 的 @on(ChatInput.Changed) 照常收

    # ---- 按键 ----
    async def _on_key(self, event: events.Key) -> None:
        if event.key == "enter":
            event.stop()
            event.prevent_default()
            self.action_submit()
            return
        if event.key in ("ctrl+j", "shift+enter"):
            event.stop()
            event.prevent_default()
            self.action_newline()
            return
        await super()._on_key(event)

    def action_newline(self) -> None:
        self.insert("\n")
        self._autosize()

    def action_submit(self) -> None:
        text = self.text
        if text.rstrip(" \t").endswith("\\"):        # 行尾 `\` + Enter = 续行（终端区分不了 Shift+Enter 时的兜底）
            self.value = text.rstrip(" \t")[:-1] + "\n"
            return
        self.post_message(self.Submitted(text, self))

    def action_hist_prev(self) -> None:
        app = self.app
        if getattr(app, "_login", None) and app._login.get("stage") == "pick":
            app.move_login(-1)
            return
        if getattr(app, "_menu", None):
            app.move_menu(-1)
            return
        if getattr(app, "_suggestions", None):
            app.move_suggestion(-1)
            return
        if self.cursor_location[0] > 0:               # 多行：光标先上移
            self.action_cursor_up()
            return
        self._recall(-1)

    def action_hist_next(self) -> None:
        app = self.app
        if getattr(app, "_login", None) and app._login.get("stage") == "pick":
            app.move_login(1)
            return
        if getattr(app, "_menu", None):
            app.move_menu(1)
            return
        if getattr(app, "_suggestions", None):
            app.move_suggestion(1)
            return
        if self.cursor_location[0] < self.document.line_count - 1:
            self.action_cursor_down()
            return
        self._recall(1)
