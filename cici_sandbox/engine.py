"""Docker CLI 边界：只发 JSON stdin，不挂宿主目录，不把任务拼进宿主 shell。"""
from __future__ import annotations

import json
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

from .limits import MAX_SECONDS, REPLY_BYTES

LABEL = 'io.cici.sandbox=generic-v1'


@dataclass(frozen=True)
class DockerConfig:
    image: str = 'cici-generic-sandbox:local'
    executable: str = 'docker'
    context: Path = Path(__file__).resolve().parent
    memory: str = '512m'
    work_bytes: int = 64 * 1024 * 1024
    temp_bytes: int = 16 * 1024 * 1024
    wall_grace_seconds: float = 15


def _docker(config: DockerConfig, *args: str, timeout: float = 30) -> subprocess.CompletedProcess:
    if not shutil.which(config.executable):
        raise RuntimeError('未找到 Docker CLI；请安装并启动 Docker Desktop')
    try:
        return subprocess.run([config.executable, *args], text=True, encoding='utf-8',
                              errors='replace', stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f'Docker 命令超时：{args[0] if args else ""}') from exc


def image_exists(config: DockerConfig) -> bool:
    proc = _docker(config, 'image', 'inspect', config.image, timeout=10)
    return proc.returncode == 0


def build_image(config: DockerConfig) -> None:
    proc = _docker(config, 'build', '--pull=false', '--tag', config.image,
                   str(config.context.resolve()), timeout=180)
    if proc.returncode:
        raise RuntimeError((proc.stderr or proc.stdout or 'Docker build failed')[-3000:])


def _run_argv(config: DockerConfig, name: str) -> list[str]:
    return [
        config.executable, 'run', '--rm', '--interactive', '--name', name,
        '--label', LABEL, '--hostname', 'cici-sandbox', '--network=none',
        '--read-only', '--cap-drop=ALL', '--security-opt=no-new-privileges',
        '--pids-limit=64', f'--memory={config.memory}',
        f'--memory-swap={config.memory}', '--cpus=1',
        '--ulimit=nofile=64:64', '--ulimit=fsize=16777216:16777216',
        f'--tmpfs=/tmp:rw,noexec,nosuid,nodev,size={config.temp_bytes},mode=1777',
        '--mount', (f'type=tmpfs,destination=/work,tmpfs-size={config.work_bytes},'
                   'tmpfs-mode=1777'),
        config.image,
    ]


def run_job(config: DockerConfig, job: dict, *, timeout: float) -> dict:
    if not image_exists(config):
        raise RuntimeError(f'Docker 镜像 {config.image!r} 不存在；先运行 --build')
    name = 'cici-sbox-' + uuid.uuid4().hex[:20]
    payload = json.dumps(job, ensure_ascii=False, separators=(',', ':'))
    try:
        proc = subprocess.run(_run_argv(config, name), input=payload, text=True,
                              encoding='utf-8', errors='replace',
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=min(MAX_SECONDS, timeout) + config.wall_grace_seconds,
                              check=False)
    except subprocess.TimeoutExpired as exc:
        try:
            _docker(config, 'rm', '--force', name, timeout=10)
        except (OSError, RuntimeError):
            pass
        raise RuntimeError('Docker 超过任务期限；已请求强制删除容器') from exc
    if proc.returncode:
        detail = (proc.stderr or proc.stdout or f'Docker exited {proc.returncode}').strip()
        raise RuntimeError(detail[-3000:])
    encoded = proc.stdout.encode('utf-8', errors='replace')
    if len(encoded) > REPLY_BYTES:
        raise RuntimeError('沙箱响应超过协议上限')
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError('沙箱未返回有效 JSON') from exc
    if not isinstance(result, dict):
        raise RuntimeError('沙箱响应不是 JSON 对象')
    return result
