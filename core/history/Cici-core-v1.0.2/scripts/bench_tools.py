"""工具层热路径基准：dispatch 一次读/列/执行 + 输出渲染 + 环境脱敏。

    python3 scripts/bench_tools.py [repeat]

跨版本对比：两个版本目录各跑一次，或交替跑多轮取最小。
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cici.tools import build  # noqa: E402
from cici.tools.output import clean_env, render  # noqa: E402


def best_of(fn, repeat):
    best = float("inf")
    for _ in range(repeat):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best * 1000


def main(repeat=3):
    tmp = Path(tempfile.mkdtemp())
    ws = tmp / "ws"
    ws.mkdir()
    (ws / "ok.txt").write_text("x" * 2000, encoding="utf-8")
    (ws / "sub").mkdir()
    for i in range(50):
        (ws / "sub" / f"f{i}.txt").write_text("y" * 100, encoding="utf-8")
    specs, dispatch = build(ws, tmp / "art")

    env = {"PATH": "/usr/bin", "HOME": "/home/x", "LANG": "C.UTF-8",
           "AWS_ACCESS_KEY_ID": "AKIA", "GITHUB_TOKEN": "ghp", "RANDOM_VAR": "1"}
    payload = ("line\n" * 4000).encode()

    rows = [
        ("dispatch read_file ×500", best_of(lambda: [dispatch("read_file", {"path": "ok.txt"}) for _ in range(500)], repeat)),
        ("dispatch list_dir ×500", best_of(lambda: [dispatch("list_dir", {"path": "sub"}) for _ in range(500)], repeat)),
        ("dispatch exec(true) ×100", best_of(lambda: [dispatch("exec", {"command": "true"}) for _ in range(100)], max(2, repeat - 1))),
        ("render 20KB ×2000", best_of(lambda: [render(tool="exec", call="x", data=payload) for _ in range(2000)], repeat)),
        ("clean_env ×5000", best_of(lambda: [clean_env(env) for _ in range(5000)], repeat)),
    ]
    print(f"\n== bench_tools（{repeat} 轮取最小）==")
    for name, ms in rows:
        print(f"  {name:<30} {ms:8.2f} ms")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 3)
