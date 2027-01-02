"""智能体团队：TUI `/team` 派出的队友（独立 kernel、共享 workspace 与黑板）。

队友 = 独立 kernel（自己的 transcript / 预算 / 上下文），共享 ws（文件互通），
黑板 ws/.cici-team/board.md；工具集取当前会话选择（get_tools()），不挂 team 自身（无递归）。
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from ..core import Budget, Recorder, Task
from .. import providers
from . import annotate_tool_result, assemble
from .ctf import system_prompt

TEAM_ROLES = {
    "recon":   "你是侦察员：先 file / strings / 读 README 与附件，判断题型与入口，结论写进共享黑板。6 步内收工。",
    "crypto":  "你是密码方向队友：RSA / 异或 / 分组密码 / 编码链。先读共享黑板再动手。",
    "reverse": "你是逆向方向队友：静态分析优先（disasm 工具），必要时模拟执行。",
    "web":     "你是 Web 方向队友：http 工具（cookie 跨调用保留）+ 源码审计。",
    "pwn":     "你是 Pwn 方向队友：用 session(PTY) 交互、写 exp。",
    "verify":  "你是验证员：独立复核候选 flag —— 重跑脚本 / 复算 / 比对判据；只给结论 + 证据，不猜。",
}
BOARD_REL = ".cici-team/board.md"


class TeamManager:
    """会话级：成员表 + 在跑句柄；spawn 同步跑完一个队友并返回摘要文本。"""

    def __init__(self, *, ws: Path | str, tag: str, model: str, provider: str,
                 llm_factory: Callable[[], Any],
                 get_tools: Callable[[], tuple[list[dict], Callable[[str, dict], str]]],
                 on_event: Callable[[dict], None] | None = None,
                 recorder_dir: Path | None = None,
                 max_members: int | None = None,
                 default_steps: int = 12) -> None:
        self.ws = Path(ws)
        self.tag = tag
        self.model = model
        self.provider = provider
        self.llm_factory = llm_factory
        self.get_tools = get_tools
        self.on_event = on_event
        self.recorder_dir = Path(recorder_dir) if recorder_dir else self.ws.parent
        try:
            env_max = int(os.environ.get("CICI_TEAM_MAX") or 0)
        except ValueError:
            env_max = 0
        base_max = 8 if max_members is None else int(max_members)
        self.max_members = max(0, env_max or base_max)
        self.default_steps = max(1, int(default_steps))
        self.members: list[dict] = []
        self._kernels: dict[int, Any] = {}
        self._lock = threading.Lock()
        self._closed = False

    # ---- 内部
    @staticmethod
    def speaker(i: int, role: str) -> str:
        return f"{role}#{i}"

    def _emit_evt(self, kind: str, **data) -> None:
        if self.on_event is not None:
            try:
                self.on_event({"kind": kind, "data": data})
            except Exception:
                pass

    def _forward(self, i: int, role: str, e) -> None:
        kind = getattr(e, "kind", "")
        data = getattr(e, "data", None) or {}
        if kind == "tool_start":
            self._emit_evt("tool", name=data.get("name") or "?",
                           brief=data.get("brief") or "",
                           speaker=self.speaker(i, role))

    def spawn(self, role: str, task: str, steps: int | None = None) -> str:
        role = str(role or "").strip().lower()
        task = str(task or "").strip()
        if role not in TEAM_ROLES:
            msg = f"team: 未知角色 {role or '(空)'}；可用：" + "/".join(TEAM_ROLES)
            self._emit_evt("status", text=msg)
            return msg
        if not task:
            msg = "team: 任务不能为空（/team <角色> <任务>）"
            self._emit_evt("status", text=msg)
            return msg
        with self._lock:
            msg = ""
            if self._closed:
                msg = "team: 团队已关闭"
            elif len(self.members) >= self.max_members:
                msg = f"team: 已达上限 {self.max_members} 个队友（/team status 看结果）"
            else:
                i = len(self.members)
                entry = {"i": i, "role": role, "task": task[:200], "reason": "running",
                         "steps": 0, "cost": 0.0, "answer": None}
                self.members.append(entry)
        if msg:
            self._emit_evt("status", text=msg)
            return msg
        specs, dispatch = self.get_tools()
        sys_msg = (system_prompt(self.ws, tools=specs, model=self.model,
                                 provider=self.provider, wsl=False)
                   + "\n\n" + TEAM_ROLES[role])
        instr = (f"【团队任务】{task}\n"
                 f"【共享黑板】{self.ws / BOARD_REL} —— 先读它（没有就先建）；"
                 "有确定发现/结论就追加一行（角色 + 结论）。\n"
                 "【汇报】结束时 3 行内说清：结论 / 证据 / 未解决。")
        # 审计闭环协议（#34，CICI_AUDIT_PROTOCOL=1 才生效）：verify 角色盲审 ——
        # 只给 rubric + evidence 清单，不给操作方的 task/claim/黑板内容（防锚定偏差）。
        if role == "verify":
            try:
                from ..core import audit as _audit
                if _audit.enabled():
                    instr = _audit.blind_instruction(self.ws)
            except Exception:  # noqa: BLE001
                pass
        rec_path = self.recorder_dir / f"{self.tag}-t{i}" / "transcript.jsonl"
        try:
            rec_path.parent.mkdir(parents=True, exist_ok=True)
            rec = Recorder(rec_path, model=self.model)
            k, _h = assemble.build_kernel(
                llm=self.llm_factory(), dispatch=dispatch, tools=specs,
                system=sys_msg, recorder=rec, interactive=False,
                on_event=lambda e: self._forward(i, role, e),
                opts=assemble.Assemble(model=self.model, ws=self.ws,
                                       facts_cwd=str(self.ws),
                                       after_dispatch=annotate_tool_result))
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            with self._lock:
                entry.update(reason="error", answer=err)
            msg = f"【{role}#{i}】error: {err[:400]}"
            self._emit_evt("status", text=msg)
            return msg
        with self._lock:
            self._kernels[i] = k
        price = providers.MODEL_PRICES.get(self.model, providers.FALLBACK_PRICE)
        try:
            res = k.run(Task(instruction=instr, workspace=self.ws, success=None,
                             budget=Budget(steps=max(1, int(steps or self.default_steps)),
                                           **price)))
        except Exception as e:
            res = None
            err = f"{type(e).__name__}: {e}"
        finally:
            try:
                k.close()
            except Exception:
                pass
            with self._lock:
                self._kernels.pop(i, None)
        if res is None:
            with self._lock:
                entry.update(reason="error", answer=err)
            msg = f"【{role}#{i}】error: {err[:400]}"
            self._emit_evt("status", text=msg)
            return msg
        text = str(res.answer or res.error or "").strip()
        with self._lock:
            entry.update(reason=res.reason, steps=res.steps,
                         cost=float(res.cost or 0.0), answer=text[:800])
        self._dump()
        spk = self.speaker(i, role)
        if text:
            self._emit_evt("assistant", text=text[:4000], speaker=spk)
        self._emit_evt("status",
                       text=f"team[{spk}] 收工：{res.reason} · {res.steps}步 · ¥{res.cost:.4f}")
        return (f"【{role}#{i}】{res.reason} · {res.steps}步 · ¥{res.cost:.4f}\n"
                f"{text[:1200]}")[:2000]

    def status(self) -> str:
        with self._lock:
            rows = list(self.members)
        if not rows:
            return ("还没有队友。用法：/team <角色> <任务>（或 /team on 进群聊模式）；角色："
                    + "/".join(TEAM_ROLES) + f"；黑板 {BOARD_REL}")
        lines = [f"团队（{len(rows)}/{self.max_members}）· 黑板 {BOARD_REL}"]
        for r in rows:
            ans = str(r.get("answer") or "").replace("\n", " ")[:80]
            lines.append(f"  #{r['i']} {r['role']} · {r['reason']} · {r['steps']}步 · "
                         f"¥{r['cost']:.4f} · {r['task'][:40]}" + (f" → {ans}" if ans else ""))
        return "\n".join(lines)

    def cancel_all(self) -> int:
        """软停所有在跑队友（队伍还能继续用）；返回被停的数量。"""
        with self._lock:
            ks = list(self._kernels.values())
        for k in ks:
            try:
                k.request_stop()
            except Exception:
                pass
        return len(ks)

    def stop_all(self) -> None:
        """会话结束：停 + 关闭，之后 spawn 返回「团队已关闭」。"""
        self.cancel_all()
        with self._lock:
            self._closed = True

    def _dump(self) -> None:
        try:
            out = self.recorder_dir / f"{self.tag}-team.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps({"tag": self.tag, "members": self.members},
                                      ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass
