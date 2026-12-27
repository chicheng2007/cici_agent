"""Docker CLI 边界：只发 JSON stdin，不挂宿主目录，不把任务拼进宿主 shell。"""
from __future__ import annotations

import json
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import limits
from .process import ProcessResult, run_bounded

LABEL = 'io.cici.sandbox=generic-v1'
# 即使未传 --env，Docker CLI 也可能从用户配置自动注入带凭据的代理地址。
_PROXY_KEYS = ('HTTP_PROXY', 'HTTPS_PROXY', 'FTP_PROXY', 'ALL_PROXY', 'NO_PROXY')


@dataclass(frozen=True)
class DockerConfig:
    image: str = 'cici-generic-sandbox:local'
    executable: str = 'docker'
    context: Path = Path(__file__).resolve().parent
    memory: str = '512m'
    work_bytes: int = 64 * 1024 * 1024
    temp_bytes: int = 16 * 1024 * 1024
    wall_grace_seconds: float = 15

    def __post_init__(self) -> None:
        if not isinstance(self.image, str):
            raise ValueError('image 必须是本地镜像名')
        name, sep, tag = self.image.partition(':')
        components = name.split('/')
        valid_name = (len(components) <= 5 and all(
            re.fullmatch(r'[a-z0-9]+(?:[._-][a-z0-9]+)*', part)
            and part not in ('.', '..') for part in components))
        valid_tag = not sep or bool(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}', tag))
        if not valid_name or not valid_tag or ':' in tag or len(self.image) > 255:
            raise ValueError('image 必须是本地镜像名，例如 cici-generic-sandbox:local')
        for value, label, maximum in ((self.work_bytes, 'work_bytes', 1024 ** 3),
                                      (self.temp_bytes, 'temp_bytes', 256 * 1024 ** 2)):
            if type(value) is not int or not 1024 * 1024 <= value <= maximum:
                raise ValueError(f'{label} 必须是 1 MiB 到 {maximum} 字节的整数')
        match = re.fullmatch(r'([1-9][0-9]{0,3})m', self.memory) if isinstance(self.memory, str) else None
        if not match or not 64 <= int(match.group(1)) <= 8192:
            raise ValueError('memory 必须是 64m 到 8192m 的整数 MiB 值')
        if (isinstance(self.wall_grace_seconds, bool)
                or not isinstance(self.wall_grace_seconds, (int, float))
                or not 0 <= self.wall_grace_seconds <= 60):
            raise ValueError('wall_grace_seconds 必须在 0 到 60 秒之间')


def _docker(config: DockerConfig, *args: str, timeout: float = 30,
            input_text: str | None = None, stdout_limit: int | None = None,
            stderr_limit: int | None = None) -> ProcessResult:
    if not shutil.which(config.executable):
        raise RuntimeError('未找到 Docker CLI；请安装并启动 Docker Desktop')
    try:
        return run_bounded(
            [config.executable, *args], input_text=input_text, timeout=timeout,
            stdout_limit=stdout_limit or limits.DOCKER_STDOUT_BYTES,
            stderr_limit=stderr_limit or limits.DOCKER_STDERR_BYTES)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f'Docker 命令失败：{args[0] if args else ""}: {exc}') from exc


def image_exists(config: DockerConfig) -> bool:
    proc = _docker(config, 'image', 'inspect', '--format={{.Id}}', config.image,
                   timeout=10, stdout_limit=4096, stderr_limit=4096)
    if proc.timed_out:
        raise RuntimeError('Docker 镜像检查超时')
    if proc.returncode:
        detail = proc.stderr.lower()
        if 'no such image' in detail or 'not found' in detail or 'does not exist' in detail:
            return False
        raise RuntimeError((proc.stderr or f'Docker image inspect exited {proc.returncode}')[-2000:])
    return bool(proc.stdout.strip())


def build_image(config: DockerConfig) -> None:
    context = Path(config.context).resolve(strict=True)
    if context != Path(__file__).resolve().parent:
        raise ValueError('构建上下文必须是 cici_sandbox 目录')
    proc = _docker(config, 'build', '--pull=false', '--tag', config.image,
                   str(context), timeout=180,
                   stdout_limit=limits.DOCKER_STDOUT_BYTES,
                   stderr_limit=limits.DOCKER_STDERR_BYTES)
    if proc.returncode or proc.timed_out:
        detail = (proc.stderr or proc.stdout or 'Docker build failed')[-3000:]
        if proc.timed_out:
            detail += '\n[Docker build timed out]'
        if proc.stdout_truncated or proc.stderr_truncated:
            detail += '\n[Docker build 日志已截断]'
        raise RuntimeError(detail)


def _run_argv(config: DockerConfig, name: str) -> list[str]:
    return [
        config.executable, 'run', '--rm', '--interactive', '--name', name,
        '--pull=never', '--user=65534:65534', '--log-driver=local',
        '--log-opt=max-size=1m', '--log-opt=max-file=1',
        '--label', LABEL, '--hostname', 'cici-sandbox', '--network=none',
        *(f'--env={key}=' for name_key in _PROXY_KEYS for key in (name_key, name_key.lower())),
        '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
        '--init', '--pids-limit=64', f'--memory={config.memory}',
        f'--memory-swap={config.memory}', '--cpus=1',
        '--ulimit=nofile=64:64', '--ulimit=fsize=16777216:16777216',
        f'--tmpfs=/tmp:rw,noexec,nosuid,nodev,size={config.temp_bytes},mode=1777',
        f'--tmpfs=/work:rw,noexec,nosuid,nodev,size={config.work_bytes},mode=1777',
        config.image,
    ]


def _remove_container(config: DockerConfig, name: str) -> None:
    """清理只针对本次生成的名字；不要用清理失败覆盖原始异常。"""
    try:
        _docker(config, 'rm', '--force', name, timeout=10,
                stdout_limit=4096, stderr_limit=4096)
    except RuntimeError:
        pass


def run_job(config: DockerConfig, job: dict, *, timeout: float) -> dict:
    payload = json.dumps(job, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    if len(payload.encode('utf-8')) > limits.REQUEST_BYTES:
        raise ValueError('任务请求超过协议上限')
    if not image_exists(config):
        raise RuntimeError(f'Docker 镜像 {config.image!r} 不存在；先执行 build 或在 run 后加 --build')
    name = 'cici-sbox-' + uuid.uuid4().hex[:20]
    try:
        proc = _docker(config, *_run_argv(config, name)[1:],
                       timeout=min(limits.MAX_SECONDS, timeout) + config.wall_grace_seconds,
                       input_text=payload, stdout_limit=limits.REPLY_BYTES)
    except (KeyboardInterrupt, RuntimeError):
        _remove_container(config, name)
        raise
    if proc.timed_out:
        _remove_container(config, name)
        raise RuntimeError(f'Docker 响应超时，已请求删除容器 {name}')
    if proc.returncode:
        detail = proc.stderr.strip() or f'Docker exited {proc.returncode}'
        suffix = '（Docker 日志已截断）' if proc.stderr_truncated else ''
        raise RuntimeError(detail[-3000:] + suffix)
    if proc.stdout_truncated:
        raise RuntimeError('沙箱响应被截断，拒绝解析或导出')
    try:
        result = json.loads(proc.stdout)
    except (ValueError, RecursionError) as exc:
        raise RuntimeError('沙箱未返回有效 JSON') from exc
    if not isinstance(result, dict):
        raise RuntimeError('沙箱响应不是 JSON 对象')
    return result
