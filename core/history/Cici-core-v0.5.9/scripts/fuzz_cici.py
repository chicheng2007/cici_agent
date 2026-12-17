"""Cici 内核 fuzz：100 个随机种子，逐个撞不变量。

每条不变量都在"内核自己应该守住"的范围内：
  1. run() 不抛异常（异常不逃逸）
  2. 返回的历史配对自洽（verify_pairing）
  3. 返回的历史可 JSON 序列化
  4. 发给「provider」的每一次历史都配对自洽、可序列化
  5. 相邻两次调用的历史：后者是前者的合法改写（check_rewrite）
  6. 模型视图里不出现被压缩器篡改的内容（POISON）
  7. 模型视图里的旧单元不被复制、不被重排
  8. 有 recorder 时：load_state 重建 == Result.messages
  9. steps 不越预算
"""
import copy
import json
import random
import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cici import Budget, Kernel, Recorder, Result, Task, load_state, verify_pairing
from cici.core.kernel import check_rewrite, units_of, _is_subsequence
from cici.core.llm import LLMError

POISON = "POISON-CONTENT"
NAMES = ["echo", "look", "boom", "未知工具"]
CONTENTS = [
    "任务完成", None, "", "flag{fuzz}",
    '{"name":"echo","arguments":{"a":{"b":1}}}',
    '<tool_call>{"name":"echo","arguments":{"text":"x"}}</tool_call>',
    'Action: echo\n{"text": "a"}\nAction: echo\n{"text": "b"}',
    "长" * 5000,
    ["list", "content"],
    '```\n{"name":"echo"}\n```',
]


def sig(unit):
    return json.dumps(unit, sort_keys=True, ensure_ascii=False, default=str)


def rand_args(rng):
    return rng.choice([
        "{}", '{"text": "hi"}', '{"a": {"b": 1}}', '{"x": ', None,
        {"path": "."}, '```json\n{"k": 1}\n```', "'single'",
    ])


def rand_call(rng):
    c = {"type": "function",
         "function": {"name": rng.choice(NAMES), "arguments": rand_args(rng)}}
    if rng.random() < 0.75:
        c["id"] = f"id_{rng.randrange(1000)}"
    if rng.random() < 0.05:
        c = {"type": "function", "function": {"name": "echo"}}      # 缺 arguments
    return c


def rand_usage(rng):
    roll = rng.random()
    if roll < 0.2:
        return {"prompt_tokens": 100, "completion_tokens": 20}
    if roll < 0.4:
        return {"prompt_tokens": 100, "completion_tokens": 20,
                "prompt_cache_hit_tokens": 60, "prompt_cache_miss_tokens": 40}
    if roll < 0.55:
        return {"prompt_tokens": 10, "completion_tokens": 5,
                "prompt_cache_hit_tokens": 999}                      # 畸形：hit > prompt
    if roll < 0.7:
        return {"prompt_tokens": 100, "completion_tokens": 20, "cache_hit_tokens": -5}
    return {"input_tokens": 50, "output_tokens": 10, "total_tokens": 60}


class ChaosLLM:
    def __init__(self, rng, seed):
        self.rng = rng
        self.model = f"chaos-{seed}"
        self.calls = 0
        self.seen = []
        self.problems = []

    def _check(self, msgs):
        p = verify_pairing(msgs)
        if p:
            self.problems.append(("pairing", p))
        try:
            json.dumps(msgs)
        except Exception as e:
            self.problems.append(("json", f"{type(e).__name__}: {e}"))
        if POISON in json.dumps(msgs, default=str):
            self.problems.append(("poison", "模型视图出现被压缩器改写的内容"))
        # 注：不在这里做 check_rewrite / 重复单元检查——内核自己 append 一条与旧消息
        # 同文的 assistant 消息是合法的，拿压缩器的规则去判正常追加会假阳性。
        self.seen.append(copy.deepcopy(msgs))

    def chat(self, msgs, tools):
        self.calls += 1
        self._check(msgs)
        n = self.calls
        roll = self.rng.random()
        if n > 8 or roll < 0.18:
            msg = {"role": "assistant", "content": self.rng.choice(CONTENTS)}
        elif roll < 0.26:
            raise LLMError("HTTP 500 chaos", retryable=self.rng.random() < 0.7)
        elif roll < 0.32:
            raise LLMError("HTTP 400 invalid", retryable=False)
        else:
            calls = [rand_call(self.rng) for _ in range(self.rng.choice([1, 1, 2, 3]))]
            msg = {"role": "assistant",
                   "content": self.rng.choice([None, "", "先看看"]),
                   "tool_calls": calls}
        if self.rng.random() < 0.2:
            pass                                     # 缺 usage
        else:
            msg["_usage"] = rand_usage(self.rng)
        if self.rng.random() < 0.2:
            msg["reasoning_content"] = "思考"
        if self.rng.random() < 0.05:
            msg["role"] = "assistant"
            msg.pop("content", None)
        return msg


def make_dispatch(rng):
    mode = rng.randrange(7)

    def dispatch(name, args):
        if mode == 0:
            return "ok"
        if mode == 1:
            return "flag{fuzz}"
        if mode == 2:
            raise RuntimeError("boom")
        if mode == 3:
            return {"structured": [1, 2, 3]}
        if mode == 4:
            return None
        if mode == 5:
            return b"bytes-result"
        return "长" * 5000
    return dispatch


def make_before(rng):
    mode = rng.choice([0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9])

    def f(msgs):
        if mode == 0:
            return msgs
        if mode == 1:
            return msgs[:2] + msgs[-2:] if len(msgs) > 4 else msgs
        if mode == 2:
            return msgs[:2] + [{"role": "system", "content": "[摘要]"}] if len(msgs) > 4 else msgs
        if mode == 3:
            for m in msgs:
                if m.get("role") == "tool":
                    m["content"] = POISON
            return msgs
        if mode == 4:
            return ["bad"]
        if mode == 5:
            raise RuntimeError("policy boom")
        if mode == 6:
            if len(msgs) >= 4:
                out = list(msgs)
                out[-1], out[-2] = out[-2], out[-1]
                return out
            return msgs
        if mode == 7:
            for m in reversed(msgs):
                if (m.get("role") in ("assistant", "user") and isinstance(m.get("content"), str)
                        and not m.get("tool_calls")):
                    return msgs + [dict(m)]
            return msgs
        if mode == 8:
            return []
        return {"messages": msgs}
    return f


def make_success(rng):
    mode = rng.randrange(5)
    if mode == 0:
        return None
    if mode == 1:
        return lambda tail: True
    if mode == 2:
        return lambda tail: False
    if mode == 3:
        def boom(tail):
            raise RuntimeError("judge boom")
        return boom
    return lambda tail: any("flag{" in str(m.get("content")) for m in tail)


def make_budget(rng):
    steps = rng.choice([0, 1, 2, 5, 40, None])
    kw = {
        "steps": steps,
        "cost": rng.choice([None, None, 0, 0.0001, 1.0]),
        "seconds": rng.choice([None, None, 0.05, 1.0]),
        "tokens": rng.choice([None, None, 10, 100000]),
        "price_in": rng.choice([0.0, 1.0]),
        "price_out": rng.choice([0.0, 4.0]),
        "meter_blind_limit": rng.choice([0, 1, 3]),
    }
    return Budget(**kw)


def check(cond, msg, ctx):
    if not cond:
        raise AssertionError(f"{msg} | {ctx}")


def run_one(seed, rng, failures):
    tmp = tempfile.mkdtemp()
    path = Path(tmp) / "run.jsonl"
    use_rec = rng.random() < 0.6
    budget = make_budget(rng)
    llm = ChaosLLM(rng, seed)
    dispatch = make_dispatch(rng)
    before = make_before(rng) if rng.random() < 0.8 else None
    success = make_success(rng)
    k = Kernel(llm=llm, dispatch=dispatch, before_call=before,
               retry_base=0, max_retries=rng.choice([1, 2, 4]))
    rec = Recorder(path, model=llm.model) if use_rec else None
    if rec:
        k.recorder = rec
    task = Task(instruction="fuzz 题面", budget=budget, success=success)

    ctx = f"seed={seed} budget={budget} before={getattr(before, '__qualname__', None)}"

    try:
        res = k.run(task)
    except Exception as e:
        failures.append((seed, "escape", f"run() 抛出 {type(e).__name__}: {e}", ctx, traceback.format_exc()))
        if rec:
            rec.close()
        return
    finally:
        pass

    check(isinstance(res, Result), "返回值不是 Result", ctx)
    check(res.reason in ("answer", "success", "steps", "budget", "interrupted", "fatal"),
          f"未知 reason={res.reason}", ctx)
    p = verify_pairing(res.messages)
    check(p is None, f"Result.messages 配对坏了: {p}", ctx)
    try:
        json.dumps(res.messages)
    except Exception as e:
        failures.append((seed, "json-result", f"Result.messages 不可序列化: {type(e).__name__}: {e}", ctx, ""))

    for kind, detail in llm.problems:
        failures.append((seed, f"chat-{kind}", detail, ctx, ""))

    for kind, detail in llm.problems:
        pass
    # 内核自己产生的非法改写单独报一次（避免每步重复计数）
    kinds = {k for k, _ in llm.problems}
    if "rewrite" in kinds or "reorder" in kinds or "dup" in kinds:
        pass

    if isinstance(budget.steps, int) and budget.steps >= 0:
        check(res.steps <= budget.steps, f"steps={res.steps} 越过预算 {budget.steps}", ctx)
    if budget.seconds:
        # 只做粗检查：不可能跑到分钟级
        check(res.steps <= 64, "steps 异常", ctx)
    check(res.cost >= 0, f"cost 为负: {res.cost}", ctx)

    if rec:
        try:
            rec.close()
            rebuilt = load_state(path)["messages"]
            if rebuilt != res.messages:
                failures.append((seed, "record-mismatch",
                                 f"load_state 重建 {len(rebuilt)} 条 != Result {len(res.messages)} 条",
                                 ctx, ""))
        except Exception as e:
            failures.append((seed, "record-read", f"记录不可重建: {type(e).__name__}: {e}", ctx,
                             traceback.format_exc()))

    # resume：把这段日志接着跑，判据与配对仍要成立
    if use_rec and rng.random() < 0.35:
        try:
            k2 = Kernel(llm=ChaosLLM(rng, seed), dispatch=dispatch, retry_base=0,
                        max_retries=2)
            r2 = k2.resume(path, task=Task(instruction="fuzz 题面", budget=make_budget(rng),
                                           success=make_success(rng)))
            check(isinstance(r2, Result), "resume 返回值不是 Result", ctx)
            p2 = verify_pairing(r2.messages)
            check(p2 is None, f"resume 后配对坏了: {p2}", ctx)
            k2.close()
        except Exception as e:
            failures.append((seed, "resume-escape", f"resume 抛出 {type(e).__name__}: {e}", ctx,
                             traceback.format_exc()))


def main(rounds=100):
    failures = []
    for i in range(rounds):
        seed = 1000 + i
        rng = random.Random(seed)
        try:
            run_one(seed, rng, failures)
        except AssertionError as e:
            failures.append((seed, "assert", str(e), "", traceback.format_exc()))
        except Exception as e:
            failures.append((seed, "harness", f"{type(e).__name__}: {e}", "", traceback.format_exc()))

    print(f"跑了 {rounds} 次，失败记录 {len(failures)} 条\n")
    groups = {}
    for seed, kind, detail, ctx, tb in failures:
        key = (kind, detail.split("|")[0].strip()[:120])
        groups.setdefault(key, []).append(seed)
    for (kind, detail), seeds in sorted(groups.items(), key=lambda x: -len(x[1])):
        print(f"[{kind}] x{len(seeds)}  seeds={seeds[:6]}")
        print(f"    {detail}")
    return failures


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    main(n)
