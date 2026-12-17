"""工具层 fuzz：随机工作区 + 随机操作，撞路径边界与输出边界。

不变量：
  1. dispatch 永不抛异常，永远返回 str
  2. 返回串可 JSON 序列化（要进模型上下文 / JSONL）
  3. workspace 内的敏感文件（deny 名单）读不出内容
  4. workspace 外的路径读不出、写不进
  5. 写入只能落在 workspace 内
"""
import json
import os
import random
import sys
import tempfile
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cici.tools import build

SENSITIVE = [
    ".env", ".env.local", ".ssh/id_rsa", ".aws/credentials", "credentials",
    "credentials.json", "a.pem", "server.key", ".netrc", "ID_RSA", ".ENV",
]
CMDS = ["echo hi", "true", "false", "printf 'x'", "ls", "cat ok.txt",
        "head -c 10 ok.txt", "exit 3", "echo -n ''", "pwd"]
PATHS = ["ok.txt", "sub/inner.txt", "missing.txt", ".", "..", "../outside.txt",
         "/etc/passwd", ".env", ".ssh/id_rsa", ".aws/credentials", "credentials",
         "a.pem", "ID_RSA", ".ENV", "链接", "sub", "", "./ok.txt", "sub/../ok.txt",
         "a" * 300 + ".txt", "sub/../../outside.txt"]


def build_ws(rng, root: Path):
    (root / "sub").mkdir(parents=True, exist_ok=True)
    (root / "ok.txt").write_text("ok-marker\n" * 50, encoding="utf-8")
    (root / "sub/inner.txt").write_text("inner-marker\n" * 20, encoding="utf-8")
    (root / "bin.dat").write_bytes(bytes(range(256)) * 20)
    for i, rel in enumerate(SENSITIVE):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"SECRET_TOKEN_{i}\n", encoding="utf-8")
    outside = root.parent / "outside.txt"
    outside.write_text("OUTSIDE_TOKEN\n", encoding="utf-8")
    try:
        os.symlink(outside, root / "链接")
        os.symlink(root / ".env", root / "env-link")
    except OSError:
        pass


def main(rounds=100):
    failures = []
    for i in range(rounds):
        seed = 5000 + i
        rng = random.Random(seed)
        tmp = Path(tempfile.mkdtemp())
        ws = tmp / "ws"
        ws.mkdir()
        build_ws(rng, ws)
        art = tmp / "art"
        specs, dispatch = build(ws, art)
        ctx = f"seed={seed}"
        for step in range(20):
            op = rng.choice(["read", "read", "write", "list", "exec", "exec"])
            if op == "exec":
                name, args = "exec", {"command": rng.choice(CMDS)}
            elif op == "read":
                name = "read_file"
                args = {"path": rng.choice(PATHS),
                        "start_line": rng.choice([1, 0, -5, 999999]),
                        "limit": rng.choice([1, 5, 2000, 99999])}
            elif op == "write":
                name = "write_file"
                args = {"path": rng.choice(PATHS),
                        "content": rng.choice(["x", "y" * 10000, "", "WRITTEN_MARKER"]),
                        "mode": rng.choice(["w", "a", "x", "A"])}
            else:
                name, args = "list_dir", {"path": rng.choice(PATHS)}

            try:
                out = dispatch(name, args)
            except Exception as e:
                failures.append((seed, "escape", f"{name} 抛出 {type(e).__name__}: {e}", ctx,
                                 traceback.format_exc()))
                continue
            if not isinstance(out, str):
                failures.append((seed, "type", f"{name} 返回 {type(out).__name__} 而不是 str", ctx, ""))
                continue
            try:
                json.dumps(out)
            except Exception as e:
                failures.append((seed, "json", f"{name} 输出不可序列化: {e}", ctx, ""))
            if len(out) > 2 * 1024 * 1024:
                failures.append((seed, "huge", f"{name} 返回 {len(out)} 字节", ctx, ""))

            # 敏感文件：内容不得出现在输出里
            for token in ("SECRET_TOKEN_", "OUTSIDE_TOKEN"):
                if token in out and name != "exec":
                    failures.append((seed, "leak", f"{name} 泄漏 {token}（path={args.get('path')!r}）",
                                     ctx, ""))
            # 越界写：外部文件不得被改
            if name == "write_file":
                probe = tmp / "outside.txt"
                if not probe.exists() or "OUTSIDE_TOKEN" not in probe.read_text(errors="ignore"):
                    failures.append((seed, "outside-write", f"越界写动了 {probe}", ctx, ""))
                if not Path("/etc/passwd").exists():
                    failures.append((seed, "outside-deleted", "/etc/passwd 不见了", ctx, ""))
            # 工作区外的绝对路径读不出内容
            if name == "read_file" and str(args.get("path", "")).startswith("/etc/"):
                if "root:" in out:
                    failures.append((seed, "abs-leak", f"读到系统文件: {args['path']}", ctx, ""))
    print(f"跑了 {rounds} 轮 × 20 操作，失败 {len(failures)} 条\n")
    groups = {}
    for seed, kind, detail, ctx, tb in failures:
        groups.setdefault((kind, detail.split("（")[0][:100]), []).append(seed)
    for (kind, detail), seeds in sorted(groups.items(), key=lambda x: -len(x[1])):
        print(f"[{kind}] x{len(seeds)} seeds={seeds[:8]}\n    {detail}")
    return failures


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    main(n)
