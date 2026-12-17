"""跑题时把敏感路径藏起来（个人调试/自测也走这里）。

问题：`exec` 是宿主权限，模型会 `cat challenges/misc11/challenge.yaml`、
`grep ../*/*/transcript.jsonl`、读 `/proc/<pid>/environ` 去找答案。
misc11 实测：12 步里 9 步在干这个，一次 `session_start` 都没调。

能做的（按效果排序）：
  1. flag 不进 workspace           —— config 的 secret_files
  2. expect 只存 sha256            —— config 的 expect_sha256
  3. flag 只进 PTY 子进程的环境     —— tools.build(session_env=...)
  4. 跑题期间把 challenges/ .env 挪走 —— 本模块

**挡住的是顺手动作，挡不住 `find /`**（同用户、同文件系统）。后者由
summary 的 suspicious 字段兜底记录，bench 判为失败。

用同分区 rename（不是 copy）：runs/ 和 challenges/ 加起来可能几百 MB。
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

#: 隐藏目录的前缀，放在项目根的**同分区父目录**下（rename 才快）
HIDE_PREFIX = ".cici-hide-"

#: 默认要藏的东西
DEFAULT_NAMES = ("challenges", ".env")


def hide_paths(root: Path, names: tuple[str, ...] = DEFAULT_NAMES) -> Path | None:
    """把 root 下的 names 挪到 root.parent/.cici-hide-<rand>/，返回隐藏目录。

    没有可藏的返回 None。带 manifest.json 记录「原来在哪」，供还原。
    """
    root = Path(root).resolve()
    hide = root.parent / (HIDE_PREFIX + os.urandom(4).hex())
    moved: list[list[str]] = []
    for name in names:
        src = root / name
        if not src.exists():
            continue
        if not moved:
            hide.mkdir(parents=True, exist_ok=True)
        dst = hide / name
        os.rename(src, dst)
        moved.append([str(dst), str(src)])
    if not moved:
        shutil.rmtree(hide, ignore_errors=True)
        return None
    (hide / "manifest.json").write_text(json.dumps(moved), encoding="utf-8")
    return hide


def _restore_manifest(hide: Path) -> list[str]:
    """按 manifest 还原，返回还原成功的原始路径。"""
    try:
        moved = json.loads((hide / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    fixed = []
    for dst, orig in moved:
        d, o = Path(dst), Path(orig)
        if d.exists() and not o.exists():
            o.parent.mkdir(parents=True, exist_ok=True)
            os.rename(d, o)
            fixed.append(orig)
    shutil.rmtree(hide, ignore_errors=True)
    return fixed


def unhide(hide: Path | None) -> None:
    """还原。可重入：已经还原过（目录没了）就什么都不做。"""
    if hide and Path(hide).exists():
        _restore_manifest(Path(hide))


def recover_stale_hides(root: Path) -> list[str]:
    """上次进程被 kill 留下的隐藏目录：启动时自动还原。

    不还原的话 `challenges/` 就永久丢在 .cici-hide-xxxx 里了。
    每跑一次 run 都调一次（开销：glob 一个目录）。
    """
    root = Path(root).resolve()
    fixed: list[str] = []
    for hide in sorted(root.parent.glob(HIDE_PREFIX + "*")):
        if hide.is_dir():
            fixed.extend(_restore_manifest(hide))
    return fixed
