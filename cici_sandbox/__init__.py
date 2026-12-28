"""通用一次性任务沙箱，宿主端只依赖 Python 标准库与 Docker CLI。"""
from .cleanup import clean
from .engine import DockerConfig
from .runner import SandboxResult, output_dir, run_once

__version__ = '0.3.0'
__all__ = ['clean', 'run_once', 'output_dir', 'SandboxResult', 'DockerConfig', '__version__']
