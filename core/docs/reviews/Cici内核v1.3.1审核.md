# Cici v1.3.1：每层只和相邻的下一层交互

> 对象：`D:\1\Cici-core-v1.2.0`（224 用例）
> 这一轮做了两件事：补上 `runtime` 层（`Runtime` / `Session`），然后把「每层只和上一层交互」
> 变成**可执行的架构测试**。交付 `Cici-core-v1.3.1`，**239 用例全绿**。

---

## 1. 运行时层

```python
from cici import Budget, OpenAILLM, Runtime

rt = Runtime(OpenAILLM(base_url="...", api_key="TOKEN", model="deepseek-chat"),
             root="runs", workspace="challenge",
             budget=Budget(steps=40, cost=2.0, price_in=1.0, price_out=4.0))

s = rt.create()                    # 新会话；rt.get("id") 从磁盘恢复
s.send("帮我找 flag")
for ev in s.events():              # 内核事件 + approval_request + result
    push(ev)
s.send("再看看 .env")              # 多轮：追加 user 消息再 resume
s.cancel()                         # 中断
s.approve(call_id, True)           # 审批（exec 默认需要）
s.history()                        # 从 JSONL 重建
```

- 一个会话 = 一个 JSONL + 一个 `Kernel` + 一条事件队列；
- 同一会话同时只跑一轮（并发 `send` 直接报错，不排队）；不同会话可并行（内核无全局状态）；
- 审批挂在 `Registry.approval` 上：没有外部回调时发 `approval_request` 事件等前端，
  超时按拒绝；也可以给 `Runtime(approval=...)` 注入外部裁决；
- 多轮不改内核：往 JSONL 追加 `user` 消息 + `resume(path)`（`instruction=""` 跳过题面校验）。

---

## 2. 分层约束

改之前 runtime 直接 import 了 `cici.storage`：

```python
from ..storage.journal import load_state
from ..storage.record import Recorder
```

这等于「上层绕过 engine 直接摸存储」。改成由 engine 转发（内核本来就负责历史持久化）：

```python
from ..engine import Kernel, Recorder, load_state
```

层序因此变成严格单向、只依赖下一层：

```
runtime    →  tools, engine
providers  →  engine.ports
engine     →  storage
tools      →  （叶子）
storage    →  （叶子）
```

`cici/engine/__init__.py` 现在就是引擎层的门面：`Kernel` / `Budget` / `Task` / `Result` /
`Compressor` / `LLM` / `LLMError` / `Recorder` / `load_state` / 四个护栏函数。

---

## 3. 用测试守住它

新增 `tests/test_layers.py`（5 条，AST 扫每个包的真实 import）：

| 断言 | 说明 |
|---|---|
| 每层依赖 ⊆ 允许的下一层 | `runtime ⊆ {tools, engine}`、`providers ⊆ {engine}`、`engine ⊆ {storage}`、`tools = storage = ∅` |
| `runtime` 不含 `cici.storage` | 上层不许绕过 engine |
| `storage` / `tools` 是叶子 | 谁反向依赖它们就红 |
| `engine` 不依赖 `providers` | 引擎只认端口，不认识供应商 |
| `providers` 只从 `engine.ports` 导入 | 更细的粒度检查 |

以后谁在 runtime 里写一行 `from ..storage import ...`，`python3 -m unittest` 直接红。

---

## 4. 验证

| 检查 | 结果 |
|---|---|
| 单元测试 | **239 全绿**（内核 161、工具 63、运行时 10、架构 5） |
| `python3 -m cici.demo` | 正常 |
| 分层检查 | 五个包全部通过（见上表） |

> 说明：`1.3.0` 没有单独出包——runtime 写完还没生成 patch，就被这一轮的分层约束覆盖了。
> `CHANGELOG.md` 里保留 `[1.3.0]` 条目记录当时的内容，交付目录只有 `1.3.1`。

---

## 5. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v1.3.1\` | `__version__ = 1.3.1`，`cici/runtime/`，239 用例全绿 |
| `D:\1\Cici-core-v1.3.1.patch` | `1.2.0 → 1.3.1`（862 行，含 runtime + 分层约束） |
| `D:\1\Cici-core-v1.2.0\` | 上一版，原样保留（224 用例） |

```bash
cd D:/1/Cici-core-v1.3.1
python3 -m unittest discover -s tests     # 239 OK（含 5 条架构测试）
python3 -m cici.demo
```

下一步：`providers/` 注册表与流式、`storage/` 接口与 SQLite 实现——都在既有层内扩展，
不会打破现在的依赖方向。
