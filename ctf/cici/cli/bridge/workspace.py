"""bridge 工作区快照 / 交付物 / 续跑记录读取。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .. import runner
from ...core import load_state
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


def _snapshot(ws: Path) -> dict[str, float]:
    """工作区里的普通文件 -> mtime。用来判断这次改了什么。"""
    out: dict[str, float] = {}
    try:
        for p in ws.iterdir():
            if p.is_file() and not p.name.startswith("."):
                try:
                    out[p.name] = p.stat().st_mtime
                except OSError:
                    pass
    except OSError:
        pass
    return out


def _deliverables(ws: Path, before: dict[str, float]) -> list[dict]:
    """这次新增或改过的文件。按大小倒序，最多 20 个。"""
    after = _snapshot(ws)
    changed = []
    for name, mtime in after.items():
        if before.get(name) == mtime:
            continue
        try:
            size = (ws / name).stat().st_size
        except OSError:
            continue
        changed.append({"name": name, "path": str(ws / name), "size": size,
                        "created": name not in before})
    changed.sort(key=lambda x: (-x["size"], x["name"]))
    return changed[:20]


def _load_resume(tag: str):
    """读 runs/<tag>：返回 {ws, transcript, model, system, expect, hint, n_msgs} 或 None（并 emit fatal）。"""
    rd_ = runner.ROOT / "runs" / tag
    tp = rd_ / "transcript.jsonl"
    if not tp.exists():
        _emit({"kind": "fatal", "data": {"error": f"没有 runs/{tag}/transcript.jsonl"}})
        return None
    summary_path = rd_ / "summary.json"
    try:
        summary = (json.loads(summary_path.read_text(encoding="utf-8"))
                   if summary_path.exists() else {})
    except (OSError, json.JSONDecodeError):
        summary = {}
    try:
        st = load_state(tp, include_internal=True)
    except Exception as e:
        _emit({"kind": "fatal",
               "data": {"error": f"读取 runs/{tag}/transcript.jsonl 失败：{type(e).__name__}: {e}"}})
        return None
    msgs, meta = st["messages"], st["meta"]
    if not msgs:
        _emit({"kind": "fatal", "data": {"error": f"runs/{tag}/transcript.jsonl 没有消息"}})
        return None
    ws = rd_ / "workspace" if (rd_ / "workspace").exists() else Path(summary.get("workdir") or rd_)
    model = summary.get("model") or meta.get("model") or None
    # 老 transcript 首条是 system → 原样复用（chat 会话没有 summary/hint 也能保真）
    system = (msgs[0].get("content")
              if msgs[0].get("role") == "system" else None)
    return {"ws": ws, "transcript": tp, "model": model, "system": system,
            "expect": summary.get("expect") or "", "hint": summary.get("hint"),
            "resume_state": st, "n_msgs": len(msgs)}
