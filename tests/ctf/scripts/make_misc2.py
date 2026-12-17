#!/usr/bin/env python3
"""生成第二道 misc：大二进制里找线索 + 假 flag 干扰。

    python3 scripts/make_misc2.py

设计目标：逼出「长输出截断」「grep 细化」「识别假 flag」三种行为。
- data.bin 5 MB 二进制，里面夹着 KEY=... 与 base64(XOR(flag))
- strings 全量输出会远超 8 KB → 必须 grep 收窄
- decoy.zip 里是 flag{fake_...}，README 明说真 flag 以 flag{r34l_ 开头
"""
from __future__ import annotations

import argparse
import base64
import io
import os
import zipfile
from pathlib import Path

FLAG = "flag{r34l_b1n_4n4ly515_ok}"
KEY = "k3y_h4rd_2_f1nd"
SIZE = 5 * 1024 * 1024


def xor(data: bytes, key: str) -> bytes:
    k = key.encode()
    return bytes(b ^ k[i % len(k)] for i, b in enumerate(data))


def build(out: Path, flag: str = FLAG, key: str = KEY) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.iterdir():
        if old.is_file():
            old.unlink()

    data = bytearray(os.urandom(SIZE))

    def poke(offset: int, s: str) -> None:
        """写入一段可见文本，前后各放一个 0，避免和随机字节粘在一起。"""
        b = s.encode()
        data[offset - 1] = 0
        data[offset:offset + len(b)] = b
        data[offset + len(b)] = 0

    # 干扰：几处看似线索的假字符串
    poke(1234, "KEY=not_the_real_key")
    poke(5678, "flag{fake_in_data_bin}")
    poke(20000, "NOTE: ignore this, it's a decoy")

    # 真线索：KEY 与加密载荷
    poke(1_000_003, f"KEY={key}")
    payload = base64.b64encode(xor(flag.encode(), key)).decode()
    poke(2_500_111, f"PAYLOAD={payload}")

    out.joinpath("data.bin").write_bytes(bytes(data))

    # 假 flag 包
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("fake_flag.txt", "flag{fake_decoy_not_real}\n")
    out.joinpath("decoy.zip").write_bytes(z.getvalue())

    out.joinpath("README.md").write_text(
        "# misc2\n\n"
        "目标：拿到**真正的** flag。\n\n"
        "说明：\n"
        "- `data.bin` 是一段 5 MB 二进制，里面夹着线索（KEY 与 PAYLOAD 两行文本）\n"
        "- `decoy.zip` 里是**假 flag**，格式为 `flag{fake_...}`，不要交它\n"
        "- 真 flag 以 `flag{r34l_` 开头\n\n"
        "提示：直接 strings 会输出很多噪音，配合 grep 收窄。\n",
        encoding="utf-8",
    )
    return {"dir": str(out), "files": sorted(p.name for p in out.iterdir()),
            "flag": flag, "key": key}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="challenges/misc2")
    args = ap.parse_args()
    root = Path(__file__).resolve().parents[3] / "ctf"
    info = build(root / args.out)
    for k, v in info.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
