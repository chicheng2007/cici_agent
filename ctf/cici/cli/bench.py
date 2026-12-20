"""回归基准：用固定题集测 agent 能力有没有退化。

不是性能测试——测的是「同一批题、同样的模型，步数/成本/成功率变了没有」。

    cici bench challenges --baseline profile/bench_baseline.json
    cici bench challenges --baseline ... --only misc5,misc9 --repeats 1
    cici bench challenges --save          # 用本次结果更新基线

基线从现有 `runs/` 汇总生成，格式见 `collect_from_runs`。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import config, runner

BASELINE_DEFAULT = runner.ROOT.parent / "tests" / "ctf" / "profile" / "bench_baseline.json"

#: 判定退化的阈值
STEP_WARN = 0.5       # 步数增加 >50%
COST_WARN = 0.5       # 成本增加 >50%


@dataclass
class BenchRow:
    challenge: str
    model: str
    hint: str
    base_steps: float | None = None
    base_cost: float | None = None
    base_ok: float | None = None
    now_steps: float = 0.0
    now_cost: float = 0.0
    now_ok: float = 0.0
    n: int = 0
    error: str | None = None

    @property
    def ok_regressed(self) -> bool:
        return (self.base_ok or 0) > 0.5 and self.now_ok < 0.5

    @property
    def steps_regressed(self) -> bool:
        if not self.base_steps:
            return False
        return self.now_steps > self.base_steps * (1 + STEP_WARN)

    @property
    def cost_regressed(self) -> bool:
        if not self.base_cost:
            return False
        return self.now_cost > self.base_cost * (1 + COST_WARN)

    @property
    def regressed(self) -> bool:
        return self.ok_regressed or self.steps_regressed or self.cost_regressed

    @property
    def improved(self) -> bool:
        if self.now_ok > 0.5 and (self.base_ok or 0) < 0.5:
            return True
        if self.base_steps and self.now_steps < self.base_steps * 0.7 and self.now_ok > 0.5:
            return True
        return False


# ---------------------------------------------------------------- 基线
def collect_from_runs(runs_dir: Path | None = None) -> dict:
    """从历史 runs/*/summary.json 汇总基线。

    按 (challenge, model, hint) 分组，取步数/成本均值与成功率。
    """
    runs_dir = runs_dir or (runner.ROOT / "runs")
    groups: dict[tuple[str, str, str], list[tuple[float, dict]]] = {}
    for d in sorted(runs_dir.iterdir()):
        f = d / "summary.json"
        if not d.is_dir() or not f.exists():
            continue
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        mtime = f.stat().st_mtime
        ch = Path(str(s.get("challenge") or "").rstrip("/")).name
        model = s.get("model")
        hint = s.get("hint_name") or ("A" if not s.get("hint") else "?")
        if not ch or not model:
            continue
        groups.setdefault((ch, model, hint), []).append((mtime, s))

    out: dict = {}
    recent = 3  # 只取每组最近 N 次：配置变了（比如开了脱困）旧数据不该再拉平均
    for (ch, model, hint), pairs in groups.items():
        rows = [s for _, s in sorted(pairs, key=lambda x: x[0])[-recent:]]
        steps = [r.get("steps") or 0 for r in rows]
        costs = [r.get("cost") or 0.0 for r in rows]
        expect = rows[0].get("expect")
        ok = sum(1 for r in rows if _is_ok(r, expect))
        out.setdefault(ch, {}).setdefault(model, {})[hint] = {
            "steps": round(sum(steps) / len(steps), 2),
            "cost": round(sum(costs) / len(costs), 4),
            "ok_rate": round(ok / len(rows), 2),
            "n": len(rows),
        }
    return out


def _is_ok(summary: dict, expect: str | None = None) -> bool:
    """成功判定：拿到真 flag 才算。reason=answer 但交出假 flag 不算。

    越界找过答案（读题目目录 / 隔壁 run / /proc）的 run 一律不算成功——
    本地沙箱没有进程隔离，这是唯一诚实的口径。
    """
    if summary.get("suspicious"):
        return False
    flag = summary.get("flag")
    if expect:
        return bool(flag) and flag == expect
    return summary.get("reason") in ("answer", "success")


def load_baseline(path: Path | str = BASELINE_DEFAULT) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def save_baseline(data: dict, path: Path | str = BASELINE_DEFAULT) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return p


def merge_rows_into_baseline(baseline: dict, rows: list[BenchRow]) -> dict:
    """把本次跑出的组合并进基线，其余组（如未跑的模型/档）原样保留。"""
    data = json.loads(json.dumps(baseline or {}))
    for r in rows:
        if r.error or not r.n:
            continue
        data.setdefault(r.challenge, {}).setdefault(r.model, {})[r.hint] = {
            "steps": r.now_steps,
            "cost": r.now_cost,
            "ok_rate": r.now_ok,
            "n": r.n,
        }
    return data


# ---------------------------------------------------------------- 跑 + 比
def bench(
    challenges_root: Path | str,
    baseline: dict,
    *,
    only: list[str] | None = None,
    models: list[str] | None = None,
    hints: list[str] | None = None,
    repeats: int = 1,
    tag_prefix: str = "bench",
    quiet: bool = True,
) -> list[BenchRow]:
    root = Path(challenges_root)
    dirs = sorted(d for d in root.iterdir() if d.is_dir() and (d / "challenge.yaml").exists())
    if only:
        want = {x.strip() for x in only}
        dirs = [d for d in dirs if d.name in want]

    rows: list[BenchRow] = []
    for d in dirs:
        ch = config.load(d)
        base_for_ch = baseline.get(ch.name, {})
        use_models = models or list(base_for_ch) or ch.models
        for model in use_models:
            hints_src = base_for_ch.get(model) or {k: None for k in ch.hints}
            hint_names = list(hints) if hints else list(hints_src)
            hint_names = [h for h in hint_names if h in ch.hints]
            if not hint_names:
                hint_names = list(hints_src)
            for hint_name in hint_names:
                hint_text = ch.hints.get(hint_name)
                steps: list[int] = []
                costs: list[float] = []
                oks = 0
                err = None
                for i in range(max(repeats, 1)):
                    tag = f"{tag_prefix}-{ch.name}-{model}-{hint_name}" + (f"-r{i}" if repeats > 1 else "")
                    try:
                        s = runner.run_once(runner.RunSpec(
                            pty=ch.pty, secret_files=ch.secret_files, expect_sha256=ch.expect_sha256, flag=ch.flag,
                            challenge_dir=ch.path, expect=ch.expect, model=model,
                            hint=hint_text, hint_name=hint_name, tag=tag,
                            hints_library=ch.hint_library, hint_budget=ch.hint_budget,
                            escape_hint=ch.escape_hint, escape_skill=ch.escape_skill,
                            escape_after=ch.escape_after,
                            stagnation_threshold=ch.stagnation_threshold,
                            stagnation_window=ch.stagnation_window,
                            thinking_hint=ch.thinking_hint,
                            repeat_block_after=ch.repeat_block_after,
                            budget_wrapup=ch.budget_wrapup,
                            tools=ch.tools,
                            steps=ch.budget.steps, cost=ch.budget.cost,
                            seconds=ch.budget.seconds,
                        ), on_event=None)
                    except runner.RunnerError as e:
                        err = str(e)
                        break
                    steps.append(s.get("steps") or 0)
                    costs.append(s.get("cost") or 0.0)
                    oks += 1 if _is_ok(s, ch.expect) else 0

                b = (base_for_ch.get(model) or {}).get(hint_name) or {}
                row = BenchRow(
                    challenge=ch.name, model=model, hint=hint_name,
                    base_steps=b.get("steps"), base_cost=b.get("cost"), base_ok=b.get("ok_rate"),
                    now_steps=round(sum(steps) / len(steps), 2) if steps else 0.0,
                    now_cost=round(sum(costs) / len(costs), 4) if costs else 0.0,
                    now_ok=round(oks / len(steps), 2) if steps else 0.0,
                    n=len(steps), error=err,
                )
                rows.append(row)
                if not quiet:
                    print(f"  {ch.name}/{model}/{hint_name}: 步 {row.now_steps} "
                          f"cost {row.now_cost:.4f} ok {row.now_ok}")
    return rows


def format_bench(rows: list[BenchRow]) -> str:
    if not rows:
        return "(没有可跑的题)"
    head = (f"{'题':8} {'模型':16} {'档':3} {'步数 基线→现在':>18} "
            f"{'cost 基线→现在':>20} {'成功':>6} 判定")
    lines = [head, "-" * len(head)]
    for r in rows:
        if r.error:
            lines.append(f"{r.challenge:8} {str(r.model)[:16]:16} {r.hint:3} "
                         f"{'—':>18} {'—':>20} {'—':>6} 错误: {r.error[:40]}")
            continue
        bs = "—" if r.base_steps is None else f"{r.base_steps:g}"
        bc = "—" if r.base_cost is None else f"{r.base_cost:.4f}"
        step_s = f"{bs}→{r.now_steps:g}"
        cost_s = f"{bc}→{r.now_cost:.4f}"
        verdict = "✓" if r.improved else ("✗ 退化" if r.regressed else "")
        lines.append(f"{r.challenge:8} {str(r.model)[:16]:16} {r.hint:3} "
                     f"{step_s:>18} {cost_s:>20} "
                     f"{r.base_ok if r.base_ok is not None else '—'}→{r.now_ok:<4} {verdict}")
    return "\n".join(lines)


def summary_line(rows: list[BenchRow]) -> str:
    bad = [r for r in rows if r.regressed]
    good = [r for r in rows if r.improved]
    return f"共 {len(rows)} 组：改善 {len(good)}、退化 {len(bad)}、其余持平"
