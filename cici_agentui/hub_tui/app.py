"""HubConsoleApp —— cici_hub 专用控制台 TUI（`python -m hub_tui`）。

和 agentui 的分工：agentui 是「一个会话的聊天窗口」，本控制台是「hub 的驾驶舱」——

  左：会话表（id / 状态 / kind / tag / model / 步 / cost）
  右：批量任务表（id / 状态 / 进度 / ok·fail·err / 并发）
  下：细节区（任务表 Enter 看逐项结果；会话表 Enter 接入聊天）

快捷键：`n` 新会话（`ctf [任务]` / `lite [任务]`）、`b` 批量跑题（`misc1,misc2 --parallel 2 --model M --kind ctf`）、
Enter 接入选中会话（用 agentui 现有 `--adapter hub --session <id>` 聊天窗口，退出后回控制台）、
`c` 取消选中任务、`d` 删选中会话、`r` 刷新（每 2s 自动）、`s`/`j` 切表焦点、`q` 退出。
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Input, Static

from .client import HubClient

EXTERNAL_PREFIX = "ext:"

CSS = """
Screen { background: #0b0d13; color: #dbe3ff; }
#top { height: 1; background: #1a1a2e; color: #7dd3fc; padding: 0 1; }
#panes { height: 1fr; }
#left { width: 1fr; }
#right { width: 1fr; }
DataTable { height: 1fr; }
.title { color: #a78bfa; height: 1; padding: 0 1; }
#detail { height: 9; border-top: solid #26304a; padding: 0 1; color: #cbd5e1; }
#input { display: none; }
#input.on { display: block; }
#hint { height: 1; color: #56618a; padding: 0 1; }
"""


def parse_batch_args(arg: str) -> tuple[list[dict], dict]:
    """`misc1,misc2 --parallel 2 --model M --kind ctf` → (items, options)。"""
    tokens = (arg or "").split()
    parallel, model, kind = 2, None, None
    challenges: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in ("--parallel", "-p") and i + 1 < len(tokens):
            try:
                parallel = max(1, min(16, int(tokens[i + 1])))
            except ValueError:
                raise ValueError("--parallel 需要数字")
            i += 2
            continue
        if t == "--model" and i + 1 < len(tokens):
            model = tokens[i + 1]
            i += 2
            continue
        if t == "--kind" and i + 1 < len(tokens):
            kind = tokens[i + 1].lower()
            i += 2
            continue
        for name in t.split(","):
            if name.strip():
                challenges.append(name.strip())
        i += 1
    if not challenges:
        raise ValueError("要挑战名，如 misc1,misc2,web1")
    opts: dict = {"parallel": parallel}
    if model:
        opts["model"] = model
    if kind:
        opts["kind"] = kind
    return [{"challenge": c} for c in challenges], opts


def parse_new_args(arg: str) -> tuple[str, str]:
    """`ctf 解 misc1` / `lite` / `解 misc1` → (kind, task)。"""
    parts = (arg or "").strip().split(None, 1)
    if parts and parts[0].lower() in ("ctf", "lite"):
        return parts[0].lower(), (parts[1].strip() if len(parts) > 1 else "")
    return "ctf", (arg or "").strip()


class HubConsoleApp(App):
    CSS = CSS
    TITLE = "cici_hub console"
    BINDINGS = [
        Binding("q", "quit_app", "退出"),
        Binding("r", "refresh", "刷新"),
        Binding("n", "new_session", "新会话"),
        Binding("b", "batch", "批量跑题"),
        Binding("c", "cancel_job", "取消任务"),
        Binding("d", "stop_session", "删会话"),
        Binding("s", "focus_sessions", "会话表"),
        Binding("j", "focus_jobs", "任务表"),
        Binding("escape", "hide_input", "关输入"),
    ]

    def __init__(self, client: HubClient, *, refresh_interval: float = 2.0) -> None:
        super().__init__()
        self.client = client
        self.refresh_interval = float(refresh_interval)
        self.sessions: list[dict] = []
        self.jobs: list[dict] = []
        self._mode: Optional[str] = None        # "new" | "batch"
        self._status = ""
        self._connected = False
        self._version = ""
        self._features: list = []

    # ---------- 布局 ----------
    def compose(self) -> ComposeResult:
        yield Static("cici_hub console", id="top")
        with Horizontal(id="panes"):
            with Vertical(id="left"):
                yield Static("会话 sessions（s 聚焦 · Enter 接入；ext= 外部只读）", classes="title")
                yield DataTable(id="sessions", cursor_type="row")
            with Vertical(id="right"):
                yield Static("批量任务 jobs（j 聚焦 · Enter 看逐项）", classes="title")
                yield DataTable(id="jobs", cursor_type="row")
        yield Static("Enter：会话表=接入聊天 · 任务表=看逐项结果", id="detail")
        yield Static("", id="hint")
        yield Input(id="input")
        yield Footer()

    async def on_mount(self) -> None:
        sessions = self.query_one("#sessions", DataTable)
        sessions.add_columns("id", "状态", "kind", "tag", "model", "步", "cost")
        jobs = self.query_one("#jobs", DataTable)
        jobs.add_columns("id", "状态", "进度", "ok/fail/err", "并发")
        sessions.focus()
        await self.refresh_data()
        self.set_interval(self.refresh_interval, self._tick)

    # ---------- 数据 ----------
    def _tick(self) -> None:
        self.run_worker(self.refresh_data(), exclusive=True, group="refresh")

    async def refresh_data(self) -> None:
        try:
            health, sessions, jobs = await asyncio.to_thread(self._fetch)
        except Exception as exc:  # noqa: BLE001
            self._connected = False
            self._status = f"连接失败：{exc}"
            self._render_top()
            return
        self._connected = True
        self._version = str(health.get("version") or "")
        feats = health.get("features")
        self._features = list(feats) if isinstance(feats, list) else []
        self.sessions, self.jobs = sessions, jobs
        self._fill_sessions()
        self._fill_jobs()
        # daemon 太旧（v0.2 及以前没有 features / external）→ 明确提示要重启
        if self._version and "external" not in self._features:
            self._status = (f"daemon v{self._version} 过旧：看不到外部会话 —— 重启 daemon"
                            f"（cici_hub shutdown，或重跑 start-hub.ps1）")
        elif self._status.startswith("daemon v"):
            self._status = ""
        self._render_top()

    def _fetch(self):
        return self.client.health(), self.client.list_sessions(), self.client.list_jobs()

    def _render_top(self) -> None:
        n_run = sum(1 for j in self.jobs if j.get("state") in ("queued", "running"))
        n_ext = sum(1 for s in self.sessions if s.get("external"))
        n_hub = len(self.sessions) - n_ext
        dot = "●" if self._connected else "○"
        ver = f" v{self._version}" if self._version else ""
        line = (f"{dot} {self.client.base_url}{ver} · 会话 {len(self.sessions)}（hub {n_hub} · 外部 {n_ext}）"
                f" · 任务 {len(self.jobs)}（进行中 {n_run}）· {time.strftime('%H:%M:%S')}")
        if self._status:
            line += f" · {self._status}"
        self.query_one("#top", Static).update(line)

    def _fill_sessions(self) -> None:
        table = self.query_one("#sessions", DataTable)
        keep = self._cursor_key(table)
        table.clear()
        for s in self.sessions:
            state = str(s.get("state") or "")
            if s.get("external"):
                state = "ext·" + state
            sid = str(s.get("id") or "")
            table.add_row(
                sid, state, str(s.get("kind") or ""),
                str(s.get("tag") or ""), str(s.get("model") or "-"),
                str(s.get("steps") or 0), f"{float(s.get('cost') or 0):.4f}",
                key=sid,
            )
        self._restore_cursor(table, keep)

    def _fill_jobs(self) -> None:
        table = self.query_one("#jobs", DataTable)
        keep = self._cursor_key(table)
        table.clear()
        for j in self.jobs:
            c = j.get("counts") or {}
            ok, failed, err = c.get("done", 0), c.get("failed", 0), c.get("error", 0)
            total = j.get("total") or sum(v for v in c.values())
            done = ok + failed + err + c.get("cancelled", 0)
            table.add_row(
                str(j.get("id") or ""), str(j.get("state") or ""), f"{done}/{total}",
                f"{ok}/{failed}/{err}", str(j.get("parallel") or ""),
                key=str(j.get("id") or ""),
            )
        self._restore_cursor(table, keep)

    @staticmethod
    def _cursor_key(table: DataTable) -> Optional[str]:
        try:
            if table.row_count <= 0:
                return None
            row = table.cursor_coordinate.row
            key = table.coordinate_to_cell_key((row, 0)).row_key.value
            return str(key) if key is not None else None
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _restore_cursor(table: DataTable, key: Optional[str]) -> None:
        if not key:
            return
        try:
            for i in range(table.row_count):
                if str(table.coordinate_to_cell_key((i, 0)).row_key.value) == key:
                    table.move_cursor(row=i)
                    return
        except Exception:  # noqa: BLE001
            pass

    def _selected_table(self) -> DataTable:
        for wid in ("#sessions", "#jobs"):
            t = self.query_one(wid, DataTable)
            if t.has_focus:
                return t
        return self.query_one("#sessions", DataTable)

    def _set_detail(self, text: str) -> None:
        self.query_one("#detail", Static).update(text)

    def _set_status(self, text: str) -> None:
        self._status = text
        self._render_top()
        self.query_one("#hint", Static).update(text)

    # ---------- 输入框 ----------
    def _show_input(self, mode: str, placeholder: str) -> None:
        self._mode = mode
        box = self.query_one("#input", Input)
        box.placeholder = placeholder
        box.value = ""
        box.add_class("on")
        box.focus()

    def action_hide_input(self) -> None:
        self._mode = None
        box = self.query_one("#input", Input)
        box.remove_class("on")
        box.value = ""
        self.query_one("#sessions", DataTable).focus()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        mode, text = self._mode, event.value.strip()
        if mode is None:
            return
        box = self.query_one("#input", Input)
        box.remove_class("on")
        self._mode = None
        if not text:
            self.query_one("#sessions", DataTable).focus()
            return
        try:
            if mode == "new":
                kind, task = parse_new_args(text)
                res = await asyncio.to_thread(
                    self.client.create_session, kind=kind, task=task or None,
                    ctf=(kind == "ctf" and bool(task)))
                self._set_status(f"已新建会话 {res.get('id')}（{kind}）· 选中按 Enter 接入")
            else:
                items, opts = parse_batch_args(text)
                job = await asyncio.to_thread(self.client.submit_job, items, **opts)
                self._set_status(f"已提交任务 {job.get('id')}（{len(items)} 项，并发 {opts.get('parallel')}）")
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"失败：{exc}")
        self.query_one("#sessions", DataTable).focus()
        await self.refresh_data()

    # ---------- 动作 ----------
    def action_refresh(self) -> None:
        self._tick()

    def action_focus_sessions(self) -> None:
        self.query_one("#sessions", DataTable).focus()

    def action_focus_jobs(self) -> None:
        self.query_one("#jobs", DataTable).focus()

    def action_new_session(self) -> None:
        self._show_input("new", "ctf [任务]  /  lite [任务]")

    def action_batch(self) -> None:
        self._show_input("batch", "misc1,misc2 --parallel 2 --model M --kind ctf")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """Enter / 点击行：会话表=接入聊天；任务表=看逐项结果。"""
        self.run_worker(self.action_attach_or_detail(), exclusive=True, group="select")

    async def action_attach_or_detail(self) -> None:
        table = self._selected_table()
        key = self._cursor_key(table)
        if not key:
            return
        if table.id == "jobs":
            try:
                job = await asyncio.to_thread(self.client.get_job, key)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"取任务失败：{exc}")
                return
            lines = [f"任务 {job.get('id')} · {job.get('state')} · 并发 {job.get('parallel')}"]
            for it in job.get("items") or []:
                res = it.get("result") or {}
                tail = ""
                if it.get("status") in ("done", "failed"):
                    if res.get("answer"):
                        tail += f" · answer={str(res.get('answer'))[:50]}"
                    tail += f" · {res.get('reason')} steps={res.get('steps')} cost={res.get('cost')}"
                elif it.get("error"):
                    tail += f" · error={str(it.get('error'))[:60]}"
                elif it.get("session"):
                    tail += f" · session={it.get('session')}"
                lines.append(f"  [{it.get('index')}] {it.get('challenge')} {it.get('status')}{tail}")
            self._set_detail("\n".join(lines))
            return
        if key.startswith(EXTERNAL_PREFIX):
            # 外部会话（hub 没起它）：只读，看摘要 + 产物文件清单
            rest = key[len(EXTERNAL_PREFIX):]
            kind, _sep, tag = rest.partition(":")
            try:
                row = await asyncio.to_thread(self.client.get_external, kind, tag)
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"取外部会话失败：{exc}")
                return
            lines = [f"外部会话（只读）· {row.get('kind')} · {row.get('tag')} · {row.get('state')}",
                     f"  challenge={row.get('challenge') or '-'}  model={row.get('model') or '-'}"
                     f"  steps={row.get('steps')}  cost={row.get('cost')}"
                     f"  ok={row.get('ok')}  reason={row.get('reason')}",
                     "  （不是 hub 起的会话：不能接入聊天 / 不能删；产物文件：）"]
            files = row.get("files") or []
            lines.append("  " + (", ".join(str(f) for f in files[:6]) if files
                                 else "（没有可列的文件）"))
            self._set_detail("\n".join(lines))
            return
        self.exit({"attach": key})

    async def action_cancel_job(self) -> None:
        table = self.query_one("#jobs", DataTable)
        key = self._cursor_key(table)
        if key:
            try:
                await asyncio.to_thread(self.client.cancel_job, key)
                self._set_status(f"已取消任务 {key}")
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"取消失败：{exc}")
            await self.refresh_data()

    async def action_stop_session(self) -> None:
        table = self.query_one("#sessions", DataTable)
        key = self._cursor_key(table)
        if key and key.startswith(EXTERNAL_PREFIX):
            self._set_status("外部会话只读（不是 hub 起的，不能删）")
            return
        if key:
            try:
                await asyncio.to_thread(self.client.delete_session, key)
                self._set_status(f"已删除会话 {key}")
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"删除失败：{exc}")
            await self.refresh_data()

    def action_quit_app(self) -> None:
        self.exit(None)


def run_hub_console(*, base_url: str, token: Optional[str] = None, workspace: str = ".",
                    hub_kind: str = "ctf", refresh: float = 2.0) -> int:
    """控制台主循环：控制台 → Enter 接入聊天（复用 agentui 的 `--adapter hub --session`）→ 退出回控制台。"""
    while True:
        client = HubClient(base_url, token=token, workspace=workspace)
        console = HubConsoleApp(client, refresh_interval=refresh)
        res = console.run()
        sid = res.get("attach") if isinstance(res, dict) else None
        if not sid:
            return 0
        try:
            from agentui.adapters.hub import HubBackend   # agentui 现有适配器，v0.29.0 起就有
            from agentui.app import AgentUI
        except ImportError as exc:  # pragma: no cover
            print(f"[hub_tui] 需要 agentui 目录在 sys.path 里：{exc}")
            return 1
        chat_backend = HubBackend(base_url, token=token, session=str(sid),
                                  kind=hub_kind, workspace=workspace)
        app = AgentUI(backend=chat_backend, title=f"hub {sid}")
        app.run()
        if getattr(app, "_reload_requested", False):
            return 2


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    import os
    p = argparse.ArgumentParser(prog="python -m hub_tui",
                                description="cici_hub 控制台 TUI（会话/任务总览 + 批量跑题 + 接入聊天）")
    p.add_argument("--hub", default=os.environ.get("CICI_HUB", "http://127.0.0.1:8787"))
    p.add_argument("--hub-token", default=os.environ.get("CICI_HUB_TOKEN"))
    p.add_argument("--workspace", default=".")
    p.add_argument("--hub-kind", default="ctf")
    p.add_argument("--refresh", type=float, default=2.0)
    a = p.parse_args(argv)
    return run_hub_console(base_url=a.hub, token=a.hub_token, workspace=a.workspace,
                           hub_kind=a.hub_kind, refresh=a.refresh)


if __name__ == "__main__":
    raise SystemExit(main())
