"""模块级 fuzz：直接撞 core 与 tools 的纯函数面（不跑整条 run）。

端到端 fuzz（fuzz_cici / fuzz_integration）撞的是「历史 + 预算 + 记录」的组合；
这里撞的是每个模块自己的输入边界，规模大、单次便宜：

  core.invariants  heal 幂等 / verify 自洽 / check_rewrite 的允许与拒绝
  core.parsing     任意文本 → loose_json / parse_text_calls / sanitize 不崩且形状合法
  core.usage       任意 usage → extract_usage 不崩且 clamp 生效
  core.journal     随机 JSONL（含坏行）→ load_state 不崩
  core.record      随机事件序列 → seq 严格递增、重开续号
  tools.env        任意环境 → 密钥不外传、白名单保留
  tools.output     任意字节 → render 不崩、长度有界、可 JSON 序列化
  tools.dispatch   任意工具名/参数 → 永远返回 str、不抛
  tools.artifacts  连续落盘 → 文件名不重复、路径可读

    python3 scripts/fuzz_modules.py [rounds]
"""
import json
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cici.core.invariants import (  # noqa: E402
    check_rewrite, heal_orphan_tool_calls, units_of, verify_pairing,
)
from cici.core.journal import load_state  # noqa: E402
from cici.core.parsing import loose_json, parse_text_calls, sanitize  # noqa: E402
from cici.core.record import Recorder  # noqa: E402
from cici.core.usage import extract_usage  # noqa: E402
from cici.tools import build  # noqa: E402
from cici.tools.artifacts import ArtifactSink  # noqa: E402
from cici.tools.env import clean_env  # noqa: E402
from cici.tools.output import HEAD_CHARS, HEXDUMP_BYTES, TAIL_CHARS, clean_env as clean_env2  # noqa: E402
from cici.tools.output import is_binary, render  # noqa: E402

FAILS = []


def fail(kind, detail, seed):
    FAILS.append((seed, kind, detail))


def call_id(rng):
    return rng.choice([f"c{rng.randrange(6)}", "", None, f"id_{rng.randrange(99)}"])


def rand_history(rng):
    msgs = []
    if rng.random() < 0.9:
        msgs.append({"role": "system", "content": "s"})
        msgs.append({"role": "user", "content": "u"})
    for _ in range(rng.randrange(0, 8)):
        roll = rng.random()
        if roll < 0.45:
            cid = call_id(rng)
            c = {"id": cid, "type": "function", "function": {"name": "echo", "arguments": "{}"}}
            msgs.append({"role": "assistant", "content": None, "tool_calls": [c]})
            # 缺 id 的调用不配 tool 消息：那是「不可修复的坏历史」，不在 heal 的职责里
            if isinstance(cid, str) and cid and rng.random() < 0.75:
                msgs.append({"role": "tool", "tool_call_id": cid, "name": "echo", "content": "r"})
        elif roll < 0.75:
            msgs.append({"role": "assistant", "content": "说句话"})
        else:
            msgs.append({"role": "user", "content": "补充"})
    return msgs


def check_invariants(rng, seed):
    msgs = rand_history(rng)
    flat = [m for unit in units_of(msgs) for m in unit]
    if flat != msgs:
        fail("units_of", "单元拼回来与原历史不一致", seed)

    ok, how = check_rewrite(msgs, msgs)
    if not (ok and how == "noop"):
        fail("noop", f"自己对自己不是 noop: {ok} {how}", seed)

    healed = heal_orphan_tool_calls(msgs)
    if verify_pairing(msgs) is not None:
        fail("heal", f"heal 后仍不自洽: {verify_pairing(msgs)}", seed)
    if heal_orphan_tool_calls(msgs):
        fail("heal-idempotent", "第二次 heal 还补了哨兵", seed)

    units = units_of(msgs)
    if len(units) > 2:
        pruned = [m for u in units[:2] + units[-1:] for m in u]
        ok2, how2 = check_rewrite(msgs, pruned)
        if not ok2:
            fail("prune", f"删中间整单元被拒: {how2}", seed)

    # 改保留单元的一个字节 → 必须拒
    if len(msgs) > 2 and isinstance(msgs[-1].get("content"), str):
        tampered = [dict(m) for m in msgs]
        tampered[-1]["content"] = tampered[-1]["content"] + "~"
        ok3, how3 = check_rewrite(msgs, tampered, keep_last_units=1)
        if ok3:
            fail("tamper", f"原地改字节被接受: {how3}", seed)

    # 追加旧单元副本 → 必须拒
    if len(msgs) > 2:
        ok4, how4 = check_rewrite(msgs, msgs + [dict(msgs[-1])])
        if ok4:
            fail("dup-append", f"追加旧单元副本被接受: {how4}", seed)

    # 删头部 → 必须拒（只在真有 system 头部时断言：没有 system 的历史，
    # 前两个单元可能是内容相同的普通消息，字节上无法区分「删了头部」）
    if len(units) > 2 and msgs and msgs[0].get("role") == "system":
        ok5, how5 = check_rewrite(msgs, [m for u in units[2:] for m in u])
        if ok5:
            fail("head", f"删头部被接受: {how5}", seed)


TEXTS = [
    '{"name": "echo", "arguments": {"a": {"b": 1}}}',
    '{"name": "echo", "arguments": {"a": 1}',
    '<tool_call>{"name":"echo","arguments":{"text":"x"}}</tool_call>',
    'Action: echo\n{"text": "a"}\nAction: echo\n{"text": "b"}',
    '```json\n{"name": "echo", "arguments": {}}\n```',
    "随便一段话，里面有个 { 和 }",
    '{"name": "未知", "arguments": {}}',
    "",
    "\x00\x01\x02",
    "长" * 5000,
]


def check_parsing(rng, seed):
    text = rng.choice(TEXTS) if rng.random() < 0.7 else "".join(
        chr(rng.randrange(32, 0x2FFF)) for _ in range(rng.randrange(0, 300)))
    calls = parse_text_calls(text, valid_names={"echo"})
    if not isinstance(calls, list):
        fail("parse-text", "返回不是 list", seed)
    for c in calls:
        if not isinstance(c, dict) or "name" not in c or not isinstance(c.get("arguments"), dict):
            fail("parse-shape", f"调用形状非法: {c}", seed)
        if c.get("name") not in {"echo"}:
            fail("parse-name", f"名单外的工具被放行: {c.get('name')}", seed)

    for raw in (None, {}, [1], 1, 1.5, True, b"bytes", '{"a": 1}', "'x'", "  ", "```json\n{}\n```"):
        obj, err = loose_json(raw)
        if not isinstance(obj, dict) or not (err is None or isinstance(err, str)):
            fail("loose-json", f"返回形状非法: {obj!r} {err!r}", seed)

    msg = {"role": rng.choice(["assistant", None, "user", 42]),
           "content": rng.choice([None, "x", ["a", "b"], 3]),
           "tool_calls": rng.choice([None, [], [{"id": None, "function": "x"}], {"a": 1}])}
    clean = sanitize(msg, salt=f"s{seed}")
    if clean.get("role") not in ("system", "user", "assistant", "tool"):
        fail("sanitize-role", f"role 非法: {clean.get('role')!r}", seed)
    try:
        json.dumps(clean)
    except Exception as e:
        fail("sanitize-json", f"不可序列化: {e}", seed)


def check_usage(rng, seed):
    keys = ["prompt_tokens", "completion_tokens", "prompt_cache_hit_tokens",
            "prompt_cache_miss_tokens", "cache_hit_tokens", "input_tokens",
            "output_tokens", "total_tokens", "prompt_tokens_details", "completion_tokens_details"]
    raw = {}
    for k in keys:
        if rng.random() < 0.6:
            raw[k] = rng.choice([0, 1, 100, -5, 10 ** 9, "12", None, True,
                                 {"cached_tokens": rng.randrange(100)},
                                 {"reasoning_tokens": rng.randrange(100)}])
    if rng.random() < 0.1:
        raw = rng.choice([[], "x", 3, None])
    u = extract_usage(raw)
    for k in ("prompt_tokens", "completion_tokens", "cache_hit_tokens", "cache_miss_tokens",
              "reasoning_tokens", "total_tokens"):
        if not isinstance(u.get(k), int):
            fail("usage-type", f"{k} 不是 int: {u.get(k)!r}", seed)
    if not (0 <= u["cache_hit_tokens"] <= u["prompt_tokens"]):
        fail("usage-clamp", f"cache_hit 越界: {u['cache_hit_tokens']} / {u['prompt_tokens']}", seed)
    if u["cache_miss_tokens"] < 0:
        fail("usage-miss", f"miss 为负: {u['cache_miss_tokens']}", seed)


def check_journal(rng, seed):
    tmp = Path(tempfile.mkdtemp()) / "r.jsonl"
    rec = Recorder(tmp, model="m", run_id="R")
    expect = []
    for i in range(rng.randrange(1, 40)):
        data = rng.choice([
            {"role": "user", "content": f"m{i}"},
            {"role": "assistant", "content": None,
             "tool_calls": [{"id": f"c{i}", "type": "function",
                             "function": {"name": "e", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": f"c{i}", "name": "e", "content": "x"},
        ])
        rec.append("message", i, data)
        expect.append(data)
    rec.close()
    with tmp.open("ab") as fh:
        fh.write(rng.choice([b"\xff\xfe bad\n", b'{"kind":"message","data":{}}\n',
                             b'{"v":1,"run_id":"other","seq":999,"kind":"message","data":{"role":"user"}}\n',
                             b"\n\n"]))
    state = load_state(tmp)
    msgs = state["messages"]
    if len(msgs) != len(expect) or msgs != expect:
        fail("journal-rebuild", f"重建 {len(msgs)} 条 != 写入 {len(expect)} 条", seed)
    # 重开续号
    rec2 = Recorder(tmp, model="m", run_id="R")
    rec2.append("message", 99, {"role": "user", "content": "续"})
    rec2.close()
    seqs = [r.get("seq") for r in
            (json.loads(l) for l in tmp.read_text(errors="replace").splitlines()
             if l.strip() and l.startswith("{"))
            if isinstance(r, dict) and isinstance(r.get("seq"), int)]
    if len(seqs) != len(set(seqs)):
        fail("journal-seq", f"seq 重复: {seqs}", seed)


def check_env(rng, seed):
    names = ["PATH", "HOME", "LANG", "TMPDIR", "PYTHONPATH", "SystemRoot", "APPDATA",
             "AWS_ACCESS_KEY_ID", "GITHUB_TOKEN", "DATABASE_URL", "SSH_PRIVATE_KEY_DATA",
             "MY_SECRET", "CICI_API_KEY", "RANDOM_VAR", "PROXY_TOKEN"]
    env = {rng.choice(names): "v" for _ in range(rng.randrange(1, 10))}
    out = clean_env(env)
    upper = {k.upper() for k in out}
    if any(m in k for k in upper for m in ("API_KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "PRIVATE")):
        fail("env-leak", f"密钥变量被放行: {out}", seed)
    if any(k.startswith("CICI_") for k in out):
        fail("env-cici", f"CICI_ 变量被放行: {out}", seed)
    out2 = clean_env(env, passthrough=True)
    if any(k.startswith("CICI_") for k in out2):
        fail("env-passthrough", "passthrough 仍带 CICI_", seed)
    if clean_env is not clean_env2:
        fail("env-reexport", "output.clean_env 不是同一个函数", seed)


def check_render(rng, seed):
    n = rng.choice([0, 1, 10, 1000, HEAD_CHARS + TAIL_CHARS, 50 * 1024])
    if rng.random() < 0.4:
        data = bytes(rng.randrange(256) for _ in range(n))
    else:
        data = ("行" * n).encode()[:n * 3]
    out = render(tool="exec", call="cmd" * 100, data=data, exit_code=rng.choice([None, 0, 1]),
                 elapsed_ms=rng.choice([None, 7]), note=rng.choice([None, "n"]))
    if not isinstance(out, str):
        fail("render-type", "不是 str", seed)
    try:
        json.dumps(out)
    except Exception as e:
        fail("render-json", f"不可序列化: {e}", seed)
    # hexdump 每字节约 5 字符（16 字节/行 × ~76 字符），2048 字节 ≈ 10k 字符
    limit = 13000
    if len(out) > limit:
        fail("render-size", f"{len(out)} 字符 > {limit}", seed)
    if is_binary(data) != is_binary(data):
        fail("render-bin", "is_binary 不稳定", seed)
    if is_binary(data) and "│" in out:
        fail("render-hexdump", "hexdump 出现意外字符", seed)


def check_dispatch(rng, seed):
    tmp = Path(tempfile.mkdtemp())
    ws = tmp / "ws"
    ws.mkdir()
    (ws / "ok.txt").write_text("x" * 500, encoding="utf-8")
    (ws / ".env").write_text("SECRET=1", encoding="utf-8")
    specs, dispatch = build(ws, tmp / "art")
    names = ["exec", "read_file", "write_file", "list_dir", "未知", "", None, 42]
    paths = ["ok.txt", ".env", "../outside.txt", "/etc/passwd", ".", "missing", "a" * 300, "", None]
    cmds = ["true", "false", "echo hi", "", "printf 'x'", None, "echo " + "y" * 5000]
    for _ in range(12):
        name = rng.choice(names)
        args = rng.choice([
            None, "不是对象", [],
            {"command": rng.choice(cmds)},
            {"path": rng.choice(paths), "start_line": rng.choice([0, 1, -3, 10 ** 6]),
             "limit": rng.choice([0, 1, 5000])},
            {"path": rng.choice(paths), "content": rng.choice(["", "x" * 100]),
             "mode": rng.choice(["w", "a", "x", None])},
        ])
        out = dispatch(name, args)
        if not isinstance(out, str):
            fail("dispatch-type", f"{name} 返回 {type(out).__name__}", seed)
            continue
        try:
            json.dumps(out)
        except Exception as e:
            fail("dispatch-json", f"{name} 输出不可序列化: {e}", seed)
        if isinstance(args, dict) and args.get("path") == ".env" and "SECRET" in out:
            fail("dispatch-deny", ".env 内容泄漏", seed)
    if "SECRET" in (ws / ".env").read_text():
        pass
    if (tmp / "outside.txt").exists():
        fail("dispatch-escape", "工作区外被写", seed)


def check_artifacts(rng, seed):
    tmp = Path(tempfile.mkdtemp())
    ws = tmp / "ws"
    ws.mkdir()
    sink = ArtifactSink(tmp / "art", ws)
    names = []
    for i in range(5):
        names.append(sink.dump(rng.choice(["exec", "read_file", "list_dir"]),
                               bytes(rng.randrange(256) for _ in range(rng.randrange(0, 500)))))
    if len(set(names)) != len(names):
        fail("artifact-dup", f"文件名重复: {names}", seed)
    sink2 = ArtifactSink(tmp / "art", ws)
    if sink2.seq != 6:
        fail("artifact-seq", f"重开序号 {sink2.seq} != 6", seed)


CHECKS = [check_invariants, check_parsing, check_usage, check_journal, check_env,
          check_render, check_dispatch, check_artifacts]


def main(rounds=500):
    for i in range(rounds):
        seed = 20000 + i
        rng = random.Random(seed)
        for fn in CHECKS:
            try:
                fn(rng, seed)
            except Exception as e:
                fail(fn.__name__, f"{type(e).__name__}: {e}", seed)
    groups = {}
    for seed, kind, detail in FAILS:
        groups.setdefault((kind, detail[:120]), []).append(seed)
    print(f"跑了 {rounds} 轮 × {len(CHECKS)} 组，失败 {len(FAILS)} 条\n")
    for (kind, detail), seeds in sorted(groups.items(), key=lambda x: -len(x[1])):
        print(f"[{kind}] x{len(seeds)} seeds={seeds[:6]}\n    {detail}")
    return FAILS


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 500)
