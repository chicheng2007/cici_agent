"""列出 ctf/runs/ 下可续跑的 run（TUI /resume 选择菜单用，纯函数）。"""
from __future__ import annotations

import json
import os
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
    if limit is not None:
        limit = max(0, int(limit))
        if not limit:
            return []

    # 目录时间决定顺序。先排目录，再按需检查文件，避免为每个旧会话打开 JSON。
    candidates: list[tuple[float, str]] = []
    try:
        with os.scandir(rd) as entries:
            for entry in entries:
                try:
                    if entry.is_dir():
                        candidates.append((entry.stat().st_mtime, entry.name))
                except OSError:
                    continue
    except OSError:
        return []

    candidates.sort(reverse=True)
    out = []
    for mtime, name in candidates:
        d = rd / name
        tp = d / "transcript.jsonl"
        sp = d / "summary.json"
        summary: dict = {}
        try:
            if sp.is_file():
                try:
                    raw = json.loads(sp.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        summary = raw
                except (OSError, ValueError):
                    pass
            elif not tp.is_file():
                continue
        except OSError:
            continue
        model = summary.get("model") or _transcript_model(tp)
        out.append({
            "tag": name,
            "when": time.strftime("%m-%d %H:%M", time.localtime(mtime)),
            "model": str(model) if model else None,
            "challenge": summary.get("challenge"),
            "reason": summary.get("reason"),
            "steps": summary.get("steps"),
            "cost": summary.get("cost"),
        })
        if limit is not None and len(out) >= limit:
            break
    return out
