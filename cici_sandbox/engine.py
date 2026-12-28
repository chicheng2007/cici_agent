"""Docker CLI 边界：只发 JSON stdin，不挂宿主目录，不把任务拼进宿主 shell。"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import uuid
import warnings
from dataclasses import dataclass
from pathlib import Path

from . import limits
from .process import ProcessResult, run_bounded

ROOT = Path(__file__).resolve().parent
PROFILE = ROOT / 'seccomp.json'
LABEL = 'io.cici.sandbox=generic-v1'
_CLI_ENV = frozenset('PATH HOME USER LOGNAME LANG LC_ALL LC_CTYPE TMP TEMP TMPDIR SYSTEMROOT '
                     'WINDIR USERPROFILE HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA PROGRAMDATA '
                     'PROGRAMFILES PATHEXT COMSPEC XDG_RUNTIME_DIR'.split())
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
        if (not isinstance(self.executable, str) or not self.executable
                or any(c.isspace() or ord(c) < 32 for c in self.executable)):
            raise ValueError('executable 必须是非空且无空白的 Docker 可执行文件名')
        try:
            context = Path(self.context).resolve(strict=True)
        except (OSError, TypeError, RuntimeError) as exc:
            raise ValueError('无效构建目录') from exc
        if context != ROOT or not context.is_dir():
            raise ValueError('构建上下文必须是 cici_sandbox 目录')
        object.__setattr__(self, 'context', context)
        if not isinstance(self.image, str) or len(self.image) > 255:
            raise ValueError('无效镜像名')
        path = self.image.split('/')
        if len(path) > 1 and ':' in path[0]:
            host, _, port = path.pop(0).partition(':')
            if (not re.fullmatch(r'[a-z0-9]+(?:[.-][a-z0-9]+)*', host)
                    or not re.fullmatch(r'[0-9]{1,5}', port) or not 1 <= int(port) <= 65535):
                raise ValueError('无效镜像仓库地址或端口')
        path[-1], sep, tag = path[-1].partition(':')
        if (not all(re.fullmatch(r'[a-z0-9]+(?:[._-][a-z0-9]+)*', part) for part in path)
                or sep and not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}', tag)):
            raise ValueError('无效镜像名或标签')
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
    executable = shutil.which(config.executable)
    if not executable:
        raise RuntimeError('未找到 Docker CLI；请安装并启动 Docker Desktop')
    try:
        return run_bounded(
            [executable, '--context', 'default', *args], input_text=input_text, timeout=timeout,
            env={k: v for k, v in os.environ.items() if k.upper() in _CLI_ENV},
            stdout_limit=stdout_limit or limits.DOCKER_STDOUT_BYTES,
            stderr_limit=stderr_limit or limits.DOCKER_STDERR_BYTES)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f'Docker 命令失败：{args[0] if args else ""}: {exc}') from exc


def _detail(proc: ProcessResult) -> str:
    for line in reversed(proc.stderr.splitlines()):
        line = line.strip()
        if line and not re.search(r'(^warn(?:ing)?\b|level=warn|^\[warn)', line, re.I):
            return line[-2000:]
    return f'Docker exited {proc.returncode}'


def image_exists(config: DockerConfig) -> bool:
    proc = _docker(config, 'image', 'inspect', '--format={{.Id}}', config.image,
                   timeout=10, stdout_limit=4096, stderr_limit=4096)
    if proc.timed_out:
        raise RuntimeError('Docker 镜像检查超时')
    if proc.returncode:
        detail = _detail(proc)
        if re.search(r'no such (?:image|object)\b', proc.stderr, re.I):
            return False
        raise RuntimeError(detail)
    if not proc.stdout.strip() or proc.stdout_truncated:
        raise RuntimeError('Docker 镜像检查返回空或不完整的 ID')
    return True


def build_image(config: DockerConfig) -> None:
    context = Path(config.context).resolve(strict=True)
    if context != Path(__file__).resolve().parent:
        raise ValueError('构建上下文必须是 cici_sandbox 目录')
    proc = _docker(config, 'build', '--pull=false', '--tag', config.image,
                   str(context), timeout=180,
                   stdout_limit=limits.DOCKER_STDOUT_BYTES,
                   stderr_limit=limits.DOCKER_STDERR_BYTES)
    if proc.returncode or proc.timed_out:
        detail = _detail(proc)
        if proc.timed_out:
            detail += '\n[Docker build timed out]'
        if proc.stdout_truncated or proc.stderr_truncated:
            detail += '\n[Docker build 日志已截断]'
        raise RuntimeError(detail)


def _run_argv(config: DockerConfig, name: str, *, profile: bool = True) -> list[str]:
    return [
        config.executable, 'run', '--rm', '--interactive', '--name', name,
        '--pull=never', '--user=0:0', '--log-driver=none', '--ulimit=nproc=128:128',
        '--cap-drop=ALL', '--cap-add=SETUID', '--cap-add=SETGID',
        *([f'--security-opt=seccomp={PROFILE}'] if profile and PROFILE.is_file() else []),
        '--label', LABEL, '--hostname', 'cici-sandbox', '--network=none',
        *(f'--env={key}=' for name_key in _PROXY_KEYS for key in (name_key, name_key.lower())),
        '--read-only', '--security-opt=no-new-privileges',
        '--init', '--pids-limit=64', f'--memory={config.memory}',
        f'--memory-swap={config.memory}', '--cpus=1',
        '--ulimit=nofile=64:64', '--ulimit=fsize=16777216:16777216',
        f'--tmpfs=/tmp:rw,noexec,nosuid,nodev,size={config.temp_bytes},mode=1777',
        f'--tmpfs=/work:rw,noexec,nosuid,nodev,size={config.work_bytes},mode=1777',
        # 旧版镜像缺少这个路径，不能在新 root 配置下意外执行旧 worker。
        '--entrypoint=/usr/local/bin/python', config.image, '-u', '/sandbox/v3/worker.py',
    ]


def _remove_container(config: DockerConfig, name: str) -> bool:
    try:
        result = _docker(config, 'rm', '--force', name, timeout=10,
                         stdout_limit=4096, stderr_limit=4096)
        return not result.timed_out and (
            result.returncode == 0 or 'no such container' in result.stderr.lower())
    except RuntimeError:
        return False


def _cleanup_note(config: DockerConfig, name: str) -> str:
    if _remove_container(config, name):
        return ''
    return f'；容器 {name} 可能未删除，请执行 docker --context default rm -f {name}'


def _profile_rejected(proc: ProcessResult) -> bool:
    # 只允许 Docker 明确在启动前拒绝 profile 的情况重试，绝不重放已执行任务。
    if proc.returncode != 125 or proc.stdout or proc.timed_out or proc.stderr_truncated:
        return False
    detail = proc.stderr.lower()
    return 'seccomp' in detail and any(token in detail for token in (
        'not supported', 'unsupported', 'not enabled', 'invalid seccomp profile',
        'failed to load seccomp', 'error loading seccomp', 'error installing seccomp',
        'error parsing seccomp', 'cannot load seccomp', 'unknown syscall'))


def run_job(config: DockerConfig, job: dict, *, timeout: float) -> dict:
    payload = json.dumps(job, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    if len(payload.encode('utf-8')) > limits.REQUEST_BYTES:
        raise ValueError('任务请求超过协议上限')
    if not image_exists(config):
        raise RuntimeError(f'Docker 镜像 {config.image!r} 不存在；先执行 build 或在 run 后加 --build')
    deadline = min(limits.MAX_SECONDS, timeout) + max(1.0, config.wall_grace_seconds)
    profile = PROFILE.is_file()
    if not profile:
        warnings.warn('未找到 seccomp.json，使用 Docker 默认策略', RuntimeWarning)
    while True:
        name = 'cici-sbox-' + uuid.uuid4().hex[:20]
        try:
            proc = _docker(config, *_run_argv(config, name, profile=profile)[1:],
                           timeout=deadline, input_text=payload, stdout_limit=limits.REPLY_BYTES)
        except KeyboardInterrupt as exc:
            note = _cleanup_note(config, name)
            if note:
                print(note, file=sys.stderr)
                raise KeyboardInterrupt('运行中断' + note) from exc
            raise
        except RuntimeError as exc:
            raise RuntimeError(str(exc) + _cleanup_note(config, name)) from exc
        if proc.timed_out:
            raise RuntimeError('Docker 响应超时' + _cleanup_note(config, name))
        if profile and _profile_rejected(proc):
            note = _cleanup_note(config, name)
            if note:
                raise RuntimeError(_detail(proc) + note)
            warnings.warn('Docker 拒绝附加 seccomp 配置，改用默认策略重试一次', RuntimeWarning)
            profile = False
            continue
        break
    if proc.stdout_truncated:
        raise RuntimeError('沙箱响应被截断，拒绝解析或导出')
    if proc.returncode in (137, 143) and not proc.stdout.strip():
        reason = '可能 OOM 或 SIGKILL' if proc.returncode == 137 else '可能收到 SIGTERM'
        return {'exit_code': proc.returncode, 'timed_out': False, 'truncated': False,
                'stdout': '', 'stderr': '', 'files': {},
                'error': f'容器被强制终止（{reason}；exit {proc.returncode}）'}
    if proc.returncode:
        suffix = '（Docker 日志已截断）' if proc.stderr_truncated else ''
        raise RuntimeError(_detail(proc) + suffix + _cleanup_note(config, name))
    try:
        result = json.loads(proc.stdout)
    except (ValueError, RecursionError) as exc:
        raise RuntimeError('沙箱未返回有效 JSON') from exc
    if not isinstance(result, dict):
        raise RuntimeError('沙箱响应不是 JSON 对象')
    return result
