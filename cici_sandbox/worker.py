"""无网络容器中的单任务 worker；stdin/stdout 只使用 JSON 协议。"""
from __future__ import annotations

import base64
import json
import os
import stat
import sys
from pathlib import PurePosixPath

if __package__:
    from . import limits
    from .process import run_bounded
else:
    import limits
    from process import run_bounded

WORK = '/work'
_DIR = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
_FILE = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)


_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'} | {
    stem + n for stem in ('COM', 'LPT') for n in '0123456789¹²³'
}


def _name(raw: str) -> str:
    if (not isinstance(raw, str) or not raw or '\x00' in raw or '\\' in raw
            or raw.startswith('/') or len(raw.encode('utf-8')) > 512):
        raise ValueError('invalid relative path')
    parts = raw.split('/')
    for part in parts:
        if (not part or part in ('.', '..') or part.endswith((' ', '.'))
                or len(part.encode('utf-8')) > 255
                or any(c in '<>:"|?*' or ord(c) < 32 for c in part)
                or part.split('.', 1)[0].rstrip().upper() in _RESERVED):
            raise ValueError('invalid relative path')
    return str(PurePosixPath(*parts))


def _parent_fd(name: str, *, create: bool) -> tuple[int, str]:
    parts = _name(name).split('/')
    fd = os.open(WORK, _DIR)
    try:
        for component in parts[:-1]:
            try:
                nxt = os.open(component, _DIR, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(component, 0o700, dir_fd=fd)
                nxt = os.open(component, _DIR, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return fd, parts[-1]
    except BaseException:
        os.close(fd)
        raise


def _write_inputs(files: object) -> None:
    if not isinstance(files, dict) or len(files) > limits.MAX_FILES:
        raise ValueError('invalid input file list')
    seen: set[str] = set()
    total = 0
    for raw, encoded in files.items():
        name = _name(raw)
        key = name.casefold()
        if not isinstance(encoded, str) or key in seen:
            raise ValueError('invalid or duplicate input path')
        if any(key.startswith(x + '/') or x.startswith(key + '/') for x in seen):
            raise ValueError('conflicting input paths')
        seen.add(key)
        data = base64.b64decode(encoded, validate=True)
        total += len(data)
        if total > limits.INPUT_BYTES:
            raise ValueError('input limit exceeded')
        parent, leaf = _parent_fd(name, create=True)
        try:
            fd = os.open(leaf, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, 'O_NOFOLLOW', 0), 0o600, dir_fd=parent)
            with os.fdopen(fd, 'wb') as out:
                out.write(data)
        finally:
            os.close(parent)


def _collect(names: object) -> dict[str, str]:
    if not isinstance(names, list) or len(names) > limits.MAX_FILES:
        raise ValueError('invalid export file list')
    files: dict[str, str] = {}
    keys: set[str] = set()
    total = 0
    for raw in names:
        name = _name(raw)
        key = name.casefold()
        if (key in keys or any(key.startswith(old + '/') or old.startswith(key + '/')
                               for old in keys)):
            raise ValueError('duplicate or conflicting export path')
        keys.add(key)
        parent, leaf = _parent_fd(name, create=False)
        try:
            fd = os.open(leaf, _FILE, dir_fd=parent)
            with os.fdopen(fd, 'rb') as f:
                info = os.fstat(f.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError('export is not an independent regular file: ' + name)
                data = f.read(limits.EXPORT_BYTES - total + 1)
        finally:
            os.close(parent)
        total += len(data)
        if total > limits.EXPORT_BYTES:
            raise ValueError('export limit exceeded')
        files[name] = base64.b64encode(data).decode('ascii')
    return files


def run(job: object) -> dict:
    if not isinstance(job, dict):
        raise ValueError('request must be an object')
    argv = job.get('argv')
    timeout = job.get('timeout')
    exports = job.get('exports', [])
    if (not isinstance(argv, list) or not argv or len(argv) > 32
            or any(not isinstance(x, str) or '\x00' in x for x in argv)):
        raise ValueError('invalid command argv')
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not limits.MIN_SECONDS <= timeout <= limits.MAX_SECONDS:
        raise ValueError('invalid timeout')

    os.umask(0o077)
    _write_inputs(job.get('files', {}))
    proc = run_bounded(argv, cwd=WORK, timeout=timeout,
                       stdout_limit=limits.STREAM_BYTES, stderr_limit=limits.STREAM_BYTES)
    result = {
        'exit_code': proc.returncode,
        'timed_out': proc.timed_out,
        'truncated': proc.stdout_truncated or proc.stderr_truncated,
        'stdout': proc.stdout,
        'stderr': proc.stderr,
        'files': {},
    }
    if not proc.timed_out and proc.returncode == 0:
        try:
            result['files'] = _collect(exports)
        except (ValueError, OSError) as exc:
            result['error'] = f'export: {exc}'
    encoded_size = len(json.dumps(result, ensure_ascii=False).encode('utf-8'))
    if encoded_size > limits.REPLY_BYTES:
        raise ValueError('sandbox response limit exceeded')
    return result


def main() -> int:
    try:
        data = sys.stdin.buffer.read(limits.REQUEST_BYTES + 1)
        if len(data) > limits.REQUEST_BYTES:
            raise ValueError('request limit exceeded')
        reply = run(json.loads(data))
    except Exception as exc:
        reply = {'error': f'{type(exc).__name__}: {exc}'}
    sys.stdout.write(json.dumps(reply, ensure_ascii=False, separators=(',', ':')) + '\n')
    sys.stdout.flush()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
