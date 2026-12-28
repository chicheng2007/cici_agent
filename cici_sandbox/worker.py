"""无网络容器中的单任务 worker；stdin/stdout 只使用 JSON 协议。"""
from __future__ import annotations

import base64
import json
import os
import stat
import sys

if __package__:
    from . import limits, isolation
    from .filenames import relative_name, names_for
    from .process import run_bounded
else:
    import limits, isolation
    from filenames import relative_name, names_for
    from process import run_bounded

WORK = '/work'
_DIR = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
_FILE = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)


def _name(raw: str) -> str:
    name = relative_name(raw, what='worker')
    if raw != name:
        raise ValueError('worker expects canonical POSIX paths')
    return name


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
    names_for(list(files), '输入')
    total = 0
    for raw, encoded in files.items():
        name = _name(raw)
        if not isinstance(encoded, str):
            raise ValueError('invalid input data')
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
    names_for(names, '导出')
    total = 0
    for raw in names:
        name = _name(raw)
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
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not limits.MIN_SECONDS <= timeout <= limits.MAX_SECONDS):
        raise ValueError('invalid timeout')

    if not isinstance(exports, list):
        raise ValueError('invalid export list')
    names_for(exports, '导出')
    with isolation.task_filesystem():
        _write_inputs(job.get('files', {}))
    proc = run_bounded(argv, cwd=WORK, timeout=timeout,
                       user=isolation.TASK_ID, group=isolation.TASK_ID, extra_groups=(),
                       terminate_group=isolation.stop_task,
                       stdout_limit=limits.STREAM_BYTES, stderr_limit=limits.STREAM_BYTES)
    result = {
        'exit_code': proc.returncode,
        'timed_out': proc.timed_out,
        'truncated': proc.stdout_truncated or proc.stderr_truncated,
        'stdout': proc.stdout,
        'stderr': proc.stderr,
        'files': {},
    }
    if not proc.timed_out and not result['truncated'] and proc.returncode == 0:
        try:
            with isolation.task_filesystem():
                result['files'] = _collect(exports)
        except (ValueError, OSError) as exc:
            result['error'] = f'export: {exc}'
    encoded_size = len(json.dumps(result, ensure_ascii=False).encode('utf-8'))
    if encoded_size > limits.REPLY_BYTES:
        raise ValueError('sandbox response limit exceeded')
    return result


def main() -> int:
    try:
        isolation.harden_worker()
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
