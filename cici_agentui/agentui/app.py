"""AgentUI 应用 —— 只做三件事：布局、渲染事件、调度命令。

所有后端接入都通过 Backend 接口注入；核心不含任何后端业务逻辑。
"""
from __future__ import annotations

import math
import os
import urllib.parse
import subprocess  # noqa: F401 — tests patch app_mod.subprocess.run (shared module)
import threading
import time
from pathlib import Path
from typing import Optional

from rich.markup import escape
from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.message import Message
from textual.widgets import Markdown, Static

from . import __version__, clipboard, envfile, models_fetch, protocol
from .backend import Backend
from .menus import SUGGEST_VISIBLE, Menu, suggest_window
from .runs_list import list_runs
def _cfg_endpoints(env: dict) -> dict:
    """读 ctf/.env 的 CICI_ENDPOINTS（JSON）：{id: {label, base_url, api_key, models, last_model}}。"""
    import json
    raw = str((env or {}).get("CICI_ENDPOINTS") or "").strip()
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(obj, dict):
        return {}
    out: dict = {}
    for k, v in obj.items():
        if not isinstance(v, dict):
            continue
        eid = str(k).strip()
        if eid:
            out[eid] = {
                "label": str(v.get("label") or eid),
                "base_url": str(v.get("base_url") or ""),
                "api_key": str(v.get("api_key") or ""),
                "models": [str(x) for x in (v.get("models") or []) if str(x).strip()],
                "last_model": str(v.get("last_model") or ""),
            }
    return out

from .settings import DEFAULTS, load_settings, save_settings
from .update import (RAW_VERSION_URL, REPO_ROOT, git_check_update, git_pull,
                     local_ctf_version, remote_version)
from .widgets import ChatInput, HistoryInput

BLUE = "#7dd3fc"; PURPLE = "#c4b5fd"; DEEP = "#a78bfa"
DIM = "#6b7290"; TEXT = "#d7e6f5"; ASST = "#ddd6fe"; ERR = "#e88a8a"
SPINNER = ["✢", "✳", "✶", "✻", "✽"]
MAX_TRANSCRIPT_WIDGETS = 600
TIP_INTERVAL = 6.0
FEATURE_TIPS = (
    "/ctf 切换 CTF 模式（通用 ⇄ CTF 提示词/工具）",
    "/team 团队模式：主 agent 自动分派队友（需 /settings 开 Agent Team）",
    "/multi 3 蜂群：多 solver 并行下注",
    "/model 运行中切换模型",
    "/mcp 查看 MCP 服务器与工具",
    "/resume 续跑历史会话",
    "/settings 开关：self_tools / Agent Team / Computer Use",
    "/step N 设当前会话步数上限",
    "/login 配置 API key",
    "/reload 原地重启 TUI（/update 之后）",
)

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
    ("team", "Agent Team（/team）", "打开即进入团队模式（= /team on）：主 agent 自己用 team_spawn 分派队友（共享黑板 .cici-team/board.md，最多 8 个、默认 12 步；默认关）"),
    ("computer_use", "Computer Use（窗口操控）", "打开后 agent 可用 window 工具：列窗口 / 读控件树 / 触发控件 / 输入 / 按键 / 剪贴板（仅 Windows，会动鼠标键盘；默认关）"),
    ("tips", "提示轮播", "输入框上方轮播功能提示（/ctf、/team、/multi…）；关掉后不显示（默认开）"),
    ("dev", "开发者模式", "放开全部限制：允许 agent 配置供应商（provider 工具）、读写 .env / 密钥等敏感文件、访问工作区外路径、子进程继承完整环境变量（密钥类名字仍剔除，CICI_ENV_EXTRA 显式放行）；key 会进对话记录，默认关"),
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
    ("team", "[on|off|status|cancel]", "团队模式（开/关/status/cancel）—— 主 agent 自己分派队友（需 /settings 开 Agent Team）"),
    ("ctf", "[on|off]", "切换 CTF 模式：CTF 提示词 + 工具 py/elf_evidence/skills（无参=开/关；需 bridge ≥ v0.53.0）"),
    ("model", "[名字]", "切换本会话的模型（无参：菜单；如 /model qwen4-max）"),
    ("mcp", "", "查看 MCP 服务器与工具（配置/挂载状态）"),
    ("settings", "", "设置（↑↓ 选 · Enter/数字 切换 · q 退出）"),
    ("update", "", "git pull 更新仓库（重启 TUI 生效）"),
    ("login", "[平台]", "配置 API key / 自定义端点（选模型用 /model）"),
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

# 各预设平台的 OpenAI 兼容端点（/login 保存 key 后自动 GET /models 拉模型清单）
PLATFORM_BASE = {
    "deepseek": "https://api.deepseek.com",
    "bailian": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "glm": "https://open.bigmodel.cn/api/paas/v4",
    "kimi": "https://api.moonshot.cn/v1",
    "minimax": "https://api.minimaxi.com/v1",
}


def _short_name(p: dict) -> str:
    """平台短名（去掉括号说明）："阿里云百炼（聚合）" → "阿里云百炼"。"""
    return str(p.get("name") or p.get("id") or "").split("（")[0].split("(")[0].strip() or str(p.get("id") or "")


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
    if "\n" in text or not text.startswith("/") or " " in text:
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

def _resume_row(i: int, it: dict, hi: bool) -> str:
    mark = f"[{BLUE}]›[/]" if hi else " "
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
    return (
        f"{mark} {i + 1:<2} {escape(tag_s):<28} {escape(model):<13} "
        f"{steps_s:>5} {cost_s:>7}  {escape(when)}"
    )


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
        Binding("ctrl+end", "latest", "回到底部", show=False, priority=True),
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
        self._pending_chunks: list[str] = []
        self._flush_timer = None
        self._thinking: Optional[Static] = None
        self._t0 = 0.0
        self._last_usage: Optional[dict] = None
        self._spinner_i = 0
        self._last_timer_text = ""
        self._trim_pending = False
        self._esc_armed = 0.0
        self._suggestions: list[tuple[str, str, str]] = []
        self._suggest_idx = 0
        self._skip_suggest_once = False
        self._login: Optional[dict] = None
        self._team_mode: bool = False
        self._ctf_mode: bool = False
        self._multi: int = 0
        self._tip_idx: int = 0
        self._menu: Optional[Menu] = None
        self._settings = load_settings()
        self._tools: list[str] = []
        self._model: str = ""
        self._model_prev: str = ""
        self._catalog: list[dict] = []          # 后端 ready 下发的 /model 菜单数据（含 label/family/context/price/has_key）
        self._engine: Optional[dict] = None
        self._reload_requested = False

    # ---------- 布局 ----------
    def compose(self) -> ComposeResult:
        with Horizontal(id="topbar"):
            yield Static(f"{LOGO_SMALL}\n[b]{self._title}[/b]", classes="brand")
            yield Static(f"v{__version__}", classes="ver")
            yield Static("", id="engine", classes="engine")
            yield Static("", id="mode", classes="mode")
            yield Static("", id="model", classes="mode")
            yield Static("", id="upd", classes="upd")
            yield Static("connecting…", id="status", classes="status")
            yield Static("", id="timer", classes="timer")
        with VerticalScroll(id="transcript"):
            pass
        yield Static("", id="suggest")
        yield Static("", id="tip", classes="tip")
        with Horizontal(id="composer"):
            yield Static("❯", id="glyph")
            yield ChatInput(placeholder="输入消息，Enter 发送 · Shift+Enter 换行", id="entry")
            yield HistoryInput(placeholder="粘贴 key…", password=True, id="secret")
        with Horizontal(id="footer"):
            yield Static(
                "Enter 发送 · Shift+Enter 换行 · ↑↓ 历史 · Ctrl+End 最新 · Esc 中断 · /help",
                id="hints", classes="hints",
            )

    def on_mount(self) -> None:
        self._show_welcome()
        if self._settings.get("dev"):
            self._sys(escape(
                "⚠ 开发者模式处于开启状态：权限已放开（见 /settings）；用完记得关闭"),
                ERR, "sys-err")
        self.query_one("#status", Static).update(
            f"[{DEEP}]{escape(self.backend.label)}[/] · proto v{protocol.PROTOCOL_VERSION}"
        )
        self._spin_timer = self.set_interval(0.12, self._spin, pause=True)
        try:
            self.backend.start(self._post_evt)
        except Exception as exc:  # 启动失败也要给用户看到
            self._sys(f"后端启动失败: {exc}", ERR)
        self._refresh_mode()
        self._tip_idx = 0
        self._tip_timer = self.set_interval(TIP_INTERVAL, self._tick_tip, pause=True)
        self._refresh_tip()
        self._tip_timer.resume()
        self._entry().focus()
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
            self._team_mode = False
            self._ctf_mode = bool(data.get("ctf_mode", False))
            self._multi = 0
            label = data.get("label") or self.backend.label
            self._model = str(data.get("model") or "").strip()
            self._model_prev = self._model
            self._endpoint_label = str(data.get("endpoint_label") or "")
            if isinstance(data.get("models"), list):
                self._catalog = [m for m in data["models"] if isinstance(m, dict)]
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
                      (f"[dim]  ·  模型 {escape(self._model_label())}[/]" if self._model else ""), DIM)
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
                if k == "tips":
                    continue                # 纯 TUI 设置，bridge 不认
                if bridge_settings.get(k) != v:
                    try:
                        self.backend.set_setting(k, v)
                    except Exception:
                        pass
            self._team_mode = bool(self._settings.get("team"))
            self._refresh_mode()
        elif kind == protocol.TOOLS:
            names = [str(x) for x in (data.get("tools") or [])]
            self._tools = names
            if self._settings.get("tools") != names:
                self._settings["tools"] = names
                save_settings(self._settings)
        elif kind == protocol.USER_INPUT:
            text = str(data.get("text") or "").strip()
            if text:
                self._sys(f"[{DIM}]↪ 已插入对话：{escape(text[:80])}[/]")
        elif kind == protocol.ASSISTANT:
            text = str(data.get("text", ""))
            speaker = str(data.get("speaker") or "").strip()
            if speaker:
                self._end_stream()
                self._append_member(speaker, text)
            else:
                await self._append_chunk(text)
        elif kind == protocol.TOOL:
            # 新工具行分隔两段正文，后续输出无需重排此前的 Markdown。
            self._end_stream()
            name = str(data.get("name", "?"))
            brief = str(data.get("brief", "")).strip()
            speaker = str(data.get("speaker") or "").strip()
            who = f"[{PURPLE}]◆ {escape(speaker)}[/] " if speaker else ""
            line = f"{who}⚙ {escape(name)}" + (f" — {escape(brief)}" if brief else "")
            self._scroll(Static(line, classes="tool-msg"))
        elif kind == protocol.MODEL_CHANGED:
            self._on_model_changed(data)
        elif kind == protocol.STATUS:
            txt = str(data.get("text", ""))
            if "切换失败" in txt or "重载失败" in txt:
                self._on_model_rejected(txt)
            self._sys(escape(txt), DIM)
        elif kind == protocol.ASK:
            # 后端说完一轮、在等用户下一句：本回合的忙线状态到此结束，
            # 必须解锁输入框，否则用户根本发不出下一句。
            u = data.get("usage")
            self._last_usage = u if isinstance(u, dict) else None
            self._finish_turn("done")
            self._awaiting = True
            ask_text = str(data.get("text") or "")
            if ask_text.strip():
                self._sys(escape(ask_text), PURPLE, "sys-await")
        elif kind == protocol.DONE:
            reason = str(data.get("reason", "done"))
            u = data.get("usage")
            if isinstance(u, dict):
                self._last_usage = u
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
    def _scroll(self, *widgets) -> None:
        vs = self.query_one("#transcript", VerticalScroll)
        follow = vs.max_scroll_y - vs.scroll_y <= 1
        vs.mount(*widgets)
        if follow:
            self._follow_latest(vs)

    def _follow_latest(self, vs: VerticalScroll) -> None:
        # 仅在跟随底部时批量回收，避免打断上翻阅读或删掉正在更新的消息。
        overflow = len(vs.children) - MAX_TRANSCRIPT_WIDGETS
        if overflow > 0 and not self._trim_pending:
            self._trim_pending = True
            self.call_later(self._trim_transcript, vs)
        vs.scroll_end(animate=False)

    async def _trim_transcript(self, vs: VerticalScroll) -> None:
        # 同一批事件只清理一次，避免重复提交尚未完成卸载的组件。
        try:
            overflow = len(vs.children) - MAX_TRANSCRIPT_WIDGETS
            if overflow <= 0 or vs.max_scroll_y - vs.scroll_y > 1:
                return
            old = [w for w in vs.children[:overflow + 32]
                   if w is not self._stream and w is not self._thinking]
            if old:
                await vs.remove_children(old)
        finally:
            self._trim_pending = False

    def action_latest(self) -> None:
        self._follow_latest(self.query_one("#transcript", VerticalScroll))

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
        self._spinner_i = 0
        self._spin_timer.resume()
        self._thinking = Static("✳ 思考中…", classes="thinking")
        self._scroll(self._thinking)
        self._update_timer(f"[{BLUE}]{SPINNER[0]} 思考 0s[/]")

    async def _append_chunk(self, text: str) -> None:
        # /resume 和主动推送也能收到正文，不以本地输入的 busy 状态过滤。
        if not text:
            return
        if self._stream is not None:
            self._pending_chunks.append(text)
            if self._flush_timer is None:
                self._flush_timer = self.set_timer(0.05, self._flush_stream)
            return

        self._drop_thinking()
        vs = self.query_one("#transcript", VerticalScroll)
        follow = vs.max_scroll_y - vs.scroll_y <= 1
        self._stream_text = text
        stream = Markdown(text, classes="asst-msg")
        self._stream = stream
        await vs.mount(stream)
        if self._stream is stream and follow:
            self._follow_latest(vs)

    def _flush_stream(self) -> None:
        self._flush_timer = None
        if self._stream is None or not self._pending_chunks:
            return
        vs = self.query_one("#transcript", VerticalScroll)
        follow = vs.max_scroll_y - vs.scroll_y <= 1
        self._stream_text += "".join(self._pending_chunks)
        self._pending_chunks.clear()
        stream = self._stream
        stream.update(self._stream_text)
        if follow:
            vs.scroll_end(animate=False)

    def _end_stream(self, *, discard: bool = False) -> None:
        if self._flush_timer is not None:
            self._flush_timer.stop()
            self._flush_timer = None
        if not discard:
            self._flush_stream()
        self._pending_chunks.clear()
        self._stream = None
        self._stream_text = ""

    def _append_member(self, speaker: str, text: str) -> None:
        """群聊发言：队友自己的名字 + 内容（不走 _stream，不污染主回合）。"""
        if not text:
            return
        self._scroll(Static(f"[{PURPLE}]◆ {escape(speaker)}[/]", classes="member-name"),
                     Markdown(text, classes="member-msg"))

    def _finish_turn(self, reason: str = "done", cost=None) -> None:
        was_busy = self._busy
        self._busy = False
        self._awaiting = False
        self._drop_thinking()
        self._spin_timer.pause()
        self._update_timer("")
        self._end_stream()
        if was_busy:
            label = str(reason or "done")
            el = max(0.05, time.monotonic() - self._t0)
            line = f"· {escape(label)} · {time.monotonic() - self._t0:.1f}s"
            if (isinstance(cost, (int, float)) and not isinstance(cost, bool)
                    and math.isfinite(cost)):
                line += f" · ¥{float(cost):.4f}"
            u = self._last_usage or {}
            try:
                out_tok = max(0, int(u.get("completion_tokens") or 0))
                in_tok = max(0, int(u.get("prompt_tokens") or 0))
            except (TypeError, ValueError):
                out_tok = in_tok = 0
            if out_tok or in_tok:
                seg = []
                if in_tok:
                    seg.append(f"in {in_tok}")
                if out_tok:
                    seg.append(f"out {out_tok}")
                if out_tok:
                    seg.append(f"{out_tok / el:.1f} tok/s")
                line += " · " + " / ".join(seg)
            self._sys(f"[{DIM}]{line}[/]")
        self._last_usage = None
        self._refocus()

    def _refocus(self) -> None:
        if self._secret().display:
            self._secret().focus()
            return
        entry = self._entry()
        if entry.disabled:
            entry.disabled = False
        entry.focus()

    def _update_timer(self, text: str) -> None:
        """右上角计时：空串 = 清掉。"""
        if text == self._last_timer_text:
            return
        try:
            self.query_one("#timer", Static).update(text)
            self._last_timer_text = text
        except Exception:
            pass

    def _spin(self) -> None:
        if not self._busy:
            return
        el = time.monotonic() - self._t0
        phase = "思考" if self._thinking is not None else "输出"
        self._update_timer(f"[{BLUE}]{SPINNER[self._spinner_i]} {phase} {el:.0f}s[/]")
        if self._thinking is not None:
            self._spinner_i = (self._spinner_i + 1) % len(SPINNER)
            self._thinking.update(f"{SPINNER[self._spinner_i]} 思考中… {el:.0f}s")

    # ---------- 输入框助手 ----------
    def _entry(self) -> ChatInput:
        return self.query_one("#entry", ChatInput)

    def _secret(self) -> HistoryInput:
        return self.query_one("#secret", HistoryInput)

    def _set_secret(self, on: bool) -> None:
        """登录要贴 key：切到单行遮蔽输入框（TextArea 没有密码模式）。"""
        e, s = self._entry(), self._secret()
        e.display = not on
        s.display = on
        s.value = ""
        (s if on else e).focus()

    # ---------- 用户输入 ----------
    def _show_welcome(self) -> None:
        self._scroll(Static(LOGO_BIG, id="welcome-logo"))
        self._scroll(Static(
            f"[b]{self._title} v{__version__}[/b] · 后端: {escape(self.backend.label)}\n"
            f"[dim]通用 TUI · 协议 v{protocol.PROTOCOL_VERSION} · /help 查看命令[/dim]",
            id="welcome",
        ))

    @on(ChatInput.Submitted)
    async def _submit(self, m: ChatInput.Submitted) -> None:
        text = (m.value or "").strip()
        entry = self._entry()
        if self._login is not None:
            entry.value = ""
            self._login_input(text)
            return
        if self._menu is not None:
            entry.value = ""
            self._menu_submit(text)
            return
        # 候选列表开着：Enter 直接执行当前高亮的命令（不用先 Tab 补全）
        if text and self._suggestions and text.startswith("/") and "\n" not in text:
            name, _args, _desc = self._suggestions[self._suggest_idx]
            text = f"/{name}"
        if not text:
            return
        entry.push(text)
        entry.value = ""
        self._hide_suggest()
        if text.startswith("/") and "\n" not in text:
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

    @on(HistoryInput.Submitted)
    async def _submit_secret(self, m: HistoryInput.Submitted) -> None:
        s = self._secret()
        text = (m.input.value or "").strip()
        s.value = ""
        if self._login is not None:
            self._login_input(text)

    async def _command(self, text: str) -> None:
        name, _, arg = text[1:].partition(" ")
        name = name.lower()
        if name in ("q", "quit", "exit"):
            self._sys("[dim]bye[/]")
            self.backend.shutdown()
            self.exit()
        elif name == "clear":
            self._end_stream(discard=True)
            self._thinking = None
            await self.query_one("#transcript", VerticalScroll).remove_children()
            self._show_welcome()
            if self._busy:
                self._thinking = Static("✳ 等待回复…", classes="thinking")
                self._scroll(self._thinking)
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
        elif name == "team":
            self._cmd_team(arg.strip())
        elif name == "ctf":
            self._cmd_ctf(arg.strip())
        elif name == "model":
            self._cmd_model(arg.strip())
        elif name == "mcp":
            self._cmd_mcp()
        elif name == "settings":
            self._open_settings_chooser()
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

    def _model_ready(self, name: str) -> bool:
        """该模型能不能用：优先后端目录的 has_key；没有目录（脚本后端）看端点/平台 key。"""
        n = str(name or "").strip()
        if not n:
            return False
        ent = self._catalog_entry(n)
        if ent is not None:
            return bool(ent.get("has_key"))
        env = envfile.read_configured()
        eid, _, bare = n.partition("/")
        eps = _cfg_endpoints(env)
        if bare and eid and eid in eps:
            key = str(eps[eid].get("api_key") or "").strip()
            if key:
                return True
            base = str(eps[eid].get("base_url") or "")      # 本地回环放行空 key
            try:
                host = (urllib.parse.urlparse(base).hostname or "").lower()
            except Exception:
                host = ""
            return host in ("localhost", "127.0.0.1", "::1")
        for p in LOGIN_PLATFORMS:
            if n in (p.get("models") or []):
                return self._login_ready(p, env)
        return bool(n)

    def _catalog_entry(self, name: str) -> Optional[dict]:
        for it in self._catalog:
            if str(it.get("ref") or "") == name:
                return it
        return None

    def _model_label(self, name: str | None = None) -> str:
        """模型 + 站点/厂家标签：`（relay-A）m9` / `（DeepSeek 官方）deepseek-flash`。

        标签只来自后端下发的目录或 .env 里用户自己写的端点 label —— 前端不按模型名前缀反推平台。
        """
        m = str((self._model if name is None else name) or "").strip()
        if not m:
            return ""
        ent = self._catalog_entry(m)
        if ent and ent.get("label"):
            return f"（{ent['label']}）{ent.get('model') or m.split('/', 1)[-1]}"
        disp = getattr(self, "_model_display", None) or {}
        if m in disp:
            return disp[m]
        eid, _, bare = m.partition("/")
        if bare:
            eps = _cfg_endpoints(envfile.read_configured())
            if eid in eps:
                return f"（{eps[eid].get('label') or eid}）{bare}"
        return m

    def _refresh_mode(self) -> None:
        """顶栏：工作模式（通用/CTF）+ 当前模型（含厂家）+ 协作模式（团队/蜂群×N）+ 开发者模式标记。"""
        work = "[#f0c674]⚑ CTF[/]" if self._ctf_mode else f"[{DIM}]通用[/]"
        parts = [work]
        if self._team_mode:
            parts.append(f"[{PURPLE}]团队[/]")
        if self._multi >= 2:
            parts.append(f"[{BLUE}]蜂群×{self._multi}[/]")
        if self._settings.get("dev"):
            parts.append(f"[{ERR}]⚠ 开发者模式[/]")
        try:
            self.query_one("#mode", Static).update(" · ".join(parts))
        except Exception:
            pass
        label = self._model_label()
        if len(label) > 40:
            label = label[:39] + "…"
        try:
            self.query_one("#model", Static).update(
                f"[#8ecdf5]◆ {escape(label)}[/]" if label else "")
        except Exception:
            pass

    def _refresh_tip(self) -> None:
        on = bool(self._settings.get("tips", True))
        try:
            w = self.query_one("#tip", Static)
            if not on:
                w.update("")
            else:
                tip = FEATURE_TIPS[self._tip_idx % len(FEATURE_TIPS)]
                w.update(f"[{DIM}]💡 {escape(tip)}[/]")
        except Exception:
            pass
        try:
            if on:
                self._tip_timer.resume()
            else:
                self._tip_timer.pause()
        except Exception:
            pass

    def _tick_tip(self) -> None:
        self._tip_idx = (self._tip_idx + 1) % len(FEATURE_TIPS)
        self._refresh_tip()

    def _tip_flash(self, msg: str) -> None:
        """在 #tip 行短暂显示一条提示（下一次 _tick_tip 会把它换回轮播）。"""
        try:
            self.query_one("#tip", Static).update(f"[{DIM}]{escape(msg)}[/]")
        except Exception:
            pass

    def on_mouse_release(self, event: events.MouseRelease) -> None:
        """鼠标松开：有选中的文本就自动复制（OSC 52 + 系统剪贴板兜底）。"""
        try:
            text = self.screen.get_selected_text()
        except Exception:
            text = None
        if text and text.strip():
            self._copy_selection(text)

    def _copy_selection(self, text: str) -> None:
        try:
            self.copy_to_clipboard(text)        # OSC 52
        except Exception:
            pass
        clipboard.write_clipboard(text)         # 系统剪贴板兜底（Windows/WSL）
        self._tip_flash(f"✓ 已复制 {len(text)} 字")

    def on_click(self, event: events.Click) -> None:
        if getattr(event, "button", 1) != 3:      # 只认右键
            return
        text = clipboard.read_clipboard()
        if not text:
            self._sys(f"[{DIM}]剪贴板为空，或读不到系统剪贴板[/]")
            return
        w = self.focused
        if isinstance(w, HistoryInput):
            w.value = (w.value or "") + text
        elif isinstance(w, ChatInput):
            w.insert(text)                         # 光标处插入（TextArea.insert）
        else:
            self._entry().insert(text)
            self._entry().focus()
        self._tip_flash(f"✓ 已粘贴 {len(text)} 字")
        event.stop()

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
            self._open_resume_chooser()
            return
        self.backend.resume(tag)
        self._sys(f"[{DIM}]· 续跑 runs/{escape(tag)} …[/]")

    # ---------- 通用菜单 ----------
    def _open_menu(self, m: Menu) -> None:
        self._suggestions = []
        self._suggest_idx = 0
        self._skip_suggest_once = False
        self._menu = m
        self._render_menu()

    def _render_menu(self) -> None:
        if self._menu is None:
            return
        w = self.query_one("#suggest", Static)
        w.update(self._menu.render())
        w.display = True

    def _close_menu(self) -> None:
        self._menu = None
        self._hide_suggest()

    def move_menu(self, delta: int) -> None:
        if self._menu is None:
            return
        self._menu.move(delta)
        self._render_menu()

    def _menu_submit(self, raw: str) -> None:
        m = self._menu
        if m is None:
            return
        res = m.handle(raw)
        if res == "cancel":
            self._close_menu()
            return
        if res == "bad":
            self._sys(f"[{ERR}]没有这个编号（1-{len(m.items)}）[/]", ERR, "sys-err")
            return
        if res in ("pick", "raw"):
            item = raw.strip() if res == "raw" else m.items[m.idx]
            closing = m.close_on_pick
            if closing:
                self._close_menu()
            if m.on_pick:
                m.on_pick(item)
            if not closing and self._menu is m:
                self._render_menu()

    # ---------- /resume 选择器 ----------
    def _open_resume_chooser(self) -> None:
        rd = self._runs_dir()
        items = list_runs(rd) if rd is not None else []
        if not items:
            self._sys("runs/ 里没有可续跑的记录", ERR)
            return
        self._open_menu(Menu("resume", items, _resume_row,
                             on_pick=self._pick_resume_tag,
                             on_cancel=lambda: self._sys("[dim]已取消 /resume[/]"),
                             raw_fallback=True))
        self._sys("[dim]已进入 /resume —— ↑↓ 选 · 数字/Enter 确认 · q 取消[/]")

    def _pick_resume_tag(self, tag) -> None:
        if isinstance(tag, dict):
            tag = tag.get("tag")
        tag = str(tag or "").strip()
        if not tag:
            return
        self.backend.resume(tag)
        self._sys(f"[{DIM}]· 续跑 runs/{escape(tag)} …[/]")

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
        n = max(0, n)
        self.backend.set_multi(n)
        self._multi = n
        self._refresh_mode()
        self._sys(f"[{DIM}]· 多 solver 并行：{'关' if n < 2 else f'{n} 个'}[/]")

    # ---------- /model 菜单 ----------
    def _model_entries(self) -> list[tuple[str, bool]]:
        """`/model` 候选项：(ref, 有 key 吗)。数据源：后端 ready 下发的目录 → 退回 .env 端点/平台表。"""
        out: list[tuple[str, bool]] = []
        seen: set[str] = set()
        if self._catalog:
            # 没配 key 的平台的模型不显示（配了 key 才列出来）
            for it in self._catalog:
                ref = str(it.get("ref") or "")
                if not ref or ref in seen or not it.get("has_key"):
                    continue
                seen.add(ref)
                out.append((ref, True))
        else:
            # 没有后端目录（别的后端）：同样只显示配了 key 的
            env = envfile.read_configured()
            for p in LOGIN_PLATFORMS:
                ready = self._login_ready(p, env)
                models = list(p.get("models") or [])
                if not models and p["id"] == "custom":
                    cm = (env.get("CICI_MODEL") or self._model or "").strip()
                    if cm:
                        models = [cm]
                if not ready and p["id"] != "custom":
                    continue                      # 没配 key 的平台不出模型
                for name in models:
                    if name not in seen:
                        seen.add(name)
                        out.append((name, True))
            for eid, ep in _cfg_endpoints(env).items():
                key = str(ep.get("api_key") or "").strip()
                if not key:
                    base = str(ep.get("base_url") or "")   # 本地回环放行空 key
                    try:
                        host = (urllib.parse.urlparse(base).hostname or "").lower()
                    except Exception:
                        host = ""
                    if host not in ("localhost", "127.0.0.1", "::1"):
                        continue
                models = list(ep.get("models") or [])
                if ep.get("last_model") and ep["last_model"] not in models:
                    models.append(ep["last_model"])
                for m in models:
                    ref = f"{eid}/{m}"
                    if ref not in seen:
                        seen.add(ref)
                        out.append((ref, True))
        if self._model and self._model not in seen:
            out.append((self._model, True))
        return out

    def _model_meta(self, name: str) -> str:
        """`[deepseek · 128K · ¥2/8]`（来自后端目录；没有就空串）。

        窗口/价格不是声明值（表/兜底）时加 `*`，提示行会解释含义。
        """
        ent = self._catalog_entry(name)
        if not ent:
            return ""
        parts = []
        if ent.get("family"):
            parts.append(str(ent["family"]))
        ctx = ent.get("context")
        try:
            if ctx:
                star = "*" if str(ent.get("context_source") or "") in ("", "fallback") else ""
                parts.append(f"{int(ctx) // 1000}K{star}")
        except (TypeError, ValueError):
            pass
        pi, po = ent.get("price_in"), ent.get("price_out")
        if pi is not None and po is not None:
            star = "*" if str(ent.get("price_source") or "") == "fallback" else ""
            parts.append(f"¥{pi:g}/{po:g}{star}")
        return f"[dim][{escape(' · '.join(parts))}][/]" if parts else ""

    def _model_row(self, i: int, item, hi: bool) -> str:
        name, ready = item
        mark = f"[{BLUE}]›[/]" if hi else " "
        current = "●" if name == self._model else " "
        ok = "✓" if ready else "[dim]— 无 key[/]"
        shown = self._model_label(name)
        meta = self._model_meta(name)
        return f"{mark} {current} {i + 1}. {escape(shown)}  {meta} {ok}".replace("  ", " ")

    def _open_model_chooser(self) -> None:
        items = self._model_entries()
        if not items:
            self._sys("[dim]没有配 key 的模型 —— 先 /login 配凭据（内置平台），"
                      "或添加自定义端点[/]")
            return
        m = Menu("model", items, self._model_row,
                 on_pick=lambda it: self._apply_model(
                     it[0] if isinstance(it, tuple) else it),
                 raw_fallback=True)
        for i, (name, _r) in enumerate(items):
            if self._model and name == self._model:
                m.idx = i
                break
        self._open_menu(m)
        self._sys("[dim]已进入 /model —— ↑↓ 选 · Enter/数字 确认 · q/Esc 取消"
                  "（窗口/价格带 * = 兜底值，可在端点声明 context_window / price_in / price_out）[/]")

    def _apply_model(self, name: str) -> None:
        name = str(name or "").strip()
        if not name:
            return
        # 没 key 的模型不让切
        if not self._model_ready(name):
            label = self._model_label(name) or name
            self._sys(f"[{ERR}]切不了 {escape(label)}：该站点还没有 key —— 先 /login 配[/]",
                      ERR, "sys-err")
            return
        self._model_prev = self._model
        try:
            self.backend.set_model(name)
        except Exception as exc:
            self._sys(f"[{ERR}]切换模型失败: {escape(str(exc))}[/]", ERR, "sys-err")
            return
        # 只做显示上的乐观更新：**不写 .env**（.env 由后端校验通过后写并回 model_changed）
        self._model = name
        if self._menu is not None:
            self._close_menu()
        self._refresh_mode()
        self._sys(f"[{DIM}]· 正在切换模型 → {escape(self._model_label(name))} …[/]")

    def _on_model_changed(self, data: dict) -> None:
        name = str(data.get("model") or "").strip()
        if not name:
            return
        self._model = name
        self._model_prev = name
        self._refresh_mode()
        self._sys(f"[{BLUE}]✓ 模型 → {escape(self._model_label(name))}"
                  f"（已记为默认 CICI_MODEL）[/]")

    def _on_model_rejected(self, text: str) -> None:
        """后端拒绝切换：把乐观更新回滚（.env 本来就没被前端动过）。"""
        if self._model_prev and self._model != self._model_prev:
            self._model = self._model_prev
            self._refresh_mode()

    def _cmd_model(self, arg: str) -> None:
        name = arg.strip()
        if not name:
            self._open_model_chooser()
            return
        # 同名不猜：裸名字对上多个候选就报错列候选（得写成 endpoint/model）
        if "/" not in name and self._catalog:
            hits = [str(c.get("ref")) for c in self._catalog
                    if str(c.get("ref")) == name or str(c.get("model") or "") == name]
            hits = sorted(set(hits))
            if len(hits) > 1:
                self._sys(f"[{ERR}]有 {len(hits)} 个候选叫 {escape(name)}，请写全："
                          f"{escape(' / '.join(hits))}[/]", ERR, "sys-err")
                return
            if len(hits) == 1:
                name = hits[0]
        self._apply_model(name)

    def _cmd_team(self, arg: str) -> None:
        if not self._settings.get("team", False):
            self._sys(f"[{DIM}]Agent Team 未开启：/settings 里把 Agent Team 打开后再用 /team[/]")
            return
        low = arg.strip().lower()
        if low in ("", "on", "off"):
            on = (not self._team_mode) if low == "" else (low == "on")
            self.backend.team_mode(on)
            self._team_mode = on
            self._refresh_mode()
            self._sys(f"[{DIM}]· {'已进入' if on else '已退出'}团队群聊模式[/]")
            return
        if low == "status":
            self.backend.team_status()
            self._sys(f"[{DIM}]· 查询团队…[/]")
            return
        if low == "cancel":
            self.backend.team_cancel()
            self._sys(f"[{DIM}]· 停止队友…[/]")
            return
        self._sys(f"[{DIM}]用法：/team（开/关）· /team on|off · /team status · /team cancel"
                  " —— 队友由主 agent 自己分派，不用你指定角色[/]")

    def _cmd_ctf(self, arg: str) -> None:
        low = arg.strip().lower()
        if low in ("", "on", "off"):
            on = (not self._ctf_mode) if low == "" else (low == "on")
            try:
                self.backend.set_ctf(on)
            except Exception as exc:
                self._sys(f"[{ERR}]切换 CTF 模式失败: {escape(str(exc))}[/]", ERR, "sys-err")
                return
            self._ctf_mode = on
            self._refresh_mode()
            self._sys(f"[{DIM}]· {'已进入 CTF 模式' if on else '已切回通用模式'}[/]")
            return
        self._sys(f"[{DIM}]用法：/ctf（开/关）· /ctf on · /ctf off[/]")

    def _cmd_mcp(self) -> None:
        self._sys(f"[{DIM}]· 查询 MCP …[/]")
        try:
            self.backend.query_mcp()
        except Exception as exc:
            self._sys(f"[{ERR}]查询 MCP 失败: {escape(str(exc))}[/]", ERR, "sys-err")
            return
        self._sys(f"[{DIM}]（若 2 秒内无输出：该后端不支持 MCP 查询；bridge 需 ctf ≥ v0.46.0）[/]")

    # ---------- /settings 菜单 ----------
    def _settings_row(self, i: int, key: str, hi: bool) -> str:
        _, title, desc = SETTINGS_ITEMS[i]
        on = self._settings.get(key, DEFAULTS.get(key, False))
        mark = f"[{BLUE}]›[/]" if hi else " "
        return (f"{mark} {i + 1}. {key}  [{'开' if on else '关'}]  "
                f"{escape(title)} — {escape(desc)}")

    def _open_settings_chooser(self) -> None:
        self._open_menu(Menu("settings", [k for k, _, _ in SETTINGS_ITEMS],
                             self._settings_row, on_pick=self._toggle_setting,
                             close_on_pick=False,
                             hint="↑↓ 移动 · Enter/数字 切换 · q/Esc 退出"))
        self._sys("[dim]已进入 /settings —— ↑↓ 选 · Enter/数字 切换 · q 退出[/]")

    def _toggle_setting(self, key: str) -> None:
        self._settings[key] = not self._settings.get(key, DEFAULTS.get(key, False))
        save_settings(self._settings)
        self.backend.set_setting(key, self._settings[key])
        self._sys(f"[{DIM}]· {key} = {'开' if self._settings[key] else '关'}[/]")
        if key == "team":
            self._team_mode = bool(self._settings.get("team"))
            self._refresh_mode()
        if key == "tips":
            self._refresh_tip()
        if key == "dev":
            self._refresh_mode()
            if self._settings["dev"]:
                self._sys(
                    f"[{ERR}]" + escape(
                        "⚠ 开发者模式已开启：agent 可以读写 .env / 密钥等敏感文件、"
                        "访问工作区外路径、子进程继承完整环境变量（密钥类名字仍剔除，CICI_ENV_EXTRA 可显式放行），也能自行配置模型供应商；"
                        "密钥可能进入对话记录与 transcript。用完请在 /settings 关闭。") + "[/]",
                    ERR, "sys-err")
            else:
                self._sys(f"[{DIM}]· 开发者模式已关闭，权限恢复默认限制[/]")

    # ---------- /login ----------
    # /login 是多阶段向导（pick → key → c_url → c_key → c_model），不走 Menu。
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
        self._sys("[dim]已进入 /login —— 只配凭据/端点；选模型用 /model（↑↓ 移动 · 数字配 key · del 删端点 · q 取消）[/]")

    def _render_login_menu(self) -> None:
        if not (self._login and self._login.get("stage") == "pick"):
            return
        env = envfile.read_configured()
        lines = ["/login 只管凭据与端点；**选哪个模型请在 /model 里做**"]
        for i, p in enumerate(LOGIN_PLATFORMS):
            mark = f"[{BLUE}]›[/]" if i == self._login["idx"] else " "
            ok = "✓" if self._login_ready(p, env) else "—"
            models = " / ".join(p["models"]) if p["models"] else "自定义（Base URL + key）"
            lines.append(f"{mark}  {i + 1}  {escape(p['name']):<18} {ok}  {escape(models)}")
        eps = _cfg_endpoints(env)
        if eps:
            lines.append("自定义端点（CICI_ENDPOINTS）：")
            for eid, ep in eps.items():
                lines.append(f"    {escape(eid)}（{escape(ep.get('label') or eid)}）"
                             f"{escape(ep['base_url'])}  "
                             f"{len(ep['models'])} 个模型  key={mask_key(ep['api_key'])}")
        if getattr(self, "_login_pending_del", None):
            lines.append(f"[yellow]再输入一次 del {escape(self._login_pending_del)} 确认删除"
                         f"（或 q 取消）[/]")
        lines.append("↑↓ 移动 · 数字 = 配置 key · del <端点id> 删除自定义端点（要二次确认） · Esc/q 取消")
        w = self.query_one("#suggest", Static)
        w.update("\n".join(lines))
        w.display = True

    def _login_prompt(self, text: str) -> None:
        w = self.query_one("#suggest", Static)
        w.update(f"[{BLUE}]login[/] · {escape(text)}")
        w.display = True

    def _cancel_login(self) -> None:
        self._login = None
        self._login_pending_del = None
        self._entry().value = ""
        self._set_secret(False)
        self._hide_suggest()

    def _finish_login(self) -> None:
        self._login = None
        self._login_pending_del = None
        self._set_secret(False)
        self._hide_suggest()

    def move_login(self, delta: int) -> None:
        if not (self._login and self._login.get("stage") == "pick"):
            return
        self._login["idx"] = (self._login["idx"] + delta) % len(LOGIN_PLATFORMS)
        self._render_login_menu()

    def _login_model_row(self, i: int, model, hi: bool) -> str:
        mark = f"[{BLUE}]›[/]" if hi else " "
        m = str(model)
        if m == "__done__":
            n = len(getattr(self, "_login_selected", None) or [])
            return f"{mark} ✔ 完成（已选 {n} 个，Enter 保存）"
        sel = getattr(self, "_login_selected", None) or []
        box = "[x]" if m in sel else "[ ]"
        return f"{mark} {i}. {box} {escape(m)}"

    def _begin_custom_fetch(self, key: str) -> None:
        """自定义端点：key 已确认 → 拉模型列表（失败可手输模型名）。"""
        self._login["key"] = key
        self._login["stage"] = "c_model"
        self._set_secret(False)
        self._login_prompt("正在拉取模型列表…")
        self._sys("[dim]正在拉取模型列表…[/]")
        ctx = {"pid": "custom", "url": self._login.get("url", ""), "key": key,
               "label": self._login.get("label")}
        threading.Thread(target=self._fetch_login_models,
                         args=(ctx["url"], key, ctx), daemon=True).start()

    def _fetch_login_models(self, base_url: str, key: str, ctx: dict | None = None) -> None:
        try:
            models = models_fetch.fetch_models(base_url, key)
        except Exception as exc:
            self._ui_call(self._after_login_models_fail, str(exc), ctx)
            return
        if not models:
            self._ui_call(self._after_login_models_fail, "列表为空", ctx)
            return
        self._ui_call(self._after_login_models, models, ctx)

    def _after_login_models(self, models: list[str], ctx: dict | None = None) -> None:
        if ctx and ctx.get("pid") == "custom":
            if not (self._login and self._login.get("stage") == "c_model"):
                return
            # 自定义端点：多选模型清单（勾进该端点的 models；不设默认）
            self._login = None
            self._set_secret(False)
            _ctx = dict(ctx or {})
            _ctx["models"] = list(models)
            self._login_model_ctx = _ctx
            self._login_selected = list(models[:1])       # 默认先勾第一个
            items = ["__done__"] + list(models)
            self._open_menu(Menu("login-models", items, self._login_model_row,
                                 on_pick=self._login_model_toggle, close_on_pick=False,
                                 hint="↑↓ 移动 · Enter/数字 切换勾选 · 选「✔ 完成」保存 · q 取消"))
            self._sys(f"[{DIM}]拉到 {len(models)} 个模型：勾选要加入该端点的模型，"
                      f"选「✔ 完成」保存（默认模型不变）[/]")
            return
        # 内置平台：凭据已存，清单只作提示
        pid = str((ctx or {}).get("pid") or "")
        name = next((p["name"] for p in LOGIN_PLATFORMS if p["id"] == pid), pid)
        shown = "、".join(models[:12]) + ("…" if len(models) > 12 else "")
        self._sys(f"[{BLUE}]✓ {escape(name)} 的 key 已存；可用模型：{escape(shown)}[/] —— "
                  f"用 /model 选一个")
        self._finish_login()

    def _after_login_models_fail(self, reason: str, ctx: dict | None = None) -> None:
        if ctx and ctx.get("pid") == "custom":
            if not (self._login and self._login.get("stage") == "c_model"):
                return
            self._sys(f"[{DIM}]拉不到模型列表（{escape(str(reason))}），请手动输入 CICI_MODEL 名字[/]")
            self._login_prompt("输入 CICI_MODEL（自定义模型名）")
            return
        if self._login is not None:
            self._finish_login()

    def _login_delete_endpoint(self, eid: str) -> None:
        """`/login` → `del <端点id>`：二次确认后删掉整条记录（key 一起删；不自动挑默认）。"""
        import json
        env = envfile.read_configured()
        eps = dict(_cfg_endpoints(env))
        eid = str(eid or "").strip()
        if not eid:
            self._sys(f"[{ERR}]用法：del <端点id>（现有：{'、'.join(eps) or '无'}）[/]", ERR, "sys-err")
            return
        if eid not in eps:
            self._sys(f"[{ERR}]没有端点 {escape(eid)}（现有：{'、'.join(eps) or '无'}）[/]",
                      ERR, "sys-err")
            return
        pending = getattr(self, "_login_pending_del", None)
        if pending != eid:
            self._login_pending_del = eid
            self._render_login_menu()
            self._sys(f"[yellow]⚠ 删除端点 {escape(eid)} 会连它的 key 一起删（不可恢复）——"
                      f"再输入一次 del {escape(eid)} 确认；其他输入取消[/]", "#f0c674")
            return
        self._login_pending_del = None
        eps.pop(eid, None)
        envfile.write_var("CICI_ENDPOINTS", json.dumps(eps, ensure_ascii=False, sort_keys=True))
        notes = [f"已删除端点 {eid}（key 一起删）"]
        if str(env.get("CICI_DEFAULT_ENDPOINT") or "").strip() == eid:
            envfile.remove_var("CICI_DEFAULT_ENDPOINT")
            notes.append("已清 CICI_DEFAULT_ENDPOINT（不自动挑下一个）")
        cur = str(env.get("CICI_MODEL") or "")
        if cur.startswith(eid + "/"):
            envfile.remove_var("CICI_MODEL")
            notes.append("CICI_MODEL 已清，请用 /model 另选")
            self._model = ""
        # 通知后端重读 .env 重建 LLM（不再留着被删端点的 key/base）
        try:
            self.backend.reload_model()
        except Exception:
            pass
        self._sys(f"[{BLUE}]✓ " + "；".join(notes) + "[/]")
        self._render_login_menu()

    def _save_custom_endpoint(self, url: str, key: str, model: str = "",
                              models=None, label: str | None = None) -> str:
        """自定义端点存档到 CICI_ENDPOINTS（多端点，不覆盖已有的）。

        **只存端点与凭据**：不写 CICI_DEFAULT_ENDPOINT、不写 CICI_MODEL（选模型归 /model）。
        """
        import json
        env = envfile.read_configured()
        eps = dict(_cfg_endpoints(env))
        host = models_fetch.url_host(url) or "custom"
        base_id = "".join(ch for ch in host.split(".")[0] if ch.isalnum()) or "custom"
        eid, n = base_id, 1
        while eid in eps and str(eps[eid].get("base_url") or "").rstrip("/") != str(url).rstrip("/"):
            n += 1
            eid = f"{base_id}{n}"
        rec = dict(eps.get(eid) or {})
        keep = list(rec.get("models") or [])
        for m in list(models or []) + ([model] if model else []):
            if m and m not in keep:
                keep.append(m)
        rec.update({"label": str(label or rec.get("label") or host), "base_url": str(url).rstrip("/"),
                    "api_key": key, "models": keep, "last_model": ""})
        eps[eid] = rec
        envfile.write_var("CICI_ENDPOINTS", json.dumps(eps, ensure_ascii=False, sort_keys=True))
        return eid

    def _login_model_pick(self, item) -> None:
        """（仅内置平台兜底用）多选菜单里点了确认：保存勾选的模型进端点；内置平台只提示用 /model。"""
        sel = [str(x) for x in (self._login_selected or []) if str(x).strip()]
        ctx = getattr(self, "_login_model_ctx", None) or {}
        if ctx.get("pid") == "custom":
            url = str(ctx.get("url") or "")
            key = str(ctx.get("key") or "")
            if not sel:
                self._sys("[dim]还没勾选任何模型 —— 至少勾一个（或手输模型名）[/]")
                return
            eid = self._save_custom_endpoint(url, key, models=sel, label=ctx.get("label"))
            self._sys(
                f"[{BLUE}]✓ 已保存端点 {escape(eid)}（{escape(ctx.get('label') or url)}）· "
                f"key={mask_key(key)} · {len(sel)} 个模型[/] —— 默认模型没变；用 /model 选一个")
        else:
            self._sys("[dim]凭据已存；选模型请用 /model[/]")
        self._login_selected = []
        self._close_menu()
        self._finish_login()

    def _login_model_toggle(self, item) -> None:
        """custom 端点模型多选：点条目切换勾选，点「完成」保存。"""
        name = str(item or "")
        if name == "__done__":
            self._login_model_pick(name)
            return
        sel = list(getattr(self, "_login_selected", None) or [])
        if name in sel:
            sel.remove(name)
        else:
            sel.append(name)
        self._login_selected = sel
        if self._menu is not None:
            self._render_menu()

    def _login_input(self, text: str) -> None:
        if self._login is None:
            return
        stage = self._login.get("stage")
        if stage == "pick":
            low = text.strip().lower()
            if low in ("q", "quit", "cancel", "取消"):
                self._cancel_login()
                self._sys("[dim]已取消 /login[/]")
                return
            raw = text.strip()
            if low.startswith(("del ", "delete ", "删除 ")):
                self._login_delete_endpoint(raw.split(None, 1)[1].strip())
                return
            idx = int(raw) - 1 if raw.isdigit() else None
            if raw.startswith(("*", "默认")):
                self._sys("[dim]/login 不再设默认模型了 —— 配完凭据后用 /model 选[/]")
                return
            if idx is not None:
                if not 0 <= idx < len(LOGIN_PLATFORMS):
                    self._sys(f"[{ERR}]编号超出范围（1-{len(LOGIN_PLATFORMS)}）[/]", ERR, "sys-err")
                    return
                self._login["idx"] = idx
                p = LOGIN_PLATFORMS[idx]
                if p["id"] == "custom":
                    self._login = {"stage": "c_url", "pid": "custom"}
                    self._sys("[dim]自定义端点：输入 Base URL（须以 http:// 或 https:// 开头）[/]")
                    self._login_prompt("输入 CICI_BASE_URL（http:// 或 https://）")
                else:
                    self._login = {"stage": "key", "pid": p["id"]}
                    self._set_secret(True)
                    var = p["vars"][0]
                    self._sys(f"[{DIM}]已选 {escape(p['name'])} —— 粘贴 {var}（输入不回显）[/]")
                    self._login_prompt(f"粘贴 {var}（{p['url']}）")
                return
            self._sys(f"[{DIM}]请输入编号 1-{len(LOGIN_PLATFORMS)}（del <端点id> 删端点 / q 取消）[/]")
            return

        if stage == "key":
            if not text:
                self._sys("[dim]key 不能为空，请重新粘贴[/]")
                return
            p = self._platform_by_id(self._login.get("pid", ""))
            var = p["vars"][0]
            envfile.write_var(var, text)
            self._sys(f"[{BLUE}]✓ 已保存到 ctf/.env：{var}={mask_key(text)}[/] —— /restart 生效")
            pid = p["id"]
            base = PLATFORM_BASE.get(pid)
            self._finish_login()
            if base:
                threading.Thread(target=self._fetch_login_models,
                                 args=(base, text, {"pid": pid}), daemon=True).start()
            return

        if stage == "c_url":
            bad = models_fetch.check_endpoint_url(text.strip())
            if bad:
                self._sys(f"[{ERR}]{escape(bad)}[/]", ERR, "sys-err")
                self._login_prompt("输入 CICI_BASE_URL（https:// 或 http://localhost）")
                return
            self._login["url"] = text.strip()
            self._login["stage"] = "c_key"
            self._set_secret(True)
            self._sys("[dim]输入 CICI_API_KEY（输入不回显）[/]")
            self._login_prompt("输入 CICI_API_KEY")
            return

        if stage == "c_key":
            if not text:
                self._sys("[dim]key 不能为空，请重新粘贴[/]")
                return
            self._login["key"] = text
            self._login["stage"] = "c_label"
            self._set_secret(False)
            host = models_fetch.url_host(self._login.get("url", ""))
            self._sys(f"[dim]给这个端点起个显示名（label，出现在 /model 与顶栏）；直接回车 = {escape(host or 'custom')}[/]")
            self._login_prompt(f"输入显示名（回车 = {host or 'custom'}）")
            return

        if stage == "c_label":
            host = models_fetch.url_host(self._login.get("url", "")) or "custom"
            self._login["label"] = (text.strip() or host)[:40]
            host_w = host
            confirmed = getattr(self, "_login_confirmed_hosts", None)
            if confirmed is None:
                confirmed = self._login_confirmed_hosts = set()
            if host_w and host_w not in confirmed:
                # 凭证发出边界：第一次向某个 host 发 key 前要人确认一次
                self._login["stage"] = "c_confirm"
                self._sys(f"[{BLUE}]⚠ 即将把 API key 发给 host = {escape(host_w)}（拉取模型列表）[/]")
                self._login_prompt(f"确认向 {host_w} 发送 API key？输入 y 继续，其他取消")
                return
            self._begin_custom_fetch(self._login.get("key", ""))
            return

        if stage == "c_confirm":
            if text.strip().lower() in ("y", "yes", "确认", "是", "1"):
                host = models_fetch.url_host(self._login.get("url", ""))
                if host:
                    confirmed = getattr(self, "_login_confirmed_hosts", None)
                    if confirmed is None:
                        confirmed = self._login_confirmed_hosts = set()
                    confirmed.add(host)
                self._begin_custom_fetch(self._login.get("key", ""))
                return
            self._sys("[dim]已取消（未向该 host 发送 key）[/]")
            self._cancel_login()
            return

        if stage == "c_model":
            if not text:
                self._sys("[dim]model 不能为空，请重新输入[/]")
                return
            url = self._login.get("url", "")
            key = self._login.get("key", "")
            eid = self._save_custom_endpoint(url, key, models=[text],
                                             label=self._login.get("label"))
            self._sys(
                f"[{BLUE}]✓ 已保存端点 {escape(eid)}（{escape(self._login.get('label') or url)}）· "
                f"key={mask_key(key)} · 模型 {escape(text)}[/] —— 默认模型没变；要切请 /model "
                f"{escape(eid + '/' + text)}")
            self._finish_login()
            return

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
    @on(ChatInput.Changed)
    def _on_entry_changed(self, m: ChatInput.Changed) -> None:
        if self._login is not None or self._menu is not None:
            return
        if self._skip_suggest_once:
            self._skip_suggest_once = False
            self._hide_suggest()
            return
        self._refresh_suggest(m.text_area.text)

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
        entry = self._entry()
        new_value = f"/{name} " if args else f"/{name}"
        if entry.value != new_value:
            self._skip_suggest_once = True
            entry.value = new_value
        entry.cursor_position = len(entry.value)
        self._hide_suggest()

    # ---------- 快捷键 ----------
    def action_esc(self) -> None:
        if self._menu is not None:
            m = self._menu
            self._close_menu()
            if m.on_cancel:
                m.on_cancel()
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
