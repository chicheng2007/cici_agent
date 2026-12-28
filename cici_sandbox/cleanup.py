"""只清理沙箱管理的目录。不跟随链接、挂载点或 Windows 重解析点。"""
from __future__ import annotations

import errno
import math
import os
import re
import stat
import time
from pathlib import Path

from . import paths

_RUN = re.compile(r'[0-9a-f]{32}')
_DIR_FLAGS = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)


def _walk(root: Path, *, outputs: bool, cutoff: float | None) -> int:
    try:
        base = paths._plain(root)
    except FileNotFoundError:
        return 0
    if not stat.S_ISDIR(base.st_mode):
        raise ValueError(f'{root} 不是目录')
    use_fd = os.name != 'nt' and os.scandir in os.supports_fd

    def visit(folder: Path, expected: os.stat_result, parent=None) -> int:
        count = 0
        fd = None
        try:
            if use_fd:
                fd = os.open(folder if parent is None else folder.name, _DIR_FLAGS, dir_fd=parent)
                opened = os.fstat(fd)
            else:
                opened = paths._plain(folder)
            if paths._identity(opened) != paths._identity(expected):
                raise ValueError(f'清理期间目录发生变化：{folder}')
            with os.scandir(fd if use_fd else folder) as entries:
                for entry in entries:
                    name = entry.name
                    if name.casefold() == '.gitkeep' and (not outputs or folder == root):
                        continue
                    item = folder / name
                    try:
                        # Windows DirEntry.stat() 的 inode、设备号和链接数可能为 0。
                        info = (entry.stat(follow_symlinks=False) if use_fd else item.lstat())
                        if (stat.S_ISLNK(info.st_mode) or info.st_dev != base.st_dev
                                or getattr(info, 'st_file_attributes', 0) & 0x400):
                            continue
                        directory = stat.S_ISDIR(info.st_mode)
                        if outputs and folder == root:
                            # 目录 mtime 作为整次发布的时间；忽略 .partial-* 和非任务目录。
                            if not directory or not _RUN.fullmatch(name):
                                continue
                            if cutoff is not None and info.st_mtime > cutoff:
                                continue
                        target = name if use_fd else item
                        if directory:
                            if item.is_mount():
                                continue
                            deleted = visit(item, info, fd)
                            count += deleted
                            if not outputs and not deleted and cutoff is not None and info.st_mtime > cutoff:
                                continue
                            try:
                                os.rmdir(target, dir_fd=fd)
                            except OSError as exc:
                                if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):
                                    raise
                        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                            if not outputs and cutoff is not None and info.st_mtime > cutoff:
                                continue
                            current = os.stat(target, dir_fd=fd, follow_symlinks=False)
                            if paths._unchanged(info, current):
                                os.unlink(target, dir_fd=fd)
                                count += 1
                    except FileNotFoundError:
                        continue
        finally:
            if fd is not None:
                os.close(fd)
        return count

    return visit(root, base)


def clean(*, inputs: bool = False, outputs: bool = False,
          older_than: float | None = None) -> dict[str, int]:
    """按天数清理；必须显式选择至少一个范围。返回各范围删除的文件数。"""
    if type(inputs) is not bool or type(outputs) is not bool or not (inputs or outputs):
        raise ValueError('请显式指定 --input 和/或 --output')
    cutoff = None
    if older_than is not None:
        if (type(older_than) not in (int, float) or not 0 <= older_than <= 3650000
                or not math.isfinite(older_than)):
            raise ValueError('--older-than 必须是有限的非负天数（最多 3650000）')
        cutoff = time.time() - older_than * 86400
    return {'input': _walk(paths.INPUT, outputs=False, cutoff=cutoff) if inputs else 0,
            'output': _walk(paths.OUTPUT, outputs=True, cutoff=cutoff) if outputs else 0}
