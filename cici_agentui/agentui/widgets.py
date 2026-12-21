"""可复用 UI 组件 —— 纯前端积木，不含任何后端逻辑。"""
from __future__ import annotations

from textual.binding import Binding
from textual.widgets import Input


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
        if getattr(app, "_resume_pick", None):
            app.move_resume(-1)
            return
        if getattr(app, "_model_menu", None):
            app.move_model(-1)
            return
        if getattr(app, "_settings_menu", None):
            app.move_setting(-1)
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
        if getattr(app, "_resume_pick", None):
            app.move_resume(1)
            return
        if getattr(app, "_model_menu", None):
            app.move_model(1)
            return
        if getattr(app, "_settings_menu", None):
            app.move_setting(1)
            return
        if getattr(app, "_suggestions", None):
            app.move_suggestion(1)
            return
        self._recall(1)
