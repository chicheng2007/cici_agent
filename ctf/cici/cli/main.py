"""cici 命令行。

    python3 -m cici run challenges/misc1
    python3 -m cici run challenges/misc5 --model qwen4-max --hint B
    python3 -m cici batch challenges
    python3 -m cici compare runs/a runs/b
    python3 -m cici report runs/a
    python3 -m cici resume runs/a
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .. import __version__
from .. import providers
from ..core import OpenAILLM, Recorder, Task, Budget, load_state
from ..drivers import annotate_tool_result, assemble, make_check, system_prompt, write_writeup
from ..tools import build
from . import bridge, chat, config, multi, runner


def _load_mcp(path: str | None) -> list:
    """--mcp-config 指定路径则读它；否则找引擎根下的 mcp_servers.yaml。没有就返回空。"""
    from ..mcp import load_config
    if path:
        return load_config(path)
    return load_config(runner.ROOT / "mcp_servers.yaml")


def _print_event(e) -> None:
    if e.kind == "assistant":
        content = (e.data.get("content") or "").replace("\n", " ")[:70]
        print(f"  [{e.step:02d}] {e.data.get('tool_calls')} {content}")
    elif e.kind == "tool_end":
        print(f"  [{e.step:02d}]   ↳ {e.data.get('name')} {e.data.get('chars')}B")
    elif e.kind in ("done", "fatal", "budget"):
        data = {k: v for k, v in e.data.items() if k != "answer"}
        print(f"  [{e.step:02d}] {e.kind} {json.dumps(data, ensure_ascii=False)}")


def cmd_run(args) -> int:
    ch = config.load(args.challenge)
    config.validate(ch, allow_loose=args.allow_loose)
    models = args.model or ch.models
    hints = ch.hints
    if args.hint:
        names = [h.strip().upper() for h in args.hint.split(",") if h.strip()]
        hints = {k: v for k, v in hints.items() if k.upper() in names}

    steps = args.steps if args.steps is not None else ch.budget.steps
    if steps is not None and steps <= 0:
        steps = None                      # 0 / 负数 = 不限
    cost = args.cost if args.cost is not None else ch.budget.cost
    seconds = args.seconds if args.seconds is not None else ch.budget.seconds

    plan = [(m, k, v) for m in models for k, v in hints.items()]
    plan_reps = [(m, k, v, args.repeats or ch.repeats_for(k)) for m, k, v in plan]
    if args.dry:
        print(f"challenge={ch.path.name} expect={ch.expect!r} kp_resistant={ch.kp_resistant}")
        steps_s = "不限" if steps is None else str(steps)
        cost_s = "不限" if cost is None else f"{cost} 元"
        seconds_s = "不限" if seconds is None else f"{seconds}s"
        for m, k, v, reps in plan_reps:
            print(f"  model={m:18} hint={k} × {reps} 次  {len(v or '')} 字符  "
                  f"budget=steps {steps_s} / {cost_s} / {seconds_s}")
        total = sum(r for *_, r in plan_reps)
        if cost is None:
            print(f"共 {len(plan_reps)} 组、{total} 次请求，成本上限 不限")
        elif steps is None:
            print(f"共 {len(plan_reps)} 组、{total} 次请求，成本上限 {total * cost:.2f} 元")
        else:
            limit = total * cost
            typical_steps = min(steps, 12)
            typical = total * typical_steps / max(steps, 1) * cost
            print(f"共 {len(plan_reps)} 组、{total} 次请求，"
                  f"成本上限 {limit:.2f} 元（按 {typical_steps} 步估 ≈ {typical:.2f} 元）")
        return 0

    rows = []
    for m, k, v, reps in plan_reps:
        for r in range(reps):
            base = f"{args.tag}-{m}-{k}" if args.tag else f"{ch.name}-{m}-{k}"
            tag = base + (f"-r{r}" if reps > 1 else "")
            print(f"== {tag}")
            spec = runner.RunSpec(
                challenge_dir=ch.path, expect=ch.expect, expect_sha256=ch.expect_sha256, flag=ch.flag,
                model=m, hint=v,
                hint_name=k, tag=tag, force=args.force,
                stagnation_threshold=(args.stagnation if args.stagnation is not None
                                      else ch.stagnation_threshold),
                stagnation_window=ch.stagnation_window,
                hints_library=ch.hint_library, hint_budget=ch.hint_budget,
                escape_hint="" if args.no_escape else ch.escape_hint,
                escape_skill="" if args.no_escape else ch.escape_skill,
                escape_after=ch.escape_after,
                pty=ch.pty, secret_files=ch.secret_files, tools=ch.tools,
                steps=steps, cost=cost, seconds=seconds,
                reasoning_effort=args.reasoning_effort,
                temperature=args.temperature,
                thinking_hint=ch.thinking_hint,
                repeat_block_after=ch.repeat_block_after,
                budget_wrapup=ch.budget_wrapup,
                mcp_servers=_load_mcp(args.mcp_config),
            )
            if args.multi and args.multi >= 2:
                res = multi.run_multi(spec, args.multi,
                                      on_event=None if args.quiet else _print_event)
                print(f"  → multi {args.multi}: winner={res['winner']} " + " | ".join(
                    f"s{s['i']} {s['reason']} {s['steps']}步 ¥{s['cost']:.4f}"
                    for s in res["solvers"]))
                if res["winner_row"]:
                    rows.append(res["winner_row"])
                continue
            try:
                s = runner.run_once(spec, on_event=None if args.quiet else _print_event)
            except runner.RunnerError as e:
                print(f"  ! {e}")
                continue
            rows.append(s)
            print(f"  → {s['reason']} 步={s['steps']} {s['elapsed_s']}s "
                  f"cost={s['cost']:.4f} hit={s['cache_hit_rate']}")

    print(f"\n完成 {len(rows)} 次")
    if rows:
        print(runner.format_aggregate(runner.aggregate(rows)))
    return 0


def cmd_chat(args) -> int:
    return chat.chat_once(args)


def cmd_bridge(args) -> int:
    return bridge.bridge(args)


def cmd_batch(args) -> int:
    root = Path(args.root)
    dirs = sorted(d for d in root.iterdir()
                  if d.is_dir() and (d / "challenge.yaml").exists())
    if not dirs:
        print(f"{root} 下没有含 challenge.yaml 的子目录")
        return 2
    rows = []
    for d in dirs:
        args.challenge = str(d)
        ch = config.load(d)
        config.validate(ch, allow_loose=args.allow_loose)
        for m in (args.model or ch.models):
            for k, v in ch.hints.items():
                tag = f"{ch.name}-{m}-{k}"
                print(f"== {tag}")
                try:
                    s = runner.run_once(runner.RunSpec(
                        challenge_dir=ch.path, expect=ch.expect, expect_sha256=ch.expect_sha256, flag=ch.flag,
                    model=m, hint=v,
                        hint_name=k, tag=tag,
                        hints_library=ch.hint_library, hint_budget=ch.hint_budget,
                        escape_hint="" if args.no_escape else ch.escape_hint,
                        escape_skill="" if args.no_escape else ch.escape_skill,
                        escape_after=ch.escape_after,
                        stagnation_threshold=ch.stagnation_threshold,
                        stagnation_window=ch.stagnation_window,
                        pty=ch.pty, secret_files=ch.secret_files, tools=ch.tools,
                        steps=ch.budget.steps, cost=ch.budget.cost, seconds=ch.budget.seconds,
                        reasoning_effort=args.reasoning_effort,
                        temperature=args.temperature,
                        thinking_hint=ch.thinking_hint,
                        repeat_block_after=ch.repeat_block_after,
                        budget_wrapup=ch.budget_wrapup,
                    ), on_event=None if args.quiet else _print_event)
                except runner.RunnerError as e:
                    print(f"  ! {e}")
                    continue
                rows.append(s)
                print(f"  → {s['reason']} 步={s['steps']} {s['elapsed_s']}s cost={s['cost']:.4f}")
    if rows:
        out = Path(args.out or (runner.ROOT / "runs" / "aggregate.md"))
        out.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# 批量跑汇总", "", "| 题 | 模型 | 结果 | 步 | 用时 | cost | hit |", "|---|---|---|---|---|---|---|"]
        for s in rows:
            lines.append(f"| {s['challenge']} | {s['model']} | {s['reason']} | {s['steps']} | "
                         f"{s['elapsed_s']}s | {s['cost']:.4f} | {s['cache_hit_rate']:.2f} |")
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\n汇总写入 {out}")
    return 0


def cmd_compare(args) -> int:
    dirs = [Path(p) for p in args.runs]
    rows = runner.compare_rows(dirs)
    print(runner.format_table(rows))
    if len(rows) > 1:
        print(f"\n基线：{rows[0]['run']}（下面每一行都相对它）")
    # hint 影响：同一 model 下各 hint 的成本/步数
    by_model: dict[str, list[dict]] = {}
    for r in rows:
        by_model.setdefault(str(r["model"]), []).append(r)
    for model, rs in by_model.items():
        if len(rs) < 2:
            continue
        base = rs[0]
        print(f"\n{model} 相对 {base['run']}:")
        for r in rs[1:]:
            dstep = (r["steps"] or 0) - (base["steps"] or 0)
            dcost = (r["cost"] or 0) - (base["cost"] or 0)
            print(f"  {r['run']:24} 步 {dstep:+d}  cost {dcost:+.4f}")
    return 0


def cmd_report(args) -> int:
    run_dir = Path(args.run_dir)
    s = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    # 用已有的 writeup 重建（需要 Result 对象 → 这里直接调用 CLI 的 writeup 简化版）
    wp = run_dir / "writeup.md"
    if wp.exists() and not args.force:
        print(f"已存在 {wp}（--force 覆盖）")
        return 0
    print(f"summary: {s['run']} {s['reason']} steps={s['steps']} cost={s['cost']:.4f}")
    print("提示：完整重生成需要原始 Result，当前用 summary 信息重建")
    lines = [
        f"# {s.get('challenge')}",
        "",
        f"- 模型：`{s.get('model')}`",
        f"- 结果：`{s.get('reason')}`",
        f"- 步数：{s.get('steps')}",
        f"- 用时：{s.get('elapsed_s')} s",
        f"- 成本：{s.get('cost', 0):.4f} 元",
        f"- 缓存命中率：{s.get('cache_hit_rate')}",
        "",
    ]
    wp.write_text("\n".join(lines), encoding="utf-8")
    print(f"写入 {wp}")
    return 0


def cmd_resume(args) -> int:
    run_dir = Path(args.run_dir)
    s = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    model = s["model"]
    env = providers.load_env()
    provider = providers.provider_of(model, env)
    key = providers.key_for(provider, env)
    if not key:
        print(f"{provider} 没有 key")
        return 2
    ws = run_dir / "workspace"
    try:
        resume_state = load_state(run_dir / "transcript.jsonl", include_internal=True)
    except Exception as e:
        print(f"读取 transcript 失败：{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if not resume_state["messages"]:
        print("没有可恢复的会话记录。", file=sys.stderr)
        return 2
    tools: list[str] = []
    ch_path = runner.ROOT / "challenges" / str(s.get("challenge") or "")
    if (ch_path / "challenge.yaml").exists():
        try:
            tools = config.load(ch_path).tools
        except Exception:
            tools = []
    specs, dispatch = build(ws, run_dir / "artifacts", tools=tools)
    _r = providers.resolve_model(model, env)
    provider, key, model = _r["provider"], (_r["api_key"] or key), _r["model"]
    llm = OpenAILLM(base_url=_r["base_url"], api_key=_r["api_key"] or key, model=_r["model"],
                    timeout=300, thinking=providers.thinking_for(provider, _r["model"]))
    rec = Recorder(run_dir / "transcript.jsonl", model=model, state=resume_state)
    kernel, _hooks = assemble.build_kernel(
        llm=llm, dispatch=dispatch, tools=specs,
        system=system_prompt(ws, s.get("hint"), model=model, provider=provider,
                             wsl=(os.name == "nt")),
        recorder=rec, on_event=None if args.quiet else _print_event, interactive=False,
        opts=assemble.Assemble(model=model, ws=ws, facts_cwd=str(ws),
                               after_dispatch=annotate_tool_result),
    )
    try:
        result = kernel.resume(
            run_dir / "transcript.jsonl",
            Task(instruction="", success=make_check(s.get("expect")),
                 budget=Budget(steps=(args.steps if (args.steps or 0) > 0 else None),
                               cost=args.cost,
                               **providers.MODEL_PRICES.get(model, providers.FALLBACK_PRICE))),
            resume_state=resume_state,
        )
    finally:
        kernel.close()
        cleanup = getattr(dispatch, "cleanup", None)
        if cleanup:
            cleanup()
    print(f"续跑结果：{result.reason} 步={result.steps} cost={result.cost:.4f}")
    return 0


def cmd_probe(args) -> int:
    from . import probe as probe_mod
    return probe_mod.run(args.providers or None, out_dir=args.out)


def cmd_bench(args) -> int:
    from . import bench as bench_mod

    baseline_path = Path(args.baseline) if args.baseline else bench_mod.BASELINE_DEFAULT
    if args.save_only:
        data = bench_mod.collect_from_runs()
        p = bench_mod.save_baseline(data, baseline_path)
        groups = sum(len(h) for per_model in data.values() for h in per_model.values())
        print(f"基线已保存 {p}（{groups} 组）")
        return 0

    baseline = bench_mod.load_baseline(baseline_path)
    rows = bench_mod.bench(
        args.root, baseline,
        only=[x.strip() for x in args.only.split(",")] if args.only else None,
        models=args.model,
        hints=[x.strip() for x in args.hint.split(",") if x.strip()] if args.hint else None,
        repeats=args.repeats or 1,
        quiet=args.quiet,
    )
    print()
    print(bench_mod.format_bench(rows))
    print()
    print(bench_mod.summary_line(rows))

    if args.save:
        p = bench_mod.save_baseline(
            bench_mod.merge_rows_into_baseline(baseline, rows), baseline_path)
        print(f"基线已更新 {p}")
    return 1 if any(r.regressed for r in rows) else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="cici", description=f"Cici {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="跑一个 challenge")
    p.add_argument("challenge")
    p.add_argument("--model", action="append", help="覆盖 challenge.yaml 的 models")
    p.add_argument("--hint", help="只跑指定 hint（A/B/C，逗号分隔）")
    p.add_argument("--multi", type=int, default=0,
                   help="多 solver 并行下注（N>=2 启用，默认关）：每 solver 一个方向卡+独立 tag/别名，先出 flag 即软停其他")
    p.add_argument("--steps", type=int, default=None,
                   help="步数上限（默认用 challenge.yaml；0 或负数 = 不限）")
    p.add_argument("--cost", type=float, default=None, help="覆盖成本上限，元（默认不限）")
    p.add_argument("--seconds", type=float, default=None, help="覆盖时间上限，秒（默认不限）")
    p.add_argument("--reasoning-effort", choices=["low", "high", "max"], default=None,
                   help="推理强度（默认 high；环境变量 CICI_REASONING_EFFORT 可覆盖）")
    p.add_argument("--temperature", type=float, default=None,
                   help="采样温度（默认不传；0 = 尽量确定）")
    p.add_argument("--tag", help="run 目录名前缀")
    p.add_argument("--dry", action="store_true", help="只打印计划不真跑")
    p.add_argument("--repeats", type=int, default=None,
                   help="覆盖 challenge.yaml 的 repeats（看方差用）")
    p.add_argument("--force", action="store_true",
                   help="允许追加到已存在的 run 目录（默认撞车报错）")
    p.add_argument("--no-escape", action="store_true",
                   help="关闭脱困注入（默认按 challenge.yaml 的 escape_hint）")
    p.add_argument("--stagnation", type=int, default=None,
                   help="不指定 = 用 challenge.yaml 的 stagnation_threshold；0 = 关闭")
    p.add_argument("--allow-loose", action="store_true", help="允许没有 expect 的宽松判据")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--mcp-config", default=None,
                   help="MCP 服务器配置文件（默认读 cici/mcp_servers.yaml，没有就跳过）")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("chat", help="交互式对话（模型答完等你下一句）")
    p.add_argument("--task", help="开场白（不给就等输入）")
    p.add_argument("--workdir", default=".", help="在哪个目录干活")
    p.add_argument("--check", help="可选的成功标记文本（子串匹配，不执行命令）")
    p.add_argument("--model", default=None,
                   help="模型（默认取 .env 的 CICI_MODEL，再退回 deepseek-flash）")
    p.add_argument("--tag", help="run 目录名")
    p.add_argument("--steps", type=int, default=None,
                   help="步数上限（默认不限；0 或负数 = 不限）")
    p.add_argument("--cost", type=float, default=None, help="成本上限，元（默认不限）")
    p.add_argument("--seconds", type=float, default=None, help="时间上限，秒（默认不限）")
    p.add_argument("--reasoning-effort", choices=["low", "high", "max"], default=None,
                   help="推理强度（默认 high；环境变量 CICI_REASONING_EFFORT 可覆盖）")
    p.add_argument("--force", action="store_true")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--allow-project-dir", action="store_true")
    p.add_argument("--mcp-config", default=None,
                   help="MCP 服务器配置（.yaml/.yml/.json；默认读 ctf/mcp_servers.yaml）")
    p.set_defaults(func=cmd_chat)

    p = sub.add_parser("bridge", help="JSONL over stdio（桌面端用的桥）")
    p.add_argument("--workdir", default=".", help="模板工作目录（默认拷到 runs/<tag>/workspace）")
    p.add_argument("--in-place", action="store_true",
                   help="直接在 --workdir 里干活（旧行为；默认每会话新建 runs/<tag>/workspace）")
    p.add_argument("--model", default=None,
                   help="模型（默认取 .env 的 CICI_MODEL，再退回 deepseek-flash）")
    p.add_argument("--tag")
    p.add_argument("--task", default="")
    p.add_argument("--check", help="可选的成功标记文本（子串匹配，不执行命令）")
    p.add_argument("--steps", type=int, default=None,
                   help="步数上限（默认不限；0 或负数 = 不限）")
    p.add_argument("--cost", type=float, default=None, help="成本上限，元（默认不限）")
    p.add_argument("--seconds", type=float, default=None, help="时间上限，秒（默认不限）")
    p.add_argument("--multi", type=int, default=0,
                   help="多 solver 并行下注（N>=2 启用，默认关）：每 solver 一个方向卡+独立 tag/别名，先出 flag 即软停其他")
    p.add_argument("--tools", default="files,py",
                   help="初始工具开关（逗号分隔；可选 files,py,elf_evidence,disasm,http,pty,skills,mcp；exec 永远在）")
    p.add_argument("--mcp-config", default=None,
                   help="MCP 服务器配置（.yaml/.yml/.json；默认读 ctf/mcp_servers.yaml；"
                        "--tools 里含 mcp 才挂出工具）")
    p.add_argument("--reasoning-effort", choices=["low", "high", "max"], default=None,
                   help="推理强度（默认 high；环境变量 CICI_REASONING_EFFORT 可覆盖）")
    p.set_defaults(func=cmd_bridge)

    p = sub.add_parser("batch", help="扫目录跑所有 challenge")
    p.add_argument("root")
    p.add_argument("--model", action="append")
    p.add_argument("--out", help="汇总 md 路径")
    p.add_argument("--reasoning-effort", choices=["low", "high", "max"], default=None,
                   help="推理强度（默认 high；环境变量 CICI_REASONING_EFFORT 可覆盖）")
    p.add_argument("--temperature", type=float, default=None,
                   help="采样温度（默认不传；0 = 尽量确定）")
    p.add_argument("--allow-loose", action="store_true")
    p.add_argument("--no-escape", action="store_true",
                   help="关闭脱困注入（默认按 challenge.yaml 的 escape_hint / escape_skill）")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_batch)

    p = sub.add_parser("compare", help="对比若干 run")
    p.add_argument("runs", nargs="+")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("report", help="生成/重建 writeup")
    p.add_argument("run_dir")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("bench", help="回归基准：固定题集对比基线")
    p.add_argument("root", nargs="?", default="challenges")
    p.add_argument("--baseline", help="基线 JSON 路径（默认 ../tests/ctf/profile/bench_baseline.json）")
    p.add_argument("--only", help="只跑这些题（逗号分隔）")
    p.add_argument("--model", action="append", help="只跑这些模型")
    p.add_argument("--hint", help="只跑这些档（逗号分隔；默认基线里有的档）")
    p.add_argument("--repeats", type=int, default=None)
    p.add_argument("--save", action="store_true", help="跑完更新基线")
    p.add_argument("--save-only", action="store_true", help="只从 runs/ 重新生成基线，不跑")
    p.add_argument("--quiet", action="store_true", default=True)
    p.set_defaults(func=cmd_bench)

    p = sub.add_parser("probe", help="探测供应商 API（usage 字段 / tool_calls / 跨模型）")
    p.add_argument("providers", nargs="*",
                   help="可选：deepseek / bailian / glm / qwen / kimi / minimax")
    p.add_argument("--out", default=None, help="产物目录，默认 ../tests/ctf/profile/")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("resume", help="断点续跑")
    p.add_argument("run_dir")
    p.add_argument("--steps", type=int, default=10,
                   help="步数上限（默认 10；0 或负数 = 不限）")
    p.add_argument("--cost", type=float, default=0.5)
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_resume)

    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("已中断。", file=sys.stderr)
        return 130
    except (config.ConfigError, runner.RunnerError) as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
