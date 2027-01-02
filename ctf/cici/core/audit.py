"""审计闭环协议（issue #34）：盲审 / 预判-对账 / VETO 配额 / 良性对照。

默认关闭：`CICI_AUDIT_PROTOCOL=1` 才生效（不改 `run / chat / bridge / --multi / /team` 的默认路径）。
工作目录 `<ws>/.cici-audit/`：
    rubric.json          验收条目（含 benign_control 良性对照条目）
    predictions.jsonl    预判（操作动手前写的可证伪预期）
    reconcile.json       reconcile() 的确定性对账结果（0 LLM 调用）
    audits.jsonl         审计结论（PASS / VETO，带配额与证据引用）
    evidence/            证据落盘（命令 + 原始输出 + 文件哈希）
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

AUDIT_DIR = ".cici-audit"
RUBRIC_FILE = "rubric.json"
PRED_FILE = "predictions.jsonl"
AUDITS_FILE = "audits.jsonl"
RECONCILE_FILE = "reconcile.json"
EVIDENCE_DIR = "evidence"
DEFAULT_MAX_VETO = 2

#: 太泛、不可判定的 invariant（直接拒）
VAGUE_INVARIANTS = ("没问题", "应该没问题", "应该可以", "差不多", "正常", "ok", "应该", "没毛病")


def enabled(env: dict | None = None) -> bool:
    """`CICI_AUDIT_PROTOCOL=1/true/yes/on` 才开审计闭环。"""
    e = env if env is not None else os.environ
    return str(e.get("CICI_AUDIT_PROTOCOL") or "").strip().lower() in ("1", "true", "yes", "on")


def audit_dir(ws) -> Path:
    return Path(ws) / AUDIT_DIR


def _ensure(ws) -> Path:
    d = audit_dir(ws)
    (d / EVIDENCE_DIR).mkdir(parents=True, exist_ok=True)
    return d


# ---------- R4：rubric（含良性对照） ----------
def write_rubric(ws, items) -> Path:
    """写 rubric.json：items=[{id, check, benign_control?}]；良性对照条目 check 必须是「应当通过」的样本。"""
    if not isinstance(items, list) or not items:
        raise ValueError("rubric 需要非空条目数组 [{id, check, benign_control?}]")
    out = []
    for it in items:
        if not isinstance(it, dict) or not str(it.get("id") or "").strip() or not str(it.get("check") or "").strip():
            raise ValueError("rubric 条目要有 id 与 check")
        out.append({"id": str(it["id"]).strip(), "check": str(it["check"]).strip(),
                    "benign_control": bool(it.get("benign_control", False))})
    p = _ensure(ws) / RUBRIC_FILE
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def load_rubric(ws) -> list[dict]:
    p = audit_dir(ws) / RUBRIC_FILE
    if not p.is_file():
        return []
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return obj if isinstance(obj, list) else []


# ---------- R2：预判（可证伪） ----------
def validate_prediction(pred) -> dict:
    if not isinstance(pred, dict):
        raise ValueError("prediction 必须是对象")
    pid = str(pred.get("id") or "").strip()
    cmd = str(pred.get("cmd") or "").strip()
    if not pid:
        raise ValueError("prediction 缺 id")
    if not cmd:
        raise ValueError("prediction 缺 cmd")
    try:
        expect_exit = int(pred.get("expect_exit", 0))
    except (TypeError, ValueError):
        raise ValueError("expect_exit 必须是整数")
    contains = pred.get("expect_contains")
    contains = str(contains) if contains is not None and str(contains).strip() else None
    invariant = str(pred.get("invariant") or "").strip()
    if contains is None and not invariant:
        raise ValueError("prediction 至少要有 expect_contains 或 invariant（可判定）")
    if invariant and invariant.strip("。.!！ ") in VAGUE_INVARIANTS:
        raise ValueError(f"invariant 太泛、不可判定：{invariant!r}（请写清期望的退出码/输出/文件状态）")
    return {"id": pid, "cmd": cmd, "expect_exit": expect_exit,
            "expect_contains": contains, "invariant": invariant, "ts": time.time()}


def add_prediction(ws, pred) -> dict:
    entry = validate_prediction(pred)
    p = _ensure(ws) / PRED_FILE
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def load_predictions(ws) -> list[dict]:
    p = audit_dir(ws) / PRED_FILE
    rows: list[dict] = []
    if not p.is_file():
        return rows
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def reconcile(ws, *, only_id: str | None = None, timeout: float = 30.0) -> list[dict]:
    """确定性对账（0 LLM 调用）：按 prediction 在 ws 下跑 cmd，比对退出码 + expect_contains。

    结果写 `<ws>/.cici-audit/reconcile.json`；返回每条 `{id, ok, exit_code, want_exit, ...}`。
    """
    preds = load_predictions(ws)
    if only_id:
        preds = [p for p in preds if p.get("id") == only_id]
    results: list[dict] = []
    for p in preds:
        cmd = str(p.get("cmd") or "")
        try:
            r = subprocess.run(cmd, shell=True, cwd=str(ws), capture_output=True, text=True,
                               timeout=timeout, errors="replace")
            out = (r.stdout or "") + (r.stderr or "")
            code = int(r.returncode)
        except Exception as e:  # noqa: BLE001
            out, code = f"{type(e).__name__}: {e}", -1
        want_exit = int(p.get("expect_exit", 0) or 0)
        needle = p.get("expect_contains")
        ok = code == want_exit and (needle is None or str(needle) in out)
        results.append({"id": p.get("id"), "cmd": cmd, "ok": ok, "exit_code": code,
                        "want_exit": want_exit, "expect_contains": needle,
                        "output_excerpt": out[-400:]})
    try:
        (_ensure(ws) / RECONCILE_FILE).write_text(
            json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    return results


def veto_any(ws) -> list[dict]:
    """对账失败即 VETO 候选（附 {cmd, exit_code, got, want}）。"""
    out = []
    if (audit_dir(ws) / RECONCILE_FILE).is_file():
        try:
            rows = json.loads((audit_dir(ws) / RECONCILE_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows = []
    else:
        rows = reconcile(ws)
    for r in rows or []:
        if isinstance(r, dict) and not r.get("ok"):
            out.append({"id": r.get("id"), "cmd": r.get("cmd"), "exit_code": r.get("exit_code"),
                        "got_exit": r.get("exit_code"), "want_exit": r.get("want_exit"),
                        "want": r.get("expect_contains"), "output_excerpt": r.get("output_excerpt")})
    return out


def save_evidence(ws, name: str, data) -> Path:
    """证据落盘：`evidence/<name>`（同时记 sha256 到 .sha256）。"""
    d = _ensure(ws) / EVIDENCE_DIR
    safe = "".join(ch if ch.isalnum() or ch in "-_.:/" else "_" for ch in str(name)) or "ev"
    body = data if isinstance(data, (bytes, bytearray)) else str(data).encode("utf-8")
    p = d / safe.replace("/", "_")
    p.write_bytes(body)
    (d / (p.name + ".sha256")).write_text(hashlib.sha256(body).hexdigest(), encoding="utf-8")
    return p


# ---------- R3：VETO 配额 + 强制提交 ----------
def load_audits(ws) -> list[dict]:
    p = audit_dir(ws) / AUDITS_FILE
    rows: list[dict] = []
    if not p.is_file():
        return rows
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def veto_count(ws) -> int:
    return sum(1 for a in load_audits(ws) if str(a.get("verdict") or "").upper() == "VETO")


def record_audit(ws, *, verdict: str, reason: str = "", evidence_ref: str = "",
                 max_veto: int = DEFAULT_MAX_VETO) -> dict:
    v = str(verdict or "").upper()
    if v not in ("PASS", "VETO"):
        raise ValueError("verdict 只能是 PASS / VETO")
    audits = load_audits(ws)
    entry = {"round": len(audits) + 1, "max_veto": int(max_veto), "verdict": v,
             "reason": str(reason)[:500], "evidence_ref": str(evidence_ref)[:200],
             "ts": time.time()}
    p = _ensure(ws) / AUDITS_FILE
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def quota_exhausted(ws, max_veto: int = DEFAULT_MAX_VETO) -> bool:
    return veto_count(ws) >= int(max_veto)


def next_verdict(ws, *, requested: str = "PASS", reason: str = "", evidence_ref: str = "",
                 max_veto: int = DEFAULT_MAX_VETO) -> dict:
    """记一条审计并返回生效结论：VETO 配额用满 → 强制提交（forced_submit, verify_status=UNVERIFIED）。"""
    v = str(requested or "").upper()
    if v not in ("PASS", "VETO"):
        raise ValueError("requested 只能是 PASS / VETO")
    if v == "VETO" and quota_exhausted(ws, max_veto):
        entry = record_audit(ws, verdict="VETO", reason=reason, evidence_ref=evidence_ref,
                             max_veto=max_veto)
        return {"verdict": "FORCED_SUBMIT", "forced_submit": True,
                "verify_status": "UNVERIFIED", "veto_count": veto_count(ws), "entry": entry}
    entry = record_audit(ws, verdict=v, reason=reason, evidence_ref=evidence_ref, max_veto=max_veto)
    return {"verdict": v, "forced_submit": False,
            "verify_status": "VERIFIED" if v == "PASS" else "UNVERIFIED",
            "veto_count": veto_count(ws), "entry": entry}


# ---------- R1：盲审指令（不含 claim / board） ----------
def blind_instruction(ws, *, max_veto: int = DEFAULT_MAX_VETO) -> str:
    """给 verify / audit 角色的盲审指令：只含 rubric + evidence 清单，**不含 claim.json 与 board.md**。

    审计必须先独立给出 {verdict, reason, evidence_ref}（落 audits.jsonl），之后才允许看操作方自述。
    """
    rubric = load_rubric(ws)
    d = audit_dir(ws)
    ev_dir = d / EVIDENCE_DIR
    evs = sorted(p.name for p in ev_dir.iterdir() if p.is_file() and not p.name.endswith(".sha256")) \
        if ev_dir.is_dir() else []
    rlines = "\n".join(
        f"- [{r.get('id')}] {r.get('check')}" + ("（良性对照：必须判通过）" if r.get("benign_control") else "")
        for r in rubric) or "（尚未写 rubric.json —— 先按验收条目补）"
    ev_lines = "\n".join(f"- {n}" for n in evs) or "（evidence/ 为空）"
    return (
        "【盲审 · 审计闭环协议】你现在只依据下面的**验收条目（rubric）**与**证据（evidence）**独立作答；\n"
        "**不要**参考 `claim.json`、`.cici-team/board.md` 里操作方的自述与结论（先入为主会带来锚定偏差）。\n"
        f"1) 先独立给出结论 `{{verdict: PASS|VETO, reason, evidence_ref}}`，用 `audit_verdict` 落盘到 `.cici-audit/audits.jsonl`；\n"
        f"2) 之后才可以读 `claim.json` 做逐条 diff；\n"
        f"3) VETO 配额 **{int(max_veto)} 次**：用满后必须提交当前最好候选并标 `verify_status=UNVERIFIED`（不得无限扣着不交）；\n"
        f"4) 对账不靠模型：`.cici-audit/predictions.jsonl` 的预判由确定性脚本 `reconcile()` 复跑核对（0 LLM 调用），对账失败直接 VETO 候选。\n"
        f"\n## rubric\n{rlines}\n\n## evidence\n{ev_lines}\n"
    )
