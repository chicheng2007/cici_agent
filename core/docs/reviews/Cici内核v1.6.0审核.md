# Cici v1.6.0：流式输出 + 模型注册表

> 对象：`D:\1\Cici-core-v1.5.0`（258 用例）
> 前端要逐字、后端要多模型，这两件事都不该动内核契约。交付 `Cici-core-v1.6.0`，**269 用例全绿**。

---

## 1. 流式

**适配器侧**（`providers/llm.py`）：

```python
llm.chat_stream(messages, tools)  →  yield 增量
# {"delta": "文本"}
# {"tool_calls": [{"index": 0, "id"?, "function": {"name"?, "arguments"?}}]}
# {"usage": {...}} / {"finish_reason": "..."}
```

`OpenAILLM.chat_stream` 解析 SSE：跳过 `event:` 行、非 JSON 行、半截行；网络异常一律转
`LLMError`（可重试）。`MockLLM.chat_stream` 按 4 字符切片，测试用。

**内核侧**（`Kernel(..., stream=True)`）：

- 有 `chat_stream` 就逐段消费，每段发 `assistant_delta` 事件；
- 聚合回与 `chat()` **完全相同**的形状（`content` / `tool_calls` / `_usage` / `_finish_reason`），
  后面 `sanitize` / 配对 / 记录 / 判据都不需要区分流式；
- `tool_calls` 按 `index` 把 `id` / `name` / `arguments` 分片拼回；
- 中途 `LLMError` → 走既有重试（已发出的 delta 不撤回，前端凭 `retry` 事件清屏）。

默认 `stream=False`：旧适配器一行不用改，行为与 1.5.0 一致。

```python
kernel = Kernel(llm, reg.dispatch, tools=reg.specs(), stream=True)
s = rt.create()
s.send("...")           # 前端会先收到一串 assistant_delta，再收到 assistant / tool_* / result
```

---

## 2. 模型注册表

```python
from cici import ProviderRegistry, OpenAILLM

reg = ProviderRegistry(default="deepseek")
reg.register("deepseek", OpenAILLM(base_url="https://api.deepseek.com", ...))
reg.register("glm", OpenAILLM(base_url="https://open.bigmodel.cn/api/paas/v4", ...))
rt = Runtime(reg.get("glm"), ...)
```

只做「名字 → 适配器」；路由 / 降级 / 限流是上层策略，不塞进来。

---

## 3. 边界与取舍

- **增量协议是我们自己的形状**，不是 OpenAI 原样：适配器负责翻译，内核只认这四种 chunk。
  换一家 provider 只要实现 `chat` +（可选）`chat_stream`。
- **`LLM` Protocol 只把 `chat` 标成必选**，`chat_stream` 写在注释里由 `getattr` 探测——
  Protocol 加必选方法会让所有旧适配器"不满足协议"。
- **半截流不崩**：按行迭代遇 EOF 只是提前结束；真 RST 走 `except → LLMError`。
  这一条在测试里写明了（`test_broken_stream_does_not_crash`），避免以后误以为"必须抛"。

---

## 4. 验证

| 检查 | 结果 |
|---|---|
| 单元测试 | **269 全绿**（内核 161、工具 63、运行时 19、架构 5、存储 10、流式 11） |
| delta 拼接 | `"".join(deltas) == 最终 content` ✓ |
| 工具分片 | 两个 chunk 的 `arguments` 拼回 `{"a":1}`，走正常分派 ✓ |
| 流式重试 | 第一次 `LLMError`、第二次成功，事件里有 `retry` ✓ |
| 默认关闭 | `Kernel()` 不产生 `assistant_delta` ✓ |
| SSE 解析 | 正常流 / 垃圾行 / tool_calls 分片 / 半截流 ✓ |
| 架构测试 | 5 条通过（providers 仍只依赖 `engine.ports`） |

---

## 5. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v1.6.0\` | `__version__ = 1.6.0`，269 用例全绿 |
| `D:\1\Cici-core-v1.6.0.patch` | `1.5.0 → 1.6.0`（663 行） |
| `D:\1\Cici-core-v1.5.0\` | 上一版，原样保留 |

```bash
cd D:/1/Cici-core-v1.6.0
python3 -m unittest discover -s tests     # 269 OK
python3 -m unittest tests.test_stream     # 流式 + 注册表
```

下一步候选：多 agent / 子任务编排（在 runtime 之上）、容器沙箱（`exec` 现在还是宿主权限）、
或把 `Session` 的审批策略细化（只读工具免审、批量审批）。
