"""只读扫描所有 Cici 产物：ctf/runs、cici_lite/runs、cici_sandbox/output + 统计。

所有读取都走白名单：tag 必须是不含路径分隔符的目录/文件名，文件必须出现在该 run 的
白名单列表里（../、绝对路径一律拒绝）。
"""
from __future__ import annotations

import fnmatch
import json
import os
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CTF_DIR = ROOT / "ctf"
LITE_DIR = ROOT / "cici_lite"
SANDBOX_DIR = ROOT / "cici_sandbox"

KINDS = ("ctf", "lite", "sandbox")
_CTF_STATIC_FILES = ("summary.json", "transcript.jsonl", "writeup.md")
_CTF_GLOBS = ("multi-*.json", "team-*.json")
_MAX_READ_BYTES = 8 * 1024 * 1024


def _runs_dir(kind: str) -> Path:
    if kind == "ctf":
        return CTF_DIR / "runs"
    if kind == "lite":
        return LITE_DIR / "runs"
    if kind == "sandbox":
        return SANDBOX_DIR / "output"
    raise ValueError(f"未知 kind: {kind}")


def valid_tag(tag: Any) -> bool:
    tag = str(tag or "")
    if not tag or tag in (".", ".."):
        return False
    if "/" in tag or "\\" in tag or "\x00" in tag:
        return False
    if os.path.isabs(tag) or Path(tag).name != tag:
        return False
    return not tag.startswith("..")


def _safe_tag(tag: Any) -> str:
    tag = str(tag or "").strip()
    if not valid_tag(tag):
        raise ValueError("非法 tag")
    return tag


def _transcript_model(path: Path) -> str | None:
    """从 transcript.jsonl 第一行（或最早带 model 的行）里取 model。"""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if not isinstance(obj, dict):
                    continue
                if obj.get("model"):
                    return str(obj["model"])
                meta = obj.get("meta")
                if isinstance(meta, dict) and meta.get("model"):
                    return str(meta["model"])
    except OSError:
        pass
    return None


def _lite_model(path: Path) -> str | None:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(obj, dict) and obj.get("model"):
                    return str(obj["model"])
    except OSError:
        pass
    return None


def _ctf_files(tag_dir: Path) -> list[str]:
    files: list[str] = []
    for name in _CTF_STATIC_FILES:
        if (tag_dir / name).is_file():
            files.append(name)
    try:
        names = sorted(p.name for p in tag_dir.iterdir() if p.is_file())
    except OSError:
        names = []
    for name in names:
        if name in files:
            continue
        if any(fnmatch.fnmatch(name, pat) for pat in _CTF_GLOBS):
            files.append(name)
    return files


def _sandbox_files(run_dir: Path) -> list[str]:
    out: list[str] = []
    try:
        for base, dirs, files in os.walk(run_dir, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            rel_base = Path(base).relative_to(run_dir)
            for name in sorted(files):
                if name.startswith("."):
                    continue
                p = Path(base) / name
                try:
                    if p.is_symlink() or not p.is_file():
                        continue
                except OSError:
                    continue
                rel = (rel_base / name).as_posix()
                out.append(rel)
    except OSError:
        pass
    return out


def list_runs(kind: str | None = None, *, limit: int | None = None) -> list[dict]:
    """统一列表：[{kind, tag, mtime, ok, reason, steps, cost, model, challenge, files}]。"""
    kinds = [kind] if kind else list(KINDS)
    out: list[dict] = []
    for k in kinds:
        if k not in KINDS:
            raise ValueError(f"未知 kind: {k}")
        if k == "ctf":
            out.extend(_list_ctf())
        elif k == "lite":
            out.extend(_list_lite())
        else:
            out.extend(_list_sandbox())
    out.sort(key=lambda row: row.get("mtime") or 0, reverse=True)
    if limit is not None and limit >= 0:
        out = out[:limit]
    return out


def _list_ctf() -> list[dict]:
    base = _runs_dir("ctf")
    rows: list[dict] = []
    try:
        entries = list(os.scandir(base))
    except OSError:
        return rows
    for entry in entries:
        try:
            if not entry.is_dir():
                continue
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        tag = entry.name
        if tag.startswith("."):
            continue
        d = Path(entry.path)
        summary: dict = {}
        reasoning = None
        sp = d / "summary.json"
        tp = d / "transcript.jsonl"
        try:
            if sp.is_file():
                raw = json.loads(sp.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    summary = raw
        except (OSError, ValueError):
            summary = {}
        if not summary and not tp.is_file():
            continue
        if not summary:
            reasoning = _transcript_model(tp)
        model = summary.get("model") or reasoning
        files = _ctf_files(d)
        rows.append({
            "kind": "ctf",
            "tag": tag,
            "mtime": mtime,
            "ok": summary.get("ok"),
            "reason": summary.get("reason"),
            "steps": summary.get("steps"),
            "cost": summary.get("cost"),
            "model": str(model) if model else None,
            "challenge": summary.get("challenge"),
            "files": files,
        })
    return rows


def _list_lite() -> list[dict]:
    base = _runs_dir("lite")
    rows: list[dict] = []
    try:
        entries = list(os.scandir(base))
    except OSError:
        return rows
    for entry in entries:
        try:
            if not entry.is_file() or not entry.name.endswith(".jsonl"):
                continue
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        p = Path(entry.path)
        rows.append({
            "kind": "lite",
            "tag": p.stem,
            "mtime": mtime,
            "ok": None,
            "reason": None,
            "steps": None,
            "cost": None,
            "model": _lite_model(p),
            "challenge": None,
            "files": [p.name],
        })
    rows.sort(key=lambda r: r.get("mtime") or 0, reverse=True)
    return rows


def _list_sandbox() -> list[dict]:
    base = _runs_dir("sandbox")
    rows: list[dict] = []
    try:
        entries = list(os.scandir(base))
    except OSError:
        return rows
    for entry in entries:
        try:
            if not entry.is_dir():
                continue
            if entry.name.startswith("."):
                continue
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        d = Path(entry.path)
        rows.append({
            "kind": "sandbox",
            "tag": entry.name,
            "mtime": mtime,
            "ok": None,
            "reason": None,
            "steps": None,
            "cost": None,
            "model": None,
            "challenge": None,
            "files": _sandbox_files(d),
        })
    return rows


# ---------- 白名单文件读写 ----------
def list_files(kind: str, tag: str) -> list[str]:
    if kind not in KINDS:
        raise ValueError(f"未知 kind: {kind}")
    tag = _safe_tag(tag)
    base = _runs_dir(kind)
    if kind == "ctf":
        d = base / tag
        if not d.is_dir():
            raise FileNotFoundError(tag)
        return _ctf_files(d)
    if kind == "lite":
        name = tag if tag.endswith(".jsonl") else tag + ".jsonl"
        p = base / name
        if not p.is_file():
            raise FileNotFoundError(tag)
        return [name]
    d = base / tag
    if not d.is_dir():
        raise FileNotFoundError(tag)
    return _sandbox_files(d)


def _read_text(path: Path, tail: int | None = None) -> str:
    with path.open("rb") as fh:
        data = fh.read(_MAX_READ_BYTES)
    text = data.decode("utf-8", "replace")
    if tail is not None and tail > 0:
        lines = text.splitlines(keepends=True)
        return "".join(lines[-int(tail):])
    return text


def read_file(kind: str, tag: str, name: str, tail: int | None = None) -> str:
    if kind not in KINDS:
        raise ValueError(f"未知 kind: {kind}")
    tag = _safe_tag(tag)
    if not name or "\x00" in str(name):
        raise ValueError("非法文件名")
    name = str(name)
    allowed = list_files(kind, tag)
    if name not in allowed:
        raise FileNotFoundError(name)
    base = _runs_dir(kind)
    if kind == "lite":
        path = base / name
    else:
        path = base / tag / name
    # 额外防线：解析后的路径必须在对应根目录内
    try:
        resolved = path.resolve()
        root = (base if kind == "lite" else base / tag).resolve()
        resolved.relative_to(root)
    except (OSError, ValueError):
        raise FileNotFoundError(name)
    if not resolved.is_file():
        raise FileNotFoundError(name)
    return _read_text(resolved, tail=tail)


# ---------- 统计 ----------
def _bucket() -> dict:
    return {"runs": 0, "ok": 0, "cost": 0.0, "steps": 0}


def _add(bucket: dict, row: dict, *, ok: bool, cost: float, steps: int) -> None:
    bucket["runs"] += 1
    if ok:
        bucket["ok"] += 1
    bucket["cost"] = round(bucket["cost"] + cost, 6)
    bucket["steps"] += steps


def stats(kind: str | None = None, by: str | None = None) -> dict:
    """聚合所有 Cici 产物（ctf/runs + cici_lite/runs + cici_sandbox/output）。

    返回：
      runs / ok_rate / total_cost / steps_total   —— ctf 口径（向后兼容旧字段）
      runs_total                                  —— 所有 kind 合计
      by_kind   {"ctf": {runs,ok,cost,steps}, "lite": {...}, "sandbox": {...}}
      by_model  {model: {runs,ok,cost,steps}}
      by_challenge {challenge: {runs,ok,cost,steps}}
      by_day    {"YYYY-MM-DD": {runs,ok,cost,steps}}
      kind / by                                  —— 回显过滤参数
    `kind` 只统计某一 kind；`by` 仅回显（CLI 用来提示按什么分组）。
    """
    if kind is not None and kind not in KINDS:
        raise ValueError(f"未知 kind: {kind}")
    rows = list_runs(kind)
    by_kind: dict[str, dict] = {k: _bucket() for k in KINDS}
    by_model: dict[str, dict] = {}
    by_challenge: dict[str, dict] = {}
    by_day: dict[str, dict] = {}
    ctf_ok = 0
    ctf_runs = 0
    ctf_cost = 0.0
    ctf_steps = 0
    for row in rows:
        k = str(row.get("kind") or "")
        okv = row.get("ok")
        ok = bool(okv) if okv is not None else False
        try:
            cost = float(row.get("cost") or 0.0)
        except (TypeError, ValueError):
            cost = 0.0
        try:
            steps = int(row.get("steps") or 0)
        except (TypeError, ValueError):
            steps = 0
        _add(by_kind.setdefault(k, _bucket()), row, ok=ok, cost=cost, steps=steps)
        model = str(row.get("model") or "unknown")
        challenge = str(row.get("challenge") or row.get("tag") or "unknown")
        _add(by_model.setdefault(model, _bucket()), row, ok=ok, cost=cost, steps=steps)
        _add(by_challenge.setdefault(challenge, _bucket()), row, ok=ok, cost=cost, steps=steps)
        try:
            day = time.strftime("%Y-%m-%d", time.localtime(float(row.get("mtime") or 0)))
        except (ValueError, OSError, TypeError):
            day = "unknown"
        _add(by_day.setdefault(day, _bucket()), row, ok=ok, cost=cost, steps=steps)
        if k == "ctf":
            ctf_runs += 1
            ctf_cost += cost
            ctf_steps += steps
            if ok:
                ctf_ok += 1
    out = {
        "runs": ctf_runs,
        "ok": ctf_ok,
        "ok_rate": round(ctf_ok / ctf_runs, 4) if ctf_runs else 0.0,
        "total_cost": round(ctf_cost, 6),
        "steps_total": ctf_steps,
        "runs_total": len(rows),
        "by_kind": {k: v for k, v in by_kind.items() if v["runs"]},
        "by_model": by_model,
        "by_challenge": by_challenge,
        "by_day": dict(sorted(by_day.items())),
        "kind": kind,
        "by": by,
    }
    return out
