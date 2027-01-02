"""bridge 会话编排：Session 持有一场 bridge 会话的全部状态与处理函数。

原来这些是 bridge(args) 里的 20 个嵌套闭包 + 外层共享变量（375 行一个函数）。
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
from pathlib import Path

from ... import __version__ as cici_version
from ... import envfile, providers
from ...core import Budget, OpenAILLM, Recorder, Task
from ...drivers import annotate_tool_result, assemble, make_check, system_prompt
from ...drivers import general
from ...drivers.team import TeamManager
from ...mcp import McpHub, load_config
from ...skills import SkillBook, load_skills
from ...tools import build, policy
from .. import multi, runner
from . import protocol, workspace
from .tools import (ALL_TOOLS, CTF_DEFAULT_TOOLS, GENERAL_DEFAULT_TOOLS, TEAM_SYSTEM_RULES,
                    ToolRuntime, clean_tools, handle_setting)

_ORIG_EMIT = protocol._emit


def _emit(obj: dict) -> None:
    # 兼容测试 patch bridge_mod._emit / session._emit / workspace._emit / protocol._emit
    pkg = sys.modules.get(__package__)
    pkg_fn = getattr(pkg, "_emit", None) if pkg is not None else None
    if pkg_fn is not None and pkg_fn is not _ORIG_EMIT:
        pkg_fn(obj)
        return
    protocol._emit(obj)


class Session:
    """一场 bridge 会话：prepare 准备环境，run 跑主循环，事件/输入回调都是方法。"""

    def __init__(self, args) -> None:
        self.args = args
        self.src = None
        self.ws = None
        self.run_dir = None
        self.tag = ""
        self.env: dict = {}
        self.model = str(getattr(args, "model", None) or "").strip()
        self.provider = ""
        self.key = ""
        self.llm = None
        self.inbox: queue.Queue[str | None] = queue.Queue()
        self.budget = Budget()
        self.state = {
            "multi": max(0, int(getattr(args, "multi", 0) or 0)),
            "cancel": threading.Event(), "kernel": None, "pending_resume": None,
            "team_mode": False, "ctf_mode": False,
            "tools": [], "settings": {"self_tools": False, "team": False,
                                      "computer_use": False, "dev": False}, "model": self.model,
        }
        self.kernel = None
        self.rec = None
        self.skill_book = None
        self.mcp_hub = None
        self.team = None
        self.tool_rt = None
        self.specs_all: list[dict] = []
        self.dispatch_all = None
        self.initial_sel: list[str] = []
        self.single_used = False
        self.k_multi = 0
        self.before: dict[str, float] = {}
        self.instruction = ""

    # ---------- 准备
    def prepare(self) -> bool:
        args = self.args
        src = Path(args.workdir).resolve()                 # 用户给的模板目录
        if not src.exists():
            _emit({"kind": "fatal", "data": {"error": f"工作目录不存在：{src}"}})
            return False
        self.src = src

        env = providers.load_env()
        self.env = env
        model = (args.model or env.get("CICI_MODEL") or "deepseek-flash").strip()

        def _resolve(ref: str):
            """返回 (provider, key, err, resolve 结果)；端点 ref 用端点自己的 key/base。"""
            try:
                r = providers.resolve_model(ref, env)
            except providers.ProviderError as e:
                return None, None, str(e), None
            return r["provider"], (r.get("api_key") or ""), "", r

        provider, key, err, _r = _resolve(model)
        if err:
            _emit({"kind": "fatal", "data": {"error": err}})
            return False
        local_ok = providers.is_local_endpoint((_r or {}).get("base_url") or "")
        if not key and local_ok:
            _emit({"kind": "status", "data": {
                "text": f"「{model}」是本地端点（无 key 也可用）"}})
        if not key and not local_ok:
            # CICI_MODEL 指向没配 key 的模型（比如 .env 里只剩半截配置）：别 fatal，
            # 回退到「有 key 的模型」并明确提示，用户还能在 /login / /model 里改。
            alt = providers.fallback_model(env, exclude=model)
            if alt:
                _emit({"kind": "status", "data": {
                    "text": f"「{model}」没有可用 key；已改用 {alt}"}})
                model = alt
                provider, key, err, _r = _resolve(model)
                if err:
                    _emit({"kind": "fatal", "data": {"error": err}})
                    return False
        self.model = model
        self.provider = provider or ""
        self.key = key
        if not key and not local_ok:
            _emit({"kind": "fatal",
                   "data": {"error": f"模型 {model} 走 {provider}，但缺 key（.env 里加 "
                                     f"{provider.upper()}_API_KEY）"}})
            return False

        tag = args.tag or f"chat-{time.strftime('%Y%m%d-%H%M%S')}"
        self.tag = tag
        run_dir = runner.ROOT / "runs" / tag
        self.run_dir = run_dir
        run_dir.mkdir(parents=True, exist_ok=True)
        if getattr(args, "in_place", False):
            ws = src                                      # 旧行为：直接在 --workdir 里干活
        else:
            ws = run_dir / "workspace"                    # 默认：每次会话一份新工作区
            try:
                runner.prepare_workspace(src, ws)         # 拷一份（排除项沿用默认）
            except Exception as e:
                _emit({"kind": "fatal",
                       "data": {"error": f"复制工作区失败：{type(e).__name__}: {e}"}})
                return False
        self.ws = ws

        user_skills = runner.user_skills_dir()
        skill_dirs = [runner.skills_dir(), user_skills]
        skill_book = SkillBook(load_skills(skill_dirs), dirs=skill_dirs)
        self.skill_book = skill_book
        self._start_mcp(ws)
        specs_all, dispatch_all = build(
            ws, run_dir / "artifacts", tools=ALL_TOOLS,
            skills=skill_book if len(skill_book) else None,
            mcp=self.mcp_hub, computer_use=True)
        self.specs_all = specs_all
        self.dispatch_all = dispatch_all
        try:
            _r = providers.resolve_model(model, env)
        except providers.ProviderError as _e:
            _emit({"kind": "fatal", "data": {"error": str(_e)}})
            return False
        self.llm = OpenAILLM(
            base_url=_r["base_url"], api_key=_r["api_key"] or key,
            model=_r["model"], timeout=300,
            thinking=providers.thinking_for(_r["provider"], _r["model"]),
            reasoning_effort=getattr(args, "reasoning_effort", None))
        self.budget = Budget(
            steps=(args.steps if (args.steps or 0) > 0 else None),
            cost=args.cost, seconds=args.seconds,
            **providers.price_for_ref(model, env))
        self.state.update({
            "multi": max(0, int(getattr(args, "multi", 0) or 0)),
            "kernel": None, "pending_resume": None,
            "team_mode": False, "ctf_mode": False,
            "tools": [], "settings": {"self_tools": False, "team": False,
                                      "computer_use": False, "dev": False}, "model": model,
        })
        self._set_endpoint_state(model)
        self.state["provider_fn"] = self.on_provider
        policy.set_dev(bool(self.state["settings"].get("dev")))
        raw_tools = getattr(args, "tools", None)
        if raw_tools is None:
            raw_tools = GENERAL_DEFAULT_TOOLS
        initial_sel = clean_tools(raw_tools)
        self.initial_sel = initial_sel
        self.tool_rt = ToolRuntime(specs_all, dispatch_all, self.state, _emit,
                                   skill_book=skill_book, skill_dir=user_skills)
        self.team = TeamManager(
            ws=ws, tag=tag, model=model, provider=provider,
            llm_factory=self._make_llm,
            get_tools=lambda: (
                [sp for sp in self.tool_rt.specs_for(self.state["tools"])[1]
                 if (sp.get("function") or {}).get("name")
                 not in ("team_spawn", "team_status")],
                self.tool_rt.dispatch),
            on_event=_emit,
            recorder_dir=runner.ROOT / "runs")
        self.state["team"] = self.team
        return True

    def _make_llm(self):
        try:
            r = providers.resolve_model(self.model, self.env)
        except providers.ProviderError:
            r = None
        if r is not None and r.get("endpoint"):
            # CICI_ENDPOINTS 端点：base_url / api_key 取端点记录；body 的 model 只填模型 id
            return OpenAILLM(base_url=r["base_url"], api_key=r["api_key"] or self.key,
                             model=r["model"], timeout=300,
                             thinking=providers.thinking_for(r["provider"], r["model"]))
        prov = providers.provider_of(self.model, self.env)
        key = providers.key_for(prov, self.env) or self.key
        return OpenAILLM(base_url=providers.base_url_for(prov, self.env), api_key=key,
                         model=self.model, timeout=300,
                         thinking=providers.thinking_for(prov, self.model))

    # ---------- MCP
    def _mcp_config_path(self) -> Path:
        raw = getattr(self.args, "mcp_config", None)
        return Path(raw) if raw else runner.ROOT / "mcp_servers.yaml"

    def _start_mcp(self, ws: Path) -> None:
        """按 ws 起 MCP hub（旧 hub 先关）；起不来只发 status，不中断会话。"""
        self._stop_mcp()
        cfgs = load_config(self._mcp_config_path())
        if not cfgs:
            return
        self.mcp_hub = McpHub(cfgs, cwd=ws)
        if getattr(self.mcp_hub, "errors", None):
            _emit({"kind": "status", "data": {"text": "MCP: " + "; ".join(self.mcp_hub.errors)}})

    def _stop_mcp(self) -> None:
        if self.mcp_hub is not None:
            try:
                self.mcp_hub.close_all()
            except Exception:
                pass
            self.mcp_hub = None

    def mcp_report(self) -> str:
        """`/mcp` 要看的文本：配置路径 / server 与工具 / 是否已挂出 / 错误 + 配置提示。"""
        path = self._mcp_config_path()
        hub = self.mcp_hub
        enabled = "mcp" in (self.state.get("tools") or [])
        if hub is None:
            return (f"MCP：未配置（{path} 里没有启用的 server）\n"
                    "配置：填 ctf/mcp_servers.yaml（YAML 或 JSON）→ 启动加 --mcp-config <文件> → "
                    "--tools 里含 mcp 才挂出（或 /settings 开 self_tools，让 agent 用 update_tools 加上）")
        tools = hub.tools()
        head = (f"MCP：{path} · {len(hub.servers)} 个 server / {len(tools)} 个工具 · "
                + ("当前工具集已挂 mcp" if enabled else
                   "当前工具集未挂（--tools …,mcp，或 /settings 开 self_tools 后 update_tools 加上）"))
        lines = [head]
        for s in hub.servers:
            names = [t.full_name for t in s.tools]
            lines.append(f"  {s.cfg.name}（{s.cfg.command}）: "
                         + (", ".join(names) if names else "（无工具）"))
        if getattr(hub, "errors", None):
            lines.append("错误：" + "; ".join(hub.errors))
        return "\n".join(lines)

    def on_mcp(self) -> None:
        """stdin {"type":"mcp"}：回一条 status（TUI 直接显示）。"""
        _emit({"kind": "status", "data": {"text": self.mcp_report()}})

    def on_team(self, obj: dict) -> None:
        if not (self.state.get("settings") or {}).get("team"):
            _emit({"kind": "status", "data": {
                "text": "team: 未开启 —— 在 TUI 里 /settings 把 team 打开"}})
            return
        act = str(obj.get("action") or "spawn").strip().lower()
        if act in ("on", "off"):
            on = act == "on"
            self.state["team_mode"] = on
            self._refresh_tools()
            if not on and self.team is not None:
                self.team.cancel_all()
            k = self.state.get("kernel")
            if k is not None and hasattr(k, "set_system_suffix"):
                k.set_system_suffix(TEAM_SYSTEM_RULES if on else "")
            _emit({"kind": "status", "data": {"text":
                ("已进入团队模式：主 agent 会自己分派队友（/team off 退出）" if on
                 else "已退出团队模式")}})
            return
        if act == "cancel":
            n = self.team.cancel_all() if self.team is not None else 0
            _emit({"kind": "status", "data": {"text": f"已停止 {n} 个队友（团队模式保持）"}})
            return
        if act == "status":
            text = self.team.status() if self.team is not None else "team: 未启用"
            _emit({"kind": "status", "data": {"text": text}})
            return
        role = str(obj.get("role") or "").strip()
        task = str(obj.get("task") or "").strip()
        threading.Thread(target=self._team_spawn_bg, args=(role, task),
                         daemon=True).start()

    def _refresh_tools(self) -> None:
        """settings（team / computer_use）或团队模式切换后重算 kernel 工具（不通知 TUI 工具集）。"""
        k = self.state.get("kernel")
        if k is None:
            return
        try:
            self.tool_rt.apply(self.state["tools"], k, notify=False)
        except Exception:
            pass

    def _team_spawn_bg(self, role: str, task: str) -> None:
        _emit({"kind": "status", "data": {"text": f"team[{role}] 已派出：{task[:60]}"}})
        try:
            out = self.team.spawn(role, task)
        except Exception as e:
            out = f"team: {type(e).__name__}: {e}"
        _emit({"kind": "status", "data": {"text": out}})

    # ---------- 事件 / 输入回调
    def forward_event(self, e) -> None:
        kind = getattr(e, "kind", "")
        step = getattr(e, "step", 0)
        data = getattr(e, "data", None)
        if self.state.get("pending_resume") and kind == "done":
            return                      # 被 /resume 切走：旧会话的 done 不往 TUI 发
        if kind == "compacted":
            d = data or {}
            if d.get("ok"):
                text = f"上下文已压缩：{d.get('before')} → {d.get('after')} 条"
            else:
                text = "压缩未生效"
            _emit({"kind": "status", "step": step, "data": {"text": text}})
            return
        _emit({"kind": kind, "step": step, "data": data})

    def _ctf_system(self) -> str:
        """CTF 模式系统提示（仓库既有的 drivers.ctf.system_prompt，与 cici run 同一函数）。"""
        _, specs = self.tool_rt.specs_for(self.state["tools"])
        return system_prompt(self.ws, has_skills=bool(len(self.skill_book)),
                             tools=specs, model=self.model, provider=self.provider,
                             wsl=(os.name == "nt"))

    def _general_system(self) -> str:
        _, specs = self.tool_rt.specs_for(self.state["tools"])
        return general.system_prompt(self.ws, tools=specs, wsl=(os.name == "nt"))

    def on_ctf(self, on: bool) -> None:
        """stdin {"type":"ctf","on":bool}：切换 CTF 模式（CTF 提示词 + CTF 默认工具集）。"""
        on = bool(on)
        self.state["ctf_mode"] = on
        self.state["tools"] = clean_tools(CTF_DEFAULT_TOOLS if on else GENERAL_DEFAULT_TOOLS)
        k = self.state.get("kernel")
        if k is not None:
            if hasattr(k, "set_system"):
                k.set_system(self._ctf_system() if on else self._general_system())
            k.after_dispatch = annotate_tool_result if on else None
        comp = self.state.get("compactor")
        if comp is not None:
            comp.general_chat = not on
        self.tool_rt.apply(self.state["tools"], k, notify=True)
        _emit({"kind": "status", "data": {"text": (
            "已进入 CTF 模式：CTF 提示词 + 工具 py/elf_evidence/skills（/ctf off 退出）" if on
            else "已切回通用模式（files,py）")}})

    def make_kernel(self, sel=None):
        if sel is None:
            sel = self.state["tools"]
        rec = Recorder(self.run_dir / "transcript.jsonl", model=self.model)
        ctf = bool(self.state.get("ctf_mode"))
        k, hooks = assemble.build_kernel(
            llm=self.llm, dispatch=self.tool_rt.dispatch, tools=[],
            system=self._ctf_system() if ctf else self._general_system(),
            recorder=rec, on_event=self.forward_event, inbox=self.inbox, interactive=True,
            opts=assemble.Assemble(model=self.model, ws=self.ws, facts_cwd=str(self.ws),
                                   general_chat=not ctf,
                                   after_dispatch=annotate_tool_result if ctf else None),
        )
        self.state["hooks"] = hooks
        self.state["compactor"] = hooks["compactor"]
        if self.state.get("team_mode") and hasattr(k, "set_system_suffix"):
            k.set_system_suffix(TEAM_SYSTEM_RULES)
        return k, rec

    def on_budget(self, d: dict) -> None:
        for k in ("steps", "cost", "seconds", "tokens"):
            if k in d:
                v = d[k]
                setattr(self.budget, k, None if v in (None, 0) else v)

    def stop_single(self) -> None:
        k = self.state.get("kernel") or self.kernel
        if k is not None:
            try:
                k.request_stop()
            except Exception:
                pass
        if self.team is not None:
            self.team.cancel_all()

    def on_cancel(self) -> None:
        self.state["cancel"].set()
        self.stop_single()

    def on_multi(self, n: int) -> None:
        self.state["multi"] = max(0, int(n or 0))
        if self.state["multi"] >= 2:
            self.stop_single()          # 让当前单 agent 交互回合收尾，转到 multi 循环

    def on_resume(self, tag: str) -> None:
        tag = str(tag or "").strip()
        if not tag:
            return
        self.state["pending_resume"] = tag
        self.state["cancel"].set()      # multi 模式：先停当前 fan-out
        self.stop_single()              # 单 agent：软停当前会话（_await_user 0.5s 内返回）

    def on_setting(self, key: str, on: bool) -> None:
        apply_tools = (self.tool_rt.apply if self.tool_rt is not None
                       else (lambda *_a, **_k: ""))
        handle_setting(self.state, key, on, apply_tools, _emit)
        if key == "team":
            self.state["team_mode"] = bool(on)          # 设置即模式
            self._refresh_tools()
            k = self.state.get("kernel")
            if k is not None and hasattr(k, "set_system_suffix"):
                k.set_system_suffix(TEAM_SYSTEM_RULES if on else "")
            if on:
                _emit({"kind": "status", "data": {"text":
                    "已进入团队模式：主 agent 可调用 team_spawn 自己分派队友（/team off 退出模式）"}})
        elif key == "computer_use":
            self._refresh_tools()
        elif key == "dev":
            policy.set_dev(bool(on))
            self._refresh_tools()
            _emit({"kind": "status", "data": {"text": (
                "开发者模式已开启：文件可越界/读写 .env 密钥、子进程继承完整环境变量（含 key）；谨慎"
                if on else "开发者模式已关闭：权限恢复默认限制")}})

    def on_tools(self, names: list[str]) -> None:
        k = self.state.get("kernel")
        if k is not None and self.tool_rt is not None:
            msg = self.tool_rt.apply(names, k)
            _emit({"kind": "status", "data": {"text": msg}})

    def _set_endpoint_state(self, ref: str) -> None:
        """state 里记当前模型走的端点与展示标签（ready / model_changed 用）。"""
        if not hasattr(self, "env") or self.env is None:
            self.env = providers.load_env()
        ep, label = providers.label_for_ref(ref, self.env)
        self.state["endpoint"] = ep
        self.state["endpoint_label"] = label

    def _model_tag(self, ref: str) -> str:
        """`（relay-A）deepseek-v4-pro` / `（DeepSeek 官方）deepseek-flash`。"""
        _ep, label = providers.label_for_ref(ref, self.env)
        return f"（{label}）{ref.split('/', 1)[-1]}" if label else str(ref)

    def _persist_default_model(self, ref: str) -> None:
        """`/model` 选中的模型落盘为默认（写 CICI_MODEL=<ref>）；只在已有 ctf/.env 时写（不在测试/无配置时凭空造文件）。

        **只有能用（有 key）的模型才写**：不把没配 key 的模型记成默认，
        否则下次启动默认就连到没 key 的平台（MiniMax 那次就是这么来的）。
        """
        try:
            # 路径：envfile.env_path() 被显式指定/打过 patch 就用它；否则跟 runner.ROOT 走
            # （测试 patch runner.ROOT 后不再写到仓库真 .env）
            _default = Path(providers.ROOT) / ".env"
            _ep = Path(envfile.env_path())
            path = _ep if _ep != _default else Path(runner.ROOT) / ".env"
            if not path.is_file() or not ref:
                return
            r = providers.resolve_model(ref, self.env)
            has_key = bool(r.get("api_key")) and not providers.is_placeholder_key(r.get("api_key"))
            if not has_key:
                return
            envfile.write_var("CICI_MODEL", ref, path)
        except Exception:  # noqa: BLE001
            pass

    def on_model(self, name: str) -> None:
        name = str(name or "").strip()
        if not name:
            return
        try:
            r = providers.resolve_model(name, self.env)
        except providers.ProviderError as e:
            _emit({"kind": "status", "data": {"text": f"切换失败：{e}"}})
            return
        prov = r["provider"]
        body_model = r["model"]
        if r.get("endpoint"):
            nkey = r["api_key"]
            nbase = r["base_url"]
        else:
            nkey = providers.key_for(prov, self.env)
            nbase = providers.base_url_for(prov, self.env)
        if not nkey and not providers.is_local_endpoint(nbase):
            _emit({"kind": "status", "data": {
                "text": f"切换失败：{prov} 没有 key（在 /login 里配）"}})
            return
        self.state["model"] = name
        self.model = name
        if self.llm is not None:
            self.llm.model = body_model
        if prov != self.provider or nkey != self.key or (self.llm is not None and getattr(self.llm, "base_url", None) != nbase):
            self.llm = OpenAILLM(
                base_url=nbase, api_key=nkey, model=body_model,
                timeout=300, thinking=providers.thinking_for(prov, body_model),
                reasoning_effort=getattr(self.args, "reasoning_effort", None))
            self.provider = prov
            self.key = nkey
        k = self.state.get("kernel") or self.kernel
        if k is not None:
            assemble.swap_llm(k, self.state.get("hooks"), self.llm, body_model)
        if self.team is not None:
            self.team.model = body_model
            self.team.provider = prov
        self._set_endpoint_state(name)
        self._persist_default_model(name)
        ep, label = providers.label_for_ref(name, self.env)
        _emit({"kind": "model_changed", "data": {
            "model": name, "endpoint": ep, "endpoint_label": label, "provider": prov}})
        _emit({"kind": "status", "data": {"text": f"模型已切换：{self._model_tag(name)}"}})

    # ---------- 开发者模式 provider 工具
    def _mask_key(self, k: str) -> str:
        k = str(k or "")
        return (k[:4] + "****" + k[-4:]) if len(k) > 8 else "****"

    def _reload_llm(self, model: str) -> str | None:
        """按当前 self.env 重建 LLM 并挂到 kernel/compactor（/model 与 provider set 共用）。"""
        try:
            r = providers.resolve_model(model, self.env)
        except providers.ProviderError as e:
            return str(e)
        prov = r["provider"]
        body_model = r["model"]
        if r.get("endpoint"):
            key, base = r["api_key"], r["base_url"]
        else:
            key, base = providers.key_for(prov, self.env), providers.base_url_for(prov, self.env)
        if not key:
            return f"{prov} 没有 key"
        self.llm = OpenAILLM(base_url=base, api_key=key,
                             model=body_model, timeout=300,
                             thinking=providers.thinking_for(prov, body_model),
                             reasoning_effort=getattr(self.args, "reasoning_effort", None))
        self.model, self.provider, self.key = model, prov, key
        self.state["model"] = model
        k = self.state.get("kernel")
        if k is not None:
            assemble.swap_llm(k, self.state.get("hooks"), self.llm, body_model)
        if self.team is not None:
            self.team.model = body_model
            self.team.provider = prov
        return None

    def on_reload_model(self) -> None:
        """重读 .env 后重建当前模型的 LLM（/login 删端点、改 key 后用；当前模型没 key 就切到有 key 的）。"""
        self.env = providers.load_env()
        cur = str(self.state.get("model") or self.model or "").strip()
        try:
            r = providers.resolve_model(cur, self.env)
            ok = bool(r.get("api_key")) and not providers.is_placeholder_key(r.get("api_key"))
        except providers.ProviderError:
            ok = False
        if not ok:
            alt = providers.fallback_model(self.env)
            if not alt:
                _emit({"kind": "status", "data": {"text": "重载失败：现在没有任何配了 key 的模型（/login 配凭据）"}})
                return
            _emit({"kind": "status", "data": {"text": f"「{cur}」已不可用；已改用 {self._model_tag(alt)}"}})
            cur = alt
        err = self._reload_llm(cur)
        if err:
            _emit({"kind": "status", "data": {"text": f"重载失败：{providers.redact(err)}"}})
            return
        self._set_endpoint_state(cur)
        ep, label = providers.label_for_ref(cur, self.env)
        _emit({"kind": "model_changed", "data": {
            "model": cur, "endpoint": ep, "endpoint_label": label, "provider": self.provider}})
        _emit({"kind": "status", "data": {"text": f"模型已重载：{self._model_tag(cur)}"}})

    def on_provider(self, args: dict) -> str:
        act = str((args or {}).get("action") or "").strip().lower()
        base_url = str(args.get("base_url") or "").strip()
        api_key = str(args.get("api_key") or "").strip()
        model = str(args.get("model") or "").strip()
        endpoint = str(args.get("endpoint") or "").strip()
        env = providers.load_env()
        eff_base = base_url or (env.get("CICI_BASE_URL") or "").strip() or providers.base_url_for(
            providers.provider_of(model or providers.parse_model_ref(env.get("CICI_MODEL") or "")[1]
                                  or "deepseek-flash", env), env)
        eff_key = api_key or providers.key_for(
            providers.provider_of(model or providers.parse_model_ref(env.get("CICI_MODEL") or "")[1]
                                  or "deepseek-flash", env), env)

        if act in ("endpoints", "list-endpoints"):
            eps = providers.load_endpoints(env)
            if not eps:
                return ("provider: 还没有自定义端点（provider(action=set, endpoint=<id>, base_url=…, "
                        "api_key=…, model=…) 新增）")
            lines = [f"自定义端点 {len(eps)} 个："]
            for eid, ep in eps.items():
                ms = "、".join(ep["models"][:6]) + ("…" if len(ep["models"]) > 6 else "")
                lines.append(f"- {eid}（{ep['label']}）{ep['base_url']} · key={self._mask_key(ep['api_key'])}"
                             f" · 模型={ms or '（未拉取）'} · last={ep['last_model'] or '-'}")
            lines.append("当前模型：" + str(self.state.get("model") or "-"))
            return "\n".join(lines)

        if act == "delete":
            if not endpoint:
                return "provider: delete 需要 endpoint=<id>（provider(action=endpoints) 查看）"
            eps = providers.load_endpoints(env)
            if endpoint not in eps:
                return f"provider: 未知端点 {endpoint}（已配：{'、'.join(sorted(eps)) or '无'}）"
            eps.pop(endpoint, None)
            providers.save_endpoints(eps)
            notes = [f"已删除端点 {endpoint}"]
            if str(env.get("CICI_DEFAULT_ENDPOINT") or "").strip() == endpoint:
                # 不自动挑下一个（约定：删默认不自动选）
                envfile.remove_var("CICI_DEFAULT_ENDPOINT")
                notes.append("已清 CICI_DEFAULT_ENDPOINT（不自动挑下一个）")
            cur_ref = str(self.state.get("model") or "")
            head, _m = providers.parse_model_ref(cur_ref)
            self.env = providers.load_env()
            if head == endpoint:
                envfile.remove_var("CICI_MODEL")
                notes.append("CICI_MODEL 已清（原模型在被删端点上），请用 /model 另选")
                # 进程内不再留着已删端点的 key/base：切回一个有 key 的模型
                alt = providers.fallback_model(self.env)
                if alt:
                    err = self._reload_llm(alt)
                    if not err:
                        self.state["model"] = alt
                        self.model = alt
                        self._set_endpoint_state(alt)
                        notes.append(f"当前会话已切到 {self._model_tag(alt)}")
            return "provider: " + "；".join(notes)

        if act == "models":
            if endpoint:
                # 指定端点：用 CICI_ENDPOINTS 里它的 base_url / api_key
                eps = providers.load_endpoints(env)
                if endpoint not in eps:
                    return f"provider: 未知端点 {endpoint}（已配：{'、'.join(sorted(eps)) or '无'}）"
                ep = eps[endpoint]
                eff_base = base_url or ep["base_url"]
                eff_key = api_key or ep["api_key"]
            if not eff_key and not providers.is_local_endpoint(eff_base):
                return "provider: 没有 api_key（传 api_key 或先配好 .env）"
            bad = providers.check_endpoint_url(eff_base)
            if bad:
                return f"provider: {bad}"
            try:
                ms = providers.list_models(eff_base, eff_key)
            except Exception as e:
                return f"provider: 拉模型列表失败：{providers.redact(str(e))}"
            head = f"可用模型（{len(ms)} 个，{eff_base}）"
            cur = providers.parse_model_ref(self.model)[1] if self.model else ""
            body = "\n".join(("● " if m == cur else "  ") + m for m in ms[:40])
            more = f"\n… 还有 {len(ms) - 40} 个（用关键词过滤或直接用 id）" if len(ms) > 40 else ""
            return head + "\n" + body + more

        if act == "set":
            if endpoint:
                # 多端点：追加/更新 CICI_ENDPOINTS 里的记录（不覆盖其它端点 / 不碰旧 CICI_BASE_URL）
                if base_url:
                    bad = providers.check_endpoint_url(base_url)
                    if bad:
                        return f"provider: {bad}"
                eps = providers.load_endpoints(env)
                ep = dict(eps.get(endpoint) or {"label": endpoint, "base_url": "", "api_key": "",
                                               "models": [], "last_model": ""})
                if base_url:
                    ep["base_url"] = base_url.rstrip("/")
                if api_key:
                    ep["api_key"] = api_key
                label = str(args.get("label") or "").strip()
                if label:
                    ep["label"] = label
                if not ep["base_url"]:
                    return f"provider: 新端点 {endpoint} 需要 base_url"
                if model:
                    if model not in ep["models"]:
                        ep["models"].append(model)
                    ep["last_model"] = model
                eps[endpoint] = ep
                providers.save_endpoints(eps)
                # 端点只管凭据/模型清单，**不改默认模型**（默认由 /model 决定；#31 职责拆分）
                self.env = providers.load_env()
                ms = ""
                try:
                    got = providers.list_models(ep["base_url"], ep["api_key"])
                    ep["models"] = sorted(set(ep["models"]) | set(got))
                    eps[endpoint] = ep
                    providers.save_endpoints(eps)
                    ms = "；可用模型：" + "、".join(got[:20]) + ("…" if len(got) > 20 else "")
                except Exception as e:
                    ms = f"；拉模型列表失败：{providers.redact(str(e))}"
                if model:
                    ms += f"；已把 {model} 记入该端点模型清单"
                return (f"已保存端点 {endpoint}（{ep['base_url']}）{ms}（默认模型不变；"
                        f"要用它请 /model {endpoint}/{model or '<模型名>'}）")
            if base_url:
                bad = providers.check_endpoint_url(base_url)
                if bad:
                    return f"provider: {bad}"
            if base_url:
                envfile.write_var("CICI_BASE_URL", base_url.rstrip("/"))
            if api_key:
                envfile.write_var("CICI_API_KEY", api_key)
            if model:
                envfile.write_var("CICI_MODEL", model)
            elif base_url:              # 只给 url/key、没给 model：写掉并回模型清单让模型自己选
                envfile.write_var("CICI_MODEL", "")   # 清掉旧模型，避免错连
            self.env = providers.load_env()
            if not model:
                try:
                    ms = providers.list_models(self.env.get("CICI_BASE_URL") or eff_base,
                                               providers.key_for("bailian", self.env)
                                               or self.env.get("CICI_API_KEY", ""))
                except Exception as e:
                    return (f"provider: 已保存 base_url/key，但拉模型列表失败："
                            f"{providers.redact(str(e))}；"
                            "用 provider(action=models) 重试或直接给 model")
                return ("已保存 base_url/key。可用模型：" + "、".join(ms[:30])
                        + ("…" if len(ms) > 30 else "") + "；再用 provider(action=set, model=…) 选定")
            err = self._reload_llm(model)
            if err:
                return f"provider: 已写入 .env，但切换失败：{providers.redact(err)}"
            _emit({"kind": "status", "data": {"text": f"模型已切换：{model}（{self.provider}）"}})
            return (f"已切换：provider={self.provider} · model={model} · base_url={self.llm.base_url}"
                    + (f" · key={self._mask_key(self.key)}" if api_key else "")
                    + "（立即生效，已写入 ctf/.env）")
        return "provider: 未知 action（可选 models / set / delete / endpoints）"

    def take_inbox(self):
        """等一条用户消息/None；期间收到 /resume 优先返回 ("resume", None)。"""
        while True:
            if self.state["pending_resume"]:
                return "resume", None
            try:
                item = self.inbox.get(timeout=0.1)
            except queue.Empty:
                continue
            if self.state["pending_resume"]:
                if item is not None:
                    self.inbox.put(item)     # 留给续跑后的会话
                return "resume", None
            return "item", item

    # ---------- 三个 while 分支
    def finished_interrupted(self) -> int:
        _emit({"kind": "finished", "data": {
            "reason": "interrupted", "steps": 0, "cost": 0.0,
            "answer": None, "usage": {}, "run": self.tag,
        }})
        return 0

    def do_resume(self, state_tag: str) -> int | None:
        if self.kernel is not None:
            try:
                self.kernel.close()
            except Exception:
                pass
            self.kernel = None
            self.rec = None
            self.state["kernel"] = None
        r = workspace._load_resume(state_tag)
        if r is None:
            return None
        self.ws = r["ws"]
        self.model = r["model"] or self.state.get("model") or self.model
        self.state["model"] = self.model
        try:
            _rr = providers.resolve_model(self.model, self.env)
            self.provider = _rr["provider"]
            self.key = ((_rr["api_key"] if _rr.get("endpoint") else None)
                        or providers.key_for(self.provider, self.env) or self.key)
        except providers.ProviderError:
            self.provider = providers.provider_of(self.model, self.env)
            self.key = providers.key_for(self.provider, self.env) or self.key
        if self.team is not None:
            self.team.ws = self.ws
            self.team.model = providers.parse_model_ref(self.model)[1]
            self.team.provider = self.provider
        self._start_mcp(self.ws)
        specs_all, dispatch_all = build(
            self.ws, r["transcript"].parent / "artifacts", tools=ALL_TOOLS,
            skills=self.skill_book if len(self.skill_book) else None,
            mcp=self.mcp_hub, computer_use=True)
        self.specs_all = specs_all
        self.dispatch_all = dispatch_all
        self.tool_rt.specs_all = specs_all
        self.tool_rt.dispatch_all = dispatch_all
        self.llm = OpenAILLM(base_url=providers.base_url_for(self.provider, self.env),
                             api_key=self.key, model=self.model, timeout=300,
                             thinking=providers.thinking_for(self.provider, self.model))
        self.rec = Recorder(r["transcript"], model=self.model,
                            state=r.get("resume_state"))
        _, prompt_specs = self.tool_rt.specs_for(self.state["tools"])
        general_chat = general.is_general_prompt(r["system"])
        self.state["ctf_mode"] = not general_chat
        self.kernel, hooks = assemble.build_kernel(
            llm=self.llm, dispatch=self.tool_rt.dispatch, tools=[],
            system=r["system"] or system_prompt(
                self.ws, r["hint"], model=self.model, provider=self.provider,
                wsl=(os.name == "nt"), tools=prompt_specs),
            recorder=self.rec, on_event=self.forward_event, inbox=self.inbox,
            interactive=True,
            opts=assemble.Assemble(model=self.state.get("model") or self.model, ws=self.ws,
                                   facts_cwd=str(self.ws), general_chat=general_chat,
                                   after_dispatch=None if general_chat else annotate_tool_result),
        )
        self.state["hooks"] = hooks
        self.state["compactor"] = hooks["compactor"]
        self.state["kernel"] = self.kernel
        if self.state.get("team_mode") and hasattr(self.kernel, "set_system_suffix"):
            self.kernel.set_system_suffix(TEAM_SYSTEM_RULES)
        self.tool_rt.apply(self.state["tools"], self.kernel)
        self.single_used = True
        self.before = workspace._snapshot(self.ws)
        _emit({"kind": "status", "data": {
            "text": f"已载入 runs/{state_tag}（{r['n_msgs']} 条历史），继续。"}})
        try:
            result = self.kernel.resume(
                r["transcript"],
                Task(instruction="", success=(general.answer_check(r["expect"])
                                              if general_chat else make_check(r["expect"] or None))),
                resume_state=r.get("resume_state"))
        except Exception as e:
            _emit({"kind": "fatal", "data": {
                "error": f"{type(e).__name__}: {e}"}})
            return 1
        finally:
            self.state["kernel"] = None
            self.kernel.close()
            self.kernel = None
            self.rec = None
        self.instruction = ""
        if self.state["pending_resume"]:
            return None
        if self.state["multi"] >= 2:
            return None
        _emit({"kind": "finished", "data": {
            "reason": result.reason, "steps": result.steps,
            "cost": result.cost, "answer": result.answer,
            "usage": result.usage, "run": state_tag,
            "files": workspace._deliverables(self.ws, self.before),
        }})
        return 0

    def multi_round(self) -> int | None:
        # multi：每条用户消息 = 一次独立 fan-out，无跨轮对话记忆
        if self.kernel is not None and not self.single_used:
            try:
                self.kernel.close()
            except Exception:
                pass
            self.kernel = None
            self.rec = None
            self.state["kernel"] = None
        text = self.instruction or None
        self.instruction = ""
        if text is None:
            kind, text = self.take_inbox()
            if kind == "resume":
                return None
            if text is None:
                return self.finished_interrupted()
        if self.state["pending_resume"]:
            if text:
                self.inbox.put(text)
            return None
        if self.state["multi"] < 2:
            self.instruction = text
            return None
        self.state["cancel"].clear()
        base_tag = f"{self.tag}-m{self.k_multi}"
        res = multi.run_multi(runner.RunSpec(
            challenge_dir=self.ws, instruction=text, expect="", expect_sha256="",
            flag="", model=self.model, tag=base_tag,
            tools=["py", "elf_evidence", "skills"],
            steps=(self.args.steps if (self.args.steps or 0) > 0 else None),
            cost=self.args.cost, seconds=self.args.seconds,
            reasoning_effort=getattr(self.args, "reasoning_effort", None),
            temperature=getattr(self.args, "temperature", None),
            budget_wrapup=True,
        ), n=self.state["multi"], on_event=self.forward_event, stop_flag=self.state["cancel"])
        self.k_multi += 1
        if self.state["pending_resume"]:
            return None
        _emit({"kind": "assistant", "data": {
            "text": str(res["winner_row"].get("answer") or "")}})
        _emit({"kind": "status", "data": {"text": "multi: " + " | ".join(
            f"s{s['i']} {s['reason']} {s['steps']}步 ¥{s['cost']:.4f}"
            for s in res["solvers"])}})
        _emit({"kind": "ask", "data": {"text": ""}})      # 等下一句
        return None

    def run_single(self) -> int | None:
        # 单 agent 交互模式（multi 关闭时与原路径一致）
        if self.kernel is None or self.single_used:
            self.kernel, self.rec = self.make_kernel(self.state["tools"])
            self.single_used = False
            self.state["kernel"] = self.kernel
            self.tool_rt.apply(self.state["tools"], self.kernel)
        self.state["kernel"] = self.kernel  # 等首句期间 cancel / multi / resume 也能软停
        if not self.instruction:
            kind, first = self.take_inbox()
            if kind == "resume":
                return None
            if first is None:
                return self.finished_interrupted()
            self.instruction = first
        if self.state["pending_resume"]:
            if self.instruction:
                self.inbox.put(self.instruction)
                self.instruction = ""
            return None
        if self.state["multi"] >= 2:
            return None                 # 刚切到 multi：这句留给 multi 循环
        self.single_used = True
        try:
            result = self.kernel.run(Task(
                instruction=self.instruction,
                workspace=self.ws,
                success=general.answer_check(self.args.check),
                budget=self.budget,
            ))
        except Exception as e:          # 桥不能把 traceback 甩给前端
            _emit({"kind": "fatal", "data": {"error": f"{type(e).__name__}: {e}"}})
            return 1
        finally:
            self.state["kernel"] = None
            self.kernel.close()
            self.kernel = None
            self.rec = None
        self.instruction = ""
        if self.state["pending_resume"]:
            return None                 # 被 /resume 打断：不 emit finished，直接切
        if self.state["multi"] >= 2:
            return None                 # 被 /multi 切走：不结束会话，进入多 solver
        # 内核自己会 emit done；这里用 finished 带汇总，避免同名冲突
        _emit({"kind": "finished", "data": {
            "reason": result.reason, "steps": result.steps,
            "cost": result.cost, "answer": result.answer,
            "usage": result.usage, "run": self.tag,
            "files": workspace._deliverables(self.ws, self.before),
        }})
        return 0

    def _write_manifest(self) -> None:
        """运行清单（#11/#16）：runs/<tag>/manifest.json —— 模式 / 工具 / 设置 / 预算，便于复现与续跑对齐。"""
        try:
            import json as _json
            import time as _time
            payload = {
                "tag": self.tag, "engine": "cici", "engine_version": cici_version,
                "model": self.state.get("model") or self.model,
                "provider": self.provider,
                "ctf_mode": bool(self.state.get("ctf_mode")),
                "team_mode": bool(self.state.get("team_mode")),
                "multi": int(self.state.get("multi") or 0),
                "tools": list(self.state.get("tools") or []),
                "settings": dict(self.state.get("settings") or {}),
                "workspace": str(self.ws),
                "budget": {"steps": getattr(self.budget, "steps", None),
                           "cost": getattr(self.budget, "cost", None),
                           "seconds": getattr(self.budget, "seconds", None)},
                "created_at": _time.time(),
            }
            if self.run_dir is not None:
                (self.run_dir / "manifest.json").write_text(
                    _json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    # ---------- 主循环
    def run(self) -> int:
        self.kernel, self.rec = self.make_kernel(self.initial_sel)
        self._write_manifest()
        self.state["kernel"] = self.kernel
        # 初始工具集随 ready 下发（不先发 tools 事件，避免把 TUI 本地保存的工具集冲掉）
        self.tool_rt.apply(self.initial_sel, self.kernel, notify=False)
        self.single_used = False
        _emit({"kind": "ready", "run": self.tag, "workspace": str(self.ws),
               "model": self.state["model"],
               "endpoint": self.state.get("endpoint"),
               "endpoint_label": self.state.get("endpoint_label"),
               "models": providers.model_catalog(self.env),
               "engine": "cici",
               "engine_version": cici_version,
               "settings": dict(self.state["settings"]), "tools": list(self.state["tools"]),
               "ctf_mode": bool(self.state.get("ctf_mode")),
               "transcript": str(self.run_dir / "transcript.jsonl")})
        threading.Thread(target=protocol._stdin_reader,
                         args=(self.inbox, self.on_cancel, self.on_budget,
                               self.on_multi, self.on_resume, self.on_setting,
                               self.on_tools, self.on_model, self.on_mcp,
                               self.on_team, self.on_ctf, self.on_reload_model),
                         daemon=True).start()
        self.before = workspace._snapshot(self.ws)
        self.instruction = (self.args.task or "").strip()
        self.k_multi = 0
        try:
            while True:
                if self.state["pending_resume"]:
                    tag = self.state["pending_resume"]
                    self.state["pending_resume"] = None
                    rc = self.do_resume(tag)
                    if rc is not None:
                        return rc
                    continue
                if self.state["multi"] >= 2:
                    rc = self.multi_round()
                    if rc is not None:
                        return rc
                    continue
                rc = self.run_single()
                if rc is not None:
                    return rc
        finally:
            if self.kernel is not None:
                try:
                    self.kernel.close()
                except Exception:
                    pass
            if self.team is not None:
                self.team.stop_all()
            policy.set_dev(False)
            cleanup = getattr(self.dispatch_all, "cleanup", None)
            if cleanup is not None:
                try:
                    cleanup()
                except Exception:
                    pass
            self._stop_mcp()


def bridge(args) -> int:
    s = Session(args)
    return s.run() if s.prepare() else 1
