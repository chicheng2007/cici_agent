"""内核热路径基准：改模块结构/加护栏之后，用它证明没有退化。

    python3 scripts/bench_core.py            # 3 轮取最小
    python3 scripts/bench_core.py 5          # 5 轮

跨版本对比：在两个版本目录里各跑一次，或把两次输出对齐比较。
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cici import Budget, Kernel, MockLLM, Recorder, Task, answer, call  # noqa: E402
from cici.core.kernel import check_rewrite, units_of  # noqa: E402
from cici.core.parsing import parse_text_calls  # noqa: E402


def best_of(fn, repeat):
    best = float("inf")
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best * 1000  # ms


def make_history(units=200):
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "题"}]
    for i in range(units):
        cid = f"c{i}"
        msgs.append({"role": "assistant", "content": None,
                     "tool_calls": [{"id": cid, "type": "function",
                                     "function": {"name": "echo", "arguments": "{}"}}]})
        msgs.append({"role": "tool", "tool_call_id": cid, "name": "echo",
                     "content": f"结果 {i} " + "x" * 200})
    return msgs


def run_kernel():
    script = [call("echo", {"text": f"v{i}"}) for i in range(20)] + [answer("done")]
    k = Kernel(MockLLM(script), lambda n, a: a.get("text", ""), retry_base=0)
    k.run(Task(instruction="x", budget=Budget(steps=25)))


def rec_append():
    with tempfile.TemporaryDirectory() as d:
        rec = Recorder(Path(d) / "r.jsonl")
        for i in range(2000):
            rec.append("message", i, {"role": "assistant", "content": f"m{i}"})
        rec.close()


def main(repeat=3):
    hist = make_history()
    new = hist[:2] + hist[-4:] + [{"role": "system", "content": "[摘要]"}]
    text = 'Action: look\n{"path": "a"}\nAction: read_file\n{"path": "b"}'
    rows = [
        ("Kernel.run 21 步 ×30", best_of(lambda: [run_kernel() for _ in range(30)], repeat)),
        ("Recorder.append ×2000（含锁+stat）", best_of(rec_append, max(2, repeat - 1))),
        ("check_rewrite ×200（200 单元历史）",
         best_of(lambda: [check_rewrite(hist, new) for _ in range(200)], repeat)),
        ("units_of ×2000（200 单元）", best_of(lambda: [units_of(hist) for _ in range(2000)], repeat)),
        ("parse_text_calls ×2000",
         best_of(lambda: [parse_text_calls(text, valid_names={"look", "read_file"}) for _ in range(2000)], repeat)),
    ]
    print(f"\n== bench_core（{repeat} 轮取最小）==")
    for name, ms in rows:
        print(f"  {name:<38} {ms:8.2f} ms")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 3)
