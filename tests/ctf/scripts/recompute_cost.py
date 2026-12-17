#!/usr/bin/env python3
"""用**真实价目**重算历史 run 的成本（不改 summary，只输出对比表）。

    python3 scripts/recompute_cost.py

为什么需要：早期实跑用 DeepSeek 价（2 / 0.04 / 8）给自己的模型折算，
qwen4-max 实际是 10 / 2 / 30（输入 / 缓存命中 / 输出，元每百万 token），
之前的成本数字偏低了 4~5 倍。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "ctf"

# 元 / 百万 token：(输入未命中, 缓存命中, 输出)
PRICES = {
    "deepseek-flash": (2.0, 0.04, 8.0),
    "deepseek-v4-pro": (9.0, 0.30, 27.0),
    "qwen4-max": (10.0, 2.0, 30.0),
    "glm-5.4": (10.0, 2.0, 30.0),   # 未核实，仅用于对比
}
FALLBACK = (10.0, 2.0, 30.0)


def cost_of(usage: dict, model: str) -> float:
    pin, pcache, pout = PRICES.get(model, FALLBACK)
    miss = usage.get("cache_miss_tokens") or 0
    hit = usage.get("cache_hit_tokens") or 0
    out = usage.get("completion_tokens") or 0
    return (miss * pin + hit * pcache + out * pout) / 1_000_000


def main() -> None:
    rows = []
    for d in sorted((ROOT / "runs").iterdir()):
        f = d / "summary.json"
        if not f.exists():
            continue
        s = json.loads(f.read_text(encoding="utf-8"))
        model = s.get("model", "?")
        real = cost_of(s.get("usage") or {}, model)
        rows.append({
            "run": d.name, "model": model, "steps": s.get("steps"),
            "old": s.get("cost", 0.0), "real": real,
            "miss": (s.get("usage") or {}).get("cache_miss_tokens", 0),
            "hit": (s.get("usage") or {}).get("cache_hit_tokens", 0),
            "out": (s.get("usage") or {}).get("completion_tokens", 0),
        })

    print(f"{'run':26} {'model':16} {'步':>2} {'旧(折算)':>9} {'真实':>8} {'倍数':>5} "
          f"{'未命中':>8} {'命中':>8} {'输出':>6}")
    for r in rows:
        mult = (r["real"] / r["old"]) if r["old"] else 0
        print(f"{r['run']:26} {r['model']:16} {r['steps']:>2} {r['old']:>8.4f} {r['real']:>7.4f} "
              f"{mult:>5.1f}x {r['miss']:>8} {r['hit']:>8} {r['out']:>6}")

    total_old = sum(r["old"] for r in rows)
    total_new = sum(r["real"] for r in rows)
    print(f"\n合计：旧折算 {total_old:.4f} 元 → 真实 {total_new:.4f} 元")


if __name__ == "__main__":
    main()
