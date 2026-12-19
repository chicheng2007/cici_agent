"""AgentUI 应用 —— 只做三件事：布局、渲染事件、调度命令。

所有后端接入都通过 Backend 接口注入；核心不含任何后端业务逻辑。
"""
from __future__ import annotations

import math
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

from rich.markup import escape
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.message import Message
from textual.widgets import Markdown, Static

from . import __version__, protocol
from .backend import Backend
from .widgets import HistoryInput

BLUE = "#7dd3fc"; PURPLE = "#c4b5fd"; DEEP = "#a78bfa"
DIM = "#6b7290"; TEXT = "#d7e6f5"; ASST = "#ddd6fe"; ERR = "#e88a8a"
SPINNER = ["✢", "✳", "✶", "✻", "✽"]

# (name, args, 说明)
COMMANDS = [
    ("help", "", "显示本帮助"),
    ("clear", "", "清屏（仅界面，不影响后端）"),
    ("restart", "", "重启后端连接"),
    ("step", "<N|off>", "临时设步数上限（本会话）"),
    ("update", "", "git pull 更新仓库（重启 TUI 生效）"),
    ("quit", "", "退出"),
]


def match_commands(text: str) -> list[tuple[str, str, str]]:
    """输入框内容 → 匹配的命令。非 '/' 开头、已带空格（进参数了）→ []"""
    if not text.startswith("/") or " " in text:
        return []
    prefix = text[1:].lower()
    return [c for c in COMMANDS if c[0].startswith(prefix)]


def _build_help() -> str:
    width = max(len(f"/{n}" + (f" {a}" if a else "")) for n, a, _ in COMMANDS) + 2
    lines = [f"[b]{PURPLE}可用命令[/b]"]
    for name, args, desc in COMMANDS:
        cmd = f"/{name}" + (f" {args}" if args else "")
        lines.append(f"[blue]{cmd}[/]{' ' * (width - len(cmd))}{desc}")
    lines.append("[dim]后端能力（模型、工具、命令）由后端自己决定，本前端不代办。[/dim]")
    return "\n".join(lines)


HELP_TEXT = _build_help()

REPO_ROOT = Path(__file__).resolve().parents[2]


def git_pull(repo: str, timeout: int = 60) -> tuple[bool, str]:
    """在 repo 里 git pull --ff-only。返回 (ok, 输出/错误)。"""
    try:
        r = subprocess.run(["git", "-C", repo, "pull", "--ff-only"],
                           capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, "没装 git"
    except subprocess.TimeoutExpired:
        return False, f"git pull 超时（{timeout}s）"
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    return r.returncode == 0, out[-400:]


class BackendMsg(Message):
    """适配器线程 → UI 主循环的事件桥。"""

    def __init__(self, evt: dict) -> None:
        super().__init__()
        self.evt = evt


class AgentUI(App):
    """通用聊天前端。"""

    CSS_PATH = "theme.tcss"
    TITLE = "Agent TUI"
    BINDINGS = [
        Binding("escape", "esc", "esc", priority=True, show=False),
        Binding("ctrl+c", "force_quit", "quit", priority=True, show=False),
        Binding("tab", "complete", "补全", show=False, priority=True),
    ]

    def __init__(self, backend: Backend, title: Optional[str] = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.backend = backend
        self._title = title or "Agent TUI"
        self._busy = False
        self._awaiting = False
        self._step_limit: Optional[int] = None
        self._stream: Optional[Markdown] = None
        self._stream_text = ""
        self._thinking: Optional[Static] = None
        self._t0 = 0.0
        self._spinner_i = 0
        self._esc_armed = 0.0
        self._suggestions: list[tuple[str, str, str]] = []
        self._suggest_idx = 0
        self._skip_suggest_once = False

    # ---------- 布局 ----------
    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(f"◆ {self._title}", classes="brand")
            yield Static(f"v{__version__}", classes="ver")
            yield Static("connecting…", id="status", classes="status")
        with VerticalScroll(id="transcript"):
            pass
        yield Static("", id="suggest")
        with Horizontal(id="composer"):
            yield Static("❯", id="glyph")
            yield HistoryInput(placeholder="输入消息，Enter 发送…", id="entry")
        with Horizontal(id="footer"):
            yield Static(
                "enter 发送 · ↑↓ 历史 · esc 中断 · ctrl+c 退出 · /help 命令",
                id="hints", classes="hints",
            )

    def on_mount(self) -> None:
        self._show_welcome()
        self.query_one("#status", Static).update(
            f"[{DEEP}]{escape(self.backend.label)}[/] · proto v{protocol.PROTOCOL_VERSION}"
        )
        self.set_interval(0.12, self._spin)
        try:
            self.backend.start(self._post_evt)
        except Exception as exc:  # 启动失败也要给用户看到
            self._sys(f"后端启动失败: {exc}", ERR)
        self.query_one("#entry", HistoryInput).focus()

    # ---------- 后端事件 ----------
    def _post_evt(self, evt: dict) -> None:
        self.post_message(BackendMsg(evt))

    @on(BackendMsg)
    async def _handle_backend(self, msg: BackendMsg) -> None:
        await self._route(msg.evt)

    async def _route(self, evt: dict) -> None:
        kind = evt.get("kind")
        data = evt.get("data") or {}
        if kind == protocol.READY:
            label = data.get("label") or self.backend.label
            self.query_one("#status", Static).update(
                f"[{DEEP}]{escape(str(label))}[/] · proto v{protocol.PROTOCOL_VERSION}"
            )
            self._sys(f"[{BLUE}]● {escape(str(label))} 已就绪[/]", DIM)
        elif kind == protocol.ASSISTANT:
            await self._append_chunk(str(data.get("text", "")))
        elif kind == protocol.TOOL:
            name = str(data.get("name", "?"))
            brief = str(data.get("brief", "")).strip()
            line = f"⚙ {escape(name)}" + (f" — {escape(brief)}" if brief else "")
            self._scroll(Static(line, classes="tool-msg"))
        elif kind == protocol.STATUS:
            self._sys(escape(str(data.get("text", ""))), DIM)
        elif kind == protocol.ASK:
            # 后端说完一轮、在等用户下一句：本回合的忙线状态到此结束，
            # 必须解锁输入框，否则用户根本发不出下一句。
            self._finish_turn("done")
            self._awaiting = True
            ask_text = str(data.get("text") or "")
            if ask_text.strip():
                self._sys(escape(ask_text), PURPLE, "sys-await")
        elif kind == protocol.DONE:
            reason = str(data.get("reason", "done"))
            self._finish_turn(reason, cost=data.get("cost"))
            if reason == "interrupted":
                self._sys(f"[{DIM}]· 会话已结束，/restart 可重连[/]")
        elif kind == protocol.ERROR:
            text = str(data.get("text") or data.get("error") or "error")
            self._sys(f"[{ERR}]✗ {escape(text)}[/]", ERR, "sys-err")
            self._finish_turn("done")
        elif kind == protocol.LOG:
            text = str(data.get("text", "")).strip()
            if text:
                self._sys(escape(text), DIM)

    # ---------- 渲染原语 ----------
    def _scroll(self, widget) -> None:
        vs = self.query_one("#transcript", VerticalScroll)
        vs.mount(widget)
        vs.scroll_end(animate=False)

    def _sys(self, markup: str, color: str = DIM, cls: str = "sys-dim") -> None:
        widget = Static(markup, classes=cls)
        widget.styles.color = color
        self._scroll(widget)

    def _drop_thinking(self) -> None:
        thinking = self._thinking
        self._thinking = None
        if thinking is not None and thinking.parent is not None:
            thinking.remove()

    def _start_turn(self) -> None:
        self._drop_thinking()
        self._busy = True
        self._awaiting = False
        self._t0 = time.monotonic()
        self._thinking = Static("✳ 思考中…", classes="thinking")
        self._scroll(self._thinking)
        entry = self.query_one("#entry", HistoryInput)
        entry.disabled = True

    async def _append_chunk(self, text: str) -> None:
        if not text:
            return
        self._drop_thinking()
        vs = self.query_one("#transcript", VerticalScroll)
        if self._stream is None:
            self._stream_text = ""
            stream = Markdown("", classes="asst-msg")
            self._stream = stream
            # 等挂载完成再 update：未挂载时 update 会被首次挂载的初始内容覆盖
            await vs.mount(stream)
        else:
            stream = self._stream
        if self._stream is not stream:
            return  # 挂载期间回合已结束/重置，丢弃迟到的分片
        self._stream_text += text
        stream.update(self._stream_text)
        vs.scroll_end(animate=False)

    def _finish_turn(self, reason: str = "done", cost=None) -> None:
        was_busy = self._busy
        self._busy = False
        self._awaiting = False
        self._drop_thinking()
        self._stream = None
        if was_busy:
            label = str(reason or "done")
            line = f"· {escape(label)} · {time.monotonic() - self._t0:.1f}s"
            if (isinstance(cost, (int, float)) and not isinstance(cost, bool)
                    and math.isfinite(cost)):
                line += f" · ¥{float(cost):.4f}"
            self._sys(f"[{DIM}]{line}[/]")
        self._refocus()

    def _refocus(self) -> None:
        entry = self.query_one("#entry", HistoryInput)
        if entry.disabled:
            entry.disabled = False
        entry.focus()

    def _spin(self) -> None:
        if self._thinking is None or not self._busy:
            return
        self._spinner_i = (self._spinner_i + 1) % len(SPINNER)
        el = time.monotonic() - self._t0
        self._thinking.update(
            f"{SPINNER[self._spinner_i]} 思考中… {el:.0f}s"
        )

    # ---------- 用户输入 ----------
    def _show_welcome(self) -> None:
        self._scroll(Static(
            f"[b]{self._title} v{__version__}[/b] · 后端: {escape(self.backend.label)}\n"
            f"[dim]通用 TUI · 协议 v{protocol.PROTOCOL_VERSION} · /help 查看命令[/dim]",
            id="welcome",
        ))

    @on(HistoryInput.Submitted)
    async def _submit(self, m: HistoryInput.Submitted) -> None:
        text = (m.input.value or "").strip()
        entry = self.query_one("#entry", HistoryInput)
        if not text:
            return
        entry.push(text)
        entry.value = ""
        self._hide_suggest()
        if text.startswith("/"):
            await self._command(text)
            return
        if self._busy:
            self._sys(f"[{DIM}]忙线中，先 esc 中断或等待回合结束[/]")
            return
        self._scroll(Static(f"[{BLUE}]❯ {escape(text)}[/]", classes="user-msg"))
        self._start_turn()
        try:
            self.backend.send(text)
        except Exception as exc:
            self._sys(f"[{ERR}]发送失败: {escape(str(exc))}[/]", ERR, "sys-err")
            self._finish_turn("done")

    async def _command(self, text: str) -> None:
        name, _, arg = text[1:].partition(" ")
        name = name.lower()
        if name in ("q", "quit", "exit"):
            self._sys("[dim]bye[/]")
            self.backend.shutdown()
            self.exit()
        elif name == "clear":
            await self.query_one("#transcript", VerticalScroll).remove_children()
            self._show_welcome()
        elif name == "help":
            self._scroll(Static(HELP_TEXT, classes="sys-help"))
        elif name == "restart":
            self._restart_backend()
        elif name == "step":
            self._cmd_step(arg.strip())
        elif name == "update":
            self._sys(f"[{DIM}]↻ 正在更新仓库：git pull …[/]")
            threading.Thread(target=self._do_update, daemon=True).start()
        else:
            self._sys(f"[{ERR}]未知命令 /{escape(name)}，/help 查看可用命令[/]")

    def _do_update(self) -> None:
        repo = str(REPO_ROOT)
        ok, out = git_pull(repo)
        if ok:
            self.call_from_thread(self._sys,
                f"[{BLUE}]✓ 已更新[/] {escape(out.splitlines()[-1] if out else 'up to date')}"
                f"  — 重启 TUI 生效（/quit 再打开）")
        else:
            self.call_from_thread(self._sys,
                f"[{ERR}]✗ 更新失败[/] {escape(out[:200])}")

    def _cmd_step(self, arg: str) -> None:
        cur = "不限" if self._step_limit is None else str(self._step_limit)
        if not arg:
            self._sys(f"[{DIM}]当前步数上限：{cur} · 用法：/step <N|off>[/]")
            return
        low = arg.lower()
        if low == "off" or (arg.isdigit() and int(arg) == 0):
            self._step_limit = None
            self.backend.set_budget(steps=0)
            self._sys("[dim]步数上限 → 不限[/]")
            return
        if arg.isdigit():
            n = int(arg)
            self._step_limit = n
            self.backend.set_budget(steps=n)
            self._sys(f"[dim]步数上限 → {n}（下一步生效）[/]")
            return
        self._sys(f"[{ERR}]用法：/step <N|off>（例如 /step 60 或 /step off）[/]", ERR, "sys-err")

    def _restart_backend(self) -> None:
        self._sys(f"[{DIM}]↻ 重启后端 {escape(self.backend.label)}…[/]")
        try:
            self.backend.shutdown()
        except Exception:
            pass
        self._finish_turn("done")
        try:
            self.backend.start(self._post_evt)
        except Exception as exc:
            self._sys(f"[{ERR}]重启失败: {escape(str(exc))}[/]", ERR, "sys-err")

    # ---------- 命令补全 ----------
    @on(HistoryInput.Changed)
    def _on_entry_changed(self, m: HistoryInput.Changed) -> None:
        if self._skip_suggest_once:
            self._skip_suggest_once = False
            self._hide_suggest()
            return
        self._refresh_suggest(m.value)

    def _refresh_suggest(self, value: str) -> None:
        sugs = match_commands(value)
        self._suggestions = sugs
        self._suggest_idx = 0
        w = self.query_one("#suggest", Static)
        if not sugs:
            w.display = False
            return
        self._render_suggest()
        w.display = True

    def _render_suggest(self) -> None:
        w = self.query_one("#suggest", Static)
        lines = []
        for i, (name, args, desc) in enumerate(self._suggestions):
            mark = f"[{BLUE}]›[/]" if i == self._suggest_idx else " "
            cmd = f"/{name}" + (f" {args}" if args else "")
            lines.append(f"{mark} {escape(cmd):<22}{escape(desc)}")
        w.update("\n".join(lines))

    def _hide_suggest(self) -> None:
        self._suggestions = []
        self._suggest_idx = 0
        self.query_one("#suggest", Static).display = False

    def move_suggestion(self, delta: int) -> None:
        if not self._suggestions:
            return
        self._suggest_idx = (self._suggest_idx + delta) % len(self._suggestions)
        self._render_suggest()

    def action_complete(self) -> None:
        if not self._suggestions:
            return
        name, args, _ = self._suggestions[self._suggest_idx]
        entry = self.query_one("#entry", HistoryInput)
        new_value = f"/{name} " if args else f"/{name}"
        if entry.value != new_value:
            self._skip_suggest_once = True
            entry.value = new_value
        entry.cursor_position = len(entry.value)
        self._hide_suggest()

    # ---------- 快捷键 ----------
    def action_esc(self) -> None:
        if self._suggestions:
            self._hide_suggest()
            return
        now = time.monotonic()
        if self._busy:
            if now - self._esc_armed < 0.4:
                self._esc_armed = 0.0
                self._sys(f"[{DIM}]⎋ 取消回合…[/]")
                try:
                    self.backend.cancel()
                except Exception as exc:
                    self._sys(f"[{ERR}]取消失败: {escape(str(exc))}[/]")
            else:
                self._esc_armed = now
                self._sys(f"[{DIM}]再按一次 esc 取消当前回合[/]")
        else:
            self._sys("[dim]按 ctrl+c 退出[/]")

    def action_force_quit(self) -> None:
        try:
            self.backend.shutdown()
        except Exception:
            pass
        self.exit()
