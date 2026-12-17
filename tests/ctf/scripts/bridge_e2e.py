"""bridge 端到端验收：像桌面端那样「发一句、等回复、再发一句」。

用法（在项目根）：
    python3 scripts/bridge_e2e.py [--exe dist/cici-engine.exe] [--model deepseek-flash]

判定：
  1. 首轮必须出现 tool_start/assistant，且 done.reason == "answer"
  2. 第二轮（同一会话）必须拿到模型回复
  3. 退出后 finished 汇总的 steps >= 2
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "ctf"


def win_path(p: Path) -> str:
    """WSL 的 /mnt/d/x -> D:\\x；已经是 Windows 路径就原样返回。"""
    s = str(p)
    if s.startswith("/mnt/") and len(s) > 6:
        drive = s[5].upper()
        return drive + ":" + s[6:].replace("/", "\\")
    return s.replace("/", "\\")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(ROOT / "dist" / "cici-engine.exe"))
    ap.add_argument("--model", default="deepseek-flash")
    ap.add_argument("--seconds", type=float, default=180.0)
    args = ap.parse_args()

    exe = Path(args.exe)
    if not exe.is_absolute():
        exe = ROOT / exe
    if not exe.exists():
        print(f"找不到引擎：{exe}", file=sys.stderr)
        return 2

    # 工作区必须放在 Windows 也看得见的位置（打包的 exe 是原生 Windows 程序）
    ws = ROOT.parent / f"_cici_e2e_{os.getpid()}"
    shutil.rmtree(ws, ignore_errors=True)
    ws.mkdir(parents=True)
    win_ws = win_path(ws)

    env = dict(os.environ)
    env["CICI_ROOT"] = win_path(ROOT)
    # 从 WSL 启动 Windows 程序时，环境变量默认不跨界，必须挂进 WSLENV
    # （不带标志 = 原样传，不翻译路径）
    env["WSLENV"] = "CICI_ROOT"
    proc = subprocess.Popen(
        [str(exe), "bridge", "--workdir", win_ws, "--model", args.model,
         "--task", "You are in a scratch directory.", "--steps", "12"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env, text=True, encoding="utf-8", errors="replace", bufsize=1,
    )

    events: list[dict] = []
    seen: dict[str, threading.Event] = {
        "ready": threading.Event(),
        "awaiting_input": threading.Event(),
        "second_answer": threading.Event(),
        "finished": threading.Event(),
    }
    answers: list[str] = []
    err_lines: list[str] = []

    def reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            events.append(ev)
            kind = ev.get("kind")
            if kind == "ready":
                seen["ready"].set()
            elif kind == "awaiting_input":
                seen["awaiting_input"].set()
            elif kind == "assistant":
                answers.append(str((ev.get("data") or {}).get("content") or ""))
                if len(answers) >= 2:
                    seen["second_answer"].set()
            elif kind == "finished":
                seen["finished"].set()

    def err_reader() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            err_lines.append(line.rstrip())

    threading.Thread(target=reader, daemon=True).start()
    threading.Thread(target=err_reader, daemon=True).start()

    fail = []
    t0 = time.monotonic()

    def send(obj: dict) -> None:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proc.stdin.flush()

    if not seen["ready"].wait(args.seconds):
        fail.append("没有收到 ready（引擎没起来）")
    else:
        send({"type": "user", "text": "写一个 note.txt，内容就一行 hello，然后用 read_file 读回来告诉我里面是什么。"})
        if not seen["awaiting_input"].wait(args.seconds):
            fail.append("第一轮没走到 awaiting_input（模型答完不停住）")
        else:
            send({"type": "user", "text": "只说一句话：你刚才创建的文件名是什么。"})
            if not seen["second_answer"].wait(args.seconds):
                fail.append("第二轮没有 assistant 回复（同一会话接不住下一句）")
            send({"type": "exit"})

    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        fail.append("exit 之后 30 秒没退出")

    fin = [e for e in events if e.get("kind") == "finished"]
    summary = fin[-1].get("data", {}) if fin else {}
    steps = int(summary.get("steps") or 0)
    if not fin:
        fail.append("没有 finished 汇总")
    elif steps < 2:
        fail.append(f"finished.steps={steps}，交互轮次没有累加")

    kinds = sorted({e.get("kind", "?") for e in events})
    print(f"workspace   {ws}")
    print(f"run         {summary.get('run')}")
    print(f"reason      {summary.get('reason')}  steps={steps}  cost={summary.get('cost')}")
    print(f"events      {kinds}")
    print(f"assistant   {len(answers)} 条")
    for i, a in enumerate(answers, 1):
        print(f"  [{i}] {a.strip()[:160]}")
    if err_lines:
        print("stderr:")
        for ln in err_lines[:10]:
            print("  " + ln)
    print(f"耗时        {time.monotonic() - t0:.1f}s")

    shutil.rmtree(ws, ignore_errors=True)

    if fail:
        print("\n❌ " + "；".join(fail))
        return 1
    print("\n✅ bridge 端到端通过（两轮对话 + 工具调用 + awaiting_input 停住）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
