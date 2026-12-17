"""运行时层基准：Session 相对「裸内核」多花多少。

三组对照，把「记录开销」和「runtime 层开销」分开：
  1. Kernel（无 recorder）—— 纯循环
  2. Kernel + Recorder —— 加上 JSONL 记录（1.0.x 就有的成本）
  3. Runtime + Session —— 再加线程、事件队列、meta、store

    python3 scripts/bench_runtime.py [repeat]
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cici import Budget, Kernel, MockLLM, Recorder, Task, answer, call  # noqa: E402
from cici.runtime import Runtime  # noqa: E402


def script():
    return [call("echo", {"text": f"v{i}"}) for i in range(20)] + [answer("done")]


def run_kernel():
    k = Kernel(MockLLM(script()), lambda n, a: a.get("text", ""), retry_base=0)
    k.run(Task(instruction="x", budget=Budget(steps=25)))


def run_kernel_recorded():
    tmp = Path(tempfile.mkdtemp())
    with Recorder(tmp / "r.jsonl") as rec:
        k = Kernel(MockLLM(script()), lambda n, a: a.get("text", ""), retry_base=0,
                   recorder=rec)
        k.run(Task(instruction="x", budget=Budget(steps=25)))


def run_session():
    tmp = Path(tempfile.mkdtemp())
    rt = Runtime(MockLLM(script()), root=tmp / "runs", workspace=tmp)
    s = rt.create()
    s.send("x")
    for _ in s.events():
        pass
    rt.close()


def run_session_sync():
    tmp = Path(tempfile.mkdtemp())
    rt = Runtime(MockLLM(script()), root=tmp / "runs", workspace=tmp)
    s = rt.create()
    s.send("x", sync=True)
    for _ in s.events():
        pass
    rt.close()


def best_of(fn, repeat):
    best = float("inf")
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best * 1000


def main(repeat=15):
    a = best_of(run_kernel, repeat)
    b = best_of(run_kernel_recorded, repeat)
    c = best_of(run_session, repeat)
    d = best_of(run_session_sync, repeat)
    print(f"Kernel（无 recorder）    {a:7.2f} ms")
    print(f"Kernel + Recorder        {b:7.2f} ms   （记录 +{b - a:.2f}）")
    print(f"Session（异步，默认）    {c:7.2f} ms   （跨线程事件 +{c - b:.2f}）")
    print(f"Session（sync=True）     {d:7.2f} ms   （runtime 层 +{d - b:.2f}）")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 15)
