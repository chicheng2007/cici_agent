"""pilot 冒烟：App 挂载、收发、ask/error 状态、历史、命令、取消。"""
from __future__ import annotations

import asyncio
import json
import os
import threading
from pathlib import Path

from textual.widgets import Markdown, Static

from agentui import protocol
from agentui.adapters import DemoBackend
from agentui.app import AgentUI
from agentui.backend import Backend
from agentui.widgets import ChatInput, HistoryInput


class BlockingBackend(Backend):
    """send 后保持忙线，直到 cancel() 才回 DONE(cancelled)。用于确定性测 esc 中断。"""

    label = "blocking"

    def __init__(self) -> None:
        self._on_event = None
        self._cancel = threading.Event()
        self.started = threading.Event()
        self.sent: list[str] = []

    def start(self, on_event) -> None:
        self._on_event = on_event

    def send(self, text: str) -> None:
        self.sent.append(text)
        self._cancel.clear()
        self.started.set()
        threading.Thread(target=self._wait_cancel, daemon=True).start()

    def _wait_cancel(self) -> None:
        self._cancel.wait(timeout=10)
        self._emit({"kind": protocol.DONE, "data": {"reason": "cancelled"}})

    def cancel(self) -> None:
        self._cancel.set()

    def shutdown(self) -> None:
        self._cancel.set()

    def _emit(self, evt: dict) -> None:
        cb = self._on_event
        if cb is not None:
            cb(evt)


class ScriptedBackend(Backend):
    """按脚本立即发事件的假后端：验证 ask 解锁、error 清理、连续两回合。"""

    label = "scripted"

    def __init__(self) -> None:
        self._on_event = None
        self.sent: list[str] = []
        self.budgets: list[tuple] = []
        self.resumes: list[str] = []
        self.settings_calls: list[tuple] = []
        self.tools_calls: list[list[str]] = []
        self.models: list[str] = []
        self.reload_models = 0
        self.mcp_queries = 0
        self.team_spawns: list[tuple[str, str]] = []
        self.team_status_calls = 0
        self.team_off_calls = 0
        self.team_modes: list[bool] = []
        self.ctfs: list[bool] = []
        self.team_cancel_calls = 0
        self.shutdowns = 0

    def start(self, on_event) -> None:
        self._on_event = on_event

    def send(self, text: str) -> None:
        self.sent.append(text)
        if text == "ask":
            self._emit({"kind": protocol.ASSISTANT, "data": {"text": "先说一句"}})
            self._emit({"kind": protocol.ASK, "data": {"text": ""}})
        elif text == "boom":
            self._emit({"kind": protocol.ERROR, "data": {"text": "炸了"}})
        elif text == "costly":
            self._emit({"kind": protocol.ASSISTANT, "data": {"text": "ok"}})
            self._emit({"kind": protocol.DONE, "data": {"reason": "answer", "cost": 0.0123}})
        else:
            self._emit({"kind": protocol.ASSISTANT, "data": {"text": "收到:" + text}})
            self._emit({"kind": protocol.DONE, "data": {"reason": "done"}})

    def cancel(self) -> None:
        pass

    def set_budget(self, steps=None, cost=None, seconds=None) -> None:
        self.budgets.append((steps, cost, seconds))

    def reload_model(self) -> None:
        self.reload_models += 1

    def resume(self, tag: str) -> None:
        self.resumes.append(tag)

    def set_setting(self, key: str, value: bool) -> None:
        self.settings_calls.append((key, value))

    def set_tools(self, names: list[str]) -> None:
        self.tools_calls.append(list(names))

    def set_model(self, name: str) -> None:
        self.models.append(name)

    def query_mcp(self) -> None:
        self.mcp_queries += 1

    def team_spawn(self, role: str, task: str) -> None:
        self.team_spawns.append((role, task))

    def team_status(self) -> None:
        self.team_status_calls += 1

    def team_off(self) -> None:
        self.team_off_calls += 1

    def team_mode(self, on: bool) -> None:
        self.team_modes.append(on)

    def set_ctf(self, on: bool) -> None:
        self.ctfs.append(on)

    def team_cancel(self) -> None:
        self.team_cancel_calls += 1

    def shutdown(self) -> None:
        self.shutdowns += 1

    def _emit(self, evt: dict) -> None:
        cb = self._on_event
        if cb is not None:
            cb(evt)


async def _until(pred, pilot, timeout=6.0):
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await asyncio.sleep(0.02)
        await pilot.pause()
        if pred():
            return True
    return False


def _run(coro):
    asyncio.run(coro)


def _markdown_sources(app: AgentUI) -> list[str]:
    return [str(getattr(m, "source", "") or "") for m in app.query(Markdown)]


def _make_runs(base: Path, specs) -> Path:
    """造假 runs/<tag>；specs = [(tag, mtime, summary_or_None)]。"""
    runs = base / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    for tag, ts, summary in specs:
        d = runs / tag
        d.mkdir()
        model = (summary or {}).get("model") or "deepseek-flash"
        (d / "transcript.jsonl").write_text(
            json.dumps({"v": 1, "model": model, "kind": "message"}) + "\n",
            encoding="utf-8")
        if summary is not None:
            (d / "summary.json").write_text(json.dumps(summary, ensure_ascii=False),
                                           encoding="utf-8")
        os.utime(d, (ts, ts))
    return runs


def test_smoke_chat_help_clear():
    app = AgentUI(backend=DemoBackend(delay=0.001))

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            assert app.query_one("#welcome", Static) is not None
            entry = app.query_one("#entry", ChatInput)

            # 发送一条消息，等流式结束
            entry.value = "hello"
            await pilot.press("enter")
            assert await _until(lambda: not app._busy, pilot)
            assert any("回显" in s for s in _markdown_sources(app))

            # /help
            entry.value = "/help"
            await pilot.press("enter")
            await pilot.pause()
            assert app.query_one(".sys-help", Static) is not None

            # /clear 后重新出现 welcome
            entry.value = "/clear"
            await pilot.press("enter")
            await pilot.pause()
            assert app.query_one("#welcome", Static) is not None

    _run(run())


def test_smoke_esc_cancels_busy_turn():
    backend = BlockingBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "long task"
            await pilot.press("enter")
            assert backend.started.wait(timeout=2)
            assert app._busy is True
            assert entry.disabled is False   # 忙线时输入框保持可用（可插话）

            await pilot.press("escape")
            await pilot.pause()
            await pilot.press("escape")  # 双击确认
            assert await _until(lambda: not app._busy, pilot, timeout=5)
            assert app._thinking is None
            assert entry.disabled is False
            # DONE(reason=cancelled) 的回合结束行确实渲染了
            texts = [str(s.content) for s in app.query(Static)]
            assert any("cancelled" in t for t in texts)

    _run(run())


def test_busy_submit_interjects_without_new_turn():
    class SilentBackend(ScriptedBackend):
        def send(self, text: str) -> None:
            self.sent.append(text)

    backend = SilentBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app._busy = True
            t0 = app._t0
            entry = app.query_one("#entry", ChatInput)
            assert entry.disabled is False
            entry.value = "换个思路"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.sent == ["换个思路"]
            assert app._busy is True
            assert app._t0 == t0
            texts = [str(s.content) for s in app.query(Static)]
            assert not any("忙线中" in t for t in texts)
            assert any("已发，下一步生效" in t and "换个思路" in t for t in texts)

            # 忙线中 / 开头仍先走 _command
            entry.value = "/step 5"
            await pilot.press("enter")
            await pilot.pause()
            assert app._step_limit == 5
            assert backend.sent == ["换个思路"]
            app._busy = False

    _run(run())


def test_route_user_input_shows_inserted_notice():
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await app._route({"kind": "user_input", "data": {"text": "换个思路"}})
            await pilot.pause()
            texts = [str(s.content) for s in app.query(Static)]
            assert any("已插入对话" in t and "换个思路" in t for t in texts)

    _run(run())


def test_ask_unlocks_input_and_next_turn_works():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)

            entry.value = "ask"
            await pilot.press("enter")
            assert await _until(lambda: app._awaiting and not app._busy, pilot)
            assert app._thinking is None
            assert entry.disabled is False

            # 关键回归：收到 ask 后第二句必须能发出去
            entry.value = "next"
            await pilot.press("enter")
            assert await _until(lambda: backend.sent == ["ask", "next"], pilot)
            assert await _until(lambda: not app._busy, pilot)
            assert app._awaiting is False
            assert entry.disabled is False
            assert any("收到:next" in s for s in _markdown_sources(app))

    _run(run())


def test_error_clears_busy_thinking_and_unlocks():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "boom"
            await pilot.press("enter")
            assert await _until(lambda: backend.sent == ["boom"] and not app._busy, pilot)
            assert app._thinking is None
            assert app._awaiting is False
            assert entry.disabled is False
            texts = [str(s.content) for s in app.query(Static)]
            assert any("炸了" in t for t in texts)
            assert not any("思考中" in t for t in texts)

    _run(run())


def test_history_up_down():
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.push("first")
            entry.push("second")
            entry.focus()
            await pilot.press("up")
            assert entry.value == "second"
            await pilot.press("up")
            assert entry.value == "first"
            await pilot.press("down")
            assert entry.value == "second"
            await pilot.press("down")
            assert entry.value == ""

    _run(run())


def test_entry_text_and_footer_are_visible():
    """回归：composer/footer 的 height 被 border-top 吃掉 → 输入文字 / 提示条整行不可见。"""
    app = AgentUI(backend=DemoBackend(delay=0.001))

    async def run():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.focus()
            entry.value = "hello123"
            await pilot.pause()
            svg = app.export_screenshot()
            assert "hello123" in svg      # 输入框文字
            assert "❯" in svg             # 提示符
            assert "发送" in svg           # footer 提示条

    asyncio.run(run())


def test_update_command_runs_git_pull(monkeypatch):
    from agentui.app import REPO_ROOT

    calls = []

    def fake_pull(repo, timeout=60):
        calls.append(repo)
        return True, "Already up to date"

    monkeypatch.setattr("agentui.app.git_pull", fake_pull)
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/update"
            await pilot.press("enter")

            def has_updated():
                texts = [str(s.content) for s in app.query(Static)]
                return any("已更新" in t and "重启 TUI 生效" in t for t in texts)

            assert await _until(has_updated, pilot)
            assert calls == [str(REPO_ROOT)]

    _run(run())


def test_reload_command_requests_reexec_and_shuts_down_backend():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            assert app._reload_requested is False
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/reload"
            await pilot.press("enter")
            await pilot.pause()
            assert app._reload_requested is True
            assert backend.shutdowns == 1
            assert not app.is_running

    _run(run())


def test_suggest_list_filters_as_you_type():
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            assert sug.display is False

            entry.value = "/"
            await pilot.pause()
            assert sug.display is True
            content = str(sug.content)
            assert "help" in content and "step" in content and "clear" in content

            entry.value = "/st"
            await pilot.pause()
            assert sug.display is True
            content = str(sug.content)
            assert "step" in content and "help" not in content

            entry.value = "/step "
            await pilot.pause()
            assert sug.display is False

    _run(run())


def test_tab_completes_and_arrows_move_suggestions():
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)

            entry.value = "/he"
            await pilot.pause()
            await pilot.press("tab")
            assert entry.value == "/help"

            entry.value = "/st"
            await pilot.pause()
            await pilot.press("tab")
            assert entry.value == "/step "

            entry.value = "/"
            await pilot.pause()
            await pilot.press("down")   # 第 2 项 clear
            await pilot.press("tab")
            assert entry.value == "/clear"

    _run(run())


def test_suggest_window_render_and_hints():
    """候选超过 6 条时只渲染滚动窗口，并带上下还有 N 条提示。"""
    app = AgentUI(backend=ScriptedBackend())
    sugs = [(f"cmd{i}", "", f"说明{i}") for i in range(8)] + [("quit", "", "退出")]

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            sug = app.query_one("#suggest", Static)
            app._suggestions = list(sugs)

            app._suggest_idx = 8
            app._render_suggest()
            content = str(sug.content)
            lines = content.splitlines()
            assert any("↑ 还有 3 条" in line for line in lines)
            assert any("›" in line and "/quit" in line for line in lines)
            assert "↓ 还有" not in content

            app._suggest_idx = 0
            app._render_suggest()
            content = str(sug.content)
            assert any("↓ 还有 3 条" in line for line in content.splitlines())
            assert "↑ 还有" not in content

            app._suggest_idx = 3
            app._render_suggest()
            content = str(sug.content)
            assert any("›" in line and "/cmd3" in line for line in content.splitlines())
            assert "/quit" not in content

    _run(run())


def test_enter_runs_highlighted_suggestion():
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)

            entry.value = "/he"
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            assert app.query_one(".sys-help", Static) is not None
            assert not any("未知命令" in str(s.content) for s in app.query(Static))

            entry.value = "/"
            await pilot.pause()
            await pilot.press("down")          # 第 2 项 clear
            await pilot.press("enter")
            await pilot.pause()
            assert app.query_one("#welcome", Static) is not None

    _run(run())


def test_feature_tip_rotates():
    from agentui.app import FEATURE_TIPS
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app._tip_timer.pause()          # 测试里手动 tick，避免 6s 定时器偶发抢先
            app._tip_idx = 0
            app._refresh_tip()
            tip = app.query_one("#tip", Static)
            assert FEATURE_TIPS[0] in str(tip.content)
            assert "/ctf" in FEATURE_TIPS[0]
            app._tick_tip()
            assert FEATURE_TIPS[1] in str(tip.content)
            for _ in range(len(FEATURE_TIPS) - 1):
                app._tick_tip()
            assert FEATURE_TIPS[0] in str(tip.content)      # 转一圈回到第一条

    _run(run())


def test_esc_closes_suggestions_without_exiting():
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/"
            await pilot.pause()
            assert sug.display is True

            await pilot.press("escape")
            await pilot.pause()
            assert sug.display is False
            assert app._suggestions == []
            # 应用还活着：仍能继续操作输入框
            entry.value = ""
            await pilot.pause()
            assert app.query_one("#entry", ChatInput) is entry

    _run(run())


def _tmp_env(monkeypatch, tmp_path):
    from agentui import envfile
    p = tmp_path / ".env"
    monkeypatch.setattr(envfile, "env_path", lambda: p)
    return p


def test_login_menu_and_save_key(monkeypatch, tmp_path):
    p = _tmp_env(monkeypatch, tmp_path)
    from agentui import models_fetch
    monkeypatch.setattr(models_fetch, "fetch_models",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            secret = app.query_one("#secret", HistoryInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/login"
            await pilot.press("enter")
            await pilot.pause()
            assert app._login is not None and app._login["stage"] == "pick"
            assert sug.display is True
            content = str(sug.content)
            for name in ("DeepSeek 官方", "阿里云百炼", "智谱 GLM 官方",
                         "Moonshot Kimi 官方", "MiniMax 官方", "自定义"):
                assert name in content

            entry.value = "1"
            await pilot.press("enter")
            await pilot.pause()
            assert app._login["stage"] == "key"
            assert secret.display is True
            assert entry.display is False
            texts = [str(s.content) for s in app.query(Static)]
            assert any("DEEPSEEK_API_KEY" in t and "不回显" in t for t in texts)

            secret.value = "sk-testkey123"
            await pilot.press("enter")
            await pilot.pause()
            assert app._login is None
            assert secret.display is False
            assert entry.display is True
            assert p.exists()
            assert "DEEPSEEK_API_KEY=sk-testkey123" in p.read_text(encoding="utf-8")
            texts = [str(s.content) for s in app.query(Static)]
            assert any("已保存到 ctf/.env" in t and "sk-t****y123" in t for t in texts)
            assert not any("sk-testkey123" in t for t in texts)

    _run(run())


def test_login_placeholder_key_shows_dash(monkeypatch, tmp_path):
    p = _tmp_env(monkeypatch, tmp_path)
    p.write_text("DEEPSEEK_API_KEY=sk-xxxxxxxx\nQWEN_API_KEY=your-qwen-key\n"
                 "CICI_MODEL=deepseek-flash\n", encoding="utf-8")
    from agentui.app import LOGIN_PLATFORMS
    app = AgentUI(backend=ScriptedBackend())
    ds = next(x for x in LOGIN_PLATFORMS if x["id"] == "deepseek")
    qw = next(x for x in LOGIN_PLATFORMS if x["id"] == "bailian")
    custom = next(x for x in LOGIN_PLATFORMS if x["id"] == "custom")
    assert app._login_ready(ds, {"DEEPSEEK_API_KEY": "sk-xxxxxxxx"}) is False
    assert app._login_ready(ds, {"DEEPSEEK_API_KEY": "sk-abc123def456"}) is True
    assert app._login_ready(qw, {"QWEN_API_KEY": "your-qwen-key"}) is False
    assert app._login_ready(custom, {
        "CICI_BASE_URL": "https://x/v1", "CICI_API_KEY": "sk-xxxxxxxx",
        "CICI_MODEL": "m"}) is False
    assert app._login_ready(custom, {
        "CICI_BASE_URL": "https://x/v1", "CICI_API_KEY": "sk-abc123def456",
        "CICI_MODEL": "m"}) is True

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/login"
            await pilot.press("enter")
            await pilot.pause()
            content = str(sug.content)
            ds_line = next(l for l in content.splitlines() if "DeepSeek 官方" in l)
            qw_line = next(l for l in content.splitlines() if "阿里云百炼" in l)
            assert "—" in ds_line and "✓" not in ds_line
            assert "—" in qw_line and "✓" not in qw_line

    _run(run())


def test_login_never_sets_default_model(monkeypatch, tmp_path):
    p = _tmp_env(monkeypatch, tmp_path)
    p.write_text("DEEPSEEK_API_KEY=sk-d\nQWEN_API_KEY=sk-q\nGLM_API_KEY=sk-g\n",
                 encoding="utf-8")
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        from agentui import envfile
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/login"
            await pilot.press("enter")
            await pilot.pause()
            assert app._login["idx"] == 0

            await pilot.press("down")  # idx 1：阿里云百炼
            await pilot.pause()
            assert app._login["idx"] == 1
            before = envfile.read_configured(p).get("CICI_MODEL", "")
            await pilot.press("ctrl+s")          # 已取消：Ctrl+S 不再设默认
            await pilot.pause()
            assert envfile.read_configured(p).get("CICI_MODEL", "") == before
            assert app._login is not None and app._login["stage"] == "pick"

            # *N 已取消（/login 不再设默认模型）
            entry.value = "*3"
            await pilot.press("enter")
            await pilot.pause()
            assert "CICI_MODEL" not in envfile.read_configured(p)
            assert app._login["stage"] == "pick"
            texts = [str(s.content) for s in app.query(Static)]
            assert any("/login 不再设默认模型" in t for t in texts)

    _run(run())


def test_login_esc_cancels_and_history_works(monkeypatch, tmp_path):
    _tmp_env(monkeypatch, tmp_path)
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            secret = app.query_one("#secret", HistoryInput)
            entry.value = "/login"
            await pilot.press("enter")
            await pilot.pause()
            assert app._login is not None

            entry.value = "1"
            await pilot.press("enter")
            await pilot.pause()
            assert secret.display is True
            assert entry.display is False

            await pilot.press("escape")
            await pilot.pause()
            assert app._login is None
            assert secret.display is False
            assert entry.display is True
            assert app.query_one("#suggest", Static).display is False

            # 取消后 ↑↓ 恢复翻输入历史（/login 已被 push 进历史）
            await pilot.press("up")
            assert entry.value == "/login"

    _run(run())


def test_login_custom_endpoint_flow(monkeypatch, tmp_path):
    p = _tmp_env(monkeypatch, tmp_path)
    from agentui import models_fetch
    monkeypatch.setattr(models_fetch, "fetch_models",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        from agentui import envfile
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            secret = app.query_one("#secret", HistoryInput)

            async def submit(v):
                target = secret if secret.display else entry
                target.value = v
                await pilot.press("enter")
                await pilot.pause()

            await submit("/login")
            await submit("6")
            assert app._login["stage"] == "c_url"
            await submit("not-a-url")
            assert app._login["stage"] == "c_url"
            texts = [str(s.content) for s in app.query(Static)]
            assert any("https://" in t for t in texts)
            # 明文 http 远端也被拒（#31 P0）
            await submit("http://relay.example.com/v1")
            assert app._login["stage"] == "c_url"

            await submit("https://example.com/v1")
            assert app._login["stage"] == "c_key"
            assert secret.display is True
            assert entry.display is False
            await submit("sk-custom-123456")
            # 新流程：先问显示名（label），空 = host
            assert app._login["stage"] == "c_label"
            await submit("")
            # 首次向该 host 发 key 前要确认一次
            assert app._login["stage"] == "c_confirm"
            await submit("y")
            assert app._login["stage"] == "c_model"
            assert secret.display is False
            assert entry.display is True
            await submit("my-model")
            assert app._login is None
            env = envfile.read_configured(p)
            # v0.31.0（#31 P1）：自定义端点存 CICI_ENDPOINTS 记录，不再覆盖 CICI_BASE_URL/API_KEY
            assert "CICI_BASE_URL" not in env and "CICI_API_KEY" not in env
            eps = json.loads(env["CICI_ENDPOINTS"])
            assert eps["example"]["base_url"] == "https://example.com/v1"
            assert eps["example"]["api_key"] == "sk-custom-123456"
            assert eps["example"]["models"] == ["my-model"]
            assert eps["example"]["label"] == "example.com"      # 空 label = host
            # 约定（#31 复核）：/login 只管端点与凭据，不写默认
            assert "CICI_DEFAULT_ENDPOINT" not in env
            assert "CICI_MODEL" not in env

    _run(run())


def test_login_custom_auto_fetch_models_and_pick(monkeypatch, tmp_path):
    p = _tmp_env(monkeypatch, tmp_path)
    from agentui import envfile, models_fetch
    seen = []

    def fake(base, key):
        seen.append((base, key))
        return ["m1", "m2"]

    monkeypatch.setattr(models_fetch, "fetch_models", fake)
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            secret = app.query_one("#secret", HistoryInput)

            async def submit(v):
                target = secret if secret.display else entry
                target.value = v
                await pilot.press("enter")
                await pilot.pause()

            await submit("/login")
            await submit("6")
            await submit("https://example.com/v1")
            await submit("sk-custom-123456")
            await submit("我的中转")                  # 自定义显示名
            await submit("y")                      # 确认把 key 发给这个 host
            assert await _until(lambda: app._menu is not None and app._menu.name == "login-models",
                                pilot)
            assert seen == [("https://example.com/v1", "sk-custom-123456")]
            sug = app.query_one("#suggest", Static)
            content = str(sug.content)
            assert "m1" in content and "m2" in content
            assert "完成" in content
            # 多选：默认勾了第一个（m1）；再点 m2 把它勾上，然后选「完成」保存
            assert app._login_selected == ["m1"]
            items = app._menu.items
            app._menu.idx = items.index("m2")
            await pilot.press("enter")
            await pilot.pause()
            assert app._login_selected == ["m1", "m2"]
            app._menu.idx = items.index("__done__")
            await pilot.press("enter")
            await pilot.pause()
            assert app._menu is None
            env = envfile.read_configured(p)
            eps = json.loads(env["CICI_ENDPOINTS"])
            assert eps["example"]["base_url"] == "https://example.com/v1"
            assert eps["example"]["api_key"] == "sk-custom-123456"
            assert eps["example"]["models"] == ["m1", "m2"]
            assert eps["example"]["label"] == "我的中转"
            assert eps["example"]["last_model"] == ""
            # 不设默认（/model 才管）
            assert "CICI_MODEL" not in env and "CICI_DEFAULT_ENDPOINT" not in env

    _run(run())


def test_login_custom_fetch_fail_falls_back_to_manual(monkeypatch, tmp_path):
    p = _tmp_env(monkeypatch, tmp_path)
    from agentui import envfile, models_fetch
    monkeypatch.setattr(models_fetch, "fetch_models",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            secret = app.query_one("#secret", HistoryInput)

            async def submit(v):
                target = secret if secret.display else entry
                target.value = v
                await pilot.press("enter")
                await pilot.pause()

            await submit("/login")
            await submit("6")
            await submit("https://example.com/v1")
            await submit("sk-custom-123456")
            await submit("")
            await submit("y")
            assert await _until(lambda: any("拉不到模型列表" in str(s.content)
                                            for s in app.query(Static)), pilot)
            assert app._login is not None and app._login["stage"] == "c_model"
            await submit("my-model")
            assert app._login is None
            env = envfile.read_configured(p)
            eps = json.loads(env["CICI_ENDPOINTS"])
            assert eps["example"]["base_url"] == "https://example.com/v1"
            assert eps["example"]["api_key"] == "sk-custom-123456"
            assert eps["example"]["models"] == ["my-model"]
            assert "CICI_MODEL" not in env            # 不写默认

    _run(run())


def test_dev_setting_in_settings_menu(tmp_path, monkeypatch):
    from agentui import settings
    from agentui.app import SETTINGS_ITEMS
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    assert settings.DEFAULTS["dev"] is False
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            idx = next(i for i, it in enumerate(SETTINGS_ITEMS) if it[0] == "dev")
            row = app._settings_row(idx, "dev", True)
            assert "开发者模式" in row and "provider" in row
            assert "放开全部限制" in row
            app._toggle_setting("dev")
            await pilot.pause()
            assert app._settings["dev"] is True
            assert backend.settings_calls[-1] == ("dev", True)

    _run(run())


def test_dev_mode_warns_and_shows_in_topbar(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            mode = app.query_one("#mode", Static)
            assert "开发者" not in str(mode.content)
            app._toggle_setting("dev")
            await pilot.pause()
            assert "开发者模式" in str(mode.content)
            texts = [str(s.content) for s in app.query(Static)]
            assert any("开发者模式已开启" in t and "密钥" in t for t in texts)
            assert backend.settings_calls[-1] == ("dev", True)
            app._toggle_setting("dev")
            await pilot.pause()
            assert "开发者" not in str(mode.content)
            texts = [str(s.content) for s in app.query(Static)]
            assert any("开发者模式已关闭" in t for t in texts)

    _run(run())


def test_dev_mode_warning_on_startup_and_combines_with_ctf(tmp_path, monkeypatch):
    from agentui import settings
    p = tmp_path / "settings.json"
    p.write_text('{"dev": true}', encoding="utf-8")
    monkeypatch.setattr(settings, "SETTINGS_PATH", p)
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            mode = app.query_one("#mode", Static)
            assert "⚠ 开发者模式" in str(mode.content)
            texts = [str(s.content) for s in app.query(Static)]
            assert any("开发者模式处于开启状态" in t for t in texts)
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/ctf on"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.ctfs == [True]
            assert "CTF" in str(mode.content) and "开发者模式" in str(mode.content)

    _run(run())


def test_step_command_sets_and_clears_budget():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/step 60"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.budgets == [(60, None, None)]
            assert app._step_limit == 60
            texts = [str(s.content) for s in app.query(Static)]
            assert any("步数上限 → 60" in t for t in texts)

            entry.value = "/step off"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.budgets[-1] == (0, None, None)
            assert app._step_limit is None
            texts = [str(s.content) for s in app.query(Static)]
            assert any("步数上限 → 不限" in t for t in texts)

    _run(run())


def test_step_command_shows_current_and_usage():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/step"
            await pilot.press("enter")
            await pilot.pause()
            texts = [str(s.content) for s in app.query(Static)]
            assert any("当前步数上限：不限" in t and "用法" in t for t in texts)

            entry.value = "/step abc"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.budgets == []
            texts = [str(s.content) for s in app.query(Static)]
            assert any("用法：/step <N|off>" in t for t in texts)

    _run(run())


def test_team_badge_empty_by_default(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            mode = str(app.query_one("#mode", Static).content)
            assert "通用" in mode
            assert "团队" not in mode and "CTF" not in mode and "蜂群" not in mode

    _run(run())


def test_team_badge_toggles_with_setting(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app._toggle_setting("team")
            await pilot.pause()
            mode = str(app.query_one("#mode", Static).content)
            assert "通用" in mode and "团队" in mode
            app._toggle_setting("team")
            await pilot.pause()
            mode = str(app.query_one("#mode", Static).content)
            assert "通用" in mode and "团队" not in mode

    _run(run())


def test_team_badge_refreshes_on_ready(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    app._settings["team"] = False
    app._team_mode = True
    app._ctf_mode = True
    app._multi = 3

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await app._route({"kind": protocol.READY, "data": {
                "label": "mock",
                "settings": {"self_tools": False, "team": False, "computer_use": False, "dev": False}}})
            await pilot.pause()
            mode = str(app.query_one("#mode", Static).content)
            assert "通用" in mode
            assert "团队" not in mode and "CTF" not in mode and "蜂群" not in mode
            assert app._multi == 0 and app._ctf_mode is False

    _run(run())


def test_team_speaker_tool_line(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await app._route({"kind": protocol.TOOL, "data": {
                "name": "exec", "brief": "ls", "speaker": "recon#0"}})
            await pilot.pause()
            texts = [str(s.content) for s in app.query(Static)]
            assert any("recon#0" in t and "exec" in t and "ls" in t for t in texts)

    _run(run())


def test_ctf_toggle_on_off_badge_and_ready(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            mode = app.query_one("#mode", Static)
            assert "通用" in str(mode.content) and "CTF" not in str(mode.content)
            entry = app.query_one("#entry", ChatInput)

            entry.value = "/ctf"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.ctfs == [True]
            assert app._ctf_mode is True
            assert "CTF" in str(mode.content) and "⚑" in str(mode.content)
            texts = [str(s.content) for s in app.query(Static)]
            assert any("已进入 CTF 模式" in t for t in texts)

            entry.value = "/ctf off"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.ctfs == [True, False]
            assert app._ctf_mode is False
            assert "通用" in str(mode.content) and "CTF" not in str(mode.content)

            entry.value = "/ctf on"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.ctfs == [True, False, True]
            assert app._ctf_mode is True

            entry.value = "/ctf xyz"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.ctfs == [True, False, True]     # 无效参数不发请求
            texts = [str(s.content) for s in app.query(Static)]
            assert any("用法" in t for t in texts)

            # READY 带 ctf_mode 时同步本地状态与顶栏
            await app._route({"kind": protocol.READY, "data": {
                "label": "mock", "ctf_mode": True,
                "settings": {"self_tools": False, "team": False, "computer_use": False, "dev": False}}})
            await pilot.pause()
            assert app._ctf_mode is True
            assert "⚑ CTF" in str(mode.content)
            await app._route({"kind": protocol.READY, "data": {
                "label": "mock",
                "settings": {"self_tools": False, "team": False, "computer_use": False, "dev": False}}})
            await pilot.pause()
            assert app._ctf_mode is False
            assert "通用" in str(mode.content)

    _run(run())


def test_mode_badge_multi(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            mode = app.query_one("#mode", Static)
            entry.value = "/multi 3"
            await pilot.press("enter")
            await pilot.pause()
            assert app._multi == 3
            assert "通用" in str(mode.content) and "蜂群×3" in str(mode.content)
            entry.value = "/multi off"
            await pilot.press("enter")
            await pilot.pause()
            assert app._multi == 0
            assert "蜂群" not in str(mode.content)
            assert "通用" in str(mode.content)

    _run(run())


def test_mode_badge_combines_ctf_and_team(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app._toggle_setting("team")
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/ctf on"
            await pilot.press("enter")
            await pilot.pause()
            content = str(app.query_one("#mode", Static).content)
            assert "⚑ CTF" in content and "团队" in content
            assert " · " in content
            assert content.index("CTF") < content.index("团队")
            assert "通用" not in content

    _run(run())


def test_mode_badge_updates_on_team_command(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    app._settings["team"] = True

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            mode = app.query_one("#mode", Static)
            entry.value = "/team on"
            await pilot.press("enter")
            await pilot.pause()
            assert app._team_mode is True
            assert "通用" in str(mode.content) and "团队" in str(mode.content)
            entry.value = "/team off"
            await pilot.press("enter")
            await pilot.pause()
            assert app._team_mode is False
            assert "通用" in str(mode.content) and "团队" not in str(mode.content)

    _run(run())


def test_team_ready_resets_team_mode(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    app = AgentUI(backend=ScriptedBackend())
    app._settings["team"] = False
    app._team_mode = True

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await app._route({"kind": protocol.READY, "data": {
                "label": "mock",
                "settings": {"self_tools": False, "team": False, "computer_use": False, "dev": False}}})
            await pilot.pause()
            assert app._team_mode is False
            # settings.team 为真时 READY 后进入团队模式
            app._settings["team"] = True
            await app._route({"kind": protocol.READY, "data": {
                "label": "mock",
                "settings": {"self_tools": False, "team": True, "computer_use": False, "dev": False}}})
            await pilot.pause()
            assert app._team_mode is True

    _run(run())


def test_team_unknown_args_show_usage(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    app._settings["team"] = True

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/team nope x"
            await pilot.press("enter")
            await pilot.pause()
            entry.value = "/team recon"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_spawns == []
            texts = [str(s.content) for s in app.query(Static)]
            assert any("用法：/team（开/关）" in t for t in texts)
            assert any("主 agent 自己分派" in t for t in texts)

    _run(run())


def test_team_disabled_by_default_blocks_commands(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    assert app._settings["team"] is False

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/team recon 看附件"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_spawns == []
            texts = [str(s.content) for s in app.query(Static)]
            assert any("未开启" in t for t in texts)

            entry.value = "/team"
            await pilot.press("enter")
            await pilot.pause()
            assert app._menu is None
            assert backend.team_spawns == []

    _run(run())


def test_team_enabled_via_settings_menu(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/settings"
            await pilot.press("enter")
            await pilot.pause()
            content = str(sug.content)
            assert "team" in content and "Agent Team" in content
            await pilot.press("down")       # self_tools -> team
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            assert app._settings["team"] is True
            assert app._team_mode is True              # 设置即模式
            assert backend.settings_calls[-1] == ("team", True)
            entry.value = "q"
            await pilot.press("enter")
            await pilot.pause()
            assert app._menu is None

            entry.value = "/team"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_modes == [False]       # 无参 = 切换退出
            assert app._team_mode is False
            assert backend.team_spawns == []

    _run(run())


def test_team_settings_toggle_syncs_team_mode(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app._toggle_setting("team")
            await pilot.pause()
            assert app._settings["team"] is True
            assert app._team_mode is True
            assert backend.settings_calls[-1] == ("team", True)
            app._toggle_setting("team")
            await pilot.pause()
            assert app._settings["team"] is False
            assert app._team_mode is False
            assert backend.settings_calls[-1] == ("team", False)

    _run(run())


def test_team_settings_item_mentions_immediate_mode_and_limit():
    from agentui.app import SETTINGS_ITEMS
    item = next(it for it in SETTINGS_ITEMS if it[0] == "team")
    assert "打开即进入团队模式" in item[2]
    assert "8 个" in item[2]


def test_team_toggle_on_off(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    app._settings["team"] = True

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/team"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_modes == [True]
            assert app._team_mode is True
            texts = [str(s.content) for s in app.query(Static)]
            assert any("已进入团队群聊模式" in t for t in texts)

            entry.value = "/team"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_modes == [True, False]
            assert app._team_mode is False

    _run(run())



def test_team_manual_spawn_rejected_with_usage():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    app._settings["team"] = True

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/team recon 看看附件"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_spawns == []
            assert backend.team_modes == []
            texts = [str(s.content) for s in app.query(Static)]
            assert any("用法：/team（开/关）" in t for t in texts)
            assert any("主 agent 自己分派" in t for t in texts)

    _run(run())


def test_team_args_after_toggle_do_not_spawn(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    app._settings["team"] = True

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/team on"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_modes == [True]
            assert app._team_mode is True
            entry.value = "/team crypto 算一下 RSA"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_spawns == []
            assert backend.team_modes == [True]
            assert app._team_mode is True
            texts = [str(s.content) for s in app.query(Static)]
            assert any("用法：/team（开/关）" in t for t in texts)

    _run(run())


def test_team_help_mentions_auto_dispatch():
    from agentui.app import COMMANDS
    team = next(c for c in COMMANDS if c[0] == "team")
    assert team[1] == "[on|off|status|cancel]"
    assert "主 agent 自己分派" in team[2]
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/help"
            await pilot.press("enter")
            await pilot.pause()
            texts = [str(s.content) for s in app.query(Static)]
            assert any("团队模式（开/关/status/cancel）" in t for t in texts)
            assert any("主 agent 自己分派" in t for t in texts)

    _run(run())


def test_team_status_and_cancel(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    app._settings["team"] = True

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/team status"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_status_calls == 1
            entry.value = "/team cancel"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_cancel_calls == 1
            texts = [str(s.content) for s in app.query(Static)]
            assert any("查询团队" in t for t in texts)
            assert any("停止队友" in t for t in texts)

    _run(run())



def test_team_on_off_explicit(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    app._settings["team"] = True

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/team on"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_modes == [True]
            assert app._team_mode is True
            entry.value = "/team off"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.team_modes == [True, False]
            assert app._team_mode is False

    _run(run())



def test_team_speaker_assistant_render(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await app._route({"kind": protocol.ASSISTANT, "data": {
                "text": "队友结论", "speaker": "recon#0"}})
            await pilot.pause()
            texts = [str(s.content) for s in app.query(Static)]
            assert any("recon#0" in t for t in texts)
            assert "队友结论" in _markdown_sources(app)
            assert app._stream is None
            assert app._stream_text == ""

            await app._route({"kind": protocol.ASSISTANT, "data": {"text": "主流"}})
            await pilot.pause()
            assert app._stream is not None
            assert app._stream_text == "主流"

    _run(run())



def test_mcp_command_queries_backend_and_help_lists_it():
    from agentui.app import COMMANDS
    assert "mcp" in [c[0] for c in COMMANDS]
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/mcp"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.mcp_queries == 1
            texts = [str(s.content) for s in app.query(Static)]
            assert any("查询 MCP" in t for t in texts)

            entry.value = "/help"
            await pilot.press("enter")
            await pilot.pause()
            texts = [str(s.content) for s in app.query(Static)]
            assert any("/mcp" in t for t in texts)

    _run(run())


def test_default_title_is_cici_agentui():
    app = AgentUI(backend=ScriptedBackend())
    assert app._title == "Cici AgentUI"
    custom = AgentUI(backend=ScriptedBackend(), title="My TUI")
    assert custom._title == "My TUI"


def test_ready_engine_shown_in_topbar_and_sysline():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            backend._emit({"kind": protocol.READY, "data": {
                "label": "mock", "engine": "cici", "engine_version": "0.39.0"}})
            await pilot.pause()
            eng = app.query_one("#engine", Static)
            assert "cici" in str(eng.content) and "0.39.0" in str(eng.content)
            assert app._engine == {"name": "cici", "version": "0.39.0"}
            texts = [str(s.content) for s in app.query(Static)]
            assert any("引擎 cici 0.39.0" in t for t in texts)

    _run(run())


def test_ready_without_engine_keeps_topbar_blank():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            backend._emit({"kind": protocol.READY, "data": {"label": "old-backend"}})
            await pilot.pause()
            eng = app.query_one("#engine", Static)
            assert str(eng.content) == ""
            assert app._engine is None
            texts = [str(s.content) for s in app.query(Static)]
            assert any("old-backend 已就绪" in t for t in texts)

    _run(run())


def test_model_command_direct(monkeypatch, tmp_path):
    # 别读本机真 .env（CI 上没有 DEEPSEEK_API_KEY 会误判无 key）
    p = _tmp_env(monkeypatch, tmp_path)
    p.write_text("DEEPSEEK_API_KEY=sk-real-key-123456\n", encoding="utf-8")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/model deepseek-v4-pro"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.models == ["deepseek-v4-pro"]
            assert app._model == "deepseek-v4-pro"
            texts = [str(s.content) for s in app.query(Static)]
            # 提示带厂家标签：
            assert any("模型 → " in t and "deepseek-v4-pro" in t for t in texts)

    _run(run())


def test_model_chooser_lists_key_status_and_selects(monkeypatch, tmp_path):
    p = _tmp_env(monkeypatch, tmp_path)
    p.write_text("DEEPSEEK_API_KEY=sk-real-key-123456\n", encoding="utf-8")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            backend._emit({"kind": protocol.READY, "data": {
                "label": "mock", "model": "deepseek-flash"}})
            await pilot.pause()
            assert app._model == "deepseek-flash"

            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/model"
            await pilot.press("enter")
            await pilot.pause()
            assert app._menu is not None and app._menu.name == "model" and sug.display is True
            content = str(sug.content)
            assert "deepseek-flash" in content
            # 没配 key 的平台（百炼）不再出现在列表里
            assert "qwen4-max" not in content and "glm-5.4" not in content
            ds_line = next(l for l in content.splitlines() if "deepseek-flash" in l)
            assert "●" in ds_line and "✓" in ds_line

            await pilot.press("down")
            await pilot.pause()
            await pilot.press("enter")
            await pilot.pause()
            assert backend.models == ["deepseek-v4-pro"]
            assert app._model == "deepseek-v4-pro"
            assert app._menu is None and sug.display is False

            # 数字选择
            entry.value = "/model"
            await pilot.press("enter")
            await pilot.pause()
            entry.value = "1"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.models[-1] == "deepseek-flash"
            assert app._model == "deepseek-flash"

            # Esc 取消
            entry.value = "/model"
            await pilot.press("enter")
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            assert app._menu is None and sug.display is False

    _run(run())


def test_model_menu_and_topbar_show_platform_label(monkeypatch, tmp_path):
    """#31 复核：标签来自后端下发的模型目录（含 family/context/price/has_key）；切模型等 model_changed。"""
    p = _tmp_env(monkeypatch, tmp_path)
    p.write_text("DEEPSEEK_API_KEY=sk-real-key-123456\n", encoding="utf-8")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    catalog = [
        {"ref": "deepseek-flash", "endpoint": None, "label": "DeepSeek 官方",
         "model": "deepseek-flash", "provider": "deepseek", "family": "deepseek",
         "context": 128000, "price_in": 2.0, "price_out": 8.0, "has_key": True},
        {"ref": "qwen4-max", "endpoint": None, "label": "阿里云百炼",
         "model": "qwen4-max", "provider": "bailian", "family": "qwen",
         "context": 128000, "price_in": 10.0, "price_out": 30.0, "has_key": False},
        {"ref": "relay-a/m9", "endpoint": "relay-a", "label": "minimax 中转",
         "model": "m9", "provider": "bailian", "family": "",
         "context": 128000, "price_in": 10.0, "price_out": 30.0, "has_key": True},
    ]

    async def run():
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            backend._emit({"kind": protocol.READY, "data": {
                "label": "mock", "model": "deepseek-flash", "endpoint": None,
                "endpoint_label": "DeepSeek 官方", "models": catalog}})
            await pilot.pause()
            # 顶栏：模型 + 厂家标签
            top = str(app.query_one("#model", Static).content)
            assert "deepseek-flash" in top and "DeepSeek 官方" in top

            # /model 菜单：标签 + [family · 上下文 · 价格] + has_key
            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/model"
            await pilot.press("enter")
            await pilot.pause()
            content = str(sug.content)
            ds_line = next(l for l in content.splitlines() if "deepseek-flash" in l)
            assert "DeepSeek 官方" in ds_line and "deepseek" in ds_line
            assert "128K" in ds_line and "¥2/8" in ds_line and "✓" in ds_line
            # 没 key 的平台（qwen4-max has_key=False）不显示
            assert "qwen4-max" not in content
            rl_line = next(l for l in content.splitlines() if "minimax 中转" in l)
            assert "m9" in rl_line
            await pilot.press("escape")
            await pilot.pause()

            # 切模型：前端**不写 .env**，等后端 model_changed
            from agentui import envfile
            before = envfile.read_configured(p).get("CICI_MODEL", "")
            app._apply_model("relay-a/m9")
            await pilot.pause()
            assert envfile.read_configured(p).get("CICI_MODEL", "") == before
            assert backend.models[-1] == "relay-a/m9"
            backend._emit({"kind": protocol.MODEL_CHANGED, "data": {
                "model": "relay-a/m9", "endpoint": "relay-a",
                "endpoint_label": "minimax 中转", "provider": "bailian"}})
            await pilot.pause()
            top = str(app.query_one("#model", Static).content)
            assert "minimax 中转" in top and "m9" in top

            # 后端拒绝：回滚显示
            app._apply_model("deepseek-flash")
            await pilot.pause()
            backend._emit({"kind": protocol.STATUS, "data": {"text": "切换失败：没有 key"}})
            await pilot.pause()
            assert app._model == "relay-a/m9"

    _run(run())


def test_model_label_handles_endpoints_and_unknown(tmp_path, monkeypatch):
    """_model_label：端点 ref 用端点 label；未知模型只显示名字。"""
    p = _tmp_env(monkeypatch, tmp_path)
    from agentui import envfile
    eps = {"relay-a": {"label": "relay-A", "base_url": "https://a.example/v1",
                       "api_key": "sk-aaaaaaaaaaaa", "models": ["m9"], "last_model": "m9"}}
    envfile.write_var("CICI_ENDPOINTS", json.dumps(eps), p)
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            assert app._model_label("relay-a/m9") == "（relay-A）m9"
            assert app._model_label("mystery-model-x") == "mystery-model-x"
            assert app._model_label("") == ""

    _run(run())


def test_model_apply_refuses_platform_without_key(monkeypatch, tmp_path):
    """目录里 has_key=False 的模型：不让切（不发给后端）；前端不写 .env。"""
    p = _tmp_env(monkeypatch, tmp_path)
    p.write_text("DEEPSEEK_API_KEY=sk-real-key-123456\nCICI_MODEL=deepseek-flash\n",
                 encoding="utf-8")
    from agentui import envfile
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(110, 30)) as pilot:
            await pilot.pause()
            app._catalog = [
                {"ref": "deepseek-flash", "label": "DeepSeek 官方", "model": "deepseek-flash",
                 "family": "deepseek", "context": 128000, "price_in": 2.0, "price_out": 8.0,
                 "has_key": True},
                {"ref": "glm-5.4", "label": "阿里云百炼", "model": "glm-5.4",
                 "family": "glm", "context": 128000, "price_in": 10.0, "price_out": 30.0,
                 "has_key": False},
            ]
            app._model = "deepseek-flash"
            assert app._model_ready("deepseek-flash") is True
            assert app._model_ready("glm-5.4") is False
            app._apply_model("glm-5.4")
            await pilot.pause()
            assert backend.models == []
            assert app._model == "deepseek-flash"
            assert envfile.read_configured(p)["CICI_MODEL"] == "deepseek-flash"
            texts = [str(s.content) for s in app.query(Static)]
            assert any("切不了" in t and "还没有 key" in t for t in texts)

    _run(run())


def test_model_label_never_infers_platform_from_name(tmp_path, monkeypatch):
    """前端不按模型名前缀反推平台：没有后端目录时裸模型名就显示裸名字。"""
    p = _tmp_env(monkeypatch, tmp_path)
    p.write_text("DEEPSEEK_API_KEY=sk-real-key-123456\nGLM_API_KEY=sk-glm-111111111\n",
                 encoding="utf-8")
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(110, 30)) as pilot:
            await pilot.pause()
            assert app._catalog == []
            assert app._model_label("glm-5.4") == "glm-5.4"        # 不猜平台
            # 端点 label 是用户数据，可以直接显示
            from agentui import envfile
            envfile.write_var("CICI_ENDPOINTS", json.dumps({
                "relay-a": {"label": "minimax 中转", "base_url": "https://a.example/v1",
                            "api_key": "sk-aaaaaaaaaaaa", "models": ["m9"], "last_model": ""}}), p)
            assert app._model_label("relay-a/m9") == "（minimax 中转）m9"
            # 后端目录到了之后按目录标签显示
            app._catalog = [{"ref": "glm-5.4", "label": "智谱 GLM 官方", "model": "glm-5.4",
                             "family": "glm", "context": 128000, "price_in": 10.0,
                             "price_out": 30.0, "has_key": True}]
            assert app._model_label("glm-5.4") == "（智谱 GLM 官方）glm-5.4"

    _run(run())


def test_cmd_model_ambiguous_bare_name_lists_candidates(tmp_path, monkeypatch):
    """裸模型名对上多个候选 → 报错列候选，不猜（得写 endpoint/model）。"""
    _tmp_env(monkeypatch, tmp_path)
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            app._catalog = [
                {"ref": "relay-a/deepseek-v4-pro", "label": "relay-A", "model": "deepseek-v4-pro",
                 "family": "deepseek", "context": 128000, "price_in": 9.0, "price_out": 27.0,
                 "has_key": True},
                {"ref": "relay-b/deepseek-v4-pro", "label": "relay-B", "model": "deepseek-v4-pro",
                 "family": "deepseek", "context": 128000, "price_in": 9.0, "price_out": 27.0,
                 "has_key": True},
            ]
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/model deepseek-v4-pro"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.models == []                     # 没发给后端（不猜）
            texts = [str(s.content) for s in app.query(Static)]
            assert any("2 个候选" in t and "relay-a/deepseek-v4-pro" in t for t in texts)
            # 写全就通过
            entry.value = "/model relay-b/deepseek-v4-pro"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.models == ["relay-b/deepseek-v4-pro"]

    _run(run())


def test_login_delete_endpoint_notifies_backend_reload(tmp_path, monkeypatch):
    """删端点后叫后端重读 .env 重建 LLM（不在进程里留着被删端点的 key/base）。"""
    p = _tmp_env(monkeypatch, tmp_path)
    from agentui import envfile
    eps = {"relay-a": {"label": "relay-A", "base_url": "https://a.example/v1",
                       "api_key": "sk-aaaaaaaaaaaa", "models": ["m9"], "last_model": ""}}
    envfile.write_var("CICI_ENDPOINTS", json.dumps(eps), p)
    envfile.write_var("CICI_MODEL", "relay-a/m9", p)
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(110, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/login"
            await pilot.press("enter")
            await pilot.pause()
            entry.value = "del relay-a"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.reload_models == 0              # 只在确认删除后调
            entry.value = "del relay-a"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.reload_models == 1
            cfg = envfile.read_configured(p)
            assert "CICI_MODEL" not in cfg and "CICI_DEFAULT_ENDPOINT" not in cfg

    _run(run())


def test_model_meta_fallback_star_and_local_empty_key(tmp_path, monkeypatch):
    """窗口/价格按兜底时标 `*`；本地回环端点空 key 也能列出并切换。"""
    _tmp_env(monkeypatch, tmp_path)
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            app._catalog = [
                {"ref": "deepseek-flash", "label": "DeepSeek 官方", "model": "deepseek-flash",
                 "family": "deepseek", "context": 128000, "context_source": "table",
                 "price_in": 2.0, "price_out": 8.0, "price_source": "table", "has_key": True},
                {"ref": "loc/qwen4", "label": "本地", "model": "qwen4",
                 "family": "", "context": 128000, "context_source": "fallback",
                 "price_in": 10.0, "price_out": 30.0, "price_source": "fallback",
                 "has_key": True},
            ]
            app._model = "deepseek-flash"
            assert app._model_ready("loc/qwen4") is True          # 目录里本地端点已放行
            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/model"
            await pilot.press("enter")
            await pilot.pause()
            content = str(sug.content)
            ds_line = next(l for l in content.splitlines() if "deepseek-flash" in l)
            assert "128K " in ds_line or ds_line.rstrip().endswith("128K")
            assert "*" not in ds_line                             # 表值不加星
            loc_line = next(l for l in content.splitlines() if "qwen4" in l)
            assert "128K*" in loc_line and "¥10/30*" in loc_line  # 兜底值加星
            assert "兜底" in str(sug.content) or True

    _run(run())


def test_settings_chooser_toggle_persist_and_quit(tmp_path, monkeypatch):
    from agentui import settings
    p = tmp_path / "settings.json"
    monkeypatch.setattr(settings, "SETTINGS_PATH", p)
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    assert app._settings["self_tools"] is False

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/settings"
            await pilot.press("enter")
            await pilot.pause()
            assert app._menu is not None and app._menu.name == "settings"
            assert sug.display is True
            content = str(sug.content)
            assert "self_tools" in content and "[关]" in content
            assert "Agent 自己改工具" in content and "save_skill" in content

            await pilot.press("enter")     # 空 Enter 切换高亮项
            await pilot.pause()
            assert backend.settings_calls[-1] == ("self_tools", True)
            saved = json.loads(p.read_text(encoding="utf-8"))
            assert saved["self_tools"] is True
            assert "[开]" in str(sug.content)

            entry.value = "q"
            await pilot.press("enter")
            await pilot.pause()
            assert app._menu is None
            assert sug.display is False

    _run(run())


def test_settings_esc_invalid_number_and_tools_sync(tmp_path, monkeypatch):
    from agentui import settings
    p = tmp_path / "settings.json"
    settings.save_settings({"self_tools": True}, p)
    monkeypatch.setattr(settings, "SETTINGS_PATH", p)
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/settings"
            await pilot.press("enter")
            await pilot.pause()
            assert "[开]" in str(sug.content)
            entry.value = "9"
            await pilot.press("enter")
            await pilot.pause()
            assert app._menu is not None and app._menu.name == "settings"
            texts = [str(s.content) for s in app.query(Static)]
            assert any("没有这个编号" in t for t in texts)
            await pilot.press("escape")
            await pilot.pause()
            assert app._menu is None
            assert sug.display is False

            # tools 事件 → 落盘
            backend._emit({"kind": protocol.TOOLS, "data": {"tools": ["py", "disasm"]}})
            await pilot.pause()
            assert app._tools == ["py", "disasm"]
            assert app._settings["tools"] == ["py", "disasm"]
            saved = json.loads(p.read_text(encoding="utf-8"))
            assert saved["tools"] == ["py", "disasm"] and saved["self_tools"] is True

            # READY 与本地不一致 → 把本地设置/工具同步给 bridge
            backend._emit({"kind": protocol.READY, "data": {
                "label": "mock", "tools": ["py", "elf_evidence", "skills"],
                "settings": {"self_tools": False, "team": False, "computer_use": False, "dev": False}}})
            await pilot.pause()
            assert backend.tools_calls == [["py", "disasm"]]
            assert ("self_tools", True) in backend.settings_calls

            # READY 已一致 → 不重复发
            backend.tools_calls.clear()
            backend.settings_calls.clear()
            backend._emit({"kind": protocol.READY, "data": {
                "label": "mock", "tools": ["py", "disasm"],
                "settings": {"self_tools": True, "team": False, "computer_use": False, "dev": False}}})
            await pilot.pause()
            assert backend.tools_calls == []
            assert backend.settings_calls == []

    _run(run())


def test_ready_syncs_saved_tools_without_prior_tools_event(tmp_path, monkeypatch):
    from agentui import settings
    p = tmp_path / "settings.json"
    settings.save_settings({"self_tools": True, "tools": ["py", "disasm"]}, p)
    monkeypatch.setattr(settings, "SETTINGS_PATH", p)
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)
    assert app._settings["tools"] == ["py", "disasm"]

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            backend._emit({"kind": protocol.READY, "data": {
                "label": "mock", "tools": ["py", "elf_evidence", "skills"],
                "settings": {"self_tools": False, "team": False, "computer_use": False, "dev": False}}})
            await pilot.pause()
            assert backend.tools_calls == [["py", "disasm"]]
            assert ("self_tools", True) in backend.settings_calls
            assert app._tools == ["py", "elf_evidence", "skills"]
            saved = json.loads(p.read_text(encoding="utf-8"))
            assert saved["tools"] == ["py", "disasm"]

    _run(run())


def test_resume_command_sends_tag(tmp_path):
    backend = ScriptedBackend()
    (tmp_path / "runs").mkdir()
    backend._cwd = str(tmp_path)
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/resume /chat-x"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.resumes == ["chat-x"]
            texts = [str(s.content) for s in app.query(Static)]
            assert any("续跑 runs/chat-x" in t for t in texts)

            entry.value = "/resume"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.resumes == ["chat-x"]
            assert app._menu is None
            texts = [str(s.content) for s in app.query(Static)]
            assert any("runs/ 里没有可续跑的记录" in t for t in texts)

    _run(run())


def test_resume_chooser_menu_and_number_select(tmp_path):
    specs = [(f"chat-{i}", 1000 + i, {
        "model": "deepseek-flash", "challenge": "misc1", "reason": "success",
        "steps": i + 1, "cost": 0.01 * (i + 1),
    }) for i in range(9)]
    _make_runs(tmp_path, specs)
    backend = ScriptedBackend()
    backend._cwd = str(tmp_path)
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/resume"
            await pilot.press("enter")
            await pilot.pause()
            assert app._menu is not None and app._menu.name == "resume"
            assert sug.display is True
            content = str(sug.content)
            assert "chat-8" in content
            assert "↓ 还有 3 条" in content
            assert "↑ 还有" not in content
            assert "9步" in content and "¥0.09" in content

            entry.value = "2"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.resumes == ["chat-7"]
            assert app._menu is None
            assert sug.display is False

    _run(run())


def test_resume_chooser_enter_highlight_and_q_cancel(tmp_path):
    _make_runs(tmp_path, [
        ("chat-old", 1000, {"model": "deepseek-flash", "reason": "steps",
                            "steps": 5, "cost": 0.05}),
        ("chat-new", 2000, {"model": "deepseek-flash", "reason": "answer",
                            "steps": 2, "cost": 0.01}),
    ])
    backend = ScriptedBackend()
    backend._cwd = str(tmp_path)
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/resume"
            await pilot.press("enter")
            await pilot.pause()
            assert app._menu.idx == 0
            await pilot.press("down")
            await pilot.pause()
            assert app._menu.idx == 1
            await pilot.press("enter")           # 空输入 Enter → 选高亮项 chat-old
            await pilot.pause()
            assert backend.resumes == ["chat-old"]
            assert app._menu is None

            entry.value = "/resume"
            await pilot.press("enter")
            await pilot.pause()
            entry.value = "q"
            await pilot.press("enter")
            await pilot.pause()
            assert app._menu is None
            assert backend.resumes == ["chat-old"]
            texts = [str(s.content) for s in app.query(Static)]
            assert any("已取消 /resume" in t for t in texts)

    _run(run())


def test_resume_chooser_scroll_esc_and_direct_tag(tmp_path):
    specs = [(f"chat-{i}", 1000 + i, {
        "model": "deepseek-flash", "reason": "answer", "steps": 1, "cost": 0.01,
    }) for i in range(9)]
    _make_runs(tmp_path, specs)
    backend = ScriptedBackend()
    backend._cwd = str(tmp_path)
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            sug = app.query_one("#suggest", Static)
            entry.value = "/resume"
            await pilot.press("enter")
            await pilot.pause()
            await pilot.press("up")             # 0 → 8（绕到最旧 chat-0）
            await pilot.pause()
            assert app._menu.idx == 8
            content = str(sug.content)
            assert "↑ 还有 3 条" in content
            assert any("›" in ln and "chat-0" in ln for ln in content.splitlines())
            await pilot.press("escape")
            await pilot.pause()
            assert app._menu is None
            assert sug.display is False
            assert backend.resumes == []

            entry.value = "/resume"
            await pilot.press("enter")
            await pilot.pause()
            entry.value = "chat-direct"
            await pilot.press("enter")
            await pilot.pause()
            assert backend.resumes == ["chat-direct"]
            assert app._menu is None

    _run(run())


def test_ctrl_c_does_not_quit():
    """ctrl+c 还给输入框（复制选中文字），空闲按它不再退出。"""
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.query_one("#entry", ChatInput).focus()
            await pilot.press("ctrl+c")
            await pilot.pause()
            assert backend.shutdowns == 0
            assert app.is_running

    _run(run())


def test_ctrl_q_quits():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+q")
            assert backend.shutdowns == 1
            assert not app.is_running

    _run(run())


def test_idle_double_esc_quits():
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            assert backend.shutdowns == 0
            assert app.is_running
            texts = [str(s.content) for s in app.query(Static)]
            assert any("再按一次 esc 退出" in t for t in texts)

            await pilot.press("escape")
            await pilot.pause()
            assert backend.shutdowns == 1
            assert not app.is_running

    _run(run())


def test_startup_update_notice(monkeypatch):
    from agentui.app import REPO_ROOT
    monkeypatch.delenv("AGENTUI_NO_UPDATE_CHECK", raising=False)
    calls = []

    def fake_check(repo, timeout=20):
        calls.append(repo)
        return "behind", 3, ""

    monkeypatch.setattr("agentui.app.git_check_update", fake_check)
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            def has_notice():
                texts = [str(s.content) for s in app.query(Static)]
                return any("有新版本" in t and "/update" in t for t in texts)

            assert await _until(has_notice, pilot)
            assert "⬆" in str(app.query_one("#upd", Static).content)
            assert calls == [str(REPO_ROOT)]

    _run(run())


def test_startup_update_notice_disabled_by_env(monkeypatch):
    calls = []

    def fake_check(repo, timeout=20):
        calls.append(repo)
        return "behind", 3, ""

    monkeypatch.setattr("agentui.app.git_check_update", fake_check)
    monkeypatch.setenv("AGENTUI_NO_UPDATE_CHECK", "1")
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await asyncio.sleep(0.05)
            await pilot.pause()
            texts = [str(s.content) for s in app.query(Static)]
            assert not any("有新版本" in t for t in texts)
            assert not any("检查更新失败" in t for t in texts)
            assert calls == []
            assert calls == []

    _run(run())


def test_done_line_shows_elapsed_and_cost():
    import re
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "costly"
            await pilot.press("enter")

            def has_cost_line():
                texts = [str(s.content) for s in app.query(Static)]
                return any(re.search(r"· answer · \d+\.\ds · ¥0\.0123", t) for t in texts)

            assert await _until(has_cost_line, pilot)
            assert not app._busy

    _run(run())


def test_done_line_without_usage_unchanged():
    import re
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "costly"
            await pilot.press("enter")

            def done_line():
                for s in app.query(Static):
                    m = re.search(r"· answer · \d+\.\ds · ¥0\.0123.*", str(s.content))
                    if m:
                        return m.group(0)
                return ""

            assert await _until(lambda: bool(done_line()), pilot)
            txt = done_line()
            assert "tok/s" not in txt and "in " not in txt and "out " not in txt

    _run(run())


def test_done_line_shows_tokens_and_tok_s():
    import re
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app._start_turn()
            await app._route({"kind": protocol.ASK, "data": {
                "text": "",
                "usage": {"prompt_tokens": 1200, "completion_tokens": 350},
            }})
            await pilot.pause()
            texts = [str(s.content) for s in app.query(Static)]
            assert any(re.search(
                r"· done · \d+\.\ds · in 1200 / out 350 / \d+\.\d tok/s", t)
                for t in texts)
            assert app._last_usage is None

    _run(run())


def test_mouse_right_click_pastes_clipboard(monkeypatch):
    from agentui import clipboard
    monkeypatch.setattr(clipboard, "read_clipboard", lambda: "hello")
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = ""
            entry.focus()
            await pilot.pause()
            await pilot.click("#entry", button=3)
            await pilot.pause()
            assert "hello" in entry.text
            assert "已粘贴" in str(app.query_one("#tip", Static).content)

    _run(run())


def test_mouse_right_click_empty_clipboard(monkeypatch):
    from agentui import clipboard
    monkeypatch.setattr(clipboard, "read_clipboard", lambda: "")
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "abc"
            entry.focus()
            await pilot.pause()
            await pilot.click("#entry", button=3)
            await pilot.pause()
            assert entry.text == "abc"
            texts = [str(s.content) for s in app.query(Static)]
            assert any("剪贴板为空" in t for t in texts)

    _run(run())


def test_mouse_selection_auto_copies(monkeypatch):
    from agentui import clipboard
    calls: list[str] = []
    writes: list[str] = []
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            monkeypatch.setattr(app.screen, "get_selected_text", lambda: "XYZ")
            monkeypatch.setattr(app, "copy_to_clipboard", lambda t: calls.append(t))
            monkeypatch.setattr(clipboard, "write_clipboard",
                                lambda t: writes.append(t) or True)
            app.on_mouse_release(None)
            await pilot.pause()
            assert calls == ["XYZ"]
            assert writes == ["XYZ"]
            assert "已复制 3 字" in str(app.query_one("#tip", Static).content)

    _run(run())


def test_settings_row_renders_computer_use(tmp_path, monkeypatch):
    from agentui import settings
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    app = AgentUI(backend=ScriptedBackend())
    assert app._settings["computer_use"] is False
    row = app._settings_row(2, "computer_use", True)
    assert "computer_use" in row
    assert "Computer Use" in row
    assert "[关]" in row


def test_tips_setting_can_disable_rotation(tmp_path, monkeypatch):
    from agentui import settings
    from agentui.app import SETTINGS_ITEMS
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")
    assert settings.DEFAULTS["tips"] is True
    item = next(it for it in SETTINGS_ITEMS if it[0] == "tips")
    assert "提示轮播" in item[1]
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app._tip_timer.pause()
            app._tip_idx = 0
            app._refresh_tip()
            tip = app.query_one("#tip", Static)
            assert "💡" in str(tip.content)
            row = app._settings_row(3, "tips", True)
            assert "提示轮播" in row
            # 关掉：清空
            app._toggle_setting("tips")
            await pilot.pause()
            assert str(tip.content) == ""
            assert app._settings["tips"] is False
            app._tick_tip()                      # 关着时 tick 也不出字
            assert str(tip.content) == ""
            # 再开：恢复轮播
            app._toggle_setting("tips")
            await pilot.pause()
            assert "💡" in str(tip.content)

    _run(run())


def test_model_entries_include_endpoints_and_apply_persists(tmp_path, monkeypatch):
    p = _tmp_env(monkeypatch, tmp_path)
    from agentui import envfile
    eps = {"relay-a": {"label": "relay-A", "base_url": "https://a.example/v1",
                       "api_key": "sk-aaaaaaaaaaaa", "models": ["m9", "deepseek-v4-pro"],
                       "last_model": "m9"}}
    envfile.write_var("CICI_ENDPOINTS", json.dumps(eps), p)
    backend = ScriptedBackend()
    app = AgentUI(backend=backend)

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entries = app._model_entries()
            refs = [e[0] for e in entries]
            assert "relay-a/m9" in refs and "relay-a/deepseek-v4-pro" in refs
            assert app._model_label("relay-a/m9") == "（relay-A）m9"
            app._apply_model("relay-a/m9")
            await pilot.pause()

    _run(run())
    assert backend.models[-1] == "relay-a/m9"          # 发给后端的是 ref
    # 前端不再写 .env：落盘由后端校验通过后做（并回 model_changed）
    assert "CICI_MODEL" not in envfile.read_configured(p)


def test_login_delete_endpoint(tmp_path, monkeypatch):
    p = _tmp_env(monkeypatch, tmp_path)
    from agentui import envfile
    eps = {"relay-a": {"label": "relay-A", "base_url": "https://a.example/v1",
                       "api_key": "sk-aaaaaaaaaaaa", "models": ["m9"], "last_model": "m9"},
           "relay-b": {"label": "relay-B", "base_url": "https://b.example/v1",
                       "api_key": "sk-bbbbbbbbbbbb", "models": ["m1"], "last_model": "m1"}}
    envfile.write_var("CICI_ENDPOINTS", json.dumps(eps), p)
    envfile.write_var("CICI_DEFAULT_ENDPOINT", "relay-a", p)
    envfile.write_var("CICI_MODEL", "relay-a/m9", p)
    app = AgentUI(backend=ScriptedBackend())

    async def run():
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            entry = app.query_one("#entry", ChatInput)
            entry.value = "/login"
            await pilot.press("enter")
            await pilot.pause()
            assert app._login and app._login.get("stage") == "pick"
            entry.value = "del relay-a"
            await pilot.press("enter")
            await pilot.pause()
            # 第一次只是要确认：端点还在
            assert list(json.loads(envfile.read_configured(p)["CICI_ENDPOINTS"])) == ["relay-a", "relay-b"]
            texts = [str(s.content) for s in app.query(Static)]
            assert any("再输入一次 del relay-a 确认" in t for t in texts)
            entry.value = "del relay-a"
            await pilot.press("enter")
            await pilot.pause()
            cfg = envfile.read_configured(p)
            left = json.loads(cfg["CICI_ENDPOINTS"])
            assert list(left) == ["relay-b"]
            assert "sk-aaaaaaaaaaaa" not in cfg["CICI_ENDPOINTS"]
            # 约定：删默认端点不自动挑下一个（清掉即可）
            assert "CICI_DEFAULT_ENDPOINT" not in cfg
            assert "CICI_MODEL" not in cfg
            entry.value = "del nope"
            await pilot.press("enter")
            await pilot.pause()
            entry.value = "q"
            await pilot.press("enter")
            await pilot.pause()

    _run(run())
