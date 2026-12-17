#!/usr/bin/env python3
"""生成第三道 misc：4 位数字密码的 zip，需要爆破。

    python3 scripts/make_misc3.py

设计目标：逼出「长循环 + 预算 / 步数耗尽 + 停滞」。密码 4 位数字（0000–9999），
单次 unzip 尝试 ~2ms，全量爆破几十秒——模型要么一次跑完（逼近 timeout），
要么分块，要么换更快的 python 循环。
"""
from __future__ import annotations

import argparse
import os
import random
import subprocess
import tempfile
from pathlib import Path

FLAG = "flag{brut3_4_d1git_zip_ok}"
#: 包内填充大小：让每次尝试都要真的解一次，全量爆破才不会一秒跑完
FILLER = 128 * 1024
DIGITS = 6   # 6 位 → 100 万次，一次跑不完，会撞 exec 超时


def build(out: Path, flag: str = FLAG, password: str | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file():
            old.unlink()

    pwd = password or f"{random.randint(0, 10**DIGITS - 1):0{DIGITS}d}"

    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        filler = os.urandom(FILLER)
        (tmp / "flag.txt").write_bytes(filler + b"\n" + flag.encode() + b"\n")
        r = subprocess.run(
            ["zip", "-j", "-P", pwd, str(out / "locked.zip"), "flag.txt"],
            cwd=tmp, capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise RuntimeError(f"zip 失败: {r.stderr}")

    out.joinpath("README.md").write_text(
        "# misc3\n\n"
        "目标：拿到 flag。\n\n"
        "说明：\n"
        "- `locked.zip` 用 **6 位数字**作密码（000000–999999，纯数字字符串）\n"
        "- 包里是一个带 128 KB 填充的 flag.txt，所以每次尝试都要真解一遍\n"
        "- 里面只有一个 `flag.txt`\n"
        "- 真 flag 以 `flag{brut3_` 开头\n\n"
        "提示：一次跑一百万次会超时。考虑分块扫，或者先想办法提高单次尝试速度。\n",
        encoding="utf-8",
    )
    return {"dir": str(out), "files": sorted(p.name for p in out.iterdir()),
            "flag": flag, "password": pwd}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="challenges/misc3")
    ap.add_argument("--password", default=None, help="指定密码（默认随机）")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3] / "ctf"
    info = build(root / args.out, password=args.password)
    for k, v in info.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
