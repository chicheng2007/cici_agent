"""兼容层：已移到 `cici.engine.compress`。"""
from .engine.compress import *  # noqa: F401,F403
from .engine import compress as _src

globals().update({k: v for k, v in vars(_src).items() if not k.startswith("__")})
