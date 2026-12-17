"""兼容层：已移到 `cici.engine.invariants`（老导入路径保留）。"""
from ..engine.invariants import *  # noqa: F401,F403
from ..engine import invariants as _src

# 把源模块的**全部**属性转发过来（含 `__all__` 之外的名字与私有名）：
# 老代码里有 `kmod.Recorder` 这种 monkeypatch 写法，只转 `__all__` 会断。
globals().update({k: v for k, v in vars(_src).items() if not k.startswith("__")})
