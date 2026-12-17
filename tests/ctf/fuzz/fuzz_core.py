#!/usr/bin/env python3
"""core 包专用 fuzz 工具（模糊测试）。

设计要点
--------
1. 分层生成器：usage / message / messages / budget / LLM 脚本，全部可 seed 复现。
2. Target 注册：每个 target 生成一个 Case（payload + 不变量检查函数）。
3. 不变量违反或异常 → Finding；对失败输入做 delta 最小化，给出最小复现。
4. 严格区分"预期异常"（如 LLMError、resume 空历史 ValueError）与真实缺陷。
5. CLI：--seed / --rounds / --samples / --target / --json / --list / --max-findings。
6. CI 友好：有发现退出码 1，无发现退出码 0。

用法
----
    python3 fuzz/fuzz_core.py --seed 42 --rounds 20 --samples 500
    python3 fuzz/fuzz_core.py --list
    python3 fuzz/fuzz_core.py --target llm --samples 2000 --json fuzz_report.json
    python3 fuzz/fuzz_core.py --seed 42 --target kernel.heal  # 复现某次发现
"""
from __future__ import annotations

import argparse
import copy
import io
import json
import math
import random
import string
import sys
import tempfile
import traceback
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

# 让工具在任意 cwd 下都能 import 到同级 core 包
ROOT = Path(__file__).resolve().parents[3] / "ctf"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cici.core import (  # noqa: E402
    Budget, Event, Kernel, MockLLM, Recorder, Result, Task,
    answer, call, check_rewrite, heal_orphan_tool_calls,
    load_messages, load_state, read_events, units_of, verify_pairing,
)
from cici.core.llm import (  # noqa: E402
    LLMError, OpenAILLM, extract_usage, loose_json, parse_text_calls,
    sanitize, tool_calls_of,
)
from cici.core.record import FormatError  # noqa: E402

# ============================================================
# 1. 生成器
# ============================================================

SCALARS = [
    None, 0, 1, -1, 1.5, -2.7, True, False, "", "abc", "100", "-5",
    "0", "1e9", "NaN", "Infinity", [], [1, 2], {}, {"a": 1},
    "3.14", "  42  ", "\x00", "你好", "\\", "{", "}", 10 ** 9,
]
ROLES = ["assistant", "user", "system", "tool", None, "x", 5]
NAME_KEYS = ["prompt_tokens", "completion_tokens", "cache_hit_tokens",
             "cache_miss_tokens", "reasoning_tokens", "total_tokens",
             "input_tokens", "output_tokens", "prompt_cache_hit_tokens",
             "prompt_cache_miss_tokens", "cached_tokens"]
DETAIL_KEYS = ["prompt_tokens_details", "completion_tokens_details",
               "input_tokens_details", "reasoning_tokens_details"]


class Generators:
    """所有随机数据生成集中在此，便于扩展与复现。"""

    def __init__(self, rng: random.Random):
        self.rng = rng

    def scalar(self) -> Any:
        return self.rng.choice(SCALARS)

    def text(self, n: int = 60) -> str:
        pool = string.ascii_letters + string.digits + '{}[]"\'`,:-\n\t <>/'
        return "".join(self.rng.choice(pool) for _ in range(self.rng.randint(0, n)))

    def usage(self) -> dict:
        u: dict = {}
        for _ in range(self.rng.randint(0, 8)):
            k = self.rng.choice(NAME_KEYS + DETAIL_KEYS)
            if k.endswith("details"):
                u[k] = self.rng.choice([
                    None, {}, {"cached_tokens": self.scalar()},
                    {"reasoning_tokens": self.scalar()}, "bad", [], 5,
                ])
            else:
                u[k] = self.scalar()
        return u

    def tool_call(self) -> Any:
        if self.rng.random() < 0.15:
            return self.rng.choice([None, "str", 5, []])
        return {
            "id": self.rng.choice([None, "c1", "c2", "", 5]),
            "function": self.rng.choice([
                None, "str", {"name": "t", "arguments": self.scalar()},
                {"name": self.scalar(), "arguments": "{}"}, {},
            ]),
        }

    def message(self) -> dict:
        m: dict = {"role": self.rng.choice(ROLES)}
        if self.rng.random() < 0.8:
            m["content"] = self.rng.choice([None, "", "text", self.text(), 123, ["a"]])
        if self.rng.random() < 0.4:
            calls = [self.tool_call() for _ in range(max(0, self.rng.randint(-1, 3)))]
            m["tool_calls"] = self.rng.choice([calls, "notalist", None, {}])
        if self.rng.random() < 0.3:
            m["tool_call_id"] = self.rng.choice([None, "c1", 5])
        if self.rng.random() < 0.2:
            m["_usage"] = self.usage()
        if self.rng.random() < 0.2:
            m["reasoning_content"] = self.text()
        return m

    def messages(self, lo: int = 0, hi: int = 10) -> list:
        return [self.message() for _ in range(self.rng.randint(lo, hi))]

    def budget(self) -> Budget:
        return Budget(
            steps=self.rng.randint(-2, 10),
            tokens=self.rng.choice([None, -5, 0, 10, 1000]),
            seconds=self.rng.choice([None, -1, 0, 0.001]),
            cost=self.rng.choice([None, 0, 0.0001]),  # 负成本不是合法输入
            price_in=self.rng.choice([0, 1.0, 1e9]),  # 负单价不是合法输入
            price_out=self.rng.choice([0, 1.0]),
            price_in_cached=self.rng.choice([None, 0, 0.1]),
            meter_blind_limit=self.rng.randint(-1, 5),
            meter_blind_ratio=self.rng.choice([0, 0.3, -1, 2]),
        )

    def llm_script(self) -> list:
        return [
            self.rng.choice([
                answer(self.text()),
                call("t", self.scalar()),
                {"role": "assistant", "content": self.text()},
                {"role": "assistant", "tool_calls": "bad"},
            ])
            for _ in range(self.rng.randint(1, 6))
        ]


# ============================================================
# 2. Case / Finding / 最小化
# ============================================================

@dataclass
class Case:
    label: str
    payload: Any
    check: Callable[[Any], None]


@dataclass
class Finding:
    target: str
    seed: int
    iteration: int
    error: str
    payload_repr: str = ""
    minimized_repr: str = ""

    def key(self) -> str:
        return f"{self.target}|{self.error.splitlines()[0][:120]}"


def _still_fails(check: Callable[[Any], None], payload: Any, error_head: str) -> bool:
    try:
        check(payload)
    except Exception as e:
        return f"{type(e).__name__}: {e}".splitlines()[0] == error_head
    return False


def _candidates(obj: Any):
    """递归生成"删一个元素/键"的候选，供 delta 最小化。"""
    if isinstance(obj, dict):
        for k in list(obj):
            c = copy.deepcopy(obj)
            del c[k]
            yield c
        for k in list(obj):
            for sub in _candidates(obj[k]):
                c = copy.deepcopy(obj)
                c[k] = sub
                yield c
    elif isinstance(obj, list):
        for i in reversed(range(len(obj))):
            c = copy.deepcopy(obj)
            del c[i]
            yield c
        for i in range(len(obj)):
            for sub in _candidates(obj[i]):
                c = copy.deepcopy(obj)
                c[i] = sub
                yield c


def minimize(check: Callable[[Any], None], payload: Any, error: str,
             budget: int = 300) -> Any:
    """贪心 delta 调试：在保证同样失败的前提下尽量缩小 payload。"""
    cur = copy.deepcopy(payload)
    head = f"{type(error).__name__ if isinstance(error, Exception) else 'Error'}: {error}".splitlines()[0]
    # 统一错误头
    head = str(error).splitlines()[0] if isinstance(error, str) else head
    for cand in _candidates(cur):
        if budget <= 0:
            break
        budget -= 1
        if _still_fails(check, cand, head):
            cur = cand
    return cur


# ============================================================
# 3. Targets
# ============================================================

TargetFn = Callable[[Generators], Case]
TARGETS: dict[str, TargetFn] = {}


def target(name: str):
    def deco(fn: TargetFn):
        TARGETS[name] = fn
        return fn
    return deco


def _finite_nonnegative(x: Any) -> bool:
    return isinstance(x, (int, float)) and math.isfinite(x) and x >= 0


@target("llm.loose_json")
def t_loose_json(g: Generators) -> Case:
    raw = g.scalar() if g.rng.random() < 0.5 else g.text()

    def check(payload):
        obj, err = loose_json(payload)
        if err is None:
            json.dumps(obj, allow_nan=False)  # 不得污染严格序列化

    return Case("loose_json", raw, check)


@target("llm.extract_usage")
def t_extract_usage(g: Generators) -> Case:
    raw = g.usage()

    def check(payload):
        out = extract_usage(payload)
        assert isinstance(out["anomalies"], list)
        for k in ("prompt_tokens", "completion_tokens", "cache_hit_tokens",
                  "cache_miss_tokens", "reasoning_tokens", "total_tokens"):
            assert _finite_nonnegative(out[k]), f"{k}={out[k]} < 0 or nonfinite"

    return Case("extract_usage", raw, check)


@target("llm.call_parsers")
def t_call_parsers(g: Generators) -> Case:
    msg = g.message()

    def check(payload):
        tool_calls_of(payload)
        clean = sanitize(payload)
        json.dumps(clean, ensure_ascii=False)
        assert "role" in clean

    return Case("tool_calls_of/sanitize", msg, check)


@target("llm.parse_text_calls")
def t_parse_text_calls(g: Generators) -> Case:
    content = g.text() if g.rng.random() < 0.7 else g.scalar()

    def check(payload):
        parse_text_calls(payload, valid_names={"t", "look"})

    return Case("parse_text_calls", content, check)


@target("kernel.heal")
def t_heal(g: Generators) -> Case:
    msgs = g.messages()

    def check(payload):
        work = copy.deepcopy(payload)
        heal_orphan_tool_calls(work)
        prob = verify_pairing(work)
        assert not (prob and "没有对应 tool 消息" in prob), prob

    return Case("heal+verify", msgs, check)


@target("kernel.units")
def t_units(g: Generators) -> Case:
    msgs = g.messages()

    def check(payload):
        units = units_of(payload)
        assert [m for u in units for m in u] == payload, "units_of 不守恒"
        ok, how = check_rewrite(payload, payload)
        assert ok and how == "noop", (ok, how)

    return Case("units/rewrite", msgs, check)


@target("kernel.charge")
def t_charge(g: Generators) -> Case:
    b, u = g.budget(), g.usage()

    def check(payload):
        bb, uu = payload
        cost = bb.charge(uu)
        assert _finite_nonnegative(cost), f"cost={cost}"

    return Case("Budget.charge", (b, u), check)


@target("kernel.result")
def t_result(g: Generators) -> Case:
    u = g.usage()

    def check(payload):
        r = Result("answer", "x", usage=payload)
        assert _finite_nonnegative(r.reasoning_tokens)
        assert _finite_nonnegative(r.cache_hit_tokens)
        assert _finite_nonnegative(r.cache_miss_tokens)
        assert 0.0 <= r.cache_hit_rate <= 1.0, r.cache_hit_rate

    return Case("Result", u, check)


@target("kernel.estimate_repeat")
def t_estimate(g: Generators) -> Case:
    b = g.budget()
    cost_so_far = g.rng.choice([0, 1.5, 100])  # 负的 cost_so_far 不是合法输入
    step = g.rng.randint(-1, 10)
    msgs = g.messages()
    call_ = {"id": "c1", "name": "t", "arguments": g.scalar()}

    def check(payload):
        bb, csf, st, mm, cc = payload
        k = Kernel(MockLLM([]), lambda n, a: "ok",
                   stagnation_window=g.rng.choice([0, 2, 5]))
        est = k._estimate_step_cost(bb, csf, st, mm)
        assert math.isfinite(est) and est >= 0, est
        rep = k._track_repeat(cc, "result")
        assert rep >= 0

    return Case("estimate/repeat", (b, cost_so_far, step, msgs, call_), check)


@target("kernel.run")
def t_run(g: Generators) -> Case:
    script = g.llm_script()
    b = g.budget()
    b.steps = max(1, b.steps)  # steps<=0 时 run 直接返回 steps，是无意义的 fuzz
    max_calls = g.rng.choice([None, 1, 2])

    def dispatch(n, a):
        return g.rng.choice(["ok", None, {"x": 1}, ["a"]])

    def check(payload):
        sc, bb, mc = payload
        k = Kernel(MockLLM(sc), dispatch, retry_base=0,
                   max_calls_per_step=mc, stagnation_window=g.rng.choice([0, 3]))
        r = k.run(Task("x", budget=bb))
        assert r.reason in ("answer", "success", "steps", "budget", "interrupted", "fatal")
        json.dumps(r.messages, ensure_ascii=False)
        assert math.isfinite(r.cost)

    return Case("Kernel.run", (script, b, max_calls), check)



@target("kernel.interactive")
def t_interactive(g: Generators) -> Case:
    """交互式：inbox 里的畸形输入 + 答完等用户，不能崩、不能破坏历史。"""
    script = g.llm_script()
    b = g.budget()
    b.steps = max(1, min(b.steps, 12))     # 交互式一轮至少一次调用
    b.seconds = None                        # 墙钟交给默认，避免等用户时超时干扰
    junk = g.rng.choice([
        b"bytes",
        None,
        "",
        "   ",
        "x" * 10000,
        "\x00\x01",
        "你好",
        123,
        {},
        [],
    ])
    # 先把 junk 塞进队列，再放哨兵：drain 吃 junk，_await_user 吃哨兵
    items = [junk, None]

    def check(payload):
        sc, bb, seq = payload
        import queue as _q
        inbox = _q.Queue()
        for it in seq:
            inbox.put(it)
        k = Kernel(MockLLM(sc), lambda n, a: "ok", retry_base=0,
                   inbox=inbox, interactive=True, await_timeout=0.01)
        r = k.run(Task("x", budget=bb))
        assert r.reason in ("answer", "success", "steps", "budget", "interrupted", "fatal"), r.reason
        json.dumps(r.messages, ensure_ascii=False)
        assert math.isfinite(r.cost)
        # 历史必须仍是严格交替的（assistant.tool_calls 都有对应 tool）
        users = [m for m in r.messages if isinstance(m, dict) and m.get("role") == "user"]
        for m in users:
            assert isinstance(m.get("content"), str), "user 消息的 content 必须是 str"

    return Case("Kernel.interactive", (script, b, items), check)

@target("record.recorder")
def t_recorder(g: Generators) -> Case:
    events = [(g.text(10), g.rng.randint(-1, 20), g.message())
              for _ in range(g.rng.randint(0, 15))]

    def check(payload):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "r.jsonl"
            with Recorder(p, model="m") as rec:
                for kind, step, data in payload:
                    rec.append(kind, step, data)
            assert isinstance(load_messages(p), list)
            assert isinstance(read_events(p), list)
            assert isinstance(load_state(p), dict)

    return Case("Recorder", events, check)


@target("llm.openai")
def t_openai(g: Generators) -> Case:
    """mock urlopen：所有网络/HTTP/JSON/结构错误都必须被包装成 LLMError。"""
    kind = g.rng.choice(["http", "url", "timeout", "json", "struct"])
    llm = OpenAILLM(
        base_url=g.rng.choice([None, "http://x", "https://api.test/"]),
        api_key=g.rng.choice([None, "", "k"]),
        model=g.rng.choice([None, "m"]),
        extra_body=g.rng.choice([None, {}, {"x": 1}]),
        temperature=g.rng.choice([None, 0, 1.5]),
        timeout=g.rng.choice([0, 1, 180]),
    )
    return Case(f"OpenAI.{kind}", kind, lambda k: _check_openai(k, llm))


def _check_openai(kind: str, llm: OpenAILLM) -> None:
    orig = urllib.request.urlopen
    try:
        if kind == "http":
            def fake(*a, **kw):
                raise urllib.error.HTTPError(
                    "u", 500, "err", {}, io.BytesIO(b"err"))
        elif kind == "url":
            def fake(*a, **kw):
                raise urllib.error.URLError("no net")
        elif kind == "timeout":
            def fake(*a, **kw):
                raise TimeoutError("t")
        elif kind == "json":
            class Resp:
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read(self): return b"not json{{"
            fake = lambda *a, **kw: Resp()
        else:  # struct
            class Resp2:
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read(self): return json.dumps({"foo": "bar"}).encode()
            fake = lambda *a, **kw: Resp2()
        urllib.request.urlopen = fake
        try:
            llm.chat([], [])
        except LLMError:
            pass  # 预期：统一包装
    finally:
        urllib.request.urlopen = orig


@target("kernel.resume")
def t_resume(g: Generators) -> Case:
    """随机文件内容喂给 resume：只允许 FormatError / 空历史 ValueError。"""
    if g.rng.random() < 0.5:
        content = g.text(200)
    else:
        content = "\n".join(
            json.dumps({"kind": g.text(8), "seq": g.rng.randint(-1, 5),
                        "data": g.message()})
            for _ in range(g.rng.randint(0, 10))
        )
    return Case("resume", content, lambda c: _check_resume(c))


def _check_resume(content: str) -> None:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "r.jsonl"
        p.write_text(content, encoding="utf-8")
        k = Kernel(MockLLM([answer("x")]), lambda n, a: "ok", retry_base=0)
        try:
            k.resume(p, task=Task("x"), strict=False)
        except FormatError:
            pass
        except ValueError as e:
            if "没有可续跑的历史" not in str(e):
                raise  # 设计内的空历史报错是允许的
        finally:
            k.close()


# ============================================================
# 4. Fuzzer
# ============================================================

class Fuzzer:
    def __init__(self, seed: int, rounds: int, samples: int,
                 selected: list[str] | None = None,
                 max_findings: int = 50, no_minimize: bool = False):
        self.seed = seed
        self.rounds = rounds
        self.samples = samples
        self.selected = selected
        self.max_findings = max_findings
        self.no_minimize = no_minimize
        self.findings: list[Finding] = []
        self.runs = 0

    def run(self) -> list[Finding]:
        names = self.selected or list(TARGETS)
        for name in names:
            if name not in TARGETS:
                raise SystemExit(f"未知 target: {name}（--list 查看全部）")
        for rnd in range(1, self.rounds + 1):
            rng = random.Random(self.seed + rnd * 10007)
            g = Generators(rng)
            for name in names:
                for i in range(1, self.samples + 1):
                    if len(self.findings) >= self.max_findings:
                        return self.findings
                    self.runs += 1
                    case = TARGETS[name](g)
                    try:
                        case.check(case.payload)
                    except Exception as e:
                        self._record(name, rnd, i, case, e)
        return self.findings

    def _record(self, name: str, rnd: int, i: int, case: Case, error: Exception) -> None:
        errtxt = f"{type(error).__name__}: {error}"
        f = Finding(target=name, seed=self.seed, iteration=(rnd - 1) * self.samples + i,
                    error=errtxt, payload_repr=repr(case.payload)[:600])
        if not self.no_minimize:
            try:
                mini = minimize(case.check, case.payload, errtxt)
                f.minimized_repr = repr(mini)[:600]
            except Exception:
                pass  # 最小化失败不影响主发现
        self.findings.append(f)


# ============================================================
# 5. CLI
# ============================================================

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="core 包专用 fuzz 工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="有发现返回退出码 1，无发现返回 0（便于 CI 使用）。",
    )
    ap.add_argument("--seed", type=int, default=42, help="随机种子（默认 42，固定即可复现）")
    ap.add_argument("--rounds", type=int, default=20, help="轮数（默认 20）")
    ap.add_argument("--samples", type=int, default=300, help="每 target 每轮的样本数（默认 300）")
    ap.add_argument("--target", action="append", help="只跑指定 target，可重复；默认跑全部")
    ap.add_argument("--list", action="store_true", help="列出所有 target 后退出")
    ap.add_argument("--json", help="把发现写入 JSON 文件")
    ap.add_argument("--max-findings", type=int, default=50, help="达到该数量即停止（默认 50）")
    ap.add_argument("--no-minimize", action="store_true", help="跳过失败输入最小化（更快）")
    args = ap.parse_args(argv)

    if args.list:
        print("可用 target：")
        for name in TARGETS:
            print(f"  {name}")
        return 0

    fuzzer = Fuzzer(args.seed, args.rounds, args.samples, args.target,
                    args.max_findings, args.no_minimize)
    findings = fuzzer.run()

    print(f"seed={args.seed} rounds={args.rounds} samples={args.samples} "
          f"targets={len(args.target or TARGETS)} runs={fuzzer.runs}")
    if not findings:
        print("✓ 0 发现：所有不变量成立")
        return 0

    print(f"✗ {len(findings)} 项发现：")
    seen: set[str] = set()
    for f in findings:
        if f.key() in seen:
            continue
        seen.add(f.key())
        print(f"  [{f.target}] 第 {f.iteration} 次: {f.error}")
        if f.minimized_repr:
            print(f"    最小复现: {f.minimized_repr}")
        else:
            print(f"    输入: {f.payload_repr}")

    if args.json:
        Path(args.json).write_text(
            json.dumps([f.__dict__ for f in findings], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"报告已写入 {args.json}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
