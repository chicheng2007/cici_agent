"""内核演示：不含任何真实工具，用假分派器展示事件流。

    python3 -m cici.demo

放在 `cici/` 而不是 `cici/core/`：它是示例，不是内核的一部分。
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from . import Kernel, Task, Budget, MockLLM, Recorder, answer, call


def fake_dispatch(name: str, args: dict) -> str:
    if name == "look":
        return f"(假)工作区里有: {args.get('path', '.')} -> app.py, notes.txt"
    if name == "boom":
        raise RuntimeError("模拟工具崩溃")
    return f"(假)执行 {name} 成功"


def main() -> None:
    script = [
        call("look", {"path": "."}),
        call("boom", {}),
        call("look", {"path": "sub"}),
        answer("内核演示结束：flag{demo}"),
    ]

    def on_event(e):
        print(e)

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "demo.jsonl"
        with Recorder(path) as rec:
            k = Kernel(MockLLM(script), fake_dispatch, on_event=on_event, retry_base=0)
            k.recorder = rec
            r = k.run(Task(
                instruction="把工作区看一遍",
                budget=Budget(steps=10),
                success=lambda msgs: any("flag{demo}" in str(m.get("content", "")) for m in msgs),
            ))
        print("\n-- 结果 --")
        print(f"reason={r.reason} ok={r.ok} steps={r.steps} tokens={r.usage} cost={r.cost}")
        print(f"answer={r.answer}")
        print("\n-- 历史（%d 条，已落盘 %s）--" % (len(r.messages), path.name))
        for m in r.messages:
            show = {k: v for k, v in m.items() if k in ("role", "content", "tool_call_id", "tool_calls")}
            print(json.dumps(show, ensure_ascii=False)[:160])
        print(f"\nJSONL 行数: {len(path.read_text(encoding='utf-8').splitlines())}")


if __name__ == "__main__":
    main()
