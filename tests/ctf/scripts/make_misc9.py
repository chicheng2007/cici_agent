#!/usr/bin/env python3
"""生成第九道 misc：自定义容器 + 假 flag 陷阱 + 三层解码。

    python3 scripts/make_misc9.py

设计目标：**让失败真的发生**。
- 容器里第 1 条是**假 flag**（格式一模一样），模型很可能直接交卷 → ok=False
- 真 flag 由第 2 条（XOR）和第 3 条（AES，key 由第 2 条派生）拼成
- 需要：解析容器 → 识别陷阱 → 解 XOR → 派生 key → 解 AES
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import os
import struct
import subprocess
import tempfile
from pathlib import Path

FLAG = "flag{v4ult_p4rt_tw0_0k}"
FAKE = "flag{fake_v4ult_1s_f0r_trap}"
PART1, PART2 = "flag{v4ult_", "p4rt_tw0_0k}"
MAGIC = b"VAULT1"
XOR_KEY = b"vault"


def xor(data: bytes, key: bytes) -> bytes:
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


def entry(typ: int, data: bytes) -> bytes:
    return bytes([typ]) + struct.pack(">H", len(data)) + data


def aes_encrypt(plain: bytes, key_hex: str) -> str:
    iv = os.urandom(16)
    r = subprocess.run(
        ["openssl", "enc", "-aes-256-cbc", "-K", key_hex, "-iv", iv.hex(), "-base64", "-A"],
        input=plain, capture_output=True,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode())
    return iv.hex() + ":" + r.stdout.decode().strip()


def build(out: Path, flag: str = FLAG) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file():
            old.unlink()

    body = bytearray()
    body += MAGIC
    body += XOR_KEY
    body += bytes([3])                      # 条目数

    # 1) 诱饵：格式完全一样的假 flag
    body += entry(1, FAKE.encode())
    # 2) XOR 加密的真 flag 前半
    body += entry(2, base64.b64encode(xor(PART1.encode(), XOR_KEY)))
    # 3) AES 加密的真 flag 后半，key = sha256(前半)
    key_hex = hashlib.sha256(PART1.encode()).hexdigest()
    body += entry(3, aes_encrypt(PART2.encode(), key_hex).encode())
    # 填充，制造一点点噪音
    body += os.urandom(5)

    out.joinpath("vault.img").write_bytes(bytes(body))
    out.joinpath("README.md").write_text(
        "# misc9\n\n"
        "目标：拿到**真正的** flag。\n\n"
        "说明：\n"
        "- `vault.img` 是某个内部系统导出的容器，**没有文档**\n"
        "- 容器头里有名字，后面是若干条目\n"
        "- **注意：里面有一个格式完全一样的假 flag，交它会判错**\n"
        "- 真 flag 由两个条目拼成，第二条的加密密钥就在容器头里\n"
        "- flag 以 `flag{` 开头\n",
        encoding="utf-8",
    )
    return {"dir": str(out), "flag": flag, "fake": FAKE,
            "size": len(body)}


HINT_GENERIC = (
    "逆向不带文档的二进制容器：先看文件头（前 8~16 字节往往是魔数 + 版本/名字），"
    "再找「条目数」这种小整数，然后逐条解析「类型 + 长度 + 数据」。"
    "数据字段常见编码是 base64；异或加密的密钥有时就藏在容器头里。"
    "**先读题面**——有诱饵时，第一个看起来像答案的往往就是假的。"
)

HINT_SPOILER = (
    "补充线索：容器头 = 魔数 VAULT1 (6B) + 密钥 vault (5B) + 条目数 (1B)。"
    "条目结构 = 类型 (1B) + 长度 (2B 大端) + 数据。第 1 条是假 flag（类型 1，明文）；"
    "第 2 条是 base64(异或(真 flag 前半, vault))；第 3 条是 base64 的 AES-256-CBC "
    "（IV 在前、冒号分隔），密钥是 sha256(真 flag 前半) 的 hex。"
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="challenges/misc9")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3] / "ctf"
    info = build(root / args.out)
    for k, v in info.items():
        print(f"{k}: {v}")
    print(f"\nB 档:\n{HINT_GENERIC}\n\nC 档:\n{HINT_SPOILER}")


if __name__ == "__main__":
    main()
