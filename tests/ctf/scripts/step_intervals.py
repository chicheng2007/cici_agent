#!/usr/bin/env python3
"""从历史 JSONL 里算每步间隔（不用重跑，不烧钱）。

    python3 scripts/step_intervals.py            # 全部 runs/
    python3 scripts/step_intervals.py runs/xxx   # 单个

判定 §5.2 前缀缓存假设的是 **max** 间隔，不是 avg：
avg 31 s 可能是「24 步 5 s + 1 步 500 s」，那一步的缓存全冷。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "ctf"
TTL_DOC = 180  # DeepSeek 常见 TTL 下限（秒），只作提示线


def intervals_of(run_dir: Path) -> dict | None:
    p = run_dir / "transcript.jsonl"
    if not p.exists():
        return None
    first_t: dict[int, float] = {}
    done_t: float | None = None
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        step = row.get("step") or 0
        t = row.get("t")
        if not isinstance(t, (int, float)):
            continue
        if row.get("kind") == "done":
            done_t = max(done_t or 0.0, float(t))
        if step:
            if step not in first_t:
                first_t[step] = float(t)
    times = [first_t[k] for k in sorted(first_t)]
    # 最后一步的耗时常常最长（爆破/编译），必须用 done 的时间封口，否则整个尾巴被漏掉
    if done_t and (not times or done_t > times[-1]):
        times.append(done_t)
    if len(times) < 2:
        return None
    iv = [round(b - a, 2) for a, b in zip(times, times[1:])]
    return {
        "run": run_dir.name,
        "steps": len(times),
        "avg": round(sum(iv) / len(iv), 2),
        "max": max(iv),
        "over_60": sum(1 for x in iv if x > 60),
        "over_180": sum(1 for x in iv if x > TTL_DOC),
        "total": round(times[-1] - times[0], 1),
    }


def main() -> None:
    base = ROOT / "runs"
    targets = ([Path(a) for a in sys.argv[1:]] if len(sys.argv) > 1
               else sorted(p for p in base.iterdir() if p.is_dir()))
    rows = [r for r in (intervals_of(t) for t in targets) if r]
    if not rows:
        print("没有可分析的 run（需要 transcript.jsonl 里带 t 字段）")
        return

    print(f"{'run':34} {'步':>3} {'总时长':>8} {'avg':>7} {'max':>8} {'>60s':>5} {'>180s':>6}")
    for r in rows:
        print(f"{r['run']:34} {r['steps']:>3} {r['total']:>7}s {r['avg']:>6}s {r['max']:>7}s "
              f"{r['over_60']:>5} {r['over_180']:>6}")

    worst = max(rows, key=lambda x: x["max"])
    print(f"\n最大单步间隔：{worst['max']}s（{worst['run']}）")
    if worst["max"] >= TTL_DOC:
        print(f"  ⚠ 已超过 {TTL_DOC}s，该步之后的前缀缓存大概率已过期")


if __name__ == "__main__":
    main()
