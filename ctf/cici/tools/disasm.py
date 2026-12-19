"""disasm：自动降级反汇编工具（capstone → llvm-mc → llvm-objdump → objdump）。

输入可以是 raw 字节码（必须显式给 arch）或 ELF（arch=auto 时读 e_machine 判架构）。
按文件偏移切 [start, start+size) 一段字节（size 封顶 64KB，limit 默认 200 条）：
  - capstone 直接吃 bytes，最方便，也支持 RISC-V 压缩指令；
  - llvm-mc --disassemble 吃十六进制字节（raw 字节最稳的一条路；LLVM 14 的
    llvm-objdump 不支持 -b binary）；
  - llvm-objdump 只对 ELF 用（-b binary 在 LLVM 14 不存在）；
  - GNU objdump 仅当 x86/x86_64 ELF 的最后兜底（本机 binutils 常没编 riscv 目标）。

某个后端不可用 / 返回 0 条指令就自动试下一个；全挂时把各自原因列给模型，
并提示 Windows 上可用 exec(wsl=true) 去 WSL 里跑 llvm-mc / objdump。
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from . import files
from .output import clean_env
from .registry import BuildContext, Registry, render_text

DEFAULT_LIMIT = 200
MAX_LIMIT = 1000

SNIPPET = "自动降级反汇编"
GUIDELINES = ["反汇编优先用 disasm，别自己手写 capstone。"]
#: 一次最多读多少字节去反汇编（防大文件把 context / 后端拖爆）
MAX_SLICE = 64 * 1024
#: 单个外部后端命令的超时（秒）
CMD_TIMEOUT = 20

#: 支持的反汇编架构
VALID_ARCHES = ("x86_64", "x86", "riscv64", "riscv32", "arm64", "arm")

#: 一张表管双后端映射：capstone 的 (CS_ARCH_*, CS_MODE_*) 与 LLVM triple
_ARCHES: dict[str, dict] = {
    "x86_64": {"capstone": ("CS_ARCH_X86", "CS_MODE_64"), "triple": "x86_64"},
    "x86": {"capstone": ("CS_ARCH_X86", "CS_MODE_32"), "triple": "i386"},
    "riscv64": {"capstone": ("CS_ARCH_RISCV", "CS_MODE_RISCV64"), "triple": "riscv64"},
    "riscv32": {"capstone": ("CS_ARCH_RISCV", "CS_MODE_RISCV32"), "triple": "riscv32"},
    "arm64": {"capstone": ("CS_ARCH_ARM64", "CS_MODE_ARM"), "triple": "aarch64"},
    "arm": {"capstone": ("CS_ARCH_ARM", "CS_MODE_ARM"), "triple": "armv7"},
}

#: objdump / llvm-objdump 指令行：`  401000: f3 0f 1e fa   endbr64`
_OBJDUMP_LINE = re.compile(
    r"^\s*([0-9a-fA-F]+):\s+(?:[0-9a-fA-F]{2}\s+)+\s*(\S.*?)\s*$")

SPEC = {
    "type": "function",
    "function": {
        "name": "disasm",
        "description": (
            "反汇编工作区内的二进制文件（自动降级后端：capstone → llvm-mc → llvm-objdump → objdump）。"
            "arch=auto 只对 ELF 有效（读 e_machine）；raw 字节码必须显式给 arch。"
            "start/size 是文件偏移/长度（十进制或 0x..，size 省略到文件尾但封顶 64KB）；"
            "limit 默认 200、上限 1000。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "工作区内的二进制文件路径（相对路径）"},
                "arch": {
                    "type": "string",
                    "enum": ["auto", *VALID_ARCHES],
                    "description": "架构：auto（仅 ELF）| x86_64 | x86 | riscv64 | riscv32 | arm64 | arm",
                },
                "start": {"type": "string",
                          "description": "起始文件偏移（十进制或 0x..），默认 0"},
                "size": {"type": "string",
                         "description": "读取字节数（十进制或 0x..），默认到文件尾，封顶 64KB"},
                "limit": {"type": "integer",
                          "description": "最多输出多少条指令，默认 200，上限 1000"},
            },
            "required": ["path"],
        },
    },
}


def _clip(text: str, n: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n] + "…"


def _parse_int(value: object, name: str) -> int:
    """接受 int / 十进制字符串 / 0x...；bool 与非法值抛 ValueError（调用方转可读错误）。"""
    if isinstance(value, bool):
        raise ValueError(f"{name} 必须是整数")
    if isinstance(value, int):
        return value
    s = str(value).strip()
    if not s:
        raise ValueError(f"{name} 不能为空")
    try:
        return int(s, 0)
    except ValueError:
        try:
            return int(s, 10)
        except ValueError:
            raise ValueError(f"{name} 不是合法整数：{s!r}（支持十进制或 0x 十六进制）") from None


def _elf_arch(head: bytes) -> str | None:
    """从 ELF header 的 e_machine 判架构；非 ELF 或未知机器返回 None。"""
    if len(head) < 20 or head[:4] != b"\x7fELF":
        return None
    ei_class = head[4]                       # 1=ELF32, 2=ELF64
    order = "big" if head[5] == 2 else "little"
    machine = int.from_bytes(head[18:20], order)
    if machine == 0x3E:                      # EM_X86_64
        return "x86_64"
    if machine == 0x03:                      # EM_386
        return "x86"
    if machine == 0xF3:                      # EM_RISCV
        return "riscv64" if ei_class == 2 else "riscv32"
    if machine == 0xB7:                      # EM_AARCH64
        return "arm64"
    if machine == 0x28:                      # EM_ARM
        return "arm"
    return None


def _try_capstone(arch: str, code: bytes, start: int, limit: int) -> list[str] | None:
    """capstone 后端；不可用 / 返回 0 条指令返回 None（交给下一个后端）。"""
    try:
        import capstone
    except Exception:
        return None
    meta = _ARCHES.get(arch)
    if not meta:
        return None
    arch_name, mode_name = meta["capstone"]
    cs_arch = getattr(capstone, arch_name, None)
    cs_mode = getattr(capstone, mode_name, None)
    if cs_arch is None or cs_mode is None:
        return None
    try:
        md = capstone.Cs(cs_arch, cs_mode)
        out: list[str] = []
        for insn in md.disasm(code, start):
            asm = f"{insn.mnemonic} {insn.op_str}".strip()
            out.append(f"0x{insn.address:x}: {asm}".rstrip())
            if len(out) >= limit:
                break
        return out or None
    except Exception:
        return None


def _run(argv: list[str], *, input_bytes: bytes | None = None) -> tuple[int, str, str] | str:
    """跑外部反汇编后端；成功返回 (rc, stdout, stderr)，起不来返回原因字符串。"""
    try:
        kwargs: dict = {}
        if input_bytes is None:
            kwargs["stdin"] = subprocess.DEVNULL
        else:
            kwargs["input"] = input_bytes
        proc = subprocess.run(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=CMD_TIMEOUT,
            env=clean_env(dict(os.environ)),
            **kwargs
        )
    except FileNotFoundError:
        return f"未安装 {argv[0]}"
    except subprocess.TimeoutExpired:
        return f"超时 {CMD_TIMEOUT}s"
    except OSError as exc:
        return f"无法执行 {argv[0]}：{exc}"
    return (proc.returncode,
            proc.stdout.decode("utf-8", "replace"),
            proc.stderr.decode("utf-8", "replace"))


def _try_llvm_mc(arch: str, code: bytes, limit: int) -> tuple[list[str], str]:
    """llvm-mc 后端：stdin 喂 0x13 0x01 ... 十六进制字节。"""
    triple = _ARCHES[arch]["triple"]
    hex_in = " ".join(f"0x{b:02x}" for b in code).encode("ascii")
    res = _run(["llvm-mc", "--disassemble", f"--triple={triple}"], input_bytes=hex_in)
    if isinstance(res, str):
        return [], res
    rc, stdout, stderr = res
    if rc != 0:
        why = _clip(stderr or stdout) or f"exit={rc}"
        return [], f"exit={rc}：{why}"
    lines: list[str] = []
    for raw in stdout.splitlines():
        s = " ".join(raw.strip().split())
        if not s or s.startswith(".") or s.endswith(":") or s.startswith("<stdin>"):
            continue
        # llvm-mc 可能带 "# encoding: [...]" 注释；默认不传 --show-encoding，这里保守剥掉
        s = s.split("#", 1)[0].strip()
        if not s:
            continue
        lines.append(s)
        if len(lines) >= limit:
            break
    if not lines:
        why = f"（{_clip(stderr)}）" if stderr.strip() else ""
        return [], f"无有效指令{why}"
    return lines, ""


def _parse_objdump(text: str, limit: int) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines():
        m = _OBJDUMP_LINE.match(raw)
        if not m:
            continue
        addr = int(m.group(1), 16)
        asm = " ".join(m.group(2).split())
        lines.append(f"0x{addr:x}: {asm}")
        if len(lines) >= limit:
            break
    return lines


def _try_llvm_objdump(path: Path, arch: str, start: int, size: int,
                      limit: int) -> tuple[list[str], str]:
    """llvm-objdump 后端（仅 ELF）：-d --triple=... --start-address/--stop-address。"""
    triple = _ARCHES[arch]["triple"]
    argv = [
        "llvm-objdump", "-d", f"--triple={triple}",
        f"--start-address=0x{start:x}", f"--stop-address=0x{start + size:x}",
        str(path),
    ]
    res = _run(argv)
    if isinstance(res, str):
        return [], res
    rc, stdout, stderr = res
    if rc != 0:
        why = _clip(stderr or stdout) or f"exit={rc}"
        return [], f"exit={rc}：{why}"
    lines = _parse_objdump(stdout, limit)
    if not lines:
        why = f"（{_clip(stderr)}）" if stderr.strip() else ""
        return [], f"无有效指令{why}"
    return lines, ""


def _try_objdump(path: Path, arch: str, limit: int) -> tuple[list[str], str]:
    """GNU objdump 后端：仅 x86/x86_64 ELF 的最后兜底（-M intel）。"""
    if arch not in ("x86_64", "x86"):
        return [], f"不支持 {arch}（仅 x86/x86_64 ELF 兜底）"
    res = _run(["objdump", "-d", "-M", "intel", str(path)])
    if isinstance(res, str):
        return [], res
    rc, stdout, stderr = res
    if rc != 0:
        why = _clip(stderr or stdout) or f"exit={rc}"
        return [], f"exit={rc}：{why}"
    lines = _parse_objdump(stdout, limit)
    if not lines:
        why = f"（{_clip(stderr)}）" if stderr.strip() else ""
        return [], f"无有效指令{why}"
    return lines, ""


def _ok(backend: str, arch: str, start: int, size: int, lines: list[str]) -> str:
    head = (f"[disasm] backend={backend} arch={arch} "
            f"@0x{start:x} +0x{size:x} → {len(lines)} 条指令")
    return head + "\n" + "\n".join(lines)


def register(reg: Registry, ctx: BuildContext) -> None:
    def handler(args: dict) -> str:
        rel = str(args.get("path") or "").strip()
        if not rel:
            return render_text("disasm", "缺少 path 参数", exit_code=1)
        try:
            p = files.resolve(ctx.workspace, rel)
        except files.PathError as exc:
            return render_text("disasm", str(exc), call=rel, exit_code=1)
        if not p.is_file():
            return render_text("disasm", f"文件不存在：{rel}", call=rel, exit_code=1)

        arch = str(args.get("arch") or "auto").strip().lower()
        if arch != "auto" and arch not in _ARCHES:
            return render_text(
                "disasm",
                f"未知 arch：{arch}（可选：auto / {' / '.join(VALID_ARCHES)}）",
                call=rel, exit_code=1,
            )

        try:
            start = _parse_int(args.get("start", 0) or 0, "start")
            raw_size = args.get("size", 0)
            size_req = _parse_int(0 if raw_size in (None, "") else raw_size, "size")
            raw_limit = args.get("limit", DEFAULT_LIMIT)
            limit = _parse_int(DEFAULT_LIMIT if raw_limit is None else raw_limit, "limit")
        except ValueError as exc:
            return render_text("disasm", str(exc), call=rel, exit_code=1)
        if start < 0:
            return render_text("disasm", "start 不能为负数", call=rel, exit_code=1)
        if size_req < 0:
            return render_text("disasm", "size 不能为负数", call=rel, exit_code=1)
        if limit <= 0:
            return render_text("disasm", "limit 必须 >= 1", call=rel, exit_code=1)
        limit = min(limit, MAX_LIMIT)

        fsize = p.stat().st_size
        if fsize == 0:
            return render_text("disasm", f"文件为空：{rel}", call=rel, exit_code=1)
        if start >= fsize:
            return render_text(
                "disasm", f"start=0x{start:x} 超出文件大小（{fsize} 字节）",
                call=rel, exit_code=1,
            )
        size = min(size_req if size_req > 0 else fsize - start, MAX_SLICE)
        if size <= 0:
            return render_text("disasm", "读取长度为 0", call=rel, exit_code=1)

        with p.open("rb") as fh:
            head = fh.read(64)
            fh.seek(start)
            code = fh.read(size)
        is_elf = head[:4] == b"\x7fELF"

        if arch == "auto":
            if not is_elf:
                return render_text(
                    "disasm",
                    f"arch=auto 只对 ELF 有效（无法从 raw 二进制推断架构）；"
                    f"请显式给 arch（{' / '.join(VALID_ARCHES)}）",
                    call=rel, exit_code=1,
                )
            detected = _elf_arch(head)
            if not detected:
                return render_text(
                    "disasm",
                    f"无法从 ELF e_machine 识别架构；请显式给 arch（{' / '.join(VALID_ARCHES)}）",
                    call=rel, exit_code=1,
                )
            arch = detected

        attempts: list[str] = []

        lines = _try_capstone(arch, code, start, limit)
        if lines:
            return render_text("disasm", _ok("capstone", arch, start, size, lines),
                               call=rel)
        attempts.append("capstone: 不可用或 0 条指令")

        lines, why = _try_llvm_mc(arch, code, limit)
        if lines:
            return render_text("disasm", _ok("llvm-mc", arch, start, size, lines),
                               call=rel)
        attempts.append(f"llvm-mc: {why or '无有效指令'}")

        if is_elf:
            lines, why = _try_llvm_objdump(p, arch, start, size, limit)
            if lines:
                return render_text("disasm", _ok("llvm-objdump", arch, start, size, lines),
                                   call=rel)
            attempts.append(f"llvm-objdump: {why or '无有效指令'}")
        else:
            attempts.append("llvm-objdump: 仅 ELF，raw 跳过")

        if is_elf and arch in ("x86_64", "x86"):
            lines, why = _try_objdump(p, arch, limit)
            if lines:
                return render_text("disasm", _ok("objdump", arch, start, size, lines),
                                   call=rel)
            attempts.append(f"objdump: {why or '无有效指令'}")
        elif is_elf:
            attempts.append(f"objdump: 不支持 {arch}（仅 x86/x86_64 ELF 兜底）")
        else:
            attempts.append("objdump: 仅 ELF，raw 跳过")

        msg = (
            "试了 capstone / llvm-mc / llvm-objdump / objdump：\n"
            + "\n".join(f"- {a}" for a in attempts)
            + "\n提示：Windows 上若没装这些工具，可用 exec(wsl=true) 在 WSL 里调用 llvm-mc / objdump / gdb。"
        )
        return render_text("disasm", msg, call=rel, exit_code=1)

    reg.add("disasm", SPEC, handler)
