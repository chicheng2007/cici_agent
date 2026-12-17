#!/usr/bin/env python3
"""生成 Cici 的应用图标源图（1024x1024 PNG，无第三方依赖）。

之后用 `npx tauri icon icons/source.png` 生成全套（32/128/256/ico/icns）。

图案：圆角方块底 + 白色 C 形环（对应 "Cici" 的首字母）。
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

SIZE = 1024
BG = (36, 82, 217)      # #2452d9 —— 和前端 --cici-accent 的浅色值一致
FG = (255, 255, 255)
RADIUS = 210            # 圆角半径（1024 画布）
PAD = 0                 # 方块铺满


def rounded_alpha(x: int, y: int) -> float:
    """圆角方块的覆盖度（0..1），边缘做 1px 抗锯齿。"""
    r = RADIUS
    cx = min(max(x, r), SIZE - 1 - r)
    cy = min(max(y, r), SIZE - 1 - r)
    d = math.hypot(x - cx, y - cy)
    if d <= r - 0.5:
        return 1.0
    if d >= r + 0.5:
        return 0.0
    return r + 0.5 - d


def ring_alpha(x: int, y: int) -> float:
    """C 形环：外径 330、内径 232，右侧留 76° 缺口。"""
    dx, dy = x - SIZE / 2, y - SIZE / 2
    dist = math.hypot(dx, dy)
    outer, inner = 330.0, 232.0
    if dist > outer + 1 or dist < inner - 1:
        return 0.0
    # 右侧缺口
    ang = math.degrees(math.atan2(dy, dx))
    if -38 <= ang <= 38:
        return 0.0
    if inner + 0.5 <= dist <= outer - 0.5:
        return 1.0
    if dist > outer - 0.5:
        return max(0.0, outer + 0.5 - dist)
    return max(0.0, dist - (inner - 0.5))


def build() -> bytes:
    raw = bytearray()
    for y in range(SIZE):
        raw.append(0)                       # 每行的 filter 字节
        for x in range(SIZE):
            a_bg = rounded_alpha(x, y)
            a_fg = ring_alpha(x, y) * a_bg
            if a_fg > 0:
                alpha = a_bg
                r, g, b = FG
            else:
                alpha = a_bg
                r, g, b = BG
            # 前景与背景混合
            if a_fg > 0 and a_fg < a_bg:
                mix = a_fg / a_bg if a_bg else 0.0
                r = int(r * mix + BG[0] * (1 - mix))
                g = int(g * mix + BG[1] * (1 - mix))
                b = int(b * mix + BG[2] * (1 - mix))
            raw += bytes((r, g, b, int(alpha * 255)))
    return bytes(raw)


def png(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(rgba, 9))
            + chunk(b"IEND", b""))


def main() -> int:
    out = Path(__file__).resolve().parent.parent / "icons"
    out.mkdir(parents=True, exist_ok=True)
    data = png(SIZE, SIZE, build())
    p = out / "source.png"
    p.write_bytes(data)
    print(f"生成 {p}（{len(data) / 1024:.0f} KB，{SIZE}x{SIZE}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
