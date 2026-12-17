#!/usr/bin/env python3
"""个人调试用：验证「跑题时藏敏感路径」的往返，不调 API、不动真题目。

    python3 scripts/dev_hide_check.py            # 在临时目录里演一遍
    python3 scripts/dev_hide_check.py --real     # 在真实项目上试（会短暂挪走 challenges/）

做四件事：
  1. 造一个假项目（challenges/ + .env + runs/）
  2. hide 后确认它们真的不在原位、也不在「顺手能看到」的地方
  3. unhide 后确认原样回来
  4. 模拟「进程被 kill」：manifest 还在但没还原 → recover_stale_hides 能救回来
"""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "ctf"))

from cici.cli.hide import (  # noqa: E402
    HIDE_PREFIX, hide_paths, recover_stale_hides, unhide,
)


def _fake_project(base: Path) -> Path:
    root = base / "proj"
    (root / "challenges" / "misc1").mkdir(parents=True)
    (root / "challenges" / "misc1" / "challenge.yaml").write_text("expect: flag{x}\n")
    (root / "challenges" / "misc1" / "data.bin").write_bytes(b"\x00" * 64)
    (root / ".env").write_text("CICI_API_KEY=secret\n")
    (root / "runs" / "old").mkdir(parents=True)
    (root / "runs" / "old" / "transcript.jsonl").write_text('{"flag":"flag{x}"}\n')
    (root / "cici").mkdir()
    (root / "cici" / "__init__.py").write_text('__version__ = "test"\n')
    return root


def _snapshot(root: Path) -> dict[str, int]:
    return {str(p.relative_to(root)): p.stat().st_size
            for p in sorted(root.rglob("*")) if p.is_file()}


def check_roundtrip() -> bool:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        root = _fake_project(base)
        before = _snapshot(root)

        hide = hide_paths(root)
        if hide is None:
            print("✗ hide_paths 返回 None")
            return False
        print(f"  hide 目录: {hide.name}")
        if (root / "challenges").exists() or (root / ".env").exists():
            print("✗ hide 之后原位还有东西")
            return False
        if not (hide / "challenges" / "misc1" / "challenge.yaml").exists():
            print("✗ 隐藏目录里没有题目")
            return False
        print("✓ hide：challenges/ 和 .env 已离位")

        unhide(hide)
        after = _snapshot(root)
        if before != after:
            print(f"✗ 还原后不一致：{set(before) ^ set(after)}")
            return False
        if hide.exists():
            print("✗ 隐藏目录没删掉")
            return False
        print("✓ unhide：内容与体积完全一致")
        return True


def check_crash_recovery() -> bool:
    """模拟进程被 kill：hide 了但没调 unhide。"""
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        root = _fake_project(base)
        hide = hide_paths(root)
        if hide is None or not hide.exists():
            print("✗ 准备失败")
            return False
        # 这里故意不调 unhide —— 相当于进程被 SIGKILL
        fixed = recover_stale_hides(root)
        if not (root / "challenges" / "misc1" / "challenge.yaml").exists():
            print(f"✗ 没救回来（返回 {fixed}）")
            return False
        if list(base.glob(HIDE_PREFIX + "*")):
            print("✗ 隐藏目录残留")
            return False
        print(f"✓ 崩溃恢复：还原 {len(fixed)} 项，无残留")
        return True


def check_real(force: bool) -> bool:
    root = Path(__file__).resolve().parents[3] / "ctf"
    if not (root / "challenges").exists():
        print("✗ 没有 challenges/，跳过")
        return False
    if not force:
        print("  （要真试请加 --real）")
        return True
    hide = hide_paths(root)
    print(f"  hide -> {hide}")
    ok = hide is not None and not (root / "challenges").exists()
    unhide(hide)
    back = (root / "challenges" / "misc11" / "challenge.yaml").exists()
    print(f"{'✓' if ok and back else '✗'} 真实项目往返：hide={ok} restore={back}")
    return ok and back


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", action="store_true", help="在真实项目上试一次（会短暂挪走 challenges/）")
    args = ap.parse_args()

    print("[1] 往返")
    ok1 = check_roundtrip()
    print("[2] 崩溃恢复")
    ok2 = check_crash_recovery()
    print("[3] 真实项目")
    ok3 = check_real(args.real)

    print()
    print("全部通过" if ok1 and ok2 and ok3 else "有失败")
    return 0 if (ok1 and ok2 and ok3) else 1


if __name__ == "__main__":
    raise SystemExit(main())
