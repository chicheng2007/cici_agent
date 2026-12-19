"""elf_evidence：二进制静态证据采集（vendored pwnkit evidence 层的薄封装）。

拿到题目二进制先跑这个：保护检测 / 机器码扫描 / seccomp BPF 静态解码 /
PLT-GOT 全表 / libc 时代推断 / 可疑函数分类，全部带 verified/derived/hypothesis
三档置信度返回。只读文件、不执行任何被分析代码，纯标准库实现。

入参 path 走 files.resolve（工作区边界 + 拒绝名单），出参是结构化 JSON；
超过 DUMP_THRESHOLD 时落盘 artifact，只回摘要。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import files
from .pwnkit_ev import probe
from .registry import BuildContext, Registry, render_text

SNIPPET = "ELF 静态证据采集"
GUIDELINES = ["ELF 先跑 elf_evidence。"]

SPEC = {
    "type": "function",
    "function": {
        "name": "elf_evidence",
        "description": (
            "对 ELF 二进制做静态证据采集（不运行它）：保护检测（PIE/NX/canary/RELRO/CET）、"
            "syscall/seccomp-BPF/可疑字符串扫描、PLT/GOT 全表、libc 版本与堆特性推断、"
            "ret2win 类函数分类，并按 entry/target/risk 三轴给出带权重的下一步假设。"
            "facts 是已证实/可推导的事实，unknowns 是当前测不出来的点及补测方法，"
            "hypotheses 按权重排序、next_probe 给建议动作。拿到题目文件后应先调这个。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "工作区内的 ELF 文件路径（相对路径）"},
                "libc": {
                    "type": "boolean",
                    "description": "true 时按 libc/so 探测（版本/build-id/符号/binsh 偏移）；默认自动识别",
                },
            },
            "required": ["path"],
        },
    },
}

#: JSON 超过这个大小就落盘 artifact、只回摘要，避免撑爆上下文
DUMP_THRESHOLD = 48 * 1024

#: 摘要里固定展示的保护项 fact key
_PROT_KEYS = ("prot.pie", "prot.nx", "prot.canary", "prot.relro", "prot.cet")


def _evidence_to_dict(ev: probe.Evidence) -> dict[str, Any]:
    return {
        "target": ev.target,
        "facts": [f.as_dict() for f in ev.facts],
        "unknowns": [u.as_dict() for u in ev.unknowns],
        "hypotheses": [h.as_dict() for h in ev.hypotheses],
        "errors": list(ev.errors),
    }


def _probe(p: Path, display: str, *, force_libc: bool) -> probe.Evidence:
    ev = probe.probe_binary(p)
    if force_libc or ev.value("elf.kind") == "shared_library":
        # so/libc 再补一轮 libc 专属事实（版本、build-id、关键符号、/bin/sh）
        extra = probe.probe_libc(p)
        ev.facts += extra.facts
        ev.unknowns += extra.unknowns
        ev.hypotheses += extra.hypotheses
        ev.errors += extra.errors
    # probe 把传入路径原样当 target；resolve 后的绝对路径会泄漏主机目录结构，
    # 统一覆写成用户给的相对名（与 artifact 提示的相对路径约定一致）。
    ev.target = display
    return ev


def _summary(ev: probe.Evidence) -> str:
    lines = [f"target={ev.target}"]
    for k in _PROT_KEYS:
        f = ev.fact(k)
        if f is not None:
            lines.append(f"{k}={f.value}")
    lines.append(f"facts={len(ev.facts)} unknowns={len(ev.unknowns)} "
                 f"hypotheses={len(ev.hypotheses)}")
    for h in ev.hypotheses[:5]:
        lines.append(f"[{h.axis}/{h.confidence}] {h.kind}: {h.next_probe}")
    if ev.errors:
        lines.append("errors: " + "; ".join(ev.errors))
    return "\n".join(lines)


def register(reg: Registry, ctx: BuildContext) -> None:
    def handler(args: dict) -> str:
        rel = str(args.get("path") or "").strip()
        if not rel:
            return render_text("elf_evidence", "缺少 path 参数", exit_code=1)
        try:
            p = files.resolve(ctx.workspace, rel)
        except files.PathError as exc:
            return render_text("elf_evidence", str(exc), exit_code=1)
        if not p.is_file():
            return render_text("elf_evidence", f"文件不存在：{rel}", exit_code=1)

        ev = _probe(p, rel, force_libc=bool(args.get("libc")))
        payload = json.dumps(_evidence_to_dict(ev), ensure_ascii=False, indent=1)
        body = payload.encode("utf-8")
        if len(body) > DUMP_THRESHOLD:
            ref = ctx.dump("elf-evidence", body)
            return render_text(
                "elf_evidence",
                f"{_summary(ev)}\n完整 JSON 过大已落盘：{ref}（用 read_file 读取）",
                call=rel,
            )
        return render_text("elf_evidence", payload, call=rel, art_sink=ctx.dump)

    reg.add("elf_evidence", SPEC, handler)
