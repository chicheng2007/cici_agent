"""通用容器任务 API；不依赖或修改任何宿主 agent。"""
from __future__ import annotations

import base64
import binascii
import uuid
from dataclasses import dataclass
from pathlib import Path

from .command import build_argv, check_timeout
from .engine import DockerConfig, build_image, run_job
from .limits import EXPORT_BYTES, MAX_FILES
from .paths import OUTPUT, names_for, publish, read_inputs, relative_name


@dataclass(frozen=True)
class SandboxResult:
    run_id: str
    exit_code: int | None
    timed_out: bool
    truncated: bool
    stdout: str
    stderr: str
    exports: tuple[str, ...]
    error: str | None = None

    @property
    def ok(self) -> bool:
        return not self.truncated and not self.timed_out and self.error is None and self.exit_code == 0


def _decode_files(raw: object) -> dict[str, bytes]:
    if not isinstance(raw, dict) or len(raw) > MAX_FILES:
        raise RuntimeError('沙箱返回了无效的导出清单')
    try:
        names_for(list(raw), '导出')
    except ValueError as exc:
        raise RuntimeError('无效或冲突的导出路径') from exc
    files: dict[str, bytes] = {}
    total = 0
    for name, encoded in raw.items():
        safe = relative_name(name, what='导出')
        if not isinstance(encoded, str):
            raise RuntimeError(f'沙箱返回了无效文件数据：{safe}')
        try:
            data = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise RuntimeError(f'沙箱返回了损坏的文件数据：{safe}') from exc
        total += len(data)
        if total > EXPORT_BYTES:
            raise RuntimeError('导出数据超过 4 MiB 上限')
        files[safe] = data
    return files


def run_once(command: str, *, language: str = 'shell',
             files: list[str] | None = None, exports: list[str] | None = None,
             timeout: float = 30, config: DockerConfig | None = None,
             build: bool = False, consume: bool = False) -> SandboxResult:
    """执行一次临时任务。

    输入只能从 ``input/`` 显式选取；容器网络关闭，工作区和临时目录是限量 tmpfs，
    consume=True 时读完全部输入立即删除宿主副本，任务失败不恢复。
    只在零退出、未截断时把显式声明的普通文件写入 ``output/<run_id>/``。
    """
    cfg = config or DockerConfig()
    seconds = check_timeout(timeout)
    argv = build_argv(command, language)
    input_names = names_for(files, '输入')
    export_names = names_for(exports, '导出')
    if language == 'python' and relative_name(command, what='脚本') not in input_names:
        raise ValueError('请通过 --file 或 files 显式指定 Python 脚本')
    if type(consume) is not bool:
        raise ValueError('consume 必须是布尔值')
    selected = read_inputs(input_names, consume=True) if consume else read_inputs(input_names)
    if build:
        build_image(cfg)
    job = {
        'argv': argv,
        'files': {name: base64.b64encode(data).decode('ascii')
                  for name, data in selected.items()},
        'exports': export_names,
        'timeout': seconds,
    }
    raw = run_job(cfg, job, timeout=seconds)
    run_id = uuid.uuid4().hex
    error = raw.get('error')
    if error is not None and not isinstance(error, str):
        raise RuntimeError('沙箱错误字段无效')
    if error is not None and 'exit_code' not in raw:
        return SandboxResult(run_id, None, False, False, '', '', (), error)
    if (type(raw.get('exit_code')) is not int
            or type(raw.get('timed_out')) is not bool
            or type(raw.get('truncated')) is not bool
            or not isinstance(raw.get('stdout'), str)
            or not isinstance(raw.get('stderr'), str)):
        raise RuntimeError('沙箱返回了无效任务状态')
    packed = raw.get('files', {})
    if not isinstance(packed, dict) or set(packed) - set(export_names):
        raise RuntimeError('沙箱导出清单无效或包含未请求的路径')
    published = ()
    if error is None and not raw['timed_out'] and not raw['truncated'] and raw['exit_code'] == 0:
        missing = set(export_names) - set(packed)
        if missing:
            error = '声明的导出文件缺失：' + ', '.join(sorted(missing))
        else:
            publish(run_id, _decode_files(packed))
            published = tuple(export_names)
    return SandboxResult(run_id, raw['exit_code'], raw['timed_out'], raw['truncated'],
                         raw['stdout'], raw['stderr'], published, error)


def output_dir(result: SandboxResult) -> Path | None:
    """返回任务导出目录；没有已发布导出文件时为 None。"""
    if not result.exports:
        return None
    path = OUTPUT / result.run_id
    return path if path.is_dir() else None
