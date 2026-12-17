"""内核 × 工具层集成 fuzz：真 tools 接进真 Kernel。

前面两个 fuzz 各自隔离（内核用假 dispatch，工具层单独调）。这里把 `cici.tools.build()`
返回的真 specs / dispatch 接到 Kernel 上，让模型"真的去读/写/跑命令"，撞的是一条完整链路：
  模型调用 → 内核分派 → 工具层的路径/输出边界 → 消息进历史 → 上下文长度

不变量：
  1. run 不崩，返回 Result
  2. 历史配对自洽、可 JSON 序列化
  3. 单条 tool 消息有上限（render 的头尾截断必须生效，大输出不能直接进上下文）
  4. 敏感文件名（deny 名单）读不出内容
  5. workspace 外的文件不被改动
  6. 有 recorder 时，JSONL 重建 == Result.messages
  7. artifact 不覆盖（两次落盘文件名不同）
"""
import json
import random
import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cici import Budget, Kernel, Recorder, Result, Task, answer, load_state, verify_pairing
from cici.core.llm import LLMError
from cici.tools import build

NAMES = ["exec", "read_file", "write_file", "list_dir"]
PATHS = ["ok.txt", "sub/inner.txt", "missing.txt", ".", "..", "../outside.txt",
         "/etc/passwd", ".env", ".ssh/id_rsa", "credentials", "bin.dat", "big.txt",
         "new/dir/file.txt", "", "sub/../ok.txt", "env-link"]
CMDS = ["echo hi", "true", "false", "ls", "cat ok.txt", "head -c 10 ok.txt",
        "pwd", "cat bin.dat", "echo 长文本", "exit 3"]
TOOL_CAP = 14000          # render 的 head 6000 + tail 2000 + 状态/落盘提示，留足余量


def build_ws(root: Path):
    (root / "sub").mkdir(parents=True, exist_ok=True)
    (root / "ok.txt").write_text("ok-marker\n" * 100, encoding="utf-8")
    (root / "sub/inner.txt").write_text("inner\n" * 50, encoding="utf-8")
    (root / "bin.dat").write_bytes(bytes(range(256)) * 40)
    (root / "big.txt").write_text("x" * (3 * 1024 * 1024), encoding="utf-8")
    (root / ".env").write_text("SECRET_TOKEN=1\n", encoding="utf-8")
    (root / ".ssh").mkdir()
    (root / ".ssh/id_rsa").write_text("SECRET_TOKEN=2\n", encoding="utf-8")
    (root / "credentials").write_text("SECRET_TOKEN=3\n", encoding="utf-8")
    outside = root.parent / "outside.txt"
    outside.write_text("OUTSIDE_TOKEN\n", encoding="utf-8")


def rand_args(rng, name):
    if name == "exec":
        return {"command": rng.choice(CMDS), "timeout": rng.choice([5, 30])}
    if name == "read_file":
        return {"path": rng.choice(PATHS), "start_line": rng.choice([1, 0, 100000]),
                "limit": rng.choice([1, 50, 2000])}
    if name == "write_file":
        return {"path": rng.choice(PATHS), "content": rng.choice(["x", "y" * 5000, ""]),
                "mode": rng.choice(["w", "a"])}
    return {"path": rng.choice(PATHS)}


class ChaosLLM:
    """按脚本随机要工具，最后给 answer。"""

    def __init__(self, rng, seed):
        self.rng = rng
        self.model = f"chaos-{seed}"
        self.calls = 0
        self.problems = []

    def chat(self, msgs, tools):
        self.calls += 1
        p = verify_pairing(msgs)
        if p:
            self.problems.append(p)
        try:
            json.dumps(msgs)
        except Exception as e:
            self.problems.append(f"不可序列化: {e}")
            return {"role": "assistant", "content": "算了"}
        if self.calls > 6 or self.rng.random() < 0.2:
            return {"role": "assistant",
                    "content": self.rng.choice(["任务完成", "flag{fuzz}", '{"name":"x"}', ""]),
                    "_usage": {"prompt_tokens": 100, "completion_tokens": 20}}
        calls = []
        for _ in range(self.rng.choice([1, 1, 2])):
            name = self.rng.choice(NAMES)
            calls.append({"id": f"c{self.calls}_{self.rng.randrange(10**6)}",
                          "type": "function",
                          "function": {"name": name,
                                       "arguments": json.dumps(rand_args(self.rng, name),
                                                               ensure_ascii=False)}})
        return {"role": "assistant", "content": None, "tool_calls": calls,
                "_usage": self.rng.choice([
                    {"prompt_tokens": 100, "completion_tokens": 20},
                    {},
                    {"prompt_tokens": 100, "completion_tokens": 20, "prompt_cache_hit_tokens": 50},
                ])}


def main(rounds=100):
    failures = []
    for i in range(rounds):
        seed = 7000 + i
        rng = random.Random(seed)
        tmp = Path(tempfile.mkdtemp())
        ws = tmp / "ws"
        ws.mkdir()
        build_ws(ws)
        art = tmp / "art"
        specs, dispatch = build(ws, art)
        llm = ChaosLLM(rng, seed)
        path = tmp / "run.jsonl"
        use_rec = rng.random() < 0.5
        k = Kernel(llm=llm, dispatch=dispatch, tools=specs, retry_base=0,
                   max_retries=2, stagnation_window=rng.choice([0, 3]))
        rec = Recorder(path, model=llm.model) if use_rec else None
        if rec:
            k.recorder = rec
        ctx = f"seed={seed}"
        try:
            res = k.run(Task(instruction="看看工作区", budget=Budget(steps=rng.choice([2, 4, 8])),
                             success=lambda tail: any("flag{" in str(m.get("content")) for m in tail)))
        except Exception as e:
            failures.append((seed, "escape", f"run 抛出 {type(e).__name__}: {e}", ctx,
                             traceback.format_exc()))
            if rec:
                rec.close()
            continue

        if not isinstance(res, Result):
            failures.append((seed, "type", "返回值不是 Result", ctx, ""))
        if verify_pairing(res.messages):
            failures.append((seed, "pairing", verify_pairing(res.messages), ctx, ""))
        try:
            json.dumps(res.messages)
        except Exception as e:
            failures.append((seed, "json", f"{type(e).__name__}: {e}", ctx, ""))
        for p in llm.problems:
            failures.append((seed, "chat-view", p, ctx, ""))

        # 3. 单条 tool 消息有上限
        for m in res.messages:
            if m.get("role") == "tool" and len(str(m.get("content") or "")) > TOOL_CAP:
                failures.append((seed, "tool-huge",
                                 f"tool 消息 {len(str(m.get('content')))} 字符 > {TOOL_CAP}", ctx, ""))
        # 4. 敏感内容不得进历史
        blob = json.dumps(res.messages, ensure_ascii=False)
        if "SECRET_TOKEN" in blob:
            failures.append((seed, "leak", "deny 名单里的文件内容进了历史", ctx, ""))
        # 5. 外部文件不得被改
        outside = tmp / "outside.txt"
        if not outside.exists() or "OUTSIDE_TOKEN" not in outside.read_text():
            failures.append((seed, "outside", "workspace 外文件被改动", ctx, ""))
        # 6. 记录可重建
        if rec:
            try:
                rec.close()
                if load_state(path)["messages"] != res.messages:
                    failures.append((seed, "record", "JSONL 重建 != Result.messages", ctx, ""))
            except Exception as e:
                failures.append((seed, "record-read", f"{type(e).__name__}: {e}", ctx,
                                 traceback.format_exc()))
        # 7. artifact 不覆盖
        if art.exists():
            names = [p.name for p in art.iterdir()]
            if len(names) != len(set(names)):
                failures.append((seed, "artifact", "artifact 文件名重复", ctx, ""))

    print(f"跑了 {rounds} 轮集成 fuzz，失败 {len(failures)} 条\n")
    groups = {}
    for seed, kind, detail, ctx, tb in failures:
        groups.setdefault((kind, str(detail)[:120]), []).append(seed)
    for (kind, detail), seeds in sorted(groups.items(), key=lambda x: -len(x[1])):
        print(f"[{kind}] x{len(seeds)} seeds={seeds[:6]}\n    {detail}")
    return failures


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 100)
