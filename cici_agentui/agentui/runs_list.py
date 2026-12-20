"""列出 ctf/runs/ 下可续跑的 run（TUI /resume 选择菜单用，纯函数）。"""
from __future__ import annotations

import json
import time
from pathlib import Path


def _transcript_model(tp: Path) -> str | None:
    """从 transcript.jsonl 第一行（或最早带 model 的行）里取 model。"""
    try:
        with tp.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except (json.JSONDecodeError, ValueError):
                    continue
                if not isinstance(obj, dict):
                    continue
                m = obj.get("model")
                if m:
                    return str(m)
                meta = obj.get("meta")
                if isinstance(meta, dict) and meta.get("model"):
                    return str(meta["model"])
    except OSError:
        pass
    return None


def list_runs(runs_dir: Path, limit: int = 15) -> list[dict]:
    """列 runs/<tag>（有 transcript.jsonl 或 summary.json 的目录），按 mtime 倒序取前 limit。

    返回 [{tag, when("12-20 15:44"), model, challenge, reason, steps, cost}]；
    summary.json 缺失（bridge 会话）时 reason/steps/cost 为 None、model 从 transcript 里取。
    """
    rd = Path(runs_dir)
    if not rd.is_dir():
        return []
    found: list[tuple[float, str, dict]] = []
    try:
        children = list(rd.iterdir())
    except OSError:
        return []
    for d in children:
        try:
            if not d.is_dir():
                continue
            tp = d / "transcript.jsonl"
            sp = d / "summary.json"
            has_tp, has_sp = tp.exists(), sp.exists()
            if not (has_tp or has_sp):
                continue
            mtime = d.stat().st_mtime
        except OSError:
            continue
        summary: dict = {}
        if has_sp:
            try:
                raw = json.loads(sp.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    summary = raw
            except (OSError, json.JSONDecodeError):
                summary = {}
        model = summary.get("model") or (_transcript_model(tp) if has_tp else None) or None
        row = {
            "tag": d.name,
            "when": time.strftime("%m-%d %H:%M", time.localtime(mtime)),
            "model": str(model) if model else None,
            "challenge": summary.get("challenge"),
            "reason": summary.get("reason") if has_sp else None,
            "steps": summary.get("steps") if has_sp else None,
            "cost": summary.get("cost") if has_sp else None,
            "_mtime": mtime,
        }
        found.append((mtime, d.name, row))
    found.sort(key=lambda x: (x[0], x[1]), reverse=True)
    if limit is not None:
        found = found[:max(0, int(limit))]
    out = []
    for _, _, row in found:
        row = dict(row)
        row.pop("_mtime", None)
        out.append(row)
    return out
