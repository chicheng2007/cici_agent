# Cici v1.2.0：工具抽象层（Tool + Registry）

> 对象：`D:\1\Cici-core-v1.1.1`（211 用例）
> 上一轮把目录按层拆开了（engine / providers / storage / tools / core）。这一轮补
> `tools` 里缺的那层抽象：四个工具从「写死的 if 链」变成「注册表里的四个 Tool」。
> 交付 `Cici-core-v1.2.0`，**224 用例全绿**。

---

## 1. 为什么要这层

原来加一个工具要改 `cici/tools/__init__.py` 的 `dispatch`：

```python
if name == "exec": ...
if name == "read_file": ...
if name == "write_file": ...
if name == "list_dir": ...
return render(... 未知工具 ...)
```

前端要「列工具、开关工具、加自己的工具」时，只能改这个文件。现在：

```python
from cici.tools import Registry, Tool, make_registry

reg = make_registry(Path("challenge"), approval=lambda tool, args: ask_user(tool, args))
reg.register(Tool("nmap", "扫端口", {"type": "object", "properties": {}},
                  run=lambda a: my_nmap(a), requires_approval=True))
reg.enable("write_file", False)        # 关掉某个工具
kernel = Kernel(llm, reg.dispatch, tools=reg.specs())
```

---

## 2. 设计

```python
@dataclass
class Tool:
    name: str
    description: str
    parameters: dict              # JSON schema
    run: Callable[[dict], str]
    requires_approval: bool = False
    enabled: bool = True

class Registry:
    register(tool, *, replace=False)
    unregister(name) / enable(name, on) / get(name) / names / __len__
    specs(enabled_only=True) -> list[dict]      # 直接喂 Kernel(tools=...)
    dispatch(name, args=None) -> str            # 直接喂 Kernel(dispatch=...)
    approval: Callable[[Tool, dict], bool] | None
```

**三条契约**（与内核一致）：

1. `dispatch` 永远返回字符串、永远不抛——未知/禁用工具一句话、非 dict 参数拒绝、
   工具异常回填、非 str 返回值 JSON 化。
2. `specs()` 只列启用中的（禁用 = 模型看不见这个工具）。
3. `requires_approval` 只是标记：真正审批由上层注入 `approval` 回调；
   **没有回调 = 放行**（保持 1.1.x 行为，不破坏现有用法）；回调抛异常按拒绝处理。

---

## 3. 内置工具的变化

- `specs.py` 不动（四份 schema 仍是纯数据）；
- 新增 `builtin.py`：`builtin_tools(workspace, artifacts_dir, deny=...)` 把四个执行函数
  包成 `Tool`，`exec` 标 `requires_approval=True`；
- `__init__.py`：新增 `make_registry(...)`，`build()` 变成
  `reg.specs(), reg.dispatch` 的薄包装——**签名与行为一字未改**（50 条既有工具测试全过）。

---

## 4. 验证

| 检查 | 结果 |
|---|---|
| 单元测试 | **224 全绿**（内核 161、工具 63） |
| `build()` 回归 | 四个工具、`read_file`/`list_dir` 行为不变（现有 50 条测试） |
| 工具层 fuzz | 40 轮 × 20 操作 → 0 |
| 集成 fuzz | 30 轮 → 0 |
| 模块级 fuzz | 100 轮 × 8 组 → 0 |
| `python3 -m cici.demo` | 正常 |

新增的 13 条测试覆盖：注册/覆盖、启停与 `specs`、非 str 结果、异常回填、坏参数、
审批拒绝/同意/回调异常/无回调放行、`build()` 仍四工具、与 `Kernel` 集成。

---

## 5. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v1.2.0\` | `__version__ = 1.2.0`，`cici/tools/{tool,builtin}.py`，224 用例全绿 |
| `D:\1\Cici-core-v1.2.0.patch` | `1.1.1 → 1.2.0`（596 行） |
| `D:\1\Cici-core-v1.1.1\` | 上一版，原样保留 |

```bash
cd D:/1/Cici-core-v1.2.0
python3 -m unittest discover -s tests     # 224 OK
python3 scripts/fuzz_tools.py 40
```

下一步：`runtime/`（`Session` / `Runtime`：多会话、取消、事件总线、审批）——它现在可以直接
拿 `Registry` 当工具源、`registry.approval` 当审批钩子。
