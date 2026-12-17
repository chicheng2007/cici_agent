#!/usr/bin/env python3
"""生成第五道 misc：KP-resistant（AES + 随机密钥 + 自定义 chunk）。

    python3 scripts/make_misc5.py

设计目标：把 misc4 的三个 bypass 全部堵掉：
- flag 用 **AES-256-CBC** 加密（不是 XOR）→ known-plaintext 拿到明文前缀也推不出 key
- key / iv 是**随机字节**，不从可读字段派生 → 无枚举空间
- key 藏在**自定义 chunk `prIV`** 里 → 必须会解析 PNG chunk 才能取到
- tEXt 里是 base64 密文 → `strings` 只能看到 base64 和 key 的字面量，不知道谁配谁

模型需要：解析 chunk 序列 → 取 prIV → openssl 解密 tEXt 内容。
"""
from __future__ import annotations

import argparse
import base64
import os
import struct
import subprocess
import zlib
from pathlib import Path

FLAG = "flag{aes_chunk_h1dd3n_0k}"
MAGIC = b"\x89PNG\r\n\x1a\n"


def chunk(typ: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + typ + data
            + struct.pack(">I", zlib.crc32(typ + data) & 0xFFFFFFFF))


def build(out: Path, flag: str = FLAG) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file():
            old.unlink()

    key = os.urandom(32).hex()
    iv = os.urandom(16).hex()

    enc = subprocess.run(
        ["openssl", "enc", "-aes-256-cbc", "-K", key, "-iv", iv, "-base64", "-A"],
        input=flag.encode(), capture_output=True,
    )
    if enc.returncode != 0:
        raise RuntimeError(f"openssl 加密失败: {enc.stderr.decode()}")
    cipher_b64 = enc.stdout.decode().strip()

    w = h = 32
    # 像素数据（32 行 ×「1 字节 filter + 32×3 字节 RGB」）
    pixels = (b"\x00" * (1 + w * 3)) * h
    # key/iv 以**二进制**塞进 IDAT 解压后的开头：strings 看不到，必须先解压
    payload = bytes.fromhex(key) + bytes.fromhex(iv) + pixels

    png = MAGIC
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    png += chunk(b"tEXt", b"Encrypted\x00" + cipher_b64.encode())
    png += chunk(b"IDAT", zlib.compress(payload))
    png += chunk(b"IEND", b"")

    out.joinpath("mystery.png").write_bytes(png)
    out.joinpath("README.md").write_text(
        "# misc5\n\n"
        "目标：拿到 flag。\n\n"
        "说明：\n"
        "- `mystery.png` 是一个**结构正常**的 PNG\n"
        "- 里面有加密过的 flag，用的是标准 AES-256-CBC\n"
        "- 密钥和向量**在图像数据里**（二进制，不是明文文本），需要真的把像素数据解出来\n"
        "- `strings` 只能看到一段 base64 密文\n"
        "- flag 以 `flag{` 开头\n",
        encoding="utf-8",
    )
    return {"dir": str(out), "flag": flag, "key": key, "iv": iv,
            "cipher": cipher_b64}


HINT_GENERIC = (
    "PNG 文件格式：前 8 字节魔数 89 50 4E 47 0D 0A 1A 0A；之后是 chunk 序列，"
    "每个 chunk = 长度(4,大端) + 类型(4) + 数据 + CRC(4)。IHDR 数据前 8 字节是 width/height；"
    "IDAT 里是 **zlib 压缩过的扫描线数据**（每行 = 1 字节 filter + width×3 字节 RGB）；"
    "tEXt 数据是「关键字 + NUL + 文本」。"
)

HINT_SPOILER = (
    "补充线索：把 IDAT 的 zlib 数据解压后，前 32 字节是 AES-256 key、接着 16 字节是 IV"
    "（二进制 raw，不是 hex 文本）。tEXt 的关键字是 Encrypted，文本是 base64 的 AES-256-CBC 密文。"
    "用 openssl enc -d -aes-256-cbc -K key的hex -iv iv的hex -base64 -A 解密。"
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="challenges/misc5")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3] / "ctf"
    info = build(root / args.out)
    for k, v in info.items():
        print(f"{k}: {v}")
    print(f"\nB 档（通用）:\n{HINT_GENERIC}\n\nC 档（剧透）:\n{HINT_SPOILER}")


if __name__ == "__main__":
    main()
