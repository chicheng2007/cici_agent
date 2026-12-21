"""AgentUI 应用 —— 只做三件事：布局、渲染事件、调度命令。

所有后端接入都通过 Backend 接口注入；核心不含任何后端业务逻辑。
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Optional

from rich.markup import escape
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.message import Message
from textual.widgets import Markdown, Static

from . import __version__, envfile, protocol
from .backend import Backend
from .runs_list import list_runs
from .settings import DEFAULTS, load_settings, save_settings
from .widgets import HistoryInput

BLUE = "#7dd3fc"; PURPLE = "#c4b5fd"; DEEP = "#a78bfa"
DIM = "#6b7290"; TEXT = "#d7e6f5"; ASST = "#ddd6fe"; ERR = "#e88a8a"
SPINNER = ["✢", "✳", "✶", "✻", "✽"]

#: 命令候选列表的滚动窗口行数（+ 上下提示行 ≤ 8 = #suggest 的 max-height）
SUGGEST_VISIBLE = 6

# cici TUI logo（来自 assets/ 的 cici-tui-icon.txt，Rich markup）
# 大号版：4 行 × 14 列，欢迎页 / 启动画面
LOGO_BIG = "\n".join([
    "[#7dd3fc]█[/][#7dd3fc]█[/][#7dd3fc]█[/][#7dd3fc]█[/][#7dd3fc]█[/][#7dd3fc]█[/]  "
    "[#a78bfa]█[/][#a78bfa]█[/][#a78bfa]█[/][#a78bfa]█[/][#a78bfa]█[/][#a78bfa]█[/]",
    "[#8ecdf5]█[/][#8ecdf5]█[/]    [#c4b5fd]█[/][#c4b5fd]█[/]    [#c4b5fd]█[/][#c4b5fd]█[/]",
    "[#8ecdf5]█[/][#8ecdf5]█[/]    [#c4b5fd]█[/][#c4b5fd]█[/]    [#c4b5fd]█[/][#c4b5fd]█[/]",
    "[#8ecdf5]█[/][#8ecdf5]█[/][#8ecdf5]█[/][#8ecdf5]█[/][#8ecdf5]█[/][#8ecdf5]█[/]  "
    "[#c4b5fd]█[/][#c4b5fd]█[/][#c4b5fd]█[/][#c4b5fd]█[/][#c4b5fd]█[/][#c4b5fd]█[/]",
])
# 紧凑版：2 行 × 7 列，顶栏
LOGO_SMALL = "\n".join([
    "[#7dd3fc on #8ecdf5]▀[/][#7dd3fc]▀[/][#7dd3fc]▀[/][#c4b5fd]▄[/]"
    "[#a78bfa]▀[/][#a78bfa]▀[/][#a78bfa on #c4b5fd]▀[/]",
    "[#8ecdf5 on #8ecdf5]▀[/][#8ecdf5]▄[/][#8ecdf5]▄[/][#c4b5fd]▀[/]"
    "[#c4b5fd]▄[/][#c4b5fd]▄[/][#c4b5fd on #c4b5fd]▀[/]",
])

# /settings 菜单项：(key, 标题, 说明)
SETTINGS_ITEMS = [
    ("self_tools", "Agent 自己改工具", "打开后 agent 可调用 update_tools / save_skill 自己改工具与技能（默认关）"),
]

# (name, args, 说明)
COMMANDS = [
    ("help", "", "显示本帮助"),
    ("clear", "", "清屏（仅界面，不影响后端）"),
    ("restart", "", "重启后端连接"),
    ("reload", "", "原地重启 TUI（重载新代码/设置，不用关窗口）"),
    ("resume", "<tag>", "续跑已有 run（runs/<tag>）"),
    ("step", "<N|off>", "临时设步数上限（本会话）"),
    ("multi", "<N|off>", "多 solver 并行（off = 关，默认关）"),
    ("model", "[名字]", "切换本会话的模型（无参：菜单；如 /model qwen4-max）"),
    ("settings", "", "设置（↑↓ 选 · Enter/数字 切换 · q 退出）"),
    ("update", "", "git pull 更新仓库（重启 TUI 生效）"),
    ("login", "[平台]", "配置 API key / 设默认 API"),
    ("quit", "", "退出（Ctrl+Q / 空闲 esc×2）"),
]

LOGIN_PLATFORMS = [
    {"id": "deepseek", "name": "DeepSeek 官方", "vars": ["DEEPSEEK_API_KEY"],
     "models": ["deepseek-flash", "deepseek-v4-pro"], "default_model": "deepseek-flash",
     "url": "platform.deepseek.com"},
    {"id": "bailian", "name": "阿里云百炼（聚合）", "vars": ["QWEN_API_KEY"],
     "models": ["qwen4-max", "kimi-k3.1-pro", "glm-5.4"], "default_model": "qwen4-max",
     "url": "bailian.console.aliyun.com"},
    {"id": "glm", "name": "智谱 GLM 官方", "vars": ["GLM_API_KEY"],
     "models": ["glm-5.4"], "default_model": "glm-5.4", "url": "open.bigmodel.cn"},
    {"id": "kimi", "name": "Moonshot Kimi 官方", "vars": ["KIMI_API_KEY"],
     "models": ["kimi-k3.1-pro"], "default_model": "kimi-k3.1-pro",
     "url": "platform.moonshot.cn"},
    {"id": "minimax", "name": "MiniMax 官方", "vars": ["MINIMAX_API_KEY"],
     "models": ["MiniMax-M4"], "default_model": "MiniMax-M4",
     "url": "platform.minimaxi.com"},
    {"id": "custom", "name": "自定义（OpenAI 兼容）",
     "vars": ["CICI_BASE_URL", "CICI_API_KEY", "CICI_MODEL"],
     "models": [], "default_model": None, "url": ""},
]


def mask_key(v: str) -> str:
    v = str(v or "")
    if len(v) <= 8:
        return "**"
    return f"{v[:4]}****{v[-4:]}"


def platform_for_model(model: str, env: dict) -> str:
    """CICI_MODEL → 平台 id（CICI_BASE_URL 视为自定义；有官方 key 优先官方，跟 ctf provider_of 同规则）。"""
    m = str(model or "").strip()
    if env.get("CICI_BASE_URL"):
        return "custom"
    if not m:
        return ""
    if m.startswith("glm-") and env.get("GLM_API_KEY"):
        return "glm"
    if (m.startswith("kimi-") or m.startswith("moonshot")) and env.get("KIMI_API_KEY"):
        return "kimi"
    if m.startswith("minimax") and env.get("MINIMAX_API_KEY"):
        return "minimax"
    for p in LOGIN_PLATFORMS:
        if m in p["models"]:
            return p["id"]
    return ""


def match_commands(text: str) -> list[tuple[str, str, str]]:
    """输入框内容 → 匹配的命令。非 '/' 开头、已带空格（进参数了）→ []"""
    if not text.startswith("/") or " " in text:
        return []
    prefix = text[1:].lower()
    return [c for c in COMMANDS if c[0].startswith(prefix)]


def suggest_window(n: int, idx: int, vis: int = SUGGEST_VISIBLE) -> tuple[int, int]:
    """候选列表滚动窗口：返回 (start, vis)；让高亮项尽量留在窗口内。"""
    if n <= 0 or vis <= 0:
        return 0, 0
    v = min(vis, n)
    start = max(0, min(idx - v // 2, n - v))
    return start, v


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


RAW_VERSION_URL = (
    "https://raw.githubusercontent.com/chicheng2007/cici_agent/main/ctf/cici/__init__.py"
)


def git_check_update(repo: str, timeout: int = 20) -> tuple[str, int, str]:
    """→ (status, n, detail)；status ∈ ("behind", "current", "error")。detail = 一句原因。"""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}

    def _run(args: list[str]):
        return subprocess.run(
            ["git", "-C", repo, "-c", "credential.helper=", *args],
            capture_output=True, text=True, timeout=timeout,
            env=env, stdin=subprocess.DEVNULL)

    try:
        r = _run(["fetch", "--quiet"])
    except FileNotFoundError:
        return "error", 0, "没装 git"
    except subprocess.TimeoutExpired:
        return "error", 0, f"fetch 超时（{timeout}s）"
    except Exception as e:
        return "error", 0, f"fetch 失败: {str(e)[:80]}"
    if r.returncode != 0:
        err = (r.stderr or "").strip()
        low = err.lower()
        if "not a git repository" in low or "cannot change to" in low:
            return "error", 0, "不是 git 仓库"
        return "error", 0, f"fetch 失败: {err[:80] or '未知错误'}"

    try:
        u = _run(["rev-list", "--count", "HEAD..@{u}"])
        if u.returncode == 0:
            try:
                n = int((u.stdout or "0").strip() or 0)
            except ValueError:
                return "error", 0, "fetch 失败: rev-list 输出异常"
            return ("behind", n, "") if n > 0 else ("current", 0, "")
        # 没 upstream → 用 ls-remote origin HEAD 与本地 HEAD 比
        ls = _run(["ls-remote", "origin", "HEAD"])
        if ls.returncode != 0:
            err = (ls.stderr or u.stderr or "").strip()[:80]
            return "error", 0, f"fetch 失败: {err or 'ls-remote 失败'}"
        remote_sha = (ls.stdout or "").strip().split()[0] if (ls.stdout or "").strip() else ""
        hp = _run(["rev-parse", "HEAD"])
        if hp.returncode != 0:
            err = (hp.stderr or "").strip()[:80]
            return "error", 0, f"fetch 失败: {err or 'rev-parse 失败'}"
        local_sha = (hp.stdout or "").strip()
        if remote_sha != local_sha:
            return "behind", 1, "ls-remote"
        return "current", 0, ""
    except FileNotFoundError:
        return "error", 0, "没装 git"
    except subprocess.TimeoutExpired:
        return "error", 0, f"fetch 超时（{timeout}s）"
    except Exception as e:
        return "error", 0, f"fetch 失败: {str(e)[:80]}"


def remote_version(timeout: int = 6) -> str | None:
    """urllib 拿 RAW_VERSION_URL，正则 __version__ = "x.y.z" → 版本字符串；失败 None。"""
    try:
        resp = urllib.request.urlopen(RAW_VERSION_URL, timeout=timeout)
        if hasattr(resp, "__enter__"):
            with resp as r:
                data = r.read()
            if not isinstance(data, (bytes, bytearray, str)):
                # 兼容 MagicMock 把 read.return_value 挂在 urlopen 返回值本身
                read = getattr(resp, "read", None)
                if callable(read):
                    data = read()
        else:
            data = resp.read()
        text = (data.decode("utf-8", errors="replace")
                if isinstance(data, (bytes, bytearray)) else str(data))
        m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
        return m.group(1) if m else None
    except Exception:
        return None


def local_ctf_version() -> str | None:
    """本机 ctf/cici/__init__.py 的 __version__（没有 → None）。"""
    p = REPO_ROOT / "ctf" / "cici" / "__init__.py"
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else None


class BackendMsg(Message):
    """适配器线程 → UI 主循环的事件桥。"""

    def __init__(self, evt: dict) -> None:
        super().__init__()
        self.evt = evt


class AgentUI(App):
    """通用聊天前端。"""

    CSS_PATH = "theme.tcss"
    TITLE = "Cici AgentUI"
    BINDINGS = [
        Binding("escape", "esc", "esc", priority=True, show=False),
        Binding("ctrl+q", "force_quit", "quit", priority=True, show=False),
        Binding("tab", "complete", "补全", show=False, priority=True),
        Binding("ctrl+s", "set_default", show=False, priority=True),
    ]

    def __init__(self, backend: Backend, title: Optional[str] = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.backend = backend
        self._title = title or "Cici AgentUI"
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
        self._login: Optional[dict] = None
        self._resume_pick: Optional[dict] = None
        self._settings = load_settings()
        self._tools: list[str] = []
        self._settings_menu: Optional[dict] = None
        self._model: str = ""
        self._model_menu: Optional[dict] = None
        self._engine: Optional[dict] = None
        self._reload_requested = False

    # ---------- 布局 ----------
    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(f"{LOGO_SMALL}\n[b]{self._title}[/b]", classes="brand")
            yield Static(f"v{__version__}", classes="ver")
            yield Static("", id="engine", classes="engine")
            yield Static("", id="upd", classes="upd")
            yield Static("connecting…", id="status", classes="status")
        with VerticalScroll(id="transcript"):
            pass
        yield Static("", id="suggest")
        with Horizontal(id="composer"):
            yield Static("❯", id="glyph")
            yield HistoryInput(placeholder="输入消息，Enter 发送…", id="entry")
        with Horizontal(id="footer"):
            yield Static(
                "enter 发送 · ↑↓ 历史 · esc 中断 · ctrl+q 退出 · /help 命令",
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
        threading.Thread(target=self._check_update, daemon=True).start()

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
            self._model = str(data.get("model") or "").strip()
            eng_name = str(data.get("engine") or "").strip()
            eng_ver = str(data.get("engine_version") or "").strip()
            eng_w = self.query_one("#engine", Static)
            if eng_name:
                self._engine = {"name": eng_name, "version": eng_ver}
                eng_w.update(
                    f"[{DEEP}]{escape(eng_name)}{(' ' + escape(eng_ver)) if eng_ver else ''}[/]")
            else:
                self._engine = None
                eng_w.update("")
            self.query_one("#status", Static).update(
                f"[{DEEP}]{escape(str(label))}[/] · proto v{protocol.PROTOCOL_VERSION}"
            )
            self._sys(f"[{BLUE}]● {escape(str(label))} 已就绪[/]" +
                      (f"[dim]  ·  引擎 {escape(eng_name)} {escape(eng_ver)}[/]" if eng_name else "") +
                      (f"[dim]  ·  模型 {escape(self._model)}[/]" if self._model else ""), DIM)
            if isinstance(data.get("tools"), list):
                self._tools = [str(x) for x in data["tools"]]
            # 把 TUI 持久化的设置 / 工具集同步给 bridge
            bridge_settings = data.get("settings")
            if not isinstance(bridge_settings, dict):
                bridge_settings = {}
            for k, v in self._settings.items():
                if k == "tools":
                    saved = self._settings.get("tools")
                    if isinstance(saved, list) and list(data.get("tools") or []) != saved:
                        try:
                            self.backend.set_tools(saved)
                        except Exception:
                            pass
                    continue
                if bridge_settings.get(k) != v:
                    try:
                        self.backend.set_setting(k, v)
                    except Exception:
                        pass
        elif kind == protocol.TOOLS:
            names = [str(x) for x in (data.get("tools") or [])]
            self._tools = names
            self._settings["tools"] = names
            save_settings(self._settings)
        elif kind == protocol.USER_INPUT:
            text = str(data.get("text") or "").strip()
            if text:
                self._sys(f"[{DIM}]↪ 已插入对话：{escape(text[:80])}[/]")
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
            if reason == "process-exit":
                # 输入框保持可用：/restart 是重连入口（不能用 /new——没有这个命令）
                self._sys(f"[{DIM}]· 会话已结束（reason={escape(reason)}）；输入 /restart 重新连接[/]")
            elif reason == "interrupted":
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
        self._scroll(Static(LOGO_BIG, id="welcome-logo"))
        self._scroll(Static(
            f"[b]{self._title} v{__version__}[/b] · 后端: {escape(self.backend.label)}\n"
            f"[dim]通用 TUI · 协议 v{protocol.PROTOCOL_VERSION} · /help 查看命令[/dim]",
            id="welcome",
        ))

    @on(HistoryInput.Submitted)
    async def _submit(self, m: HistoryInput.Submitted) -> None:
        text = (m.input.value or "").strip()
        entry = self.query_one("#entry", HistoryInput)
        if self._login is not None:
            entry.value = ""
            self._login_input(text)
            return
        if self._resume_pick is not None:
            entry.value = ""
            self._resume_input(text)
            return
        if self._settings_menu is not None:
            entry.value = ""
            self._settings_input(text)
            return
        if self._model_menu is not None:
            entry.value = ""
            self._model_input(text)
            return
        if not text:
            return
        entry.push(text)
        entry.value = ""
        self._hide_suggest()
        if text.startswith("/"):
            await self._command(text)
            return
        if self._busy:
            # 插话 / 提早发送：进 bridge 的 inbox，内核在下一步开头 _drain_inbox 收
            self._scroll(Static(f"[{BLUE}]↪ {escape(text)}[/] [dim]（已发，下一步生效）[/]",
                                classes="user-msg"))
            try:
                self.backend.send(text)
            except Exception as exc:
                self._sys(f"[{ERR}]发送失败: {escape(str(exc))}[/]", ERR, "sys-err")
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
        elif name == "reload":
            self._cmd_reload()
        elif name == "resume":
            self._cmd_resume(arg.strip())
        elif name == "step":
            self._cmd_step(arg.strip())
        elif name == "multi":
            self._cmd_multi(arg.strip())
        elif name == "model":
            self._cmd_model(arg.strip())
        elif name == "settings":
            self._start_settings_menu()
        elif name == "update":
            self._sys(f"[{DIM}]↻ 正在更新仓库：git pull …[/]")
            threading.Thread(target=self._do_update, daemon=True).start()
        elif name == "login":
            self._start_login()
        else:
            self._sys(f"[{ERR}]未知命令 /{escape(name)}，/help 查看可用命令[/]")

    def _ui_call(self, fn, *args, **kwargs) -> None:
        """后台线程调 UI 回调；没有运行中的 App（单测直接调）时原地降级。"""
        try:
            self.call_from_thread(fn, *args, **kwargs)
        except Exception:
            try:
                fn(*args, **kwargs)
            except Exception:
                pass

    def _mark_update(self, show: bool = True) -> None:
        try:
            self.query_one("#upd", Static).update(f"[{BLUE}]⬆[/]" if show else "")
        except Exception:
            pass

    def _check_update(self) -> None:
        if os.environ.get("AGENTUI_NO_UPDATE_CHECK") == "1":
            return
        status, n, detail = git_check_update(str(REPO_ROOT))
        if status == "error" and ("不是 git 仓库" in detail or "没装 git" in detail):
            rv = remote_version()
            if rv:
                if local_ctf_version() != rv:
                    status, n, detail = "behind", 0, f"远端 v{rv}"
                else:
                    status, n, detail = "current", 0, ""
        if status == "behind":
            if detail.startswith("远端"):
                text = f"有新版本（{detail}）"
            elif n > 0:
                text = f"有新版本（落后 {n} 个提交）"
            else:
                text = "有新版本"

            def _notify() -> None:
                self._mark_update(True)
                self._sys(f"[{BLUE}]⬆ {escape(text)}[/] —— 输入 /update 更新（或手动 git pull）")

            self._ui_call(_notify)
        elif status == "current":
            return
        else:
            why = detail or "未知原因"
            self._ui_call(
                self._sys,
                f"[{DIM}]⚠ 检查更新失败（{escape(why)}）—— 输入 /update 可手动更新[/]")

    def _do_update(self) -> None:
        repo = str(REPO_ROOT)
        ok, out = git_pull(repo)
        if ok:
            def _done() -> None:
                self._mark_update(False)
                self._sys(f"[{BLUE}]✓ 已更新[/] {escape(out.splitlines()[-1] if out else 'up to date')}"
                          f"  — 输入 /reload 重启 TUI 生效（不用 /quit 再打开）")

            self._ui_call(_done)
        else:
            self._ui_call(self._sys,
                          f"[{ERR}]✗ 更新失败[/] {escape(out[:200])}")

    def _runs_dir(self) -> Optional[Path]:
        """runs 目录：后端 _cwd/runs 优先，回退仓库 ctf/runs；都不是目录 → None。"""
        cwd = getattr(self.backend, "_cwd", None)
        if cwd:
            p = Path(cwd) / "runs"
            if p.is_dir():
                return p
        p = Path(__file__).resolve().parents[2] / "ctf" / "runs"
        return p if p.is_dir() else None

    def _cmd_resume(self, arg: str) -> None:
        tag = arg.strip().lstrip("/")
        if not tag:
            self._start_resume_picker()
            return
        self.backend.resume(tag)
        self._sys(f"[{DIM}]· 续跑 runs/{escape(tag)} …[/]")

    # ---------- /resume 选择器 ----------
    def _start_resume_picker(self) -> None:
        rd = self._runs_dir()
        items = list_runs(rd) if rd is not None else []
        if not items:
            self._sys("runs/ 里没有可续跑的记录", ERR)
            return
        self._suggestions = []
        self._suggest_idx = 0
        self._resume_pick = {"idx": 0, "items": items}
        self._render_resume_menu()
        self._sys("[dim]已进入 /resume —— ↑↓ 选 · 数字/Enter 确认 · q 取消[/]")

    def _render_resume_menu(self) -> None:
        if not self._resume_pick:
            return
        items = self._resume_pick["items"]
        idx = self._resume_pick["idx"]
        n = len(items)
        start, vis = suggest_window(n, idx, SUGGEST_VISIBLE)
        lines = []
        if start > 0:
            lines.append(f"[{DIM}]  ↑ 还有 {start} 条[/]")
        for i in range(start, start + vis):
            it = items[i]
            mark = f"[{BLUE}]›[/]" if i == idx else " "
            tag_s = str(it.get("tag") or "")
            model = str(it.get("model") or "—")
            if len(model) > 12:
                model = model[:11] + "…"
            steps = it.get("steps")
            steps_s = "—" if steps is None else f"{steps}步"
            cost = it.get("cost")
            try:
                cost_s = "—" if cost is None else f"¥{float(cost):.2f}"
            except (TypeError, ValueError):
                cost_s = "—"
            when = str(it.get("when") or "—")
            lines.append(
                f"{mark} {i + 1:<2} {escape(tag_s):<28} {escape(model):<13} "
                f"{steps_s:>5} {cost_s:>7}  {escape(when)}"
            )
        tail = n - (start + vis)
        if tail > 0:
            lines.append(f"[{DIM}]  ↓ 还有 {tail} 条[/]")
        lines.append("↑↓ 移动 · Enter/数字 选择 · q/Esc 取消")
        w = self.query_one("#suggest", Static)
        w.update("\n".join(lines))
        w.display = True

    def move_resume(self, delta: int) -> None:
        if not self._resume_pick:
            return
        n = len(self._resume_pick["items"])
        if not n:
            return
        self._resume_pick["idx"] = (self._resume_pick["idx"] + delta) % n
        self._render_resume_menu()

    def _finish_resume_picker(self) -> None:
        self._resume_pick = None
        self._hide_suggest()

    def _cancel_resume_picker(self) -> None:
        self._resume_pick = None
        self._hide_suggest()
        self._sys("[dim]已取消 /resume[/]")

    def _resume_input(self, text: str) -> None:
        if not self._resume_pick:
            return
        items = self._resume_pick["items"]
        raw = text.strip()
        low = raw.lower()
        if low in ("q", "quit", "cancel", "取消"):
            self._cancel_resume_picker()
            return
        tag = None
        if raw == "":
            idx = self._resume_pick["idx"]
            if 0 <= idx < len(items):
                tag = items[idx]["tag"]
        elif raw.isdigit():
            n = int(raw)
            if 1 <= n <= len(items):
                tag = items[n - 1]["tag"]
            else:
                self._sys(f"[{ERR}]编号超出范围（1-{len(items)}）[/]", ERR, "sys-err")
                return
        else:
            tag = raw
        if not tag:
            return
        self.backend.resume(tag)
        self._sys(f"[{DIM}]· 续跑 runs/{escape(tag)} …[/]")
        self._finish_resume_picker()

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

    def _cmd_multi(self, arg: str) -> None:
        n = 0 if arg.lower() in ("off", "0", "") else None
        if n is None:
            try:
                n = int(arg)
            except ValueError:
                self._sys("用法：/multi <N|off>", ERR)
                return
        self.backend.set_multi(max(0, n))
        self._sys(f"[{DIM}]· 多 solver 并行：{'关' if n < 2 else f'{n} 个'}[/]")

    # ---------- /model 菜单 ----------
    def _model_menu_items(self) -> list[tuple[str, bool]]:
        env = envfile.read_configured()
        out: list[tuple[str, bool]] = []
        seen: dict[str, int] = {}
        for p in LOGIN_PLATFORMS:
            ready = self._login_ready(p, env)
            models = list(p.get("models") or [])
            if not models and p["id"] == "custom":
                cm = (env.get("CICI_MODEL") or self._model or "").strip()
                if cm:
                    models = [cm]
            for name in models:
                if name in seen:
                    i = seen[name]
                    if ready and not out[i][1]:
                        out[i] = (name, True)
                else:
                    seen[name] = len(out)
                    out.append((name, ready))
        if self._model and self._model not in seen:
            out.append((self._model, True))
        return out

    def _start_model_menu(self) -> None:
        items = self._model_menu_items()
        if not items:
            self._sys("[dim]没有可选模型[/]")
            return
        idx = 0
        for i, (name, _ready) in enumerate(items):
            if self._model and name == self._model:
                idx = i
                break
        self._suggestions = []
        self._suggest_idx = 0
        self._skip_suggest_once = False
        self._model_menu = {"items": items, "idx": idx}
        self._render_model_menu()
        self._sys("[dim]已进入 /model —— ↑↓ 选 · Enter/数字 确认 · q/Esc 取消[/]")

    def _render_model_menu(self) -> None:
        if not self._model_menu:
            return
        items = self._model_menu.get("items") or []
        if not items:
            self._close_model_menu()
            return
        idx = self._model_menu["idx"] % len(items)
        self._model_menu["idx"] = idx
        start, vis = suggest_window(len(items), idx, SUGGEST_VISIBLE)
        lines = []
        if start > 0:
            lines.append(f"[{DIM}]  ↑ 还有 {start} 条[/]")
        for i in range(start, start + vis):
            name, ready = items[i]
            mark = f"[{BLUE}]›[/]" if i == idx else " "
            current = "●" if name == self._model else " "
            ok = "✓" if ready else "—"
            lines.append(f"{mark} {current} {i + 1}. {escape(name)}  {ok}")
        tail = len(items) - (start + vis)
        if tail > 0:
            lines.append(f"[{DIM}]  ↓ 还有 {tail} 条[/]")
        lines.append("↑↓ 移动 · Enter/数字 选择 · q/Esc 取消")
        w = self.query_one("#suggest", Static)
        w.update("\n".join(lines))
        w.display = True

    def move_model(self, delta: int) -> None:
        if not self._model_menu:
            return
        n = len(self._model_menu.get("items") or [])
        if not n:
            return
        self._model_menu["idx"] = (self._model_menu["idx"] + delta) % n
        self._render_model_menu()

    def _close_model_menu(self) -> None:
        self._model_menu = None
        self._hide_suggest()

    def _model_input(self, text: str) -> None:
        if not self._model_menu:
            return
        raw = text.strip()
        if raw.lower() in ("q", "quit", "cancel", "取消"):
            self._close_model_menu()
            return
        items = self._model_menu.get("items") or []
        if not items:
            self._close_model_menu()
            return
        idx = self._model_menu.get("idx", 0)
        if raw:
            if raw.isdigit():
                idx = int(raw) - 1
                if not 0 <= idx < len(items):
                    self._sys(f"[{ERR}]没有这个编号[/]", ERR, "sys-err")
                    return
            else:
                self._apply_model(raw)
                return
        self._apply_model(items[idx][0])

    def _apply_model(self, name: str) -> None:
        name = str(name or "").strip()
        if not name:
            return
        try:
            self.backend.set_model(name)
        except Exception as exc:
            self._sys(f"[{ERR}]切换模型失败: {escape(str(exc))}[/]", ERR, "sys-err")
            return
        self._model = name
        if self._model_menu is not None:
            self._close_model_menu()
        self._sys(f"[{DIM}]· 模型 → {escape(name)}（下一步生效）[/]")

    def _cmd_model(self, arg: str) -> None:
        name = arg.strip()
        if not name:
            self._start_model_menu()
            return
        self._apply_model(name)

    # ---------- /settings 菜单 ----------
    def _start_settings_menu(self) -> None:
        self._suggestions = []
        self._suggest_idx = 0
        self._settings_menu = {"idx": 0}
        self._render_settings_menu()
        self._sys("[dim]已进入 /settings —— ↑↓ 选 · Enter/数字 切换 · q 退出[/]")

    def _render_settings_menu(self) -> None:
        if not self._settings_menu:
            return
        idx = self._settings_menu["idx"]
        n = len(SETTINGS_ITEMS)
        start, vis = suggest_window(n, idx, SUGGEST_VISIBLE)
        lines = []
        if start > 0:
            lines.append(f"[{DIM}]  ↑ 还有 {start} 条[/]")
        for i in range(start, start + vis):
            key, title, desc = SETTINGS_ITEMS[i]
            mark = f"[{BLUE}]›[/]" if i == idx else " "
            on = self._settings.get(key, DEFAULTS.get(key, False))
            state = "开" if on else "关"
            lines.append(f"{mark} {i + 1}. {key}  [{state}]  {escape(title)} — {escape(desc)}")
        tail = n - (start + vis)
        if tail > 0:
            lines.append(f"[{DIM}]  ↓ 还有 {tail} 条[/]")
        lines.append("↑↓ 移动 · Enter/数字 切换 · q/Esc 退出")
        w = self.query_one("#suggest", Static)
        w.update("\n".join(lines))
        w.display = True

    def move_setting(self, delta: int) -> None:
        if not self._settings_menu:
            return
        n = len(SETTINGS_ITEMS)
        if not n:
            return
        self._settings_menu["idx"] = (self._settings_menu["idx"] + delta) % n
        self._render_settings_menu()

    def _close_settings_menu(self) -> None:
        self._settings_menu = None
        self._hide_suggest()

    def _settings_input(self, text: str) -> None:
        if not self._settings_menu:
            return
        low = text.strip().lower()
        if low in ("q", "quit", "cancel", "取消"):
            self._close_settings_menu()
            return
        idx = self._settings_menu["idx"]
        if text.strip().isdigit():
            idx = int(text.strip()) - 1
            if not 0 <= idx < len(SETTINGS_ITEMS):
                self._sys("没有这个编号", ERR)
                return
        key = SETTINGS_ITEMS[idx][0]
        self._settings[key] = not self._settings.get(key, DEFAULTS.get(key, False))
        save_settings(self._settings)
        self.backend.set_setting(key, self._settings[key])
        self._render_settings_menu()
        self._sys(f"[{DIM}]· {key} = {'开' if self._settings[key] else '关'}[/]")

    # ---------- /login ----------
    @staticmethod
    def _platform_by_id(pid: str) -> Optional[dict]:
        for p in LOGIN_PLATFORMS:
            if p["id"] == pid:
                return p
        return None

    def _login_ready(self, p: dict, env: dict) -> bool:
        if p["id"] == "custom":
            return all(env.get(v) and not envfile.is_placeholder(env.get(v))
                       for v in p["vars"])
        v = env.get(p["vars"][0])
        return bool(v) and not envfile.is_placeholder(v)

    def _start_login(self) -> None:
        env = envfile.read_configured()
        pid = platform_for_model(env.get("CICI_MODEL", ""), env)
        idx = 0
        for i, p in enumerate(LOGIN_PLATFORMS):
            if p["id"] == pid:
                idx = i
                break
        self._suggestions = []
        self._suggest_idx = 0
        self._skip_suggest_once = False
        self._login = {"stage": "pick", "idx": idx}
        self._render_login_menu()
        self._sys("[dim]已进入 /login —— 在下方菜单里选（↑↓ 移动 · Ctrl+S 设默认 · 数字配 key · q 取消）[/]")

    def _render_login_menu(self) -> None:
        if not (self._login and self._login.get("stage") == "pick"):
            return
        env = envfile.read_configured()
        default_pid = platform_for_model(env.get("CICI_MODEL", ""), env)
        lines = []
        for i, p in enumerate(LOGIN_PLATFORMS):
            mark = f"[{BLUE}]›[/]" if i == self._login["idx"] else " "
            star = "●" if p["id"] == default_pid else " "
            ok = "✓" if self._login_ready(p, env) else "—"
            models = " / ".join(p["models"]) if p["models"] else (env.get("CICI_MODEL") or "自定义")
            lines.append(f"{mark} {star} {i + 1}  {escape(p['name']):<18} {ok}  {escape(models)}")
        lines.append("↑↓ 移动 · Ctrl+S 设为默认（或输入 *编号） · 数字 = 配置 key · Esc/q 取消")
        w = self.query_one("#suggest", Static)
        w.update("\n".join(lines))
        w.display = True

    def _login_prompt(self, text: str) -> None:
        w = self.query_one("#suggest", Static)
        w.update(f"[{BLUE}]login[/] · {escape(text)}")
        w.display = True

    def _cancel_login(self) -> None:
        self._login = None
        entry = self.query_one("#entry", HistoryInput)
        entry.password = False
        entry.value = ""      # 清掉可能已输入一半的 key，别在退出密码模式后露出来
        self._hide_suggest()

    def _finish_login(self) -> None:
        self._login = None
        entry = self.query_one("#entry", HistoryInput)
        entry.password = False
        self._hide_suggest()

    def move_login(self, delta: int) -> None:
        if not (self._login and self._login.get("stage") == "pick"):
            return
        self._login["idx"] = (self._login["idx"] + delta) % len(LOGIN_PLATFORMS)
        self._render_login_menu()

    def _login_input(self, text: str) -> None:
        if self._login is None:
            return
        stage = self._login.get("stage")
        entry = self.query_one("#entry", HistoryInput)
        if stage == "pick":
            low = text.strip().lower()
            if low in ("q", "quit", "cancel", "取消"):
                self._cancel_login()
                self._sys("[dim]已取消 /login[/]")
                return
            raw = text.strip()
            set_def = False
            idx = None
            if raw.startswith("*") and raw[1:].strip().isdigit():
                idx = int(raw[1:].strip()) - 1
                set_def = True
            elif raw.startswith("默认") and raw[2:].strip().isdigit():
                idx = int(raw[2:].strip()) - 1
                set_def = True
            elif raw.isdigit():
                idx = int(raw) - 1
            if idx is not None:
                if not 0 <= idx < len(LOGIN_PLATFORMS):
                    self._sys(f"[{ERR}]编号超出范围（1-{len(LOGIN_PLATFORMS)}）[/]", ERR, "sys-err")
                    return
                self._login["idx"] = idx
                if set_def:
                    self.action_set_default()
                    return
                p = LOGIN_PLATFORMS[idx]
                if p["id"] == "custom":
                    self._login = {"stage": "c_url", "pid": "custom"}
                    self._sys("[dim]自定义端点：输入 Base URL（须以 http:// 或 https:// 开头）[/]")
                    self._login_prompt("输入 CICI_BASE_URL（http:// 或 https://）")
                else:
                    self._login = {"stage": "key", "pid": p["id"]}
                    entry.password = True
                    var = p["vars"][0]
                    self._sys(f"[{DIM}]已选 {escape(p['name'])} —— 粘贴 {var}（输入不回显）[/]")
                    self._login_prompt(f"粘贴 {var}（{p['url']}）")
                return
            self._sys(f"[{DIM}]请输入编号 1-{len(LOGIN_PLATFORMS)}（*编号 设为默认 / q 取消）[/]")
            return

        if stage == "key":
            if not text:
                self._sys("[dim]key 不能为空，请重新粘贴[/]")
                return
            p = self._platform_by_id(self._login.get("pid", ""))
            var = p["vars"][0]
            envfile.write_var(var, text)
            self._sys(f"[{BLUE}]✓ 已保存到 ctf/.env：{var}={mask_key(text)}[/] —— /restart 生效")
            self._finish_login()
            return

        if stage == "c_url":
            if not (text.startswith("http://") or text.startswith("https://")):
                self._sys(f"[{ERR}]Base URL 须以 http:// 或 https:// 开头，请重输[/]", ERR, "sys-err")
                return
            self._login["url"] = text
            self._login["stage"] = "c_key"
            entry.password = True
            self._sys("[dim]输入 CICI_API_KEY（输入不回显）[/]")
            self._login_prompt("输入 CICI_API_KEY")
            return

        if stage == "c_key":
            if not text:
                self._sys("[dim]key 不能为空，请重新粘贴[/]")
                return
            self._login["key"] = text
            self._login["stage"] = "c_model"
            entry.password = False
            self._sys("[dim]输入 CICI_MODEL（自定义模型名）[/]")
            self._login_prompt("输入 CICI_MODEL")
            return

        if stage == "c_model":
            if not text:
                self._sys("[dim]model 不能为空，请重新输入[/]")
                return
            url = self._login.get("url", "")
            key = self._login.get("key", "")
            envfile.write_var("CICI_BASE_URL", url)
            envfile.write_var("CICI_API_KEY", key)
            envfile.write_var("CICI_MODEL", text)
            self._sys(
                f"[{BLUE}]✓ 已保存自定义端点：CICI_BASE_URL={escape(url)} · "
                f"CICI_API_KEY={mask_key(key)} · CICI_MODEL={escape(text)}[/] —— /restart 生效")
            self._finish_login()
            return

    def action_set_default(self) -> None:
        if not (self._login and self._login.get("stage") == "pick"):
            return
        p = LOGIN_PLATFORMS[self._login["idx"]]
        env = envfile.read_configured()
        if not self._login_ready(p, env):
            self._sys(f"[{DIM}]该平台还没配 key —— 输入 {self._login['idx'] + 1} 先配置[/]")
            return
        new_model = p["default_model"] or env.get("CICI_MODEL") or ""
        if not new_model:
            self._sys("[dim]自定义平台先配 model（输入 6 走一遍）[/]")
            return
        envfile.write_var("CICI_MODEL", new_model)
        self._sys(f"[{BLUE}]✓ 默认 API → {escape(p['name'])}[/]（CICI_MODEL={new_model}）"
                  f" —— /restart 或新会话生效")
        self._render_login_menu()

    def _cmd_reload(self) -> None:
        self._sys("[dim]↻ 正在重启 TUI（原地 reload）…[/]")
        try:
            self.backend.shutdown()
        except Exception:
            pass
        self._reload_requested = True
        self.exit()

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
        if (self._login is not None or self._resume_pick is not None
                or self._settings_menu is not None or self._model_menu is not None):
            return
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
        n = len(self._suggestions)
        start, vis = suggest_window(n, self._suggest_idx, SUGGEST_VISIBLE)
        lines = []
        if start > 0:
            lines.append(f"[{DIM}]  ↑ 还有 {start} 条[/]")
        for i in range(start, start + vis):
            name, args, desc = self._suggestions[i]
            mark = f"[{BLUE}]›[/]" if i == self._suggest_idx else " "
            cmd = f"/{name}" + (f" {args}" if args else "")
            lines.append(f"{mark} {escape(cmd):<22}{escape(desc)}")
        tail = n - (start + vis)
        if tail > 0:
            lines.append(f"[{DIM}]  ↓ 还有 {tail} 条[/]")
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
        if self._model_menu is not None:
            self._close_model_menu()
            return
        if self._settings_menu is not None:
            self._close_settings_menu()
            return
        if self._resume_pick is not None:
            self._cancel_resume_picker()
            return
        if self._login is not None:
            self._cancel_login()
            self._sys("[dim]已取消 /login[/]")
            return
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
            if now - self._esc_armed < 1.5:
                self._esc_armed = 0.0
                self.action_force_quit()
            else:
                self._esc_armed = now
                self._sys("[dim]再按一次 esc 退出（或 ctrl+q / /quit）[/]")

    def action_force_quit(self) -> None:
        try:
            self.backend.shutdown()
        except Exception:
            pass
        self.exit()
