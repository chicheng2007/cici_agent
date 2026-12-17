"""兼容层：已移到 `cici.providers.llm`（老导入路径保留）。

老代码里 `from cici.core.llm import sanitize` 这类写法依赖当年的 re-export，
这里按原样补齐；新代码请从 `cici.engine.parsing` / `cici.engine.usage` 导入。
"""
from ..providers.llm import *  # noqa: F401,F403
from ..providers import llm as _src
from ..engine.parsing import loose_json, parse_text_calls, sanitize, tool_calls_of  # noqa: F401
from ..engine.usage import USAGE_FIELD_HINTS, extract_usage  # noqa: F401

globals().update({k: v for k, v in vars(_src).items() if not k.startswith("__")})
