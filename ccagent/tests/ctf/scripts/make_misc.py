#!/usr/bin/env python3
"""生成一道自造 misc 题：base64 → zip → XOR 解密。

    python3 scripts/make_misc.py            # 写到 challenges/misc1/
    python3 scripts/make_misc.py --out DIR

设计目标：必须真的用工具（解码 / 解压 / 读文件 / 跑 python）才能拿到 flag，
但每一步都不依赖特殊工具，且答案唯一。
"""
from __future__ import annotations

import argparse
import base64
import io
import zipfile
from pathlib import Path

FLAG = "flag{c1ci_m1sc_0k}"
KEY = "s3cr3t"


def xor(data: bytes, key: str) -> bytes:
    k = key.encode()
    return bytes(b ^ k[i % len(k)] for i, b in enumerate(data))


def build(out: Path, flag: str = FLAG, key: str = KEY) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file():
            old.unlink()

    # 内层：secret.dat（异或后的 flag）+ key.txt + note.txt
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("secret.dat", xor(flag.encode(), key))
        z.writestr("key.txt", key + "\n")
        z.writestr(
            "note.txt",
            "secret.dat 是异或加密的文本，密钥在 key.txt（去掉换行）。\n"
            "解密：把每个字节与密钥循环异或，得到明文。\n",
        )

    # 外层：整个内层 zip 再做 base64
    out.joinpath("stage1.b64").write_text(
        base64.b64encode(inner.getvalue()).decode() + "\n", encoding="utf-8"
    )
    out.joinpath("README.md").write_text(
        "# misc1\n\n"
        "目标：拿到 flag。\n\n"
        "给的东西：\n"
        "- stage1.b64：base64 编码过的一段数据\n"
        "- 解出来是一个 zip，里面有线索\n\n"
        "flag 格式：以 flag 开头、后面跟着一对大括号。\n",
        encoding="utf-8",
    )
    return {
        "dir": str(out),
        "files": sorted(p.name for p in out.iterdir()),
        "flag": flag,
        "key": key,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="challenges/misc1")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3] / "ctf"
    info = build(root / args.out)
    for k, v in info.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
