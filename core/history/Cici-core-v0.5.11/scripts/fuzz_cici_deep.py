"""Cici 内核深 fuzz（第二轮）：在 fuzz_cici.py 之上加六个维度。

新增维度：
  - 畸形 tools（function 不是 dict / 元素不是 dict）
  - keep_last_units / max_calls_per_step / stagnation_window 随机
  - 软停注入：tool_start 后按概率 request_stop（打 heal 哨兵路径）
  - 策略内调模型：before_call 里 report_external_usage
  - resume 链：一次不行来两次
  - 日志损坏：往 JSONL 尾部追加半截行 / 非 UTF-8 字节 / 无 run_id 的 message 行

不变量同 fuzz_cici.py：不逃逸、配对自洽、可序列化、每次发给 provider 的历史自洽、
不含被压缩器改写的内容、记录可重建、steps 不越预算。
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


def rand_args(rng):
    return rng.choice(["{}", '{"text": "hi"}', '{"a": {"b": 1}}', '{"x": ', None,
                       {"path": "."}, '```json\n{"k": 1}\n```', "'single'"])


def rand_call(rng):
    c = {"type": "function",
         "function": {"name": rng.choice(NAMES), "arguments": rand_args(rng)}}
    if rng.random() < 0.75:
        c["id"] = f"id_{rng.randrange(1000)}"
    if rng.random() < 0.05:
        c = {"type": "function", "function": {"name": "echo"}}
    return c


def rand_tools(rng):
    if rng.random() < 0.2:                      # 畸形 tools
        return rng.choice([
            [{"type": "function", "function": "not-a-dict"}],
            [None, 42, "str"],
            [],
            [{"function": {"name": ""}}, {"function": {}}],
        ])
    return [{"type": "function", "function": {"name": n, "parameters": {}}} for n in NAMES]


def rand_usage(rng):
    roll = rng.random()
    if roll < 0.2:
        return {"prompt_tokens": 100, "completion_tokens": 20}
    if roll < 0.4:
        return {"prompt_tokens": 100, "completion_tokens": 20,
                "prompt_cache_hit_tokens": 60, "prompt_cache_miss_tokens": 40}
    if roll < 0.55:
        return {"prompt_tokens": 10, "completion_tokens": 5, "prompt_cache_hit_tokens": 999}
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
        self.seen.append(copy.deepcopy(msgs))

    def chat(self, msgs, tools):
        self.calls += 1
        self._check(msgs)
        roll = self.rng.random()
        if self.calls > 8 or roll < 0.18:
            msg = {"role": "assistant", "content": self.rng.choice(CONTENTS)}
        elif roll < 0.26:
            raise LLMError("HTTP 500 chaos", retryable=self.rng.random() < 0.7)
        elif roll < 0.32:
            raise LLMError("HTTP 400 invalid", retryable=False)
        else:
            calls = [rand_call(self.rng) for _ in range(self.rng.choice([1, 1, 2, 3, 5]))]
            msg = {"role": "assistant", "content": self.rng.choice([None, "", "先看看"]),
                   "tool_calls": calls}
        if self.rng.random() < 0.2:
            pass
        else:
            msg["_usage"] = rand_usage(self.rng)
        if self.rng.random() < 0.2:
            msg["reasoning_content"] = "思考"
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


def make_before(rng, kernel_holder):
    mode = rng.choice([0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9])
    report = rng.random() < 0.2

    def f(msgs):
        k = kernel_holder.get("k")
        if k is not None and report:
            k.report_external_usage("compact", rand_usage(rng))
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
    return Budget(
        steps=rng.choice([0, 1, 2, 5, 40, None]),
        cost=rng.choice([None, None, 0, 0.0001, 1.0]),
        seconds=rng.choice([None, None, 0.05, 1.0]),
        tokens=rng.choice([None, None, 10, 100000]),
        price_in=rng.choice([0.0, 1.0]),
        price_out=rng.choice([0.0, 4.0]),
        meter_blind_limit=rng.choice([0, 1, 3]),
    )


def check(cond, msg, ctx):
    if not cond:
        raise AssertionError(f"{msg} | {ctx}")


def corrupt_log(path: Path, rng):
    mode = rng.randrange(4)
    with path.open("ab") as fh:
        if mode == 0:
            fh.write(b"\xff\xfe broken utf8\n")
        elif mode == 1:
            fh.write(b'{"v":1,"run_id":"x","seq":\n')
        elif mode == 2:
            fh.write(b'{"kind":"message","data":{"role":"tool"}}\n')
        else:
            fh.write(b"\n\n\x00\n")


def run_one(seed, rng, failures):
    tmp = tempfile.mkdtemp()
    path = Path(tmp) / "run.jsonl"
    use_rec = rng.random() < 0.7
    budget = make_budget(rng)
    llm = ChaosLLM(rng, seed)
    dispatch = make_dispatch(rng)
    tools = rand_tools(rng)
    holder = {}
    before = make_before(rng, holder) if rng.random() < 0.8 else None
    success = make_success(rng)
    stop_prob = rng.choice([0.0, 0.0, 0.15])

    def on_event(e):
        if stop_prob and e.kind == "tool_start" and rng.random() < stop_prob:
            k.request_stop()

    k = Kernel(llm=llm, dispatch=dispatch, tools=tools, before_call=before,
               on_event=on_event, retry_base=0, max_retries=rng.choice([1, 2, 4]),
               keep_last_units=rng.choice([0, 0, 1, 2, 4]),
               max_calls_per_step=rng.choice([None, None, 1, 2]),
               stagnation_window=rng.choice([0, 0, 2, 3]))
    holder["k"] = k
    rec = Recorder(path, model=llm.model) if use_rec else None
    if rec:
        k.recorder = rec
    ctx = f"seed={seed} budget={budget} tools={len(tools)} stop={stop_prob}"

    try:
        res = k.run(Task(instruction="fuzz 题面", budget=budget, success=success))
    except Exception as e:
        failures.append((seed, "escape", f"run() 抛出 {type(e).__name__}: {e}", ctx,
                         traceback.format_exc()))
        if rec:
            rec.close()
        return

    check(isinstance(res, Result), "返回值不是 Result", ctx)
    check(res.reason in ("answer", "success", "steps", "budget", "interrupted", "fatal"),
          f"未知 reason={res.reason}", ctx)
    p = verify_pairing(res.messages)
    check(p is None, f"Result.messages 配对坏了: {p}", ctx)
    try:
        json.dumps(res.messages)
    except Exception as e:
        failures.append((seed, "json-result", f"消息不可序列化: {type(e).__name__}: {e}", ctx, ""))
    for kind, detail in llm.problems:
        failures.append((seed, f"chat-{kind}", detail, ctx, ""))
    if isinstance(budget.steps, int) and budget.steps >= 0:
        check(res.steps <= budget.steps, f"steps={res.steps} 越过预算 {budget.steps}", ctx)
    check(res.cost >= 0, f"cost 为负: {res.cost}", ctx)

    if not rec:
        return
    try:
        rec.close()
        if rng.random() < 0.3:
            corrupt_log(path, rng)
        rebuilt = load_state(path)["messages"]
        if rebuilt != res.messages:
            failures.append((seed, "record-mismatch",
                             f"load_state 重建 {len(rebuilt)} 条 != Result {len(res.messages)} 条",
                             ctx, ""))
    except Exception as e:
        failures.append((seed, "record-read", f"记录不可重建: {type(e).__name__}: {e}", ctx,
                         traceback.format_exc()))
        return

    if rng.random() < 0.5:
        try:
            k2 = Kernel(llm=ChaosLLM(rng, seed), dispatch=dispatch, retry_base=0, max_retries=2,
                        tools=tools)
            r2 = k2.resume(path, task=Task(instruction="fuzz 题面", budget=make_budget(rng),
                                          success=make_success(rng)))
            check(isinstance(r2, Result), "resume 返回值不是 Result", ctx)
            check(verify_pairing(r2.messages) is None, "resume 后配对坏了", ctx)
            if rng.random() < 0.25:
                k3 = Kernel(llm=ChaosLLM(rng, seed), dispatch=dispatch, retry_base=0,
                            max_retries=2, tools=tools)
                r3 = k3.resume(path, task=Task(instruction="fuzz 题面", budget=make_budget(rng)))
                check(verify_pairing(r3.messages) is None, "二次 resume 后配对坏了", ctx)
                k3.close()
            k2.close()
        except Exception as e:
            failures.append((seed, "resume-escape", f"resume 抛出 {type(e).__name__}: {e}", ctx,
                             traceback.format_exc()))


def main(rounds=300):
    failures = []
    for i in range(rounds):
        seed = 9000 + i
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
        groups.setdefault((kind, detail.split("|")[0].strip()[:130]), []).append(seed)
    for (kind, detail), seeds in sorted(groups.items(), key=lambda x: -len(x[1])):
        print(f"[{kind}] x{len(seeds)}  seeds={seeds[:6]}")
        print(f"    {detail}")
    return failures


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 300)
