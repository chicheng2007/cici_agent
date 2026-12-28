"""跨平台相对路径、限量输入、按任务发布导出物。"""
from __future__ import annotations

import os
import shutil
import stat
import tempfile
from pathlib import Path

from .limits import INPUT_BYTES
from .filenames import names_for, relative_name

ROOT = Path(__file__).resolve().parent
INPUT = ROOT / 'input'
OUTPUT = ROOT / 'output'


def _plain(path: Path) -> os.stat_result:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ValueError('不支持符号链接或重解析点：' + str(path))
    return info


def _identity(info: os.stat_result) -> tuple[int, int]:
    return int(info.st_dev), int(info.st_ino)


def _open_regular_input(name: str) -> int:
    parts = relative_name(name, what='输入').split('/')
    if os.name != 'nt' and hasattr(os, 'O_NOFOLLOW') and hasattr(os, 'O_DIRECTORY'):
        dirs: list[int] = []
        try:
            parent = os.open(INPUT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            dirs.append(parent)
            for component in parts[:-1]:
                parent = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                 dir_fd=parent)
                dirs.append(parent)
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=parent)
        finally:
            for dir_fd in reversed(dirs):
                os.close(dir_fd)
    else:
        root = INPUT
        if not stat.S_ISDIR(_plain(root).st_mode):
            raise ValueError('input/ 必须是普通目录')
        path = root
        for component in parts:
            path /= component
            before = _plain(path)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError('输入必须是独立普通文件：' + name)
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
                     | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0))
        try:
            opened = os.fstat(fd)
            current = _plain(path)
            if not (_identity(before) == _identity(opened) == _identity(current)):
                raise ValueError('读取期间输入文件发生变化：' + name)
        except BaseException:
            os.close(fd)
            raise
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(fd)
        raise ValueError('输入必须是独立普通文件：' + name)
    return fd


def _consume(name: str, original: os.stat_result) -> None:
    # 仅删除刚读到的同一普通文件；不跟随被调换的中间目录链接。
    parts = name.split('/')
    if os.name != 'nt' and os.unlink in os.supports_dir_fd and hasattr(os, 'O_NOFOLLOW'):
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        parent = os.open(INPUT, flags)
        try:
            for part in parts[:-1]:
                child = os.open(part, flags, dir_fd=parent)
                os.close(parent)
                parent = child
            current = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
            if not _unchanged(original, current):
                raise ValueError('输入已变化，取消删除：' + name)
            os.unlink(parts[-1], dir_fd=parent)
        finally:
            os.close(parent)
    else:
        path = INPUT
        _plain(path)
        for part in parts:
            path /= part
            current = _plain(path)
        if not _unchanged(original, current):
            raise ValueError('输入已变化，取消删除：' + name)
        path.unlink()


def _unchanged(before: os.stat_result, after: os.stat_result) -> bool:
    return (stat.S_ISREG(after.st_mode) and after.st_nlink == 1
            and _identity(before) == _identity(after)
            and before.st_mtime_ns == after.st_mtime_ns and before.st_size == after.st_size)


def read_inputs(names: list[str], *, consume: bool = False) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    left = INPUT_BYTES
    snapshots = {}
    for name in names_for(names, '输入'):
        if consume and name.split('/')[-1].casefold() == '.gitkeep':
            raise ValueError('不能消费 .gitkeep')
        fd = _open_regular_input(name)
        with os.fdopen(fd, 'rb') as stream:
            snapshots[name] = os.fstat(fd)
            data = stream.read(left + 1)
        left -= len(data)
        if left < 0:
            raise ValueError('输入超过 8 MiB')
        result[name] = data
    if consume:
        for name, snapshot in snapshots.items():
            _consume(name, snapshot)
    return result


def publish(run_id: str, files: dict[str, bytes]) -> None:
    if not files:
        return
    if (not run_id or any(c not in '0123456789abcdef' for c in run_id)
            or len(run_id) != 32):
        raise ValueError('invalid run id')
    OUTPUT.mkdir(mode=0o700, exist_ok=True)
    if not stat.S_ISDIR(_plain(OUTPUT).st_mode):
        raise ValueError('output/ 必须为普通目录')
    if os.name != 'nt':
        fd = os.open(OUTPUT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fchmod(fd, 0o700)
        finally:
            os.close(fd)
    # 新建私有暂存目录，整批成功再在同一文件系统上改名。Windows 不支持 dir_fd。
    stage = Path(tempfile.mkdtemp(prefix='.partial-', dir=OUTPUT))
    try:
        for raw, data in files.items():
            target = stage / relative_name(raw, what='导出')
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as f:
                f.write(data)
        stage.rename(OUTPUT / run_id)
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
