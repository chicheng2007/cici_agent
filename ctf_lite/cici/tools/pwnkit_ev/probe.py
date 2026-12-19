"""证据采集：把 ELF 变成可复核的事实，并显式标出"不知道什么"。

三档置信度，绝不混用：
  verified   直接读出来的（段标志、符号表、重定位、版本串）
  derived    由事实推出来的（PLT 地址由重定位表推导，依赖 .plt 布局）
  hypothesis 猜的（漏洞类型、攻击面），必须由动态证据升级或否掉
"""
from __future__ import annotations

import hashlib
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import elfread

VERIFIED, DERIVED, HYPOTHESIS = "verified", "derived", "hypothesis"

WRITE_FUNCS = ("gets", "strcpy", "strcat", "sprintf", "vsprintf", "scanf", "sscanf", "fgets", "read")
OUT_FUNCS = ("printf", "puts", "write", "fwrite", "putchar", "fprintf")
HEAP_FUNCS = ("malloc", "calloc", "realloc", "free")
SANDBOX_FUNCS = ("prctl", "seccomp", "syscall")
INTERESTING = ("system", "execve", "open", "read", "write", "mprotect", "setcontext", "setvbuf")

MENU_RE = re.compile(r"^[^\w]{0,3}[1-9]\s*[\.\):、]\s*\S", re.M)
MENU_HINT = ("choice", "Choice", "CHOICE", ">>", "Your choice", "option", "Option", "command")
# 菜单项里出现这些词，说明很可能是围绕分配/释放的操作面板
MENU_HEAP_KW = ("add", "delete", "del", "free", "edit", "show", "use", "alloc",
                "remove", "create", "list", "new", "input", "change")
FMT_RE = re.compile(r"%(?:[0-9]+\$)?[pnsxdu]")
# 函数名里出现这些词，通常是"送分函数"（ret2win 类题的核心事实）
# 强线索：名字本身就是"送你 shell/flag"
FUNC_STRONG = re.compile(r"(?i)(ret2win|\bwin\b|flag|shell|backdoor|secret|magic)")
# 弱线索：useful / give 之类，常是诱饵（split 的 usefulFunction 只调 system("/bin/ls")）
FUNC_WEAK = re.compile(r"(?i)(useful|give|get_flag|pwn_me)")
# 注意：C++ 修饰名以 _Z 开头（_ZN5Human10give_shellEv），不能一律跳过，否则漏掉 give_shell 这类关键函数
SKIP_FUNC = re.compile(r"^(_fini|_init|_start|_dl_|deregister|register|frame_dummy|__do_global|"
                       r"__libc_csu|call_weak|completed|dso_handle|__GLOBAL|data_start|__bss_start|"
                       r"_GLOBAL__sub_I)")


@dataclass
class Fact:
    key: str
    value: Any
    confidence: str
    source: str
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "value": self.value, "confidence": self.confidence,
                "source": self.source, "detail": self.detail}


@dataclass
class Unknown:
    key: str
    why: str
    blocks: list[str] = field(default_factory=list)
    resolve_with: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "why": self.why, "blocks": self.blocks,
                "resolve_with": self.resolve_with}


@dataclass
class Hypothesis:
    kind: str
    confidence: str
    axis: str = "entry"          # entry=怎么进 / target=打到哪 / risk=风险
    signals: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    next_probe: str = ""
    weight: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "axis": self.axis, "confidence": self.confidence,
                "signals": self.signals, "missing": self.missing,
                "next_probe": self.next_probe}


@dataclass
class Evidence:
    target: str
    facts: list[Fact] = field(default_factory=list)
    unknowns: list[Unknown] = field(default_factory=list)
    hypotheses: list[Hypothesis] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def fact(self, key: str) -> Fact | None:
        for f in self.facts:
            if f.key == key:
                return f
        return None

    def value(self, key: str, default: Any = None) -> Any:
        f = self.fact(key)
        return default if f is None else f.value

    def unknown(self, key: str) -> Unknown | None:
        for u in self.unknowns:
            if u.key == key:
                return u
        return None


# 发行版 -> 随附 glibc（用于从 .comment 推"这题属于哪个时代"）
DISTRO_GLIBC = (
    ("24.04", "Ubuntu 24.04", "2.39"), ("22.04", "Ubuntu 22.04", "2.35"),
    ("20.04", "Ubuntu 20.04", "2.31"), ("18.04", "Ubuntu 18.04", "2.27"),
    ("16.04", "Ubuntu 16.04", "2.23"), ("14.04", "Ubuntu 14.04", "2.19"),
    # Debian 的 .comment 只写 gcc 版本，按 gcc 与 Debian 发行版的对应关系推断（标注为推断）
    ("Debian 12", "Debian 12", "2.36"), ("Debian 11", "Debian 11", "2.31"),
    ("Debian 10", "Debian 11", "2.31"), ("Debian 9.2", "Debian 10", "2.28"),
    ("Debian 9.3", "Debian 10", "2.28"), ("Debian 8.1", "Debian 9", "2.24"),
    ("Debian 7.", "Debian 9", "2.24"), ("Debian 6.4", "Debian 9", "2.24"),
)


def _glibc_pair(v: str) -> tuple[int, int] | None:
    m = re.search(r"(\d+)\.(\d+)", v or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def _libc_era(comment: str, needed: list[str]) -> tuple[str, str, str]:
    """返回 (时代描述, 依据, 堆特性)。题目不带 libc 时，这是唯一能做的推断。"""
    floor = None
    for name in needed:
        m = re.search(r"GLIBC_(\d+\.\d+)", name)
        if m:
            pair = _glibc_pair(m.group(1))
            if pair and (floor is None or pair > floor[0]):
                floor = (pair, m.group(1))
    distro, ver = None, None
    for tag, label, gv in DISTRO_GLIBC:
        if tag in comment:
            distro, ver = label, gv
            break
    if distro:
        era = f"{distro} 构建 → glibc {ver}"
        basis = ".comment 里的发行版标记"
    elif floor:
        era = f"glibc ≥ {floor[1]}（下限，具体发行版未知）"
        basis = f".gnu.version_r 最大需求 GLIBC_{floor[1]}"
    else:
        return ("未知", "无 .comment 也无版本需求", "")
    pair = _glibc_pair(ver or (floor[1] if floor else "0.0"))    # floor = ((major,minor), "x.y")
    feats = []
    if pair:
        # Ubuntu 把 2.29 才有的 tcache key 校验回植到了 2.27（实测会 double free detected）
        backported = bool(distro) and "Ubuntu" in distro and pair == (2, 27)
        feats.append(f"tcache={'有' if pair >= (2, 26) else '无'}")
        if pair >= (2, 29):
            feats.append("tcache_key校验=有")
        elif backported:
            feats.append("tcache_key校验=有(Ubuntu 回植)")
        else:
            feats.append("tcache_key校验=无")
        feats.append(f"safe-linking={'有' if pair >= (2, 32) else '无'}")
    return era, basis, "，".join(feats)


def _cet_text(cet: dict[str, bool] | None) -> str:
    if cet is None:
        return "未标注"
    names = [n for n, on in (("IBT", cet.get("ibt")), ("SHSTK", cet.get("shstk"))) if on]
    return "+".join(names) if names else "无"


STRINGS_LIMIT = 20000          # 提过 6000：超大附件会因此漏掉 /bin/sh



# ---- 轻量静态规则：不反编译也能看见 syscall / mmap RWX / seccomp BPF ----
SYSCALL_NAMES = {
    0: "read", 1: "write", 2: "open", 3: "close", 4: "stat", 5: "fstat", 8: "lseek",
    9: "mmap", 10: "mprotect", 11: "munmap", 12: "brk", 15: "rt_sigreturn",
    16: "ioctl", 20: "writev", 21: "access", 33: "dup2", 39: "getpid", 41: "socket",
    42: "connect", 43: "accept", 59: "execve", 60: "exit", 62: "kill",
    72: "fcntl", 78: "getdents", 87: "unlink", 96: "gettimeofday",
    101: "ptrace", 157: "prctl", 186: "gettid", 202: "futex",
    231: "exit_group", 257: "openat", 262: "newfstatat", 273: "set_robust_list",
    293: "pipe2", 302: "prlimit64", 318: "getrandom", 322: "execveat", 334: "rseq",
}
# seccomp BPF 里的特征立即数（x86_64）
BPF_MAGICS = ((0xC000003E, "AUDIT_ARCH_X86_64"), (0x7FFF0000, "SECCOMP_RET_ALLOW"),
              (0x80000000, "BPF_LD|BPF_W|BPF_ABS"))
BOUNDED_WRITE = ("fgets", "read", "recv", "recvfrom", "fread", "memcpy", "memmove")


def _scan_code(data: bytes) -> dict[str, Any]:
    """在机器码里找 syscall / mmap(prot=7) / seccomp BPF 的痕迹。

    只看字节模式，不需要反编译器；命中就给事实，未命中什么都不说。
    """
    sc_pos = [m.start() for m in re.finditer(rb"\x0f\x05", data)]
    nums: list[int] = []
    setters = (
        (re.compile(rb"\x48\xc7\xc0(.{4})", re.S), lambda m: struct.unpack("<I", m.group(1))[0]),
        (re.compile(rb"\x48\xb8(.{8})", re.S), lambda m: struct.unpack("<Q", m.group(1))[0]),
        (re.compile(rb"\xb8(.{4})", re.S), lambda m: struct.unpack("<I", m.group(1))[0]),
        (re.compile(rb"\x48\x31\xc0"), lambda m: 0),          # xor rax, rax
        (re.compile(rb"\x31\xc0"), lambda m: 0),              # xor eax, eax
        (re.compile(rb"\x48\x29\xc0"), lambda m: 0),          # sub rax, rax
        (re.compile(rb"\x29\xc0"), lambda m: 0),              # sub eax, eax
        (re.compile(rb"\xb0(.)", re.S), lambda m: m.group(1)[0]),          # mov al, imm8
        (re.compile(rb"\x6a(.)\x58", re.S), lambda m: m.group(1)[0]),     # push imm8; pop rax
    )
    for pos in sc_pos:
        win_start = max(0, pos - 64)
        win = data[win_start:pos]
        best: tuple[int, int] | None = None       # (位置, 值)：取最靠近 syscall 的那个
        for pat, val in setters:
            for m in pat.finditer(win):
                if best is None or m.start() > best[0]:
                    best = (m.start(), val(m))
        if best is not None and 0 <= best[1] <= 511:
            nums.append(best[1])

    prot7 = bool(re.search(rb"\xba\x07\x00\x00\x00"            # mov edx, 7
                           rb"|\x48\xc7\xc2\x07\x00\x00\x00"   # mov rdx, 7
                           rb"|\x41\xba\x07\x00\x00\x00", data))  # mov r10d, 7
    bpf = [name for val, name in BPF_MAGICS if struct.pack("<I", val) in data]
    prctl26 = any(p in data for p in (b"\xbf\x26\x00\x00\x00", b"\xba\x26\x00\x00\x00"))
    prctl16 = any(p in data for p in (b"\xbf\x16\x00\x00\x00", b"\xba\x16\x00\x00\x00"))
    return {"syscall_count": len(sc_pos), "syscall_nums": sorted(set(nums)),
            "prot7": prot7, "bpf": bpf, "prctl26": prctl26, "prctl16": prctl16}



# seccomp 返回码
SECCOMP_RET = {0x7FFF0000: "allow", 0x80000000: "kill", 0x00030000: "trap",
               0x00050000: "errno", 0x7FFC0000: "notify", 0x7FF00000: "trace"}
_BPF_CODES = {0x00, 0x02, 0x04, 0x05, 0x06, 0x15, 0x20, 0x25, 0x35, 0x45, 0x54, 0x60}


def _bpf_prog_at(data: bytes, base: int, count: int) -> list[tuple[int, int, int, int]] | None:
    insns = []
    for i in range(count):
        off = base + i * 8
        if off + 8 > len(data):
            return None
        code, jt, jf, k = struct.unpack_from("<HBBI", data, off)
        if code not in _BPF_CODES:
            return None
        insns.append((code, jt, jf, k))
    return insns


def _bpf_ret(insns: list[tuple[int, int, int, int]], nr: int) -> int | None:
    """模拟一条线性 BPF：A=寄存器，M=暂存，返回 RET 的 k。"""
    a, mem, pc = 0, {}, 0
    for _ in range(256):
        if pc < 0 or pc >= len(insns):
            return None
        code, jt, jf, k = insns[pc]
        if code == 0x20:      # ld [k]
            a = nr if k == 0 else (0xC000003E if k == 4 else 0)
            pc += 1
        elif code == 0x15:    # jeq k
            pc += 1 + (jt if a == k else jf)
        elif code == 0x35:    # jge k
            pc += 1 + (jt if a >= k else jf)
        elif code == 0x25:    # jgt k
            pc += 1 + (jt if a > k else jf)
        elif code == 0x45:    # jset k
            pc += 1 + (jt if (a & k) else jf)
        elif code == 0x05:    # ja k
            pc += 1 + k
        elif code == 0x06:    # ret k
            return k
        elif code == 0x00:
            a = k; pc += 1
        elif code == 0x54:
            a &= k; pc += 1
        elif code == 0x04:
            a = (a + k) & 0xFFFFFFFF; pc += 1
        elif code == 0x02:
            mem[k] = a; pc += 1
        elif code == 0x60:
            a = mem.get(k, 0); pc += 1
        else:
            return None
    return None


def _decode_bpf(data: bytes) -> dict[str, Any]:
    """静态解码 seccomp BPF：两种形态都支持。

    1) 数组在 .rodata/.data 里：直接扫 8 字节 sock_filter 序列
    2) 数组在栈上现拼（movabs 立即数 + mov [rsp+x], reg + shl）——silentness 就是这种
    """
    # 形态 1：找 "ld [4]" 后面紧跟 "jeq 0xc000003e"
    for m in re.finditer(rb"\x20\x00\x00\x00\x04\x00\x00\x00", data):
        base = m.start()
        for count in range(4, 65):
            insns = _bpf_prog_at(data, base, count)
            if insns is None:
                break
            if insns[-1][0] == 0x06:
                allowed = [nr for nr in range(0, 512) if _bpf_ret(insns, nr) == 0x7FFF0000]
                return {"allowed": allowed, "count": count, "source": "rodata"}
        # 形态 2 需要栈上数组：跳过

    # 形态 2：找 movabs 里的 arch 检查（code=0x15, k=0xc000003e）
    for m in re.finditer(rb"\x48[\xb8-\xbf](.{8})", data, re.S):
        v = struct.unpack("<Q", m.group(1))[0]
        if (v >> 32) != 0xC000003E or (v & 0xFFFF) != 0x15:
            continue
        start = max(0, m.start() - 0x200)
        end = min(len(data), m.start() + 0x400)
        regs: dict[int, int] = {}
        mem: dict[int, int] = {}
        base_off = None
        prog_len = None
        i = start
        while i < end:
            b = data[i]
            nxt = data[i + 1] if i + 1 < len(data) else 0
            if b == 0x48 and 0xB8 <= nxt <= 0xBF and i + 10 <= len(data):
                regs[nxt - 0xB8] = struct.unpack_from("<Q", data, i + 2)[0]
                i += 10
            elif 0xB8 <= b <= 0xBF and i + 5 <= len(data):
                regs[b - 0xB8] = struct.unpack_from("<I", data, i + 1)[0]
                i += 5
            elif b == 0x48 and nxt == 0xC1 and i + 4 <= len(data) and 0xE0 <= data[i + 2] <= 0xE7:
                r = data[i + 2] - 0xE0
                regs[r] = (regs.get(r, 0) << data[i + 3]) & 0xFFFFFFFFFFFFFFFF
                i += 4
            elif b == 0x48 and nxt == 0x8D and i + 5 <= len(data) and data[i + 2] in (
                    0x44, 0x4C, 0x54, 0x5C, 0x64, 0x6C, 0x74, 0x7C) and data[i + 3] == 0x24:
                base_off = data[i + 4]          # lea reg,[rsp+disp8]
                i += 5
            elif b == 0x48 and nxt == 0x89 and i + 5 <= len(data) and data[i + 3] == 0x24 \
                    and data[i + 2] in (0x44, 0x4C, 0x54, 0x5C, 0x64, 0x6C, 0x74, 0x7C):
                r = (data[i + 2] - 0x44) // 8
                mem[data[i + 4]] = regs.get(r, 0)
                i += 5
            elif b == 0x48 and nxt == 0x89 and i + 8 <= len(data) and data[i + 3] == 0x24 \
                    and data[i + 2] in (0x84, 0x8C, 0x94, 0x9C, 0xA4, 0xAC, 0xB4, 0xBC):
                r = (data[i + 2] - 0x84) // 8
                mem[struct.unpack_from("<i", data, i + 4)[0]] = regs.get(r, 0)
                i += 8
            elif b == 0x48 and nxt == 0xC7 and i + 9 <= len(data) and data[i + 2] == 0x44 and data[i + 3] == 0x24:
                mem[data[i + 4]] = struct.unpack_from("<I", data, i + 5)[0]
                i += 9
            elif b == 0x66 and nxt == 0xC7 and i + 6 <= len(data) and data[i + 2] == 0x04 and data[i + 3] == 0x24:
                prog_len = struct.unpack_from("<H", data, i + 4)[0]
                i += 6
            else:
                i += 1
        if prog_len is None or base_off is None:
            continue
        # 栈数组：从 base_off 开始、步长 8 的连续槽位
        insns = []
        for idx in range(prog_len):
            v = mem.get(base_off + idx * 8)
            if v is None:
                break
            insns.append(((v & 0xFFFF), (v >> 16) & 0xFF, (v >> 24) & 0xFF, (v >> 32) & 0xFFFFFFFF))
        if len(insns) != prog_len or any(c not in _BPF_CODES for c, _, _, _ in insns):
            continue
        allowed = [nr for nr in range(0, 512) if _bpf_ret(insns, nr) == 0x7FFF0000]
        return {"allowed": allowed, "count": prog_len, "source": "stack(movabs)"}
    return {"allowed": [], "count": 0, "source": ""}


def _strings(data: bytes, minlen: int = 4, limit: int = STRINGS_LIMIT) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for m in re.finditer(rb"[\x20-\x7e]{%d,}" % minlen, data):
        out.append((m.start(), m.group().decode("latin1")))
        if len(out) >= limit:
            break
    return out


def _section_addr(elf: elfread.ELF, file_offset: int) -> int | None:
    """文件偏移 -> 虚拟地址（用于把字符串偏移变成可用地址）。"""
    for s in elf.segments:
        if s.type == elfread.PT_LOAD and s.offset <= file_offset < s.offset + s.filesz:
            return s.vaddr + (file_offset - s.offset)
    return None


# --------------------------------------------------------------------------- #
# 文件与 ELF 事实
# --------------------------------------------------------------------------- #
def probe_binary(path: str | Path) -> Evidence:
    p = Path(path)
    ev = Evidence(target=str(p))
    try:
        elf = elfread.load(p)
    except elfread.ElfError as exc:
        ev.errors.append(str(exc))
        ev.unknowns.append(Unknown(
            key="file.type", why="不是可解析的 ELF，可能是压缩包或 32/64 位以外格式",
            resolve_with="先解包：unzip / 7z 后再指定具体文件"))
        return ev
    except OSError as exc:
        ev.errors.append(f"读取失败: {exc}")
        return ev

    data = elf.data
    ev.facts += [
        Fact("file.size", len(data), VERIFIED, "stat", f"{len(data)} 字节"),
        Fact("file.sha256", hashlib.sha256(data).hexdigest(), VERIFIED, "sha256"),
        Fact("elf.class", f"ELF{elf.bits}", VERIFIED, "e_ident[EI_CLASS]"),
        Fact("elf.machine", elf.arch, VERIFIED, "e_machine", f"0x{elf.machine:x}"),
        Fact("elf.endian", elf.endian, VERIFIED, "e_ident[EI_DATA]"),
        Fact("elf.type", elf.type_name, VERIFIED, "e_type",
             "DYN+INTERP 视为 PIE；EXEC 为固定基址"),
    ]

    # ---- 是不是题目二进制 ----
    if elf.etype == 3 and not elf.has_interp:
        ev.facts.append(Fact("elf.kind", "shared_library", VERIFIED, "e_type + PT_INTERP",
                             "DYN 且无 INTERP：这是 libc/so，不是可执行题目"))
    else:
        ev.facts.append(Fact("elf.kind", "executable", VERIFIED, "e_type + PT_INTERP"))

    # ---- 保护 ----
    pie = elf.is_pie
    stack = elf.gnu_stack_flags()
    nx = not (stack is not None and stack & 1)
    canary = any(s.name == "__stack_chk_fail" for s in elf.dynsym)
    ev.facts += [
        Fact("prot.pie", pie, VERIFIED, "e_type + PT_INTERP",
             f"type={elf.type_name}, interp={elf.has_interp}"),
        Fact("prot.nx", nx, VERIFIED, "PT_GNU_STACK.p_flags",
             f"flags=0x{stack:x}" if stack is not None else "无 PT_GNU_STACK（默认不可执行）"),
        Fact("prot.canary", canary, VERIFIED, "dynsym",
             "__stack_chk_fail 存在" if canary else "无 __stack_chk_fail"),
        Fact("prot.relro", elf.relro_kind(), VERIFIED, "PT_GNU_RELRO + DT_BIND_NOW/FLAGS"),
        Fact("prot.cet", _cet_text(elf.cet_features()), VERIFIED,
             "PT_GNU_PROPERTY / NT_GNU_PROPERTY_TYPE_0",
             "IBT=间接跳转需落在 endbr64；SHSTK=影子栈，返回地址覆写可能失效"),
        Fact("elf.dynamic", elf.dynamic_linked, VERIFIED, "PT_DYNAMIC + PT_INTERP"),
        Fact("elf.needed", elf.needed, VERIFIED, "DT_NEEDED"),
    ]

    # ---- 导入 ----
    imports = sorted({s.name for s in elf.imports()})
    ev.facts.append(Fact("elf.imports", imports, VERIFIED, "dynsym(UND)",
                         f"共 {len(imports)} 个导入符号"))
    for cat, group in (("write", WRITE_FUNCS), ("out", OUT_FUNCS),
                       ("heap", HEAP_FUNCS), ("sandbox", SANDBOX_FUNCS)):
        hit = [n for n in imports if n in group]
        ev.facts.append(Fact(f"imports.{cat}", hit, VERIFIED, "dynsym",
                             ", ".join(hit) if hit else "无"))

    # ---- 机器码特征：syscall / mmap RWX / seccomp BPF ----
    asm = _scan_code(data)
    sc_names = [f"#{n} {SYSCALL_NAMES.get(n, '?')}" for n in asm["syscall_nums"]]
    ev.facts.append(Fact(
        "imports.syscalls", sc_names, VERIFIED, "机器码扫描（0f 05 + 前置 mov eax/rax 立即数）",
        f"syscall 指令 {asm['syscall_count']} 处"
        + (f"，识别出 {len(sc_names)} 个 syscall 号" if sc_names else "")))
    _mmap_seen = ("mmap" in imports or "mprotect" in imports or 9 in asm["syscall_nums"])
    if asm["prot7"] and _mmap_seen:
        _rwx = "命中 mmap(prot=7)"
    elif asm["prot7"]:
        _rwx = "仅见 mov edx/rdx,7 立即数（无 mmap 调用，不算 RWX）"
    else:
        _rwx = "无"
    ev.facts.append(Fact("risk.runtime_rwx", _rwx, VERIFIED, "机器码扫描（mov edx/rdx, 7）",
                         "PROT_READ|WRITE|EXEC 立即数"))
    ev.facts.append(Fact(
        "risk.seccomp_bpf", asm["bpf"], VERIFIED, "机器码常量扫描",
        ("含 seccomp BPF 特征常量" if asm["bpf"] else "无 BPF 特征常量")))
    bpf_dec = _decode_bpf(data) if asm["bpf"] else {"allowed": [], "count": 0, "source": ""}
    if bpf_dec["count"]:
        ev.facts.append(Fact(
            "risk.seccomp_allowed",
            [SYSCALL_NAMES.get(n, f"#{n}") for n in bpf_dec["allowed"]],
            VERIFIED, f"静态解码 seccomp BPF（{bpf_dec['source']}，{bpf_dec['count']} 条指令）",
            "允许的 syscall 集合（模拟执行得到）"))

    # ---- PLT / GOT ----
    plt, got = elf.plt_map(), elf.got_map()
    plt_conf = VERIFIED if elf.plt_resolved else DERIVED
    plt_src = ("PLT stub 指令 (jmp *GOT)" if elf.plt_resolved
               else ".rela.plt + .plt 顺序推导")
    # 全部 PLT 都值得给：callme 这类题的调用目标不在"感兴趣"名单里
    for name, addr in sorted(plt.items(), key=lambda kv: kv[1])[:48]:
        ev.facts.append(Fact(f"plt.{name}", hex(addr), plt_conf, plt_src,
                             "stub 内 jmp 目标与 GOT 表反查" if elf.plt_resolved else ""))
        if name in got:
            ev.facts.append(Fact(f"got.{name}", hex(got[name]), VERIFIED, ".rela.plt r_offset"))

    # ---- libc 时代（题目不带 libc 时，靠构建痕迹推断）----
    era, era_basis, era_feats = _libc_era(elf.comment, elf.glibc_needed)
    ev.facts.append(Fact("elf.comment", elf.comment or "（无）", VERIFIED, ".comment 段",
                         "编译器与发行版痕迹"))
    ev.facts.append(Fact("env.libc_era", era, VERIFIED, era_basis,
                         "题目没带 libc 时按构建痕迹推断，不是实测"))
    ev.facts.append(Fact("env.heap_features", era_feats or "未知", VERIFIED,
                         "由推断出的 glibc 版本推出",
                         "决定能不能用 tcache / safe-linking / 能否裸双释放"))

    # ---- 局部函数（只有未 strip 才有；ret2win / pwnable 类题的关键事实）----
    funcs = elf.functions()
    ev.facts.append(Fact("elf.stripped", elf.is_stripped, VERIFIED, ".symtab 存在性",
                         "无 .symtab，局部函数名不可得" if elf.is_stripped else
                         f".symtab 保留 {len(funcs)} 个函数符号"))
    def _kind(name: str) -> str | None:
        flat = name.replace("_ZN", "").replace("Ev", "")
        if FUNC_STRONG.search(name) or FUNC_STRONG.search(flat):
            return "strong"
        if FUNC_WEAK.search(name) or FUNC_WEAK.search(flat):
            return "weak"
        return None

    suspicious = [(f.name, f.value, _kind(f.name))
                  for f in funcs
                  if _kind(f.name) and not SKIP_FUNC.search(f.name)]
    suspicious.sort(key=lambda x: x[1])
    if suspicious:
        ev.facts.append(Fact(
            "func.suspicious", [f"{n}@0x{v:x}({k})" for n, v, k in suspicious[:8]], VERIFIED,
            ".symtab 函数符号",
            "strong=名字直接指向 win/flag/shell；weak=useful/give 之类需反编译确认"))
    if funcs:
        ev.facts.append(Fact(
            "func.all", [f"{f.name}@0x{f.value:x}" for f in funcs[:24]], VERIFIED,
            ".symtab", f"共 {len(funcs)} 个函数，这里列前 24 个"))

    # ---- 字符串 ----
    strings = _strings(data, limit=STRINGS_LIMIT)
    # 扫描被封顶时，"没找到"不能算事实——否则超大文件会得出"二进制内无 /bin/sh"这种假结论
    truncated = len(strings) >= STRINGS_LIMIT
    sconf = DERIVED if truncated else VERIFIED
    s_note = f"扫描已达上限 {STRINGS_LIMIT} 条，结果可能不全" if truncated else ""
    binsh = [o for o, s in strings if s == "/bin/sh"]
    for o in binsh[:2]:
        a = _section_addr(elf, o)
        ev.facts.append(Fact("strings.binsh", hex(a) if a else hex(o), VERIFIED,
                             f"文件偏移 {hex(o)}", "/bin/sh 常量"))
        break
    if not binsh:
        ev.facts.append(Fact("strings.binsh", None, sconf, "全文搜索",
                             "二进制内无 /bin/sh" + (f"（{s_note}）" if truncated else "")))

    # flag / cat / sh 之类的字符串，往往直接是 payload 素材
    interesting = []
    for o, text in strings:
        if len(text) > 48 or not re.search(r"(?i)(flag|/bin/cat|/bin/sh|/bin/ls|secret)", text):
            continue
        addr = _section_addr(elf, o)
        interesting.append(f"{text!r}@0x{addr:x}" if addr is not None else f"{text!r}@file+0x{o:x}")
        if len(interesting) >= 6:
            break
    ev.facts.append(Fact("strings.flag", interesting, sconf, "字符串扫描 + 文件偏移转虚拟地址",
                         (f"命中 {len(interesting)} 条，形如 字符串@地址" if interesting else "无")
                         + (f"（{s_note}）" if truncated else "")))

    menus = [s for o, s in strings if (MENU_RE.search(s) or any(h in s for h in MENU_HINT))
             and len(s) < 60]
    ev.facts.append(Fact("strings.menu", menus[:8], sconf, "字符串扫描",
                         f"命中 {len(menus)} 条菜单样式串"
                         + (f"（{s_note}）" if truncated else "")))

    short = _strings(data, minlen=2, limit=STRINGS_LIMIT)
    fmts = sorted({t for o, t in short
                   if len(t) <= 24 and re.fullmatch(r"[^%]*%[0-9$]*[pnsxdu][^%]*", t)})
    ev.facts.append(Fact("strings.format", fmts[:8], sconf, "字符串扫描",
                         f"命中 {len(fmts)} 条格式化样式串"
                         + (f"（{s_note}）" if truncated else "")))

    # ---- 未知（静态拿不到的）----
    ev.unknowns += [
        Unknown("dyn.crash", "栈偏移/寄存器控制需要真实崩溃现场",
                ["stack_overflow", "ret2text", "ret2libc"],
                f'pwnkit run pwntools:cyclic -p length=200 然后 gdb:batch -ex run -ex "info registers rip"'),
        Unknown("dyn.protocol", "菜单实际输出与交互序列只能运行才知道",
                ["heap"], "pwnkit run pwntools:script -p script=drafts/probe.py"),
        Unknown("static.layout", "结构体字段顺序/长度需反编译",
                ["heap"], "pwnkit run ida:analyze -b <binary>"),
    ]

    if ev.value("elf.kind") == "shared_library":
        ev.unknowns.append(Unknown(
            "file.role", "这是共享库而非可执行题目；如需偏移用 `pwnkit brief --libc`",
            [], "pwnkit brief --libc <该文件>"))
    else:
        _hypothesize(ev, elf, imports, strings, pie, nx, canary)
    return ev


# --------------------------------------------------------------------------- #
# 假设生成（全部标 hypothesis，必须动态验证）
# --------------------------------------------------------------------------- #
def _hypothesize(ev: Evidence, elf: elfread.ELF, imports: list[str],
                 strings: list[tuple[int, str]], pie: bool, nx: bool, canary: bool) -> None:
    """两个轴分开：入口（怎么进）决定打法，目标（打到哪）决定收益。

    混在一起会把"目标就绪、入口未知"错报成某个具体打法
    （例如 pwnable_uaf：system 和 /bin/sh 都在，但漏洞是 UAF 不是栈溢出）。
    """
    hy: list[Hypothesis] = []
    write_hit = [n for n in imports if n in WRITE_FUNCS]
    out_hit = [n for n in imports if n in OUT_FUNCS]
    heap_hit = [n for n in imports if n in HEAP_FUNCS]
    menu_hit = [s for o, s in strings if MENU_RE.search(s) or any(h in s for h in MENU_HINT)]
    has_binsh = ev.value("strings.binsh") is not None
    has_system = "system" in imports
    plt_system = ev.fact("plt.system")
    sandbox = [n for n in imports if n in SANDBOX_FUNCS]
    menu_kw = [m for m in menu_hit if any(k in m.lower() for k in MENU_HEAP_KW)]
    heap_fired = False

    # ---------------- 入口轴 ----------------
    heap_weight = 80 if menu_kw else (60 if menu_hit else 30)
    if heap_hit or menu_kw:
        heap_fired = True
        conf = "medium" if heap_weight >= 60 else "low"
        sig = []
        if heap_hit:
            sig.append(f"堆函数导入: {','.join(heap_hit)}")
        else:
            sig.append("无堆函数导入但菜单项含分配/释放语义（可能是 C++ new/delete 或自实现分配器）")
        if menu_hit:
            sig.append(f"菜单样式串 {len(menu_hit)} 条: {menu_hit[0][:40]}")
        hy.append(Hypothesis("entry:heap", conf, "entry", sig,
                             ["chunk 尺寸与结构体（需反编译）", "edit 长度上限",
                              "是否存在 free 后未清指针",
                              "目标 glibc 版本（见 env.libc_era：决定 tcache / safe-linking / key 校验）"],
                             
                             "pwnkit run ida:analyze -b <binary> -- --top 60",
                             weight=heap_weight))

    if write_hit:
        unbounded = [n for n in write_hit if n not in BOUNDED_WRITE]
        if unbounded:
            conf = "medium"
            sig = [f"危险写入函数导入: {','.join(write_hit)}",
                   "canary 无（溢出可直接踩返回地址）" if not canary else "canary 有，需先泄漏"]
            weight = 60
        else:
            # fgets/read 带长度：是否溢出取决于长度参数与目标缓冲，不能单独当强信号
            conf, weight = "low", 30
            sig = [f"只有带长度的输入函数: {','.join(write_hit)}",
                   "是否溢出取决于长度参数/目标缓冲（需反编译确认），不单独作为栈溢出依据"]
        if heap_fired and heap_weight >= 60:
            weight = 25   # 堆信号强时，栈假设只作备选
            sig.append("同时存在堆信号，先确认漏洞在栈还是堆")
        hy.append(Hypothesis("entry:stack_overflow", conf, "entry", sig,
                             ["栈偏移（需动态）", "是否有长度校验（需反编译）"],
                             'pwnkit run pwntools:cyclic -p length=200 + gdb:batch -ex run '
                             '-ex "info registers rip"', weight=weight))

    # 运行期 RWX：mmap(prot=7) + 存在 mmap/mprotect（导入或 syscall #9）
    asm = _scan_code(elf.data)
    has_mmap = ("mmap" in imports or "mprotect" in imports or 9 in asm["syscall_nums"])
    if asm["prot7"] and has_mmap:
        hy.append(Hypothesis(
            "entry:shellcode", "high", "entry",
            ["机器码含 mov edx/rdx, 7（PROT_READ|WRITE|EXEC）",
             "同时存在 mmap/mprotect：运行期生成并执行 RWX 代码，静态看不到那段指令"],
            ["shellcode 的来源与写入路径", "跳转到该区域的指令"],
            "gdb 在 mmap 返回处下断，看返回值与后续 jmp/ret", weight=85))

    fmt_literals = ev.value("strings.format") or []
    if "printf" in imports:
        if fmt_literals:
            sig = ["printf 导入", f"二进制内有 {len(fmt_literals)} 条格式化样式串"]
            weight = 30
        elif not write_hit:
            # 有 printf、无格式串、也没有栈写入原语：才把 printf(buf) 当主线索
            sig = ["printf 导入", "无格式化样式串，且无其它写入原语（疑为 printf(buf) 直接透传）"]
            weight = 45
        else:
            # 同时存在 read/gets 之类：printf 很可能是正常输出，不能抢戏
            sig = ["printf 导入", "无格式化样式串（但存在写入原语，先按栈溢出查）"]
            weight = 22
        hy.append(Hypothesis("entry:fmtstr", "medium" if weight >= 45 else "low", "entry", sig,
                             ["printf 的实参是否为栈缓冲（需反编译或运行验证）"],
                             "pwnkit run ida:decompile -b <binary> -p func=main", weight=weight))

    # ---------------- 目标轴 ----------------
    suspicious = ev.value("func.suspicious") or []
    strong = [x for x in suspicious if x.endswith("(strong)")]
    weak = [x for x in suspicious if x.endswith("(weak)")]
    if strong:
        hy.append(Hypothesis("target:direct_call", "high" if not pie else "medium", "target",
                             [f"符号表里有强线索函数: {', '.join(strong[:3])}",
                              "无 PIE，地址可直接硬编码" if not pie else "PIE 开启，需先泄漏基址"],
                             ["栈偏移（需动态）", "函数体是否真的读 flag（需反编译确认）"],
                             "pwnkit run ida:decompile -b <binary> -p func=<上表函数名>",
                             weight=95 if not pie else 60))
    if weak:
        hy.append(Hypothesis("target:decoy_call", "low", "target",
                             [f"符号表里有弱线索函数: {', '.join(weak[:3])}（可能是诱饵）"],
                             ["该函数实际调用什么（split 的 usefulFunction 只调 system(\"/bin/ls\")）"],
                             "pwnkit run ida:decompile -b <binary> -p func=<上表函数名>",
                             weight=35))

    # system@plt + 可用的 cat/flag 字符串：比"调某个函数"更硬的路径
    flag_str = ev.value("strings.flag") or []
    plt_system_f = ev.fact("plt.system")
    cat_str = [x for x in flag_str if "/bin/cat" in x or "flag" in x.lower()]
    if plt_system_f and cat_str and not any(x in (ev.value("strings.format") or []) for x in cat_str):
        hy.append(Hypothesis("target:system_string", "high", "target",
                             [f"system@plt={plt_system_f.value}", f"目标字符串 {cat_str[0]}"],
                             ["需要 pop rdi 之类传参 gadget", "栈偏移（需动态）",
                              "16 字节栈对齐：system 内部有 movaps，必要时链首多插一个 ret"],
                             'pwnkit run ropgadget:search -b <binary> -p only="pop rdi"',
                             weight=92))

    if not pie and plt_system and has_binsh:
        conf = "high" if not canary else "medium"
        hy.append(Hypothesis("target:system_direct", conf, "target",
                             ["无 PIE", f"system@plt={plt_system.value}",
                              "/bin/sh 在二进制内"] + ([] if canary else ["无 canary"]),
                             [] if not canary else ["canary 泄漏点"],
                             "目标已就绪，等入口验证后即可拼 chain",
                             weight=90 if not canary else 70))
    if ev.value("elf.dynamic") and out_hit and not has_system:
        hy.append(Hypothesis("target:libc_leak", "medium", "target",
                             ["动态链接但未导入 system", f"有输出函数: {','.join(out_hit)}"],
                             ["泄漏点", "libc 版本"],
                             "pwnkit run libcdb:resolve-auto -p leak=puts=0x<泄漏地址>", weight=65))
    if not nx:
        hy.append(Hypothesis("target:shellcode", "high", "target",
                             ["PT_GNU_STACK 带 PF_X（栈可执行）"],
                             ["可控缓冲地址（需动态或反编译）"],
                             "确认栈地址后可直接跳 shellcode", weight=85))
    if not ev.value("elf.dynamic"):
        sc_sig = ["无 PT_INTERP（静态链接）", "无 libc 可泄漏"]
        if asm["syscall_count"]:
            sc_sig.append(f"机器码里有 {asm['syscall_count']} 处 syscall 指令"
                          + (f"（{', '.join(SYSCALL_NAMES.get(n, str(n)) for n in asm['syscall_nums'])}）"
                             if asm["syscall_nums"] else ""))
        hy.append(Hypothesis("target:syscall", "medium", "target", sc_sig,
                             ["可用 syscall / int 0x80 gadget"],
                             'pwnkit run ropgadget:search -b <binary> -p only="syscall|int 0x80"',
                             weight=60 if asm["syscall_count"] else 50))

    # ---------------- 风险轴 ----------------
    cet = elf.cet_features()
    if cet and cet.get("shstk"):
        hy.append(Hypothesis("risk:shstk", "medium", "risk",
                             ["GNU 属性标注 SHSTK（影子栈）",
                              "若运行时真正启用，覆盖返回地址的 ret2* 会直接失效"],
                             ["目标环境是否真的开启（需 CPU 支持 + 内核 + glibc>=2.39）"],
                             "先在目标环境试一次覆盖返回地址，看是否被 SHSTK 拦下",
                             weight=70))
    if asm["bpf"]:
        bpf_sig = [f"seccomp BPF 常量: {', '.join(asm['bpf'])}"]
        if asm["prctl26"] or asm["prctl16"]:
            bpf_sig.append("prctl 立即数 0x26/0x16（PR_SET_NO_NEW_PRIVS / PR_SET_SECCOMP）")
        bpf_dec = _decode_bpf(elf.data)
        if bpf_dec["count"]:
            bpf_sig.append("静态解码允许: "
                           + ", ".join(SYSCALL_NAMES.get(n, f"#{n}") for n in bpf_dec["allowed"]))
            bpf_missing = ["被禁的 syscall 里哪些仍可利用（open/write 是否被封）"]
        else:
            bpf_missing = ["允许的 syscall 集合（要 dump BPF 才能确定）"]
        hy.append(Hypothesis("risk:seccomp_bpf", "high" if len(asm["bpf"]) >= 2 else "medium",
                             "risk", bpf_sig, bpf_missing,
                             "pwnkit run seccomp:dump -b ./chal  （或 seccomp:static 看静态解码）",
                             weight=80))
    if sandbox:
        hy.append(Hypothesis("risk:sandbox", "low", "risk",
                             [f"导入 {','.join(sandbox)}（可能是 seccomp 或仅设置线程名）"],
                             ["prctl 的实参（需反编译）", "允许的 syscall 集合"],
                             "pwnkit run ida:decompile -b <binary> -p func=init", weight=45))

    order = {"entry": 0, "target": 1, "risk": 2}
    hy.sort(key=lambda h: (order.get(h.axis, 9), -h.weight))
    ev.hypotheses = hy

    if not any(h.axis == "entry" for h in hy):
        ev.unknowns.append(Unknown(
            "hypothesis.entry", "静态信号未命中任何入口模式（可能是特殊协议/自研逻辑）",
            [], "把二进制与题目描述一起交给人工/模型判断"))


# --------------------------------------------------------------------------- #
# libc 证据
# --------------------------------------------------------------------------- #
LIBC_SYMBOLS = ("system", "puts", "printf", "read", "__free_hook", "__malloc_hook",
                "__realloc_hook", "_IO_2_1_stdout_", "_IO_list_all", "setcontext")


def probe_libc(path: str | Path) -> Evidence:
    p = Path(path)
    ev = Evidence(target=str(p))
    try:
        elf = elfread.load(p)
    except (elfread.ElfError, OSError) as exc:
        ev.errors.append(str(exc))
        return ev

    data = elf.data
    ver = re.search(rb"release version ([\d.]+)", data)
    glibc = re.search(rb"GNU C Library[^\x00]{0,120}", data)
    ev.facts += [
        Fact("libc.version", ver.group(1).decode() if ver else None, VERIFIED,
             "版本字符串", glibc.group().decode("latin1")[:90] if glibc else ""),
        Fact("libc.class", f"ELF{elf.bits} {elf.arch}", VERIFIED, "e_machine"),
        Fact("file.sha256", hashlib.sha256(data).hexdigest(), VERIFIED, "sha256"),
    ]

    # build-id
    bid = re.search(rb"GNU\x00([0-9a-f]{40})", data)
    if bid:
        ev.facts.append(Fact("libc.build_id", bid.group(1).decode(), VERIFIED,
                             ".note.gnu.build-id"))
    else:
        ev.facts.append(Fact("libc.build_id", None, VERIFIED, ".note.gnu.build-id", "未找到"))

    syms = {s.name: s.value for s in elf.dynsym if s.name}
    for name in LIBC_SYMBOLS:
        if name in syms:
            ev.facts.append(Fact(f"libc.{name}", hex(syms[name]), VERIFIED, "dynsym"))
        else:
            note = "未导出" if name != "__free_hook" else "未导出或该版本已移除（2.34+）"
            ev.facts.append(Fact(f"libc.{name}", None, VERIFIED, "dynsym", note))

    off = data.find(b"/bin/sh\x00")
    ev.facts.append(Fact("libc.binsh", hex(off) if off >= 0 else None, VERIFIED,
                         "字符串搜索", f"文件偏移 0x{off:x}" if off >= 0 else "未找到"))

    if ev.value("libc.main_arena") is None:
        ev.unknowns.append(Unknown(
            "libc.main_arena",
            "main_arena 通常不在 .dynsym 里，无法静态确定偏移",
            ["heap"],
            "用带调试符号的 libc（dbg 包）或按该版本已知偏移手工核对；"
            "也可运行时从 freed chunk 的 fd/bk 反推"))
    return ev
