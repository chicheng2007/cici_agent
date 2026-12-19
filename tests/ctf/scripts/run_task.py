#!/usr/bin/env python3
"""兼容入口：等价于 `python3 -m cici run`（保留旧参数）。

新代码建议直接用 CLI：
    python3 -m cici run challenges/misc1 --model deepseek-flash
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "ctf"
sys.path.insert(0, str(ROOT))

from cici.cli import config, runner


def _print_event(e) -> None:
    if e.kind == "assistant":
        content = (e.data.get("content") or "").replace("\n", " ")[:70]
        print(f"  [{e.step:02d}] {e.data.get('tool_calls')} {content}")
    elif e.kind == "tool_end":
        print(f"  [{e.step:02d}]   ↳ {e.data.get('name')} {e.data.get('chars')}B")
    elif e.kind in ("done", "fatal", "budget"):
        data = {k: v for k, v in e.data.items() if k != "answer"}
        print(f"  [{e.step:02d}] {e.kind} {json.dumps(data, ensure_ascii=False)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default=None, help="已废弃：provider 按模型名自动推断")
    ap.add_argument("--model", default="deepseek-flash")
    ap.add_argument("--challenge", default="challenges/misc1")
    ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--cost", type=float, default=1.0)
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--tag", default=None)
    ap.add_argument("--expect", default=None)
    ap.add_argument("--hint", default=None)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    print(f"== {args.challenge} / {args.model}")
    ch_dir = ROOT / args.challenge
    tools = config.load(ch_dir).tools if (ch_dir / "challenge.yaml").exists() else []
    s = runner.run_once(runner.RunSpec(
        challenge_dir=ch_dir,
        expect=args.expect or "",
        model=args.model,
        hint=args.hint,
        tag=args.tag,
        tools=tools,
        steps=args.steps,
        cost=args.cost,
        seconds=args.seconds,
    ), on_event=None if args.quiet else _print_event)

    print(f"\nreason={s['reason']} steps={s['steps']} {s['elapsed_s']}s "
          f"cost={s['cost']:.4f} hit={s['cache_hit_rate']}")
    print(f"日志=runs/{s['run']}/")
    return 0 if s["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
