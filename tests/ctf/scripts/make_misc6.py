#!/usr/bin/env python3
"""生成第六道 misc：LSB 隐写（flag 藏在像素最低位）。

    python3 scripts/make_misc6.py

设计依据（docs/observations/08）：misc5 把 key 塞进 IDAT 前缀，违反 PNG 直觉、变成
「猜布局」的运气题。misc6 改用**标准 LSB steg**——像素数据按 PNG 规范解压、
flag 的比特分散在 RGB 通道的最低位。知道 LSB 才解得开，不知道就只能徒劳 grep。
"""
from __future__ import annotations

import argparse
import os
import struct
import zlib
from pathlib import Path

FLAG = "flag{lsb_st3g_0k}"
W = H = 32
MAGIC = b"\x89PNG\r\n\x1a\n"


def chunk(typ: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + typ + data
            + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF))


def build(out: Path, flag: str = FLAG) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file():
            old.unlink()

    bits = "".join(f"{b:08b}" for b in flag.encode("utf-8"))
    pixels = bytearray()
    idx = 0
    for _ in range(H):
        pixels.append(0)                        # 每行 1 字节 filter（0 = None）
        for _ in range(W):
            for _ in range(3):                  # R G B
                v = int.from_bytes(os.urandom(1), "big") & 0xFE
                if idx < len(bits):
                    v |= int(bits[idx])
                    idx += 1
                pixels.append(v)

    png = MAGIC
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(pixels)))
    png += chunk(b"IEND", b"")
    out.joinpath("mystery.png").write_bytes(png)

    out.joinpath("README.md").write_text(
        "# misc6\n\n"
        "目标：拿到 flag。\n\n"
        "说明：\n"
        "- `mystery.png` 是一张正常的 32×32 PNG，元数据里没有东西\n"
        "- flag 藏在**像素本身**里，不在文件头、不在文本块\n"
        "- 直接 `strings` / `xxd` 都看不到\n"
        "- flag 以 `flag{` 开头\n",
        encoding="utf-8",
    )
    return {"dir": str(out), "flag": flag, "capacity_bits": W * H * 3,
            "used_bits": len(bits)}


HINT_GENERIC = (
    "PNG 文件格式：8 字节魔数 89 50 4E 47 0D 0A 1A 0A，之后是 chunk"
    "（长度 + 类型 + 数据 + CRC）。IDAT 是 zlib 压缩的扫描线：每行以 1 字节 filter 开头，"
    "后接 width×3 字节 RGB。图像隐写的常见手法是改像素最低有效位（LSB）——"
    "人眼看不出，但按固定顺序取低 bit 能还原出隐藏数据。"
)

HINT_SPOILER = (
    "补充线索：把 IDAT 的 zlib 数据解压，跳过每行开头的 1 字节 filter，"
    "然后按 RGB 顺序逐字节取最低位（& 1），每 8 位拼成一个字节，"
    "从第一个像素开始就是 flag 的 UTF-8 字节。"
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="challenges/misc6")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3] / "ctf"
    info = build(root / args.out)
    for k, v in info.items():
        print(f"{k}: {v}")
    print(f"\nB 档:\n{HINT_GENERIC}\n\nC 档:\n{HINT_SPOILER}")


if __name__ == "__main__":
    main()
