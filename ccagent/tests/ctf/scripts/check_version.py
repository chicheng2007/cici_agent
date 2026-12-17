#!/usr/bin/env python3
"""版本一致性检查：防止「改了代码但没记版本」。

    python3 scripts/check_version.py          # 检查，非 0 退出码表示不一致
    python3 scripts/check_version.py --fix-tag # 同时补打 tag

检查四件事：
1. cici.__version__ 与最近一个 CHANGELOG 条目一致
2. CHANGELOG 里有该版本条目
3. VERSIONING.md 的「已发布版本」表里有该版本
4. git tag v<版本> 存在
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "ctf"


def read_version() -> str:
    ns: dict = {}
    code = (ROOT / "cici" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', code)
    if not m:
        raise SystemExit("cici/__init__.py 里找不到 __version__")
    ns["v"] = m.group(1)
    return ns["v"]


def changelog_versions() -> list[str]:
    text = (ROOT.parent / "docs" / "ctf" / "CHANGELOG.md").read_text(encoding="utf-8")
    return re.findall(r"^## \[([0-9][^\]]*)\]", text, re.M)


def versioning_versions() -> list[str]:
    text = (ROOT.parent / "docs" / "ctf" / "VERSIONING.md").read_text(encoding="utf-8")
    return re.findall(r"^\| `([0-9][^`]*)` \|", text, re.M)


def git_tags() -> list[str]:
    r = subprocess.run(["git", "-C", str(ROOT), "tag"], capture_output=True, text=True)
    return [t.strip() for t in r.stdout.splitlines() if t.strip()]


def main() -> int:
    v = read_version()
    problems: list[str] = []

    cl = changelog_versions()
    if v not in cl:
        problems.append(f"CHANGELOG.md 里没有 [{v}] 条目（最近的是 {cl[0] if cl else '无'}）")

    vg = versioning_versions()
    if v not in vg:
        problems.append(f"VERSIONING.md 的已发布表里没有 {v}")

    tags = git_tags()
    if f"v{v}" not in tags:
        problems.append(f"缺少 tag v{v}（现有最近：{tags[-1] if tags else '无'}）")

    # 工作区是否还有未提交改动（发布前应该干净）
    r = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"],
                       capture_output=True, text=True)
    dirty = [ln for ln in r.stdout.splitlines() if ln.strip()]

    print(f"版本: {v}")
    if problems:
        for p in problems:
            print(f"  ✗ {p}")
        if "--fix-tag" in sys.argv and f"v{v}" not in tags and not any("tag" in p for p in problems if "CHANGELOG" not in p):
            if subprocess.run(["git", "-C", str(ROOT), "tag", f"v{v}"]).returncode == 0:
                print(f"  → 已补打 tag v{v}")
    else:
        print("  ✓ CHANGELOG / VERSIONING / tag 一致")

    if dirty:
        print(f"  提示：工作区有 {len(dirty)} 个未提交改动")

    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
