#!/usr/bin/env python3
"""
selftest.py — 一键自检：验证 MCP server 能启动、profile 隔离生效、工具可调用

用法：
  python3 scripts/selftest.py

不需要装任何取证工具 —— 缺失时工具返回结构化错误，那正是要验证的行为。
"""
import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

PASS, FAIL = "\033[1;32mPASS\033[0m", "\033[1;31mFAIL\033[0m"
results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"  [{PASS if ok else FAIL}] {name}" + (f"  → {detail}" if detail else ""))


async def probe(profile, expect_tools):
    """起一个 MCP 实例，列出工具并调用一个无害工具。"""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=[str(ROOT / "tools" / "forensics_mcp.py")],
        env={**os.environ, "FP_PROFILE": profile},
    )
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            listed = await s.list_tools()
            names = {t.name for t in listed.tools}
            call_ok, call_detail = False, ""
            try:
                res = await s.call_tool("unix_ts", {"value": "2024-01-01 00:00:00"})
                call_ok = "2024" in (res.content[0].text if res.content else "")
                call_detail = (res.content[0].text or "").splitlines()[-1] if res.content else ""
            except Exception as e:
                call_detail = str(e)[:120]
            return names, call_ok, call_detail


async def main():
    print("\n=== forensics-kit 自检 ===\n")

    print("[1] 依赖检查")
    try:
        import mcp  # noqa
        import importlib.metadata as md
        check("mcp SDK", True, md.version("mcp"))
    except Exception as e:
        check("mcp SDK", False, str(e)[:100])
        print("  请先 pip install mcp")
        return 1

    print("\n[2] profile 隔离")
    for prof, expect in [("disk", 6), ("network", 5), ("mobile", 6), ("misc", 6)]:
        try:
            names, _, _ = await probe(prof, expect)
            check(f"FP_PROFILE={prof}", len(names) == expect,
                  f"可见 {len(names)} 个工具（期望 {expect}）")
        except Exception as e:
            check(f"FP_PROFILE={prof}", False, str(e)[:120])

    print("\n[3] 工具可调用")
    try:
        names, ok, detail = await probe("misc", 6)
        check("unix_ts 调用", ok, detail)
    except Exception as e:
        check("unix_ts 调用", False, str(e)[:120])

    print("\n[4] 越权工具不可见")
    try:
        names, _, _ = await probe("misc", 6)
        check("misc 下 sqlite_query 不可见", "sqlite_query" not in names)
    except Exception as e:
        check("misc 下 sqlite_query 不可见", False, str(e)[:120])

    print("\n[5] 外部取证工具（缺失不影响启动，只影响功能）")
    import shutil
    for t in ["fls", "ewfinfo", "tshark", "exiftool", "sqlite3", "7z", "ffmpeg", "vol.py"]:
        mark = "有" if shutil.which(t) else "缺"
        print(f"  {mark}  {t}")

    failed = [r for r in results if not r[1]]
    print(f"\n{'=' * 30}")
    print(f"通过 {len(results) - len(failed)}/{len(results)}")
    if failed:
        print("失败项: " + ", ".join(n for n, _, _ in failed))
    print("=" * 30)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
