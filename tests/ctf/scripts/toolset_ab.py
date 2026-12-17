"""工具集 A/B：同一道题，「四件套」vs「只给 exec」跑同样次数。

用途：回答「工具是不是太多了」这类问题——不看感觉，看步数与成本。

    python3 scripts/toolset_ab.py --challenge challenges/misc5 --repeats 1
    python3 scripts/toolset_ab.py --challenge challenges/misc1 \
        --profiles full,execonly,filesonly --model deepseek-flash

profile：
  full        现有的 exec/read_file/write_file/list_dir（+ 技能/提示工具）
  execonly    只挂 exec（文件读写靠 shell 重定向 / cat / ls）
  filesonly   只挂文件三件套（不给 exec）

实现方式：monkeypatch `cici.cli.runner.build`，把 specs 过滤一遍再交给内核。
dispatch 仍是完整的那一个（模型看不到的名字它也不会调），所以这是纯粹的
「可见工具集」对照，不掺别的变量。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "ctf"
sys.path.insert(0, str(ROOT))

from cici.cli import config, runner  # noqa: E402

PROFILES: dict[str, set[str] | None] = {
    "full": None,                                   # 不过滤
    "execonly": {"exec"},
    "filesonly": {"read_file", "write_file", "list_dir"},
    "nocore": {"session_start", "session_send", "session_recv", "session_close"},
}

_orig_build = runner.build


def make_build(keep: set[str] | None):
    def build(workspace, artifacts_dir=None, **kw):
        specs, dispatch = _orig_build(workspace, artifacts_dir, **kw)
        if keep is None:
            return specs, dispatch
        filtered = [s for s in specs
                    if (s.get("function") or {}).get("name") in keep]
        return filtered, dispatch
    return build


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--challenge", default="challenges/misc5")
    ap.add_argument("--model", default="deepseek-flash")
    ap.add_argument("--hint", default="A")
    ap.add_argument("--profiles", default="full,execonly")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--tag", default="")
    args = ap.parse_args()

    ch = config.load(ROOT / args.challenge if not Path(args.challenge).is_absolute()
                     else args.challenge)
    hint_text = ch.hints.get(args.hint)
    stamp = args.tag or time.strftime("%H%M%S")

    rows = []
    for prof in [p.strip() for p in args.profiles.split(",") if p.strip()]:
        if prof not in PROFILES:
            print(f"未知 profile：{prof}（可选 {', '.join(PROFILES)}）")
            return 2
        runner.build = make_build(PROFILES[prof])
        for i in range(max(1, args.repeats)):
            tag = f"toolsab-{prof}-{Path(str(ch.path)).name}-{args.hint}-r{i}"
            try:
                s = runner.run_once(runner.RunSpec(
                    challenge_dir=ch.path, expect=ch.expect,
                    expect_sha256=ch.expect_sha256,
                    model=args.model, hint=hint_text, hint_name=args.hint,
                    tag=tag, steps=ch.budget.steps, cost=ch.budget.cost,
                    seconds=ch.budget.seconds,
                    hints_library=ch.hint_library, hint_budget=ch.hint_budget,
                    escape_hint="",              # 关掉脱困，只比工具集
                    pty=ch.pty, secret_files=ch.secret_files,
                    force=True,
                ))
            except runner.RunnerError as e:
                print(f"  ! {e}")
                continue
            s["_profile"] = prof
            rows.append(s)
            print(f"  → {prof:10s} {s['reason']:8s} 步={s['steps']:2d} "
                  f"cost={s['cost']:.4f} hit={s.get('cache_hit_rate', 0):.2f} "
                  f"{s['elapsed_s']}s")

    runner.build = _orig_build

    if not rows:
        print("没有跑成功的样本")
        return 1

    print("\n| profile | 题目 | hint | 结果 | 步数 | cost | cache hit |")
    print("|---|---|---|---|---|---|---|")
    for s in rows:
        print(f"| {s['_profile']} | {Path(str(ch.path)).name} | {args.hint} | "
              f"{s['reason']} | {s['steps']} | {s['cost']:.4f} | "
              f"{s.get('cache_hit_rate', 0):.3f} |")

    by = {}
    for s in rows:
        by.setdefault(s["_profile"], []).append(s)
    print("\n汇总：")
    for prof, ss in by.items():
        ok = sum(1 for s in ss if s["reason"] == "success")
        steps = sum(s["steps"] for s in ss) / len(ss)
        cost = sum(s["cost"] for s in ss) / len(ss)
        print(f"  {prof:10s} 成功 {ok}/{len(ss)}  平均步数 {steps:.1f}  "
              f"平均 cost {cost:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
