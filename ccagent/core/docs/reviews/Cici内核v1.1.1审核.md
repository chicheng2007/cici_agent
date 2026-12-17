# Cici 内核 v1.1.1：按层拆目录

> 对象：`D:\1\Cici-core-v1.1.0`（211 用例）
> 之前的 `cici/core` 是长出来的桶：内核、解析、用量、记录、HTTP 客户端都往里塞。
> 这轮按层拆成 `engine` / `providers` / `storage`，`cici/core` 降级成兼容层。**211 用例全绿**。

---

## 1. 拆完的样子

| 目录 | 内容 | 行数 |
|---|---|---|
| `cici/engine/` | `kernel`（循环）/ `models`（数据）/ `invariants`（历史护栏）/ `parsing`（宽松解析）/ `usage`（计费字段）/ `dispatch`（工具分派）/ `events` / `ports`（LLM 端口）/ `compress`（默认压缩策略） | 1586 |
| `cici/providers/` | `llm`（OpenAI 兼容 + Mock，实现 `engine.ports.LLM`） | 141 |
| `cici/storage/` | `record`（写入器）/ `journal`（读取重建） | 345 |
| `cici/tools/` | 不变（`specs` / `files` / `shell` / `env` / `output` / `artifacts` + `build()`） | 720 |
| `cici/core/` | **兼容层**：11 个 shim（`from ..engine.x import *` + 全属性转发） | 109 |

依赖（AST 扫描，无环）：

```
engine      → storage
providers   → engine.ports
tools       → （独立，不依赖引擎）
core        → engine / providers / storage（兼容层，不算分层）
```

---

## 2. 顺手消掉一个环：端口归 engine

拆完先扫依赖，发现 `engine ↔ providers` 互相依赖：

- `engine.kernel` 要 `LLM` / `LLMError`（类型注解 + 重试判断）→ 依赖 `providers.llm`
- `providers.llm` 为了兼容 re-export 了 `engine.parsing` / `engine.usage` → 依赖 `engine`

解法：把 `LLM` Protocol 与 `LLMError` 提到 `engine/ports.py`。

- **端口归 engine**（引擎定义它需要什么），**适配器归 providers**（实现它）；
- `providers.llm` 不再 re-export 解析/用量，改为 `cici/core/llm.py` 这个兼容 shim 来补齐；
- 结果：`providers → engine.ports` 单向，`engine` 不再认识任何具体供应商。

---

## 3. 兼容层怎么做的

`cici/core/*.py` 每个文件 6 行：

```python
"""兼容层：已移到 `cici.engine.kernel`（老导入路径保留）。"""
from ..engine.kernel import *            # noqa: F401,F403
from ..engine import kernel as _src

globals().update({k: v for k, v in vars(_src).items() if not k.startswith("__")})
```

第三行是关键：`import *` 只搬 `__all__`，而老代码里有

- `from cici.core.invariants import _unit_ids`（私有名）
- `kmod.Recorder`、`kmod.FormatError`（`__all__` 外的名字，测试里 monkeypatch 用）

所以把源模块的**全部非 dunder 属性**转发过来。`cici.compress` 也保留成同样的 shim。

**测试只改了一行**：`tests/core/test_regressions.py` 里

```python
import cici.core.kernel as kmod     →     import cici.engine.kernel as kmod
```

因为 monkeypatch 要打在**真实实现**上——shim 转发的是值，改 shim 的属性不会影响真实模块。
这条写进了 CHANGELOG，避免下次踩。

---

## 4. 验证

| 检查 | 结果 |
|---|---|
| 单元测试 | **211 全绿**（内核 161、工具 50） |
| 兼容性 | `cici.core.{kernel,llm,record,invariants,journal,parsing,dispatch,events,usage,models,compress}` 全部可导入，私有名也可 |
| 公开面 | `from cici import Kernel, Task, Budget, Compressor` 不变 |
| `python3 -m cici.demo` | 正常 |
| 模块级 fuzz | 200 轮 × 8 组 → 0 |
| 深 fuzz | 100 → 0 |
| 工具层 fuzz | 50 轮 × 20 操作 → 0 |
| HTTP fuzz | 40 → 0 逃逸 |
| 集成 fuzz | 30 → 0 |

---

## 5. 下一步

目录已经按层就位，接下来两件：

1. **`tools/tool.py` + `tools/registry.py`**：把 4 个写死的工具变成「Tool 协议 + 注册表」，
   `cici/tools` 降级成 `builtin` 工具包；`Registry.specs()` / `Registry.dispatch()` 直接喂给 Kernel。
2. **`runtime/`**：`Session` / `Runtime`（多会话、取消、事件总线、审批）——前端真正对接的那层。

顺序不能反：runtime 要拿工具集和存储，先把工具的抽象与存储接口定下来。

---

## 6. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v1.1.1\` | `__version__ = 1.1.1`，211 用例全绿 |
| `D:\1\Cici-core-v1.1.1.patch` | `1.1.0 → 1.1.1`（4490 行；文件移动在 diff 里是删 + 增） |
| `D:\1\Cici-core-v1.1.0\` | 上一版，原样保留 |

```bash
cd D:/1/Cici-core-v1.1.1
python3 -m unittest discover -s tests     # 211 OK
python3 -m cici.demo
python3 scripts/fuzz_modules.py 200
```
