"""通用一次性任务沙箱，宿主端只依赖 Python 标准库与 Docker CLI。"""
from .engine import DockerConfig
from .runner import SandboxResult, output_dir, run_once

__version__ = '0.2.0'
__all__ = ['run_once', 'output_dir', 'SandboxResult', 'DockerConfig', '__version__']
