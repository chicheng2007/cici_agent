"""bridge 工具层：工具开关过滤 / update_tools / save_skill / setting。"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .. import runner
from ...skills import MAX_BODY
from . import protocol
_ORIG_EMIT = protocol._emit


def _emit(obj: dict) -> None:
    # 兼容测试 patch bridge_mod._emit / session._emit / workspace._emit / protocol._emit
    pkg = sys.modules.get(__package__)
    pkg_fn = getattr(pkg, "_emit", None) if pkg is not None else None
    if pkg_fn is not None and pkg_fn is not _ORIG_EMIT:
        pkg_fn(obj)
        return
    protocol._emit(obj)


ALL_TOOLS = ["files", "py", "elf_evidence", "disasm", "http", "pty", "skills", "mcp"]
#: CTF 模式默认工具（v0.52.3 之前的 TUI 默认；`/ctf` 打开时用）
CTF_DEFAULT_TOOLS = "py,elf_evidence,skills"
#: 通用模式默认工具（v0.52.3 起）
GENERAL_DEFAULT_TOOLS = "files,py"
TOOL_NAMES = {
    "files": {"read_file", "write_file", "list_dir"},
    "pty": {"session"},
    "skills": {"skill"},
    "py": {"py"},
    "elf_evidence": {"elf_evidence"},
    "disasm": {"disasm"},
    "http": {"http"},
}
SPEC_UPDATE_TOOLS = {"type": "function", "function": {
    "name": "update_tools",
    "description": "给自己增/减本会话可用的工具（能力）：传入新的工具开关列表，会替换当前列表。"
                   "可选：" + ", ".join(ALL_TOOLS) + "；exec 永远在。",
    "parameters": {"type": "object",
                   "properties": {"tools": {"type": "array", "items": {"type": "string"}}},
                   "required": ["tools"]}}}


SPEC_SAVE_SKILL = {"type": "function", "function": {
    "name": "save_skill",
    "description": "给自己新增/覆盖一条技能（写入 ~/.cici/skills/<name>.md，立即生效并留给以后的会话）。",
    "parameters": {"type": "object", "required": ["name", "body"],
                   "properties": {"name": {"type": "string"},
                                  "when": {"type": "string"},
                                  "tags": {"type": "array", "items": {"type": "string"}},
                                  "body": {"type": "string"}}}}}

SPEC_TEAM_SPAWN = {"type": "function", "function": {
    "name": "team_spawn",
    "description": "【团队模式】你是队长，默认主动使用本工具把子任务分派给队友，不必等用户开口："
                   "任务开头可派 recon 侦察；独立子问题派 crypto / reverse / web / pwn；"
                   "给出最终结论前派 verify 独立复核（重跑脚本 / 复算 / 比对判据）。"
                   "同步等队友跑完，结论直接作为本次工具结果返回。"
                   "角色：recon（侦察）/ crypto / reverse / web / pwn / verify。"
                   "队友共享当前工作区与黑板 .cici-team/board.md；队友不能再分派。",
    "parameters": {"type": "object", "required": ["role", "task"],
                   "properties": {"role": {"type": "string"},
                                  "task": {"type": "string"},
                                  "steps": {"type": "integer"}}}}}

SPEC_TEAM_STATUS = {"type": "function", "function": {
    "name": "team_status",
    "description": "查看已分派过的队友（角色 / 状态 / 步数 / 花费 / 摘要）。",
    "parameters": {"type": "object", "properties": {}}}}

TEAM_SYSTEM_RULES = (
    "【团队模式】你是 CTF 小队的队长，有 6 个可调用队友，用 team_spawn(role, task[, steps]) 分派："
    "recon（侦察：看目录/读题面/判题型）、crypto、reverse、web、pwn、verify（独立复核结论）。\n"
    "团队模式规则（必须遵守）：\n"
    "1) 用户每给一个新任务，第一步就 team_spawn 合适角色的队友（用户点名要 N 个 agent 时就起 N 个，"
    "可一步并行多个 team_spawn）；\n"
    "2) 分派后你自己也继续推进，不要空等；\n"
    "3) 给出最终答案前，必须 team_spawn(verify, …) 独立复核；\n"
    "4) 队友结论以工具结果返回，最终由你汇总；team_status 可查看队友。\n"
    "5) 别回答“没有开 agent 的能力”——team_spawn 就在你的工具列表里。")

SPEC_PROVIDER = {"type": "function", "function": {
    "name": "provider",
    "description": "配置模型供应商（仅开发者模式挂出）。"
                   "action=models：拉取某端点可用模型列表（用传入 base_url/api_key，缺省用当前配置）；"
                   "action=set：写入 ctf/.env —— 给了 endpoint 就写入/更新 CICI_ENDPOINTS 里那条端点"
                   "（可带 label 自定义显示名、model 记入该端点模型清单，**不改默认模型**）；"
                   "没给 endpoint 就写旧的 CICI_BASE_URL / CICI_API_KEY / CICI_MODEL 并立即切换当前会话模型；"
                   "action=delete：配 endpoint 删除该端点（无 key 回显；给了 api_key 时返回里只回显 sk-****后4位）。",
    "parameters": {"type": "object", "required": ["action"],
                   "properties": {"action": {"type": "string"},
                                  "endpoint": {"type": "string"},
                                  "label": {"type": "string"},
                                  "base_url": {"type": "string"},
                                  "api_key": {"type": "string"},
                                  "model": {"type": "string"}}}}}


def _clean_tools(sel) -> list[str]:
    if isinstance(sel, str):
        sel = sel.split(",")
    out: list[str] = []
    try:
        for x in (sel or []):
            n = str(x).strip()
            if n in ALL_TOOLS and n not in out:
                out.append(n)
    except TypeError:
        return []
    return out


class _ToolRuntime:
    """工具开关的唯一入口：按当前选择过滤全量 specs，维护 kernel.tools/tool_names 与 state。"""

    def __init__(self, specs_all, dispatch_all, state: dict, emit=None,
                 skill_book=None, skill_dir=None):
        self.specs_all = specs_all or []
        self.dispatch_all = dispatch_all
        self.state = state
        self.emit = emit or _emit
        self.skill_book = skill_book
        self.skill_dir = skill_dir

    def specs_for(self, sel):
        clean = _clean_tools(sel)
        names = {"exec"}
        for n in clean:
            names |= TOOL_NAMES.get(n, set())
        want_mcp = "mcp" in clean
        specs = []
        for s in self.specs_all:
            fn = str((s.get("function") or {}).get("name") or "")
            if fn in names or (want_mcp and fn.startswith("mcp__")):
                specs.append(s)
        if self.state.get("settings", {}).get("self_tools"):
            specs = specs + [SPEC_UPDATE_TOOLS]
            if "skills" in clean:
                specs = specs + [SPEC_SAVE_SKILL]
        if self.state.get("team_mode") and self.state.get("settings", {}).get("team"):
            specs = specs + [SPEC_TEAM_SPAWN, SPEC_TEAM_STATUS]
        if self.state.get("settings", {}).get("computer_use"):
            win_specs = [s for s in self.specs_all
                         if (s.get("function") or {}).get("name") == "window"]
            if win_specs:
                specs = specs + win_specs[:1]
        if self.state.get("settings", {}).get("dev"):
            specs = specs + [SPEC_PROVIDER]
        return clean, specs

    def apply(self, sel, kernel, notify: bool = True) -> str:
        clean, specs = self.specs_for(sel)
        if kernel is not None:
            tools_list = getattr(kernel, "tools", None)
            if isinstance(tools_list, list):
                tools_list[:] = specs
            else:
                kernel.tools = specs
            kernel.tool_names = {(s.get("function") or {}).get("name") for s in specs}
        self.state["tools"] = clean
        if notify:
            self.emit({"kind": "tools", "data": {"tools": clean}})
        return ("工具已切换：exec" + (", " + ", ".join(clean) if clean else "")
                + f"（{len(specs)} 个）")

    def dispatch(self, name, args):
        if name == "provider":
            return self._provider(args)
        if name in ("team_spawn", "team_status"):
            tm = self.state.get("team")
            if tm is None:
                return "team: 团队未就绪"
            if name == "team_status":
                return tm.status()
            a = args or {}
            return tm.spawn(a.get("role"), a.get("task"), a.get("steps"))
        if name == "save_skill":
            return self._save_skill(args)
        if name == "update_tools":
            want = (args or {}).get("tools")
            if not isinstance(want, list) or not all(isinstance(x, str) for x in want):
                return "update_tools: tools 必须是字符串数组（会替换当前工具列表）"
            k = self.state.get("kernel")
            if k is None:
                return "update_tools: 当前会话未就绪"
            msg = self.apply(want, k)
            self.emit({"kind": "status", "data": {"text": msg}})
            return msg
        return self.dispatch_all(name, args)

    def _provider(self, args) -> str:
        fn = self.state.get("provider_fn")
        if fn is None:
            return "provider: 开发者模式未就绪"
        try:
            return str(fn(args if isinstance(args, dict) else {}))
        except Exception as e:
            return f"provider: {type(e).__name__}: {e}"

    def _save_skill(self, args) -> str:
        args = args if isinstance(args, dict) else {}
        name = str(args.get("name") or "").strip()
        body = args.get("body")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name):
            return "save_skill: name 必须匹配 ^[A-Za-z0-9_-]{1,40}$（不能含路径分隔符）"
        if not isinstance(body, str) or not body.strip():
            return "save_skill: body 不能为空"
        if len(body.encode("utf-8")) > MAX_BODY:
            return f"save_skill: body 超过 {MAX_BODY // 1024}KB 上限"
        when = args.get("when")
        when = " ".join(str(when).splitlines()).strip() if when else ""
        raw_tags = args.get("tags")
        if isinstance(raw_tags, str):
            raw_tags = re.split(r"[,，]", raw_tags)
        tags: list[str] = []
        if isinstance(raw_tags, (list, tuple)):
            for t in raw_tags:
                t2 = " ".join(str(t).splitlines()).strip()
                if t2:
                    tags.append(t2)
        base = Path(self.skill_dir) if self.skill_dir else runner.user_skills_dir()
        lines = ["---", f"name: {name}"]
        if when:
            lines.append(f"when: {when}")
        if tags:
            lines.append("tags: " + ", ".join(tags))
        lines.append("---")
        text = "\n".join(lines) + "\n" + body.strip() + "\n"
        try:
            base.mkdir(parents=True, exist_ok=True)
            path = base / f"{name}.md"
            tmp = base / f".{name}.md.tmp"
            try:
                tmp.write_text(text, encoding="utf-8")
                os.replace(tmp, path)
            finally:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    pass
        except OSError as e:
            return f"save_skill: 写入失败：{type(e).__name__}: {e}"
        if self.skill_book is not None:
            try:
                self.skill_book.reload()
            except Exception:
                pass
        return f"已保存并生效：{path}（用 skill({name}) 可读）"


def _handle_setting(state: dict, key: str, on: bool, apply_tools, emit=None) -> bool:
    if key not in ("self_tools", "team", "computer_use", "dev"):
        return False                     # 未知键忽略（向前兼容）
    state.setdefault("settings", {})[key] = bool(on)
    if key in ("team", "computer_use", "dev"):
        if emit is not None:
            emit({"kind": "status", "data": {"text": f"{key} = {'开' if on else '关'}"}})
        return True
    # ---- 以下原 self_tools 逻辑不变 ----
    k = state.get("kernel")
    if k is not None:
        msg = apply_tools(state["tools"], k)
        if emit is not None:
            emit({"kind": "status", "data": {
                "text": f"{key} = {'开' if on else '关'} · {msg}"}})
    return True


# 非下划线别名（新代码/测试可直接用；旧名照旧保留）
ToolRuntime = _ToolRuntime
clean_tools = _clean_tools
handle_setting = _handle_setting
