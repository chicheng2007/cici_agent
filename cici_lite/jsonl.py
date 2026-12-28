"""JSONL over stdio（`cici_lite --jsonl`）：给外部驱动器（编辑器 / 控制台 / 脚本）当被管子进程用。

stdin 每行一个 JSON 对象：
    {"type":"user","text":"..."}                       发起一轮
    {"type":"cancel"}                                  软停当前轮
    {"type":"budget","steps":N,"cost":C,"seconds":S}   改本轮预算（None 键忽略）
    {"type":"exit"} 或 EOF                             退出
stdout 每行一个 JSON 对象（与 ctf bridge 事件同形：kind + data）：
    {"kind":"ready","data":{engine,engine_version,model,workspace,transcript}}
    {"kind":"user","data":{"text":...}}                收到用户消息（回显事件）
    {"kind":"<kernel event>","data":{...,"step":N}}    内核事件（tool_start/assistant/tool_end/...）
    {"kind":"finished","data":{reason,answer,steps,cost,usage}}   一轮结束
    {"kind":"fatal","data":{"error":...}}              本轮异常（不退出进程）
进程退出由驱动方（hub 适配器）补 done / process-exit 事件。
"""
from __future__ import annotations

import json
import sys
import threading

from . import __version__
from .events import Event


def emit(obj: dict, out) -> None:
    out.write(json.dumps(obj, ensure_ascii=False) + "\n")
    out.flush()


def kernel_event_to_msg(event: Event) -> dict:
    data = dict(event.data or {})
    data.setdefault("step", event.step)
    return {"kind": event.kind, "data": data}


def run_jsonl(chat, stdin=None, stdout=None) -> int:
    """在 chat 上跑 JSONL 循环，直到 stdin EOF 或收到 exit。返回进程退出码。"""
    stdin = stdin if stdin is not None else sys.stdin
    stdout = stdout if stdout is not None else sys.stdout
    lock = threading.Lock()

    def on_event(event: Event) -> None:
        with lock:
            emit(kernel_event_to_msg(event), stdout)

    chat.on_event = on_event
    transcript = str(chat.transcript) if chat.transcript else None
    emit({"kind": "ready", "data": {
        "engine": "cici_lite", "engine_version": __version__,
        "model": chat.model, "workspace": str(chat.ws), "transcript": transcript,
    }}, stdout)

    for raw in stdin:
        line = (raw or "").strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(cmd, dict):
            continue
        kind = str(cmd.get("type") or "").strip().lower()
        if kind in ("exit", "quit"):
            break
        if kind == "cancel":
            try:
                chat.kernel.request_stop()
            except Exception:
                pass
            continue
        if kind == "budget":
            budget = chat.budget
            try:
                if cmd.get("steps") is not None:
                    budget.steps = max(0, int(cmd["steps"]))
                if cmd.get("cost") is not None:
                    budget.cost = float(cmd["cost"])
                if cmd.get("seconds") is not None:
                    budget.seconds = float(cmd["seconds"])
            except (TypeError, ValueError):
                pass
            continue
        if kind == "user":
            text = str(cmd.get("text") or "").strip()
            if not text:
                continue
            with lock:
                emit({"kind": "user", "data": {"text": text}}, stdout)
            try:
                result = chat.ask(text)
            except Exception as exc:  # noqa: BLE001
                with lock:
                    emit({"kind": "fatal",
                          "data": {"error": f"{type(exc).__name__}: {exc}"}}, stdout)
                continue
            with lock:
                emit({"kind": "finished", "data": {
                    "reason": result.reason,
                    "answer": result.answer,
                    "steps": result.steps,
                    "cost": result.cost,
                    "usage": dict(result.usage or {}),
                }}, stdout)
    return 0
