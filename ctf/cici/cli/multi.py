"""多 solver 并行下注（v0.36.0，对齐 prtseek chat.go:131 的 delegate_agents）。

N 个互补方向的 solver 同时跑同一道题（各自方向卡 / tag / cwd 别名），
共享 --cost C（每个 solver 分 C/N；steps/seconds 每 solver 各自一份），
先出 flag 即软停其余 solver。
"""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import runner

ANGLES = [
    ("static",    "本题方向：静态分析。先 file/strings/objdump 过一遍，找校验分支与关键常量，再写脚本逆推。"),
    ("dynamic",   "本题方向：动态执行/模拟。能跑就跑（gdb / unicorn / angr 挑一个），盯输入到比较处，别死读汇编。"),
    ("structure", "本题方向：结构与数学。看数据编码（异或 / 自解码 / 哈希 / 校验和），找可逆变换从输出反推输入。"),
]


def _is_win(summary: dict, expect: str) -> bool:
    """是否算“先出 flag”：reason=success，或 flag/answer 与 expect 相等。"""
    if summary.get("reason") == "success":
        return True
    if expect and (summary.get("flag") == expect or summary.get("answer") == expect):
        return True
    return False


def _solver_entry(i: int, angle: str, summary: dict, expect: str) -> dict:
    cost = summary.get("cost")
    return {
        "i": i,
        "angle": angle,
        "reason": summary.get("reason") or ("error" if summary.get("error") else "unknown"),
        "steps": int(summary.get("steps") or 0),
        "cost": float(cost) if isinstance(cost, (int, float)) else 0.0,
        "flag": summary.get("flag"),
        "ok": _is_win(summary, expect),
    }


def run_multi(base_spec, n: int, *, on_event=None,
              stop_flag: "threading.Event | None" = None) -> dict:
    """N 个 solver 并行跑同一道 base_spec（各自方向卡/tag/别名），先出即软停其余。

    返回 {"winner": "s1"|None, "solvers": [{i, angle, reason, steps, cost, flag, ok}],
         "winner_row": {...winner 的 summary dict 或 {}...}}
    """
    n = max(0, int(n or 0))
    base_tag = base_spec.tag or f"multi-{time.strftime('%H%M%S')}"
    specs = []
    for i in range(n):
        angle_name, angle_text = ANGLES[i % len(ANGLES)]
        hint = ((base_spec.thinking_hint or "") + "\n" + angle_text).strip()
        cost = (base_spec.cost / n) if base_spec.cost else None
        specs.append((angle_name, replace(
            base_spec,
            tag=f"{base_tag}-s{i}",
            alias_suffix=f"-s{i}",
            force=True,
            thinking_hint=hint,
            cost=cost,
            on_kernel=None,          # 下面按 solver 包一层
        )))

    lock = threading.Lock()
    cancelled = threading.Event()
    kernels: dict[int, Any] = {}
    solvers: dict[int, dict] = {}
    win: tuple[int, dict] | None = None
    first_answer: tuple[int, dict] | None = None

    def _request_stop(k: Any) -> None:
        try:
            k.request_stop()
        except Exception:
            pass

    def _stop_all(exclude: int | None = None) -> None:
        with lock:
            items = [(i, k) for i, k in kernels.items() if i != exclude]
        for _, k in items:
            _request_stop(k)

    def _on_kernel_for(i: int):
        def _cb(k: Any) -> None:
            with lock:
                kernels[i] = k
                should_stop = cancelled.is_set()
                orig = base_spec.on_kernel
            if should_stop:
                _request_stop(k)
            if orig is not None:
                try:
                    orig(k)
                except Exception:
                    pass
        return _cb

    for i, (_, spec) in enumerate(specs):
        spec.on_kernel = _on_kernel_for(i)

    def _user_stopped() -> bool:
        return bool(stop_flag is not None and stop_flag.is_set())

    def _run_one(i: int):
        if cancelled.is_set() or _user_stopped():
            return None
        angle_name, spec = specs[i]
        return angle_name, runner.run_once(spec, on_event=on_event)

    # 用户取消（TUI esc / stdin cancel）：软停已起的 solver，且不再提交新的
    done_evt = threading.Event()
    if stop_flag is not None:
        def _watch() -> None:
            while not done_evt.is_set():
                if stop_flag.wait(0.05):
                    cancelled.set()
                    _stop_all()
                    return
        threading.Thread(target=_watch, daemon=True).start()

    if not _user_stopped() and n:
        with ThreadPoolExecutor(max_workers=n) as pool:
            futures: dict[Any, int] = {}
            for i in range(n):
                if _user_stopped() or cancelled.is_set():
                    break
                futures[pool.submit(_run_one, i)] = i
            for fut in as_completed(futures):
                i = futures[fut]
                try:
                    got = fut.result()
                except Exception as e:
                    angle_name = specs[i][0]
                    summary = {"reason": "error", "steps": 0, "cost": 0.0,
                               "flag": None, "answer": None,
                               "error": f"{type(e).__name__}: {e}"}
                else:
                    if got is None:
                        continue
                    angle_name, summary = got
                expect = base_spec.expect or ""
                is_win = _is_win(summary, expect)
                entry = _solver_entry(i, angle_name, summary, expect)
                with lock:
                    solvers[i] = entry
                    if is_win and win is None:
                        win = (i, summary)
                        cancelled.set()
                    if summary.get("reason") == "answer" and first_answer is None:
                        first_answer = (i, summary)
                if is_win:
                    _stop_all(exclude=i)
    done_evt.set()

    # 没有成功时，退而取第一个 answer 的 solver 作为展示 winner
    chosen = win if win is not None else first_answer
    winner_i, winner_row = chosen if chosen is not None else (None, {})
    winner = f"s{winner_i}" if winner_i is not None else None
    solver_list = [solvers[i] for i in sorted(solvers)]
    payload = {"winner": winner, "solvers": solver_list}
    out = Path(runner.ROOT) / "runs" / f"multi-{base_tag}.json"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
    except OSError:
        pass
    return {"winner": winner, "solvers": solver_list, "winner_row": winner_row or {}}
