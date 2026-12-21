#!/usr/bin/env python3
"""把 ljagiello/ctf-skills 的指定类目 SKILL.md 转成 Cici 技能格式。

用法：
    python3 tests/ctf/scripts/import_skills.py --src <本地 ctf-skills 克隆或 URL> \
        [--only ctf-web,ctf-forensics,ctf-pwn] [--check]

--src 是 URL（http(s):// 或 git@）时 git clone --depth 1 到临时目录；是目录直接用。
frontmatter 使用 Cici 的极简单行 `key: value`（when/tags 来自内置表），上游 YAML
frontmatter（含多行 description）只丢弃、不解析。正文尾部附来源与 MIT 声明。
转换必须自包含，不许留相对链接（相对 .md 链接会断链；应改写为中文精简版或内联所需内容）。
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "ctf"
sys.path.insert(0, str(ROOT))

from cici.skills import MAX_BODY, load_skill_file  # noqa: E402

UPSTREAM = "ljagiello/ctf-skills"
UPSTREAM_URL = "https://github.com/ljagiello/ctf-skills"

# 内置 when / tags 表（改文案就改这里）
SKILLS: dict[str, dict[str, str]] = {
    "ctf-web": {
        "when": "Web 题：拿到 URL 或源码、表单，检查 SQLi / XSS / SSRF / LFI / JWT / 上传 / 反序列化",
        "tags": "web, sql, ssrf",
        "upstream": "ctf-web/SKILL.md",
    },
    "ctf-forensics": {
        "when": "电子取证题（非隐写）：磁盘镜像、内存、流量包、日志、时间线",
        "tags": "forensics, disk, memory, network",
        "upstream": "ctf-forensics/SKILL.md",
    },
    "ctf-pwn": {
        "when": "Pwn 题：二进制漏洞利用（栈溢出、canary、ROP、格式化串、堆）",
        "tags": "pwn, elf, rop, heap",
        "upstream": "ctf-pwn/SKILL.md",
    },
}

_FRONT = re.compile(r"^---\s*\n.*?\n---\s*\n?", re.S)


def strip_frontmatter(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    m = _FRONT.match(text)
    return text[m.end():] if m else text


def convert(cat: str, src_root: Path) -> str:
    meta = SKILLS[cat]
    up = src_root / meta["upstream"]
    if not up.exists():
        raise FileNotFoundError(f"上游文件不存在：{up}")
    body = strip_frontmatter(up.read_text(encoding="utf-8")).strip()
    if not body:
        raise ValueError(f"{up} 正文为空")
    tail = (
        "---\n"
        f"来源：{UPSTREAM} 的 {meta['upstream']}（MIT License，© ljagiello）\n"
        f"{UPSTREAM_URL} —— 完整参考文档见上游 {cat}/ 目录\n"
    )
    payload = body + "\n\n" + tail
    if len(payload.encode("utf-8")) > MAX_BODY:
        raise ValueError(
            f"{cat}: 正文+尾注 {len(payload.encode('utf-8'))} 字节 > MAX_BODY {MAX_BODY}，需人工处理")
    return (
        "---\n"
        f"name: {cat}\n"
        f"when: {meta['when']}\n"
        f"tags: {meta['tags']}\n"
        "---\n"
        f"{payload}"
    )


def check_parse(cat: str, text: str) -> None:
    """用 cici 的 load_skill_file 验证 frontmatter/正文能被解析且不超限。"""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / f"{cat}.md"
        p.write_text(text, encoding="utf-8")
        s = load_skill_file(p)
        if s is None:
            raise ValueError(f"{cat}: load_skill_file 解析失败")
        if s.name != cat:
            raise ValueError(f"{cat}: 解析出的 name={s.name!r}")
        if not s.body.strip():
            raise ValueError(f"{cat}: 解析出的正文为空")
        if len(s.body.encode("utf-8")) > MAX_BODY:
            raise ValueError(f"{cat}: 解析出的正文超过 MAX_BODY")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", required=True, help="本地 ctf-skills 克隆目录，或 GitHub URL")
    ap.add_argument("--only", default=None, help="逗号分隔类目（默认全部：%s）" % ",".join(SKILLS))
    ap.add_argument("--check", action="store_true", help="只检查不写入")
    args = ap.parse_args(argv)

    cats = [c.strip() for c in (args.only or ",".join(SKILLS)).split(",") if c.strip()]
    unknown = [c for c in cats if c not in SKILLS]
    if unknown:
        print(f"[x] 未知类目：{unknown}（可选：{', '.join(SKILLS)}）", file=sys.stderr)
        return 2

    tmp: tempfile.TemporaryDirectory | None = None
    try:
        src = args.src
        if "://" in src or src.startswith("git@"):
            tmp = tempfile.TemporaryDirectory()
            clone_dir = Path(tmp.name) / "ctf-skills"
            r = subprocess.run(["git", "clone", "--depth", "1", src, str(clone_dir)],
                               capture_output=True, text=True)
            if r.returncode != 0:
                print(f"[x] git clone 失败：{r.stderr.strip()[:200]}", file=sys.stderr)
                return 1
            src_root = clone_dir
        else:
            src_root = Path(src).resolve()
        if not src_root.is_dir():
            print(f"[x] --src 不是目录：{src_root}", file=sys.stderr)
            return 1

        out_dir = ROOT / "skills"
        out_dir.mkdir(parents=True, exist_ok=True)
        rc = 0
        for cat in cats:
            try:
                text = convert(cat, src_root)
                check_parse(cat, text)
            except Exception as e:
                print(f"[x] {cat}: {e}", file=sys.stderr)
                rc = 1
                continue
            dst = out_dir / f"{cat}.md"
            size = len(text.encode("utf-8"))
            if args.check:
                print(f"[check] {cat}: OK（{size} 字节，解析通过）")
                continue
            existed = dst.exists()
            dst.write_text(text, encoding="utf-8")
            print(f"[ok] {cat}: {'覆盖' if existed else '写入'} {dst}（{size} 字节）")
        return rc
    finally:
        if tmp is not None:
            tmp.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
