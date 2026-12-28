# 依赖 Pillow，仅生成资源时用
"""cici TUI icon: coloured block-art logo (Rich / ANSI / plain) + raster/vector icon files."""
import io
import os
import struct
from PIL import Image, ImageDraw

OUT = os.path.dirname(os.path.abspath(__file__))

# cc wordmark on a unit grid (same construction as the icon files)
GRID = ["SSS.GGG",
        "B..P..P",
        "B..P..P",
        "BBB.PPP"]

# 淡蓝 × 淡紫，取自 agentui/theme.tcss（顶栏深蓝底 #1a1a2e）
PAL = {"S": "#7dd3fc", "B": "#8ecdf5", "G": "#a78bfa", "P": "#c4b5fd"}
TUI_BG = "#1a1a2e"      # topbar background in theme.tcss

# 每条版本线一套双色（S/B = 左半 cc 一色，G/P = 右半 cc 另一色）
PALETTES = {
    "tui":     PAL,                                                              # 淡蓝 × 淡紫（ctf / cici_agentui）
    "lite":    {"S": "#6ee7b7", "B": "#34d399", "G": "#5eead4", "P": "#2dd4bf"},  # 薄荷绿 × 青
    "hub":     {"S": "#f9a8d4", "B": "#f472b6", "G": "#d8b4fe", "P": "#c084fc"},  # 玫粉 × 紫罗
    "sandbox": {"S": "#fdba74", "B": "#fb923c", "G": "#fde047", "P": "#facc15"},  # 琥珀橙 × 明黄
    "core":    {"S": "#cbd5e1", "B": "#94a3b8", "G": "#a5b4fc", "P": "#818cf8"},  # 银灰 × 靛蓝
}


def hex2rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


# ------------------------------------------------------------------ block art
def half_block_rows(grid):
    """Two pixel rows per text line: returns list of lines, each cell = (char, fg, bg)."""
    lines = []
    for y in range(0, len(grid), 2):
        top = grid[y]
        bot = grid[y + 1] if y + 1 < len(grid) else "." * len(top)
        cells = []
        for x in range(len(top)):
            t, b = top[x], bot[x]
            tc, bc = PAL.get(t), PAL.get(b)
            if tc and bc:
                cells.append(("▀", tc, bc))      # top colour as fg, bottom as bg
            elif tc:
                cells.append(("▀", tc, None))
            elif bc:
                cells.append(("▄", bc, None))
            else:
                cells.append((" ", None, None))
        lines.append(cells)
    return lines


def full_block_rows(grid, wide=2):
    """One pixel row per text line, each pixel `wide` chars wide (square-ish pixels)."""
    lines = []
    for row in grid:
        cells = []
        for ch in row:
            col = PAL.get(ch)
            cells.extend([("█" if col else " ", col, None)] * wide)
        lines.append(cells)
    return lines


def to_rich(lines):
    out = []
    for cells in lines:
        s = ""
        for ch, fg, bg in cells:
            if not fg:
                s += " "
            elif bg:
                s += "[%s on %s]%s[/]" % (fg, bg, ch)
            else:
                s += "[%s]%s[/]" % (fg, ch)
        out.append(s)
    return out


def to_ansi(lines):
    out = []
    for cells in lines:
        s = ""
        for ch, fg, bg in cells:
            if not fg:
                s += " "
                continue
            r, g, b = hex2rgb(fg)
            s += "\x1b[38;2;%d;%d;%dm" % (r, g, b)
            if bg:
                r2, g2, b2 = hex2rgb(bg)
                s += "\x1b[48;2;%d;%d;%dm" % (r2, g2, b2)
            s += ch + "\x1b[0m"
        out.append(s)
    return out


def to_plain(lines):
    out = []
    for cells in lines:
        s = ""
        for ch, fg, bg in cells:
            s += ch if fg else " "
        out.append(s.rstrip())
    return out


# ------------------------------------------------------------------ raster / vector
def rects_for(rows, color):
    gw, gh = len(rows[0]), len(rows)
    used = [[False] * gw for _ in range(gh)]
    out = []
    for y in range(gh):
        for x in range(gw):
            if used[y][x] or rows[y][x] != color:
                continue
            w = 1
            while x + w < gw and rows[y][x + w] == color and not used[y][x + w]:
                w += 1
            h = 1
            while y + h < gh and all(rows[y + h][x + i] == color and not used[y + h][x + i] for i in range(w)):
                h += 1
            for yy in range(y, y + h):
                for xx in range(x, x + w):
                    used[yy][xx] = True
            out.append((x, y, w, h))
    return out


def svg(rows, size=512, fill_ratio=0.72, bg=TUI_BG, transparent=False, pal=None):
    gw, gh = len(rows[0]), len(rows)
    unit = size * fill_ratio / gw
    ox, oy = (size - gw * unit) / 2, (size - gh * unit) / 2
    n = lambda v: ("%.2f" % v).rstrip("0").rstrip(".")
    pal = pal or PAL
    p = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" shape-rendering="crispEdges">' % (size, size, size, size),
         "  <title>cici</title>"]
    if not transparent:
        p.append('  <rect width="%d" height="%d" fill="%s"/>' % (size, size, bg))
    for color, hexv in pal.items():
        for (x, y, cw, ch) in rects_for(rows, color):
            p.append('  <rect x="%s" y="%s" width="%s" height="%s" fill="%s"/>' % (
                n(ox + x * unit), n(oy + y * unit), n(cw * unit), n(ch * unit), hexv))
    p.append("</svg>")
    return "\n".join(p) + "\n"


def png(rows, size, fill_ratio=0.72, bg=TUI_BG, transparent=False, pal=None):
    pal = pal or PAL
    gw, gh = len(rows[0]), len(rows)
    unit = max(1, round(size * fill_ratio / gw))
    w, h = gw * unit, gh * unit
    ox, oy = (size - w) // 2, (size - h) // 2
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0) if transparent else hex2rgb(bg) + (255,))
    d = ImageDraw.Draw(img)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch in pal:
                d.rectangle([ox + x * unit, oy + y * unit, ox + (x + 1) * unit - 1, oy + (y + 1) * unit - 1],
                            fill=hex2rgb(pal[ch]) + (255,))
    return img


def ico_bytes(images):
    """[(size, png_bytes)] → 多尺寸 ICO（PNG-in-ICO，Vista+ 支持；无需 Pillow 保存 ICO）。"""
    n = len(images)
    header = struct.pack("<HHH", 0, 1, n)
    offset = 6 + 16 * n
    entries = []
    blobs = []
    for size, raw in images:
        b = 0 if size >= 256 else size
        entries.append(struct.pack("<BBBBHHII", b, b, 0, 0, 1, 32, len(raw), offset))
        offset += len(raw)
        blobs.append(raw)
    return header + b"".join(entries) + b"".join(blobs)


def write_ico(path, pal=None):
    """生成 cici-icon.ico：16/32/48/64/128/256，来源透明 PNG（48 现场画一张）；pal 给定则现场按该配色画。"""
    images = []
    for s in (16, 32, 48, 64, 128, 256):
        src = os.path.join(OUT, "cici-icon-transparent-%d.png" % s)
        if pal is not None:
            buf = io.BytesIO()
            png(GRID, s, transparent=True, pal=pal).save(buf, format="PNG")
            images.append((s, buf.getvalue()))
            continue
        if os.path.exists(src):
            with open(src, "rb") as f:
                raw = f.read()
        else:
            buf = io.BytesIO()
            png(GRID, s, transparent=True).save(buf, format="PNG")
            raw = buf.getvalue()
        images.append((s, raw))
    with open(path, "wb") as f:
        f.write(ico_bytes(images))


if __name__ == "__main__":
    small = half_block_rows(GRID)
    large = full_block_rows(GRID, wide=2)

    txt = ["# cici TUI icon — 字符画版本",
           "#",
           "# 1) 紧凑版（2 行 × 7 列，半块字符）—— 适合顶栏",
           "#    Rich / Textual markup：",
           ""]
    txt += ["    " + l for l in to_rich(small)]
    txt += ["", "#    纯文本（无颜色）：", ""]
    txt += ["    " + l for l in to_plain(small)]
    txt += ["", "# 2) 大号版（4 行 × 14 列，整块字符）—— 适合欢迎页 / 启动画面",
            "#    Rich / Textual markup：", ""]
    txt += ["    " + l for l in to_rich(large)]
    txt += ["", "#    纯文本（无颜色）：", ""]
    txt += ["    " + l for l in to_plain(large)]
    txt += ["", "# 3) ANSI 转义版（直接 print 到终端）：", ""]
    txt += ["    " + repr(l) for l in to_ansi(small)]
    txt.append("")
    with open(os.path.join(OUT, "cici-tui-icon.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(txt))

    with open(os.path.join(OUT, "cici-icon.svg"), "w", encoding="utf-8") as f:
        f.write(svg(GRID))
    with open(os.path.join(OUT, "cici-icon-transparent.svg"), "w", encoding="utf-8") as f:
        f.write(svg(GRID, transparent=True))
    for s in (512, 256, 128, 64, 32, 16):
        png(GRID, s).save(os.path.join(OUT, "cici-icon-%d.png" % s))
        png(GRID, s, transparent=True).save(os.path.join(OUT, "cici-icon-transparent-%d.png" % s))
    write_ico(os.path.join(OUT, "cici-icon.ico"))

    print("small rich:")
    for l in to_rich(small):
        print("   ", l)
    print("small plain:")
    for l in to_plain(small):
        print("   ", l)
    print("large plain:")
    for l in to_plain(large):
        print("   ", l)
    write_variants()
    print("files:", sorted(os.listdir(OUT)))


def write_variants():
    """每条版本线一套配色：cici-icon-<line>.ico / .svg / -<size>.png（默认蓝紫 = tui）。"""
    for name, pal in PALETTES.items():
        with open(os.path.join(OUT, "cici-icon-%s.svg" % name), "w", encoding="utf-8") as f:
            f.write(svg(GRID, pal=pal))
        with open(os.path.join(OUT, "cici-icon-%s-transparent.svg" % name), "w", encoding="utf-8") as f:
            f.write(svg(GRID, transparent=True, pal=pal))
        for s in (512, 256, 128, 64, 32, 16):
            png(GRID, s, pal=pal).save(os.path.join(OUT, "cici-icon-%s-%d.png" % (name, s)))
            png(GRID, s, transparent=True, pal=pal).save(os.path.join(OUT, "cici-icon-%s-transparent-%d.png" % (name, s)))
        write_ico(os.path.join(OUT, "cici-icon-%s.ico" % name), pal=pal)
