"""跨平台相对路径、限量输入、按任务发布导出物。"""
from __future__ import annotations

import os
import shutil
import stat
import tempfile
from pathlib import Path

from .limits import INPUT_BYTES, MAX_FILES

_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'} | {
    stem + n for stem in ('COM', 'LPT') for n in '0123456789¹²³'
}

ROOT = Path(__file__).resolve().parent
INPUT = ROOT / 'input'
OUTPUT = ROOT / 'output'


def relative_name(raw: str, *, what: str) -> str:
    if not isinstance(raw, str) or not raw or len(raw.encode('utf-8')) > 512:
        raise ValueError(f'{what}路径必须是 1–512 字节的字符串')
    name = raw.replace('\\', '/')
    for part in name.split('/'):
        if (not part or part in ('.', '..') or part.endswith((' ', '.'))
                or len(part.encode('utf-8')) > 255
                or any(c in '<>:"|?*' or ord(c) < 32 for c in part)
                or part.split('.', 1)[0].rstrip().upper() in _RESERVED):
            raise ValueError(f'{what}包含不支持的路径段：{part!r}')
    return name


def names_for(paths: list[str] | None, what: str) -> list[str]:
    if paths is None:
        return []
    if not isinstance(paths, (tuple, list)) or len(paths) > MAX_FILES:
        raise ValueError(f'{what}须为列表，最多 {MAX_FILES} 个文件')
    result = [relative_name(x, what=what) for x in paths]
    seen: set[str] = set()
    for name in result:
        key = name.casefold()
        if key in seen or any(key.startswith(x + '/') or x.startswith(key + '/') for x in seen):
            raise ValueError(f'{what}文件名重复或目录冲突：{name}')
        seen.add(key)
    return result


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


def read_inputs(names: list[str]) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    left = INPUT_BYTES
    for name in names:
        fd = _open_regular_input(name)
        with os.fdopen(fd, 'rb') as stream:
            data = stream.read(left + 1)
        left -= len(data)
        if left < 0:
            raise ValueError('输入超过 8 MiB')
        result[name] = data
    return result


def publish(run_id: str, files: dict[str, bytes]) -> None:
    if not files:
        return
    if (not run_id or any(c not in '0123456789abcdef' for c in run_id)
            or len(run_id) != 32):
        raise ValueError('invalid run id')
    OUTPUT.mkdir(mode=0o700, exist_ok=True)
    _plain(OUTPUT)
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
