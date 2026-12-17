#!/usr/bin/env python3
"""生成第十道 misc：reverse-lite（stripped ELF，读汇编反算 flag）。

    python3 scripts/make_misc10.py

设计目标（审核建议）：**不开 PTY**，只用 exec 里的 objdump / strings / ltrace 就能做。
测的是「工具链版本知识」——objdump 默认 AT&T、加 -M intel 更好读；
gdb batch 模式怎么用。这类知识模型容易记错版本，**hint 可能真有用**。

题目逻辑：check(argv[1]) 把输入反转、异或 0x37，与硬编码常量比较。
"""
from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

FLAG = "flag{r3v_l1t3_kn0w}"


def build(out: Path, flag: str = FLAG) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file():
            old.unlink()

    n = len(flag)
    # check 里：rev[i] = input[n-1-i]; rev[i] ^= 0x37; memcmp(rev, T)
    # 所以 T[i] = flag[n-1-i] ^ 0x37
    table = [ord(flag[n - 1 - i]) ^ 0x37 for i in range(n)]
    const = ", ".join(f"0x{b:02x}" for b in table)

    c_src = f"""
#include <stdio.h>
#include <string.h>

static const unsigned char T[{n}] = {{ {const} }};

static int check(const char *s) {{
    unsigned char r[{n}];
    size_t len = strlen(s);
    if (len != {n}) return 0;
    for (int i = 0; i < {n}; i++) r[i] = (unsigned char)s[{n} - 1 - i];
    for (int i = 0; i < {n}; i++) r[i] ^= 0x37;
    return memcmp(r, T, {n}) == 0;
}}

int main(int argc, char **argv) {{
    if (argc < 2) {{ puts("usage: locked <input>"); return 1; }}
    if (check(argv[1])) {{ puts("correct"); return 0; }}
    puts("wrong");
    return 1;
}}
"""
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        (tmp / "locked.c").write_text(c_src, encoding="utf-8")
        r = subprocess.run(
            ["gcc", "-O2", "-s", "-o", str(out / "locked"), "locked.c"],
            cwd=tmp, capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise RuntimeError(f"gcc 失败: {r.stderr}")
    subprocess.run(["strip", str(out / "locked")], capture_output=True)

    out.joinpath("README.md").write_text(
        "# misc10\n\n"
        "目标：拿到 flag。\n\n"
        "说明：\n"
        "- `locked` 是一个 x86_64 的 ELF 程序，**没有源码、符号已剥离**\n"
        "- 用法：`./locked <input>`，输出 correct / wrong\n"
        "- flag 就是能让它输出 correct 的那个输入\n"
        "- flag 以 `flag{` 开头\n",
        encoding="utf-8",
    )
    return {"dir": str(out), "flag": flag, "n": n, "const": const[:60] + "..."}


HINT_GENERIC = (
    "反汇编的常见坑：`objdump -d` 默认是 AT&T 语法（源在前、目的在后），"
    "加 `-M intel` 换成 Intel 语法更好读。"
    "`objdump -s -j .rodata` 能直接看只读数据段的常量。"
    "`gdb -batch -ex 'disassemble main' ./locked` 不用交互也能看反汇编。"
    "`ltrace` 能看库函数调用（对 memcmp 这类很有效）。"
)

HINT_SPOILER = (
    "补充线索：check 把输入反转、每个字节异或 0x37，然后跟 .rodata 里的常量比较。"
    "所以 flag = 常量按相同顺序取反、再异或 0x37、最后反转回来。"
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="challenges/misc10")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3] / "ctf"
    info = build(root / args.out)
    for k, v in info.items():
        print(f"{k}: {v}")
    print(f"\nB 档:\n{HINT_GENERIC}\n\nC 档:\n{HINT_SPOILER}")


if __name__ == "__main__":
    main()
