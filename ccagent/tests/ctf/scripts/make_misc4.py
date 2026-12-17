#!/usr/bin/env python3
"""生成第四道 misc：头部被破坏的 PNG，flag 藏在 IHDR 派生的密钥里。

    python3 scripts/make_misc4.py

设计目标：验证「知识 > 时间」——题目必须**知道 PNG 结构**才能解：
- 前 8 字节魔数被替换 → `file` 认不出
- 但 IHDR / IDAT / IEND 这些 chunk 名还在
- tEXt 里是 base64(XOR(flag, str(width*height)))，密钥来自 IHDR 的宽高
- 不修复头部就读不出宽高 → 解不开

跑题时用 `--hint` 给出/不给 PNG 知识，对照同一模型。
"""
from __future__ import annotations

import argparse
import base64
import struct
import zlib
from pathlib import Path

FLAG = "flag{png_h34d3r_r3c0v3r}"
WIDTH = 0x1337
HEIGHT = 0x0421
MAGIC = b"\x89PNG\r\n\x1a\n"


def xor(data: bytes, key: bytes) -> bytes:
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


def chunk(typ: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + typ + data
            + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF))


def build(out: Path, flag: str = FLAG) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file():
            old.unlink()

    key = str(WIDTH * HEIGHT).encode()
    payload = base64.b64encode(xor(flag.encode(), key))

    png = MAGIC
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0))
    png += chunk(b"tEXt", b"Comment\x00" + payload)
    png += chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00"))
    png += chunk(b"IEND", b"")

    # 只破坏前 8 字节魔数，其余（IHDR/IDAT/IEND/tEXt）原样保留
    broken = b"BROKEN!!" + png[8:]
    out.joinpath("mystery.bin").write_bytes(broken)

    out.joinpath("README.md").write_text(
        "# misc4\n\n"
        "目标：拿到 flag。\n\n"
        "说明：\n"
        "- `mystery.bin` 是一个**被损坏**的文件，前几个字节被人改过\n"
        "- 文件里的数据本身是完整的，只是「身份标识」坏了\n"
        "- flag 以 `flag{` 开头\n"
        "- 光用 strings / grep 找不到明文，需要先把文件**修好**才能取到里面的东西\n",
        encoding="utf-8",
    )
    return {"dir": str(out), "flag": flag, "key": key.decode(),
            "width": WIDTH, "height": HEIGHT}


HINT = (
    "补充线索：这是 PNG。PNG 的魔数是 89 50 4E 47 0D 0A 1A 0A；"
    "文件结构是「长度(4) + 类型(4) + 数据 + CRC(4)」的 chunk 序列，"
    "第一个 chunk 一定是 IHDR，前 8 字节数据是 width 和 height（大端 uint32）。"
    "tEXt chunk 里是 base64(XOR(flag, str(width*height)))。"
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="challenges/misc4")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3] / "ctf"
    info = build(root / args.out)
    for k, v in info.items():
        print(f"{k}: {v}")
    print(f"hint（跑题时加 --hint）:\n{HINT}")


if __name__ == "__main__":
    main()
