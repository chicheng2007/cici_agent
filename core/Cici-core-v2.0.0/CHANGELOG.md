# 变更日志

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本约定见 `VERSIONING.md`。

## [2.0.0] - 2026-12-20

**Cici-core v2.0.0（自主维护，对齐 Pi 风格）：从 v1.7.1 复制后对齐 Pi 1.10.0 的工具 / 输出 / prompt 思路；工具面 / 输出上限 / 提示 / 审批策略改变，按版本规则升 MAJOR。**
277 用例全绿（`PYTHONPATH=. python3 -m pytest tests -q`）；原版 `core/Cici-core-v1.7.1/` 未动。

### 变更

- **thinking 回传**：`sanitize` 保留 assistant 的 `reasoning_content`；流式 `_read_stream` 聚合
  `reasoning_content` / `reasoning` delta 并写回 assistant 消息，让模型可以“接着想”
- **工具集对齐 Pi**：`exec → bash`（真 `/bin/bash`）、`read_file → read`（`offset`/`limit`）、
  `write_file → write`（覆盖写）、新增 `edit`（精确文本替换，一次可多处 disjoint edits）；
  `list_dir` 保留作探索保底；schema / snippet / guidelines 按 Pi 工具定义重写
- **输出上限**：从 head 6000 + tail 2000 字符改为 Pi 的 **2000 行 / 50KB（先到先截）**；
  `truncate_head`（read）与 `truncate_tail`（bash，结果/报错在尾部）双模式
- **Pi 分段 system prompt**：新增 `cici/tools/prompt.py`，输出 preamble + `<tools>` + `<rules>` +
  `<model>` + `<cwd>`，规则来自工具自带 guideline + 两条固定规则
- **审批策略**：`ApprovalPolicy.require` 默认 `{"exec"}` → `{"bash"}`

### 测试

277 用例全绿；`PYTHONPATH=. python3 -m cici demo` 假数据演示通过。

## [1.7.1] - 2026-12-10

代码审查（`Cici-core-v1.7.0-代码审查报告.md`）的问题逐条处理。277 用例全绿（命令与产物一致）。

### 修复

- **P1 `tests/` 顶层缺 `__init__.py`**：`test_fuzz_round3.py` 用 `from tests.core...` 绝对导入，
  在把 `tests` 当顶层目录跑的 `discover -s tests` 下，Python 3.11 会报
  `ModuleNotFoundError: No module named 'tests.core'`（3.14 的 namespace 包恰好能过）。
  补空 `__init__.py` 后，`discover -s tests` 在所有版本都把 `tests` 当包，**无需改命令**。
- **P2 `estimate_step_cost` 双实现**：`Kernel._estimate_step_cost` 曾是 `models.estimate_step_cost`
  的复制版，两份实现一旦只改一处就会让「对外导出的估算」和「实际计费」悄悄分叉。
  现在 kernel 的方法只做委托（`return estimate_step_cost(budget, cost_so_far, step,
  self._last_step_cost, msgs)`），实现只有一份。
- **P2 分段 content 破坏 `str | None` 契约**：多模态 provider 回
  `content=[{"type":"text","text":"..."}]` 时，list 被原样写进历史，`Result.answer` /
  `last_text` 出口返回 list，调用方一个 `re.search` 就 `TypeError`。
  `sanitize` 现在把分段 content 归并成字符串（只取 `text` 段），`last_text` 出口再兜一层。
- **P3 审批默认 fail-open 需要显式提示**：`requires_approval` 只是标记位，真正拦截靠上层注入
  回调；README / TOOLS.md 都加了醒目说明（裸 `Registry + Kernel` = 直接执行）。
- **P3 `ApprovalChannel` 的 `_decisions` 并发**：超时分支与 `decide()` 都对 `_decisions`
  读写但没进锁；现在两处都在 `self._lock` 内，`decide` 仍在锁外 `evt.set()`（不持锁唤醒）。

### 文档

- 用例数统一为 **277**（README 的旧命令注释 211、KERNEL.md 头部的分项合计与 §13 标题的 139 都改了）。
- 审查报告里的"观察项"（`_track_repeat` 用进程内 `hash()`）**不改**：`_recent` 是实例内 deque，
  单次 run 内一致，本来就不用于跨进程比较。

### 测试

277 用例全绿（`tests/__init__.py` 补齐后 `python3 -m unittest discover -s tests` 在 3.11/3.14 一致）。


## [1.7.0] - 2026-12-09

审批策略（`Cici内核v1.7.0审核.md`）：哪些工具要问、批准后记不记、会话之间是否串。
276 用例全绿。

### 新增

- **`cici/runtime/policy.py`（`ApprovalPolicy`）**：
  - `require`：需要人工裁决的工具名集合（默认 `{"exec"}`）；
  - `remember=True`：批准一次后，本会话内不再问同类工具；
  - `copy()`：每个 `Session` 拿一份拷贝，「记住」不会串到别的会话。
- **`Session.approve(call_id, allowed, *, remember=False)`**：显式记住某个工具。
- **`Runtime(policy=...)`**：把策略下发给新建 / 恢复的会话。
- `ApprovalChannel.decide()` 现在返回被裁决的工具名（供 remember 用）。

### 两层是分开的

- `Tool.requires_approval` 决定「这个工具要不要走审批通道」；
- `ApprovalPolicy.require` 决定「走通道时要不要真的打扰前端」——
  不在名单里的（比如只读工具）直接放行，连事件都不发。

```python
from cici.runtime import ApprovalPolicy
rt = Runtime(llm, policy=ApprovalPolicy(require={"exec", "write_file"}, remember=True))

# 前端收到 approval_request 后：
s.approve(call_id, True, remember=True)   # 本会话后续 exec 不再问
```

### 性能

模块化不能白加成本，补了两个基准与两处优化：

| 场景 | 耗时 |
|---|---|
| `Kernel`（无 recorder） | 0.25 ms / 21 步 |
| `Kernel + Recorder` | 1.10 ms |
| `Session`（异步，默认） | 4.46 ms |
| `Session(sync=True)` | **1.11 ms** |

- `Kernel.run` 相对 1.0.2 **-0.4%**（去掉每步现造的闭包）；
- 异步 Session 多出的 ~3.4ms 是**跨线程事件分发**的成本（`send` 立刻返回的代价），
  真实模型每步 200ms 时 <0.1%；
- 脚本/批量跑题用 `send(..., sync=True)`：调用线程直接跑，零跨线程开销（1.11ms）。

### 测试

269 → 276（`tests/test_policy.py` 7 条）：不在名单不问、在名单问、remember 生效、
不 remember 每次都问、`approve(remember=True)` 显式记住、策略按会话隔离、拒绝仍然拦住。


## [1.6.0] - 2026-12-09

流式输出 + 模型注册表（`Cici内核v1.6.0审核.md`）。269 用例全绿。

### 新增

- **`Kernel(..., stream=True)`**：适配器实现 `chat_stream(messages, tools)` 时逐 token 消费，
  聚合回与 `chat()` 相同形状的消息，同时逐段发 `assistant_delta` 事件。
  没实现 `chat_stream` 或 `stream=False`（默认）时行为与 1.5.0 完全一致。
- **`OpenAILLM.chat_stream`**：SSE 解析。增量协议（自己的形状，不是 OpenAI 原样）：
  `{"delta": ...}` / `{"tool_calls": [{index, id, function:{name, arguments}}]}` /
  `{"usage": ...}` / `{"finish_reason": ...}`。跳过 `event:` 行、非 JSON 行、半截行；
  网络异常一律转 `LLMError`（可重试）。
- **`MockLLM.chat_stream`**：把脚本消息按 4 字符切片，测试用。
- **`ProviderRegistry`**（`cici/providers/registry.py`）：`register` / `get(name=None)` /
  `names` / `default`；顶层导出 `from cici import ProviderRegistry`。

### 设计

- 增量协议与聚合都留在**适配器 / 内核**两端，中间那层（`ports.LLM`）只多了一段注释说明
  "可选实现 `chat_stream`"，`chat` 仍是唯一必选方法——旧适配器不用改。
- 流式失败：中途抛 `LLMError` 会被 `_chat_with_retry` 捕获并按既有规则重试（已发出的 delta
  不撤回，前端靠 `retry` 事件知道要清屏）。
- `tool_calls` 的增量按 `index` 聚合（`id` / `name` / `arguments` 分片拼回），
  聚合后走与整段完全相同的 `sanitize` / 配对 / 记录路径。

### 测试

258 → 269（`tests/test_stream.py` 11 条）：delta 拼接 == 完整内容、默认不流式、
工具调用分片聚合、流式错误重试、`ProviderRegistry` 三态、`OpenAILLM.chat_stream` 解析 SSE /
跳垃圾行 / 拼 tool_calls / 半截流不崩。


## [1.5.0] - 2026-12-09

存储接口化 + SQLite 实现（`Cici内核v1.5.0审核.md`）：`SessionStore` 协议 + 两种实现，
runtime 通过注入使用（不 import storage 包）。258 用例全绿。

### 新增

- **`cici/storage/store.py`**：`SessionStore` 协议（六个方法）——
  `recorder` / `rows(since_seq)` / `messages` / `meta` / `set_meta` / `sessions` / `close`。
- **`cici/storage/jsonl.py`（`JsonlStore`）**：现有行为的封装（一个会话一个 `.jsonl` + `.meta.json`），
  仍是默认实现。
- **`cici/storage/sqlite.py`（`SqliteStore`）+ `sqlite_recorder.py`**：一张 `events` 表
  （`(session_id, seq)` 主键）+ 一张 `sessions` 表；消息重建复用 `journal._rebuild`
  （checkpoint 起算 + 其后增量），写入器实现内核的 `Recorder` 契约。
- **`Task.history`**：外部直接把历史交给内核（`task.history=[...]`），内核不再必须从文件读——
  SQLite 之类的存储才能用；`resume_from` 保留。
- **`Runtime(store=...)`**：默认 `JsonlStore(root)`；传 `SqliteStore("runs.db")` 即换存储。
  `Session` 全部读写走 store（`recorder` / `messages` / `rows` / `meta` / `set_meta`）。

### 模块化

storage 拆成 4 个实现文件 + 1 个协议 + 原有 journal/record，每块一句话：

| 文件 | 职责 |
|---|---|
| `store.py` | `SessionStore` 协议（唯一规格） |
| `jsonl.py` | JSONL 实现（默认） |
| `sqlite.py` | SQLite 门面（连接 / 表 / 读写） |
| `sqlite_recorder.py` | SQLite 写入器（内核 `Recorder` 契约） |
| `journal.py` / `record.py` | 原有的读取重建 / JSONL 写入器 |

依赖仍是包内单向：`jsonl → journal + record`、`sqlite → journal + sqlite_recorder`；
`storage` 仍然不依赖任何其它 cici 包（`tests/test_layers.py` 断言）。

### 测试

248 → 258（`tests/test_storage.py` 10 条）：同一套契约跑两种实现（recorder/rows/messages/
checkpoint 重建/增量 rows/meta/sessions 排序/未知会话），外加 Runtime 用两种 store
跑完整两轮对话、重开 Runtime 恢复。


## [1.4.0] - 2026-12-09

会话元数据 + 事件回放，`runtime` 内部按职责拆开（`Cici内核v1.4.0审核.md`）。248 用例全绿。

### 新增

- **会话元数据** `<id>.meta.json`：`id` / `title`（首条消息截 40 字）/ `created_at` /
  `updated_at` / `rounds` / `last_message` / `status`。读不到或坏了返回默认值，不影响对话。
- **事件回放** `events(since_seq=n)`：先回放记录里 `seq > n` 的行（`message` / `compacted` /
  `retry` / `done→result`），再（如果正在跑）接实时；没有运行中的轮次时回放完直接返回，不挂在队列上。
  不传 `since_seq` 时保持原行为（只订阅实时）。
- **`Runtime.info()`**：会话列表带元数据，按 `updated_at` 倒序；坏 meta 也能列出来（默认值）。

### 重构（runtime 内部）

| 文件 | 职责 |
|---|---|
| `session.py` | 会话生命周期：`send` / `events` / `cancel` / `approve` / `wait` / `close` / `history` |
| `meta.py` | 元数据读写、标题截断、轮数统计（坏了返回默认值） |
| `replay.py` | JSONL 记录行 → 前端帧（跳过 checkpoint，`done` 转 `result`） |
| `approval.py` | 审批通道：发 `approval_request`、等裁决、超时拒绝、取消时批量释放 |
| `runtime.py` | 会话目录：`create` / `get` / `list` / `info` / `close` |

每层内部同样单向：`session → meta / replay / approval`，`runtime → session`；
`tests/test_layers.py` 的包级断言仍然通过（包内依赖被排除在"跨层"之外）。

### 测试

239 → 248（`tests/test_runtime_meta.py` 9 条）：meta 字段、标题截断、第二轮更新、
跨 Runtime 恢复、回放帧、增量回放、空闲时不阻塞、`info()` 排序、坏 meta 不炸。


## [1.3.1] - 2026-12-09

分层约束（`Cici内核v1.3.1审核.md`）：每层只和**相邻的下一层**交互，并加一条架构测试守着它。
239 用例全绿。

### 重构

- **runtime 不再直接碰 `cici.storage`**：`Recorder` / `load_state` 由 `cici.engine` 转发
  （内核本来就负责历史持久化），runtime 只 import `engine` + `tools`。
- **`cici/engine/__init__.py` 成为引擎层的公开门面**：`Kernel` / `Budget` / `Task` / `Result` /
  `Compressor` / `LLM` / `LLMError` / `Recorder` / `load_state` / 护栏函数。
- 层序（单向，只依赖下一层）：

  ```
  runtime    →  tools, engine
  providers  →  engine.ports
  engine     →  storage
  tools      →  （叶子）
  storage    →  （叶子）
  ```

### 架构测试

新增 `tests/test_layers.py`（5 条）：AST 扫每个包的实际 import，断言

- 每层依赖 ⊆ 允许的下一层；
- `runtime` 不含 `cici.storage`；
- `storage` / `tools` 是叶子（不依赖任何 cici 包）；
- `engine` 不依赖 `providers`（只认端口）；
- `providers` 只从 `engine.ports` 导入。

以后谁在 runtime 里写 `from ..storage import ...`，测试直接红。

### 测试

234 → 239（`tests/test_layers.py` 5 条）。


## [1.3.0] - 2026-12-09

运行时层（`Cici内核v1.3.0审核.md`）：`cici/runtime/` 的 `Runtime` + `Session`。
内核与工具层都不动，234 用例全绿。

### 新增

- **`cici/runtime/session.py`**：`Session` = 一个 JSONL + 一个 `Kernel` + 一条事件队列。
  - `send(text)`：首轮 `run(Task(instruction=text))`；之后「往 JSONL 追加 user 消息 + `resume`」实现多轮，
    `instruction=""` 跳过题面校验。同一会话同时只跑一轮（并发 `send` 直接报错，不排队）。
  - `events()`：阻塞生成器，帧就是内核事件（`type` = `Event.kind`），末尾补一帧 `result` 再收尾。
  - `approve(call_id, ok)`：挂到 `Registry.approval` 上；`requires_approval` 的工具执行前
    发 `approval_request` 事件并阻塞等裁决（超时 = 拒绝）。也可以给 Session 传一个外部 `approval`
    回调（例如前端直接问），有回调就不走事件等待。
  - `cancel()`：`request_stop` + 释放等待中的审批（按拒绝）。
  - `history()`：从 JSONL 重建（磁盘即真相）；`running` / `wait()` / `close()`。
- **`cici/runtime/runtime.py`**：`Runtime` 管一个目录（默认 `runs/`），一个会话一个 JSONL。
  - `create(session_id=None, system=..., budget=..., extra_tools=[...])` / `get(id)` / `list()` / `close()`
  - `get(id)` 从磁盘恢复历史（重启后继续同一个会话）
- **顶层导出**：`from cici import Runtime, Session`。

### 设计取舍

- **不共享事件总线**：每个 `Session` 自己一条队列，前端按会话订阅即可；`Runtime` 只做生命周期。
- **不改内核**：多轮、审批、取消全部靠既有接口（`resume` / `request_stop` / `Registry.approval`）。
- **不做 HTTP/WS**：那是前端的事，`events()` 的输出直接就是 SSE/WS 的帧。

### 测试

224 → 234（`tests/test_runtime.py` 10 条）：单轮事件序列、多轮追加 user、并发 `send` 拒绝、
审批拒绝拦工具、外部审批回调、`cancel` 中断、磁盘恢复、未知会话、自定义工具可见可调。


## [1.2.0] - 2026-12-09

工具抽象层（`Cici内核v1.2.0审核.md`）：`Tool` 协议 + `Registry`，四个内置工具从「写死的 if 链」
变成「注册表里的四个 Tool」。`build()` 行为不变，224 用例全绿。

### 新增

- **`cici/tools/tool.py`**：`Tool(name, description, parameters, run, requires_approval, enabled)`
  与 `Registry`：
  - `register / unregister / enable / get / names / specs(enabled_only)`
  - `dispatch(name, args)`：未知或禁用 → 一句话；非 dict 参数 → 拒绝；工具异常 → 回填字符串；
    非 str 返回值 → JSON 序列化。**永远返回字符串、永远不抛**（与内核契约一致）。
  - `approval` 回调：`requires_approval` 的工具执行前问一句；回调抛异常按拒绝处理；
    没有回调 = 放行（保持 1.1.x 的行为）
- **`cici/tools/builtin.py`**：`builtin_tools(workspace, artifacts_dir, deny=...)` 把
  exec / read_file / write_file / list_dir 包成 4 个 `Tool`（schema 仍来自 `specs.py`）。
  `exec` 标记 `requires_approval=True`，其余不标记。
- **`cici/tools/__init__.py`**：`make_registry(...)` 新入口；`build()` 变成
  `reg.specs(), reg.dispatch` 的薄包装（签名与行为一字未改）。

### 为什么

前端/后端要「列工具、开关工具、加自己的工具」，原来只能改 `cici/tools/__init__.py` 的 if 链。
现在：

```python
reg = make_registry(Path("ws"), approval=ask_user)
reg.register(Tool("nmap", "扫端口", {"type": "object", "properties": {}},
                  run=lambda a: my_nmap(a), requires_approval=True))
reg.enable("write_file", False)
kernel = Kernel(llm, reg.dispatch, tools=reg.specs())
```

### 测试

211 → 224（`tests/tools/test_registry.py` 13 条）：注册/覆盖、启停与 specs、非 str 结果、
异常回填、坏参数、审批拒绝/同意/回调异常/无回调放行、`build()` 仍四工具、与 Kernel 集成。
工具层 fuzz 40 轮、集成 fuzz 30 轮、模块级 fuzz 100×8 全 0。


## [1.1.1] - 2026-12-09

按层拆目录（`Cici内核v1.1.1审核.md`）：`cici/core` 这一个桶 → `engine` / `providers` / `storage`，
旧的 `cici.core` 降级成兼容层。211 用例全绿，五套 fuzz 抽查全 0。

### 重构

| 目录 | 内容 | 行数 |
|---|---|---|
| `cici/engine/` | `kernel`（循环）/ `models`（数据）/ `invariants`（历史护栏）/ `parsing`（宽松解析）/ `usage`（计费字段）/ `dispatch`（工具分派）/ `events` / `ports`（LLM 端口）/ `compress`（默认压缩策略） | 1586 |
| `cici/providers/` | `llm`（OpenAI 兼容 + Mock，实现 `engine.ports.LLM`） | 141 |
| `cici/storage/` | `record`（写入器）/ `journal`（读取重建） | 345 |
| `cici/tools/` | 不变（`specs` / `files` / `shell` / `env` / `output` / `artifacts` + `build()`） | 720 |
| `cici/core/` | **兼容层**：11 个 shim，全部转发到新位置 | 109 |

依赖（无环）：`engine → storage`、`providers → engine.ports`、`tools → （独立）`；
`cici.core` 在兼容层里依赖所有三个包，不在分层内。

### 端口化

`LLM` Protocol 与 `LLMError` 从 `providers/llm.py` 提到 `engine/ports.py`——否则
`engine.kernel` 为了类型/重试要依赖 providers，而 providers 又要 re-export `engine.parsing`，
两边成环。现在：**端口归 engine，适配器归 providers**，单向。

### 兼容

- `cici.core.*` 全部老导入可用（shim 连私有名 `_unit_ids` / `_scan_object` 都转发；
  `cici.core.kernel.Recorder` 这种 monkeypatch 写法也照旧）；
- `cici.compress` 保留为 shim；
- `from cici import Kernel, Task, Budget, Compressor` 不变。

### 文档

- 新增 `README.md`：定位、最小示例（离线可跑）、接真实模型 + 压缩、目录分层、核心概念
  （预算 / 事件 / 压缩 / 续跑）、扩展点、稳定性冻结清单、测试与 fuzz 命令、边界与路线。

### 测试

211 用例全绿。只改了一行：`tests/core/test_regressions.py` 里 `import cici.core.kernel as kmod`
→ `import cici.engine.kernel as kmod`——monkeypatch 必须打在真实实现上，shim 转发的是**值**，
改 shim 的属性不会影响真实模块。


## [1.1.0] - 2026-12-09

新增内置压缩策略（`Cici内核v1.1.0审核.md`）：钩子、护栏、checkpoint、`keep_last_units` 一直在，
但仓库里没有一个能直接用的 `before_call`——每个 driver 都要自己写一遍。211 个测试（内核 161、工具 50）。

### 新增

- **`cici/compress.py`（`Compressor`）**：保留 `system` + 首条 `user` + 最近 K 个单元，
  中段交给摘要模型压成一段 `system` 摘要追加在末尾。摘要失败/空内容 → 退化为「只删不追加」。
  - 用法：`Compressor(summary_llm, keep_last_units=4, trigger_units=12).attach(kernel)`
  - 摘要用量走 `report_external_usage`（来源 `compress`），计入预算
  - 摘要头部带轮次（`[前情摘要 N]`）：否则第二次压缩会产出与上一版**逐字节相同**的 system，
    被 `check_rewrite` 判成「复制旧单元」而整次回滚（fuzz 之外的口径冲突，测试里钉住了）
- **`Kernel.set_before_call(fn)` + 策略的 `trigger_msgs`**：策略可以声明「消息数不超过它时
  一定不需要处理」，内核据此**跳过快照与调用**。热路径实测：接 `Compressor` 的 noop 路径
  **+0.4%**；不做这个跳过是 **+274%**（每步一次整条历史 deepcopy，34µs/步）。

### 性能

| 场景 | 无钩子 | 接 Compressor（noop） | 差 |
|---|---|---|---|
| `Kernel.run` 21 步 ×30（排除构造成本） | 7.01 ms | 7.04 ms | **+0.4%** |

触发压缩时才付摘要请求（一次模型调用）与一次 `deepcopy`，与「上下文涨到爆掉重发整段历史」比是净赚。

### 测试

200 → 211（`tests/test_compress.py` 11 条）：头部/尾部保留、`check_rewrite` 通过、
`keep_last_units` 位置对齐、摘要失败退化 prune、用量回报、超长截断、真内核 30 步压缩 + 记录重建、
连续两次压缩合法（轮次头）、大工具输出不撑爆摘要请求。


## [1.0.2] - 2026-12-09

模块级 fuzz（`Cici内核v1.0.1审核.md`）：新增 `scripts/fuzz_modules.py`，1000 轮 × 8 组直接撞
core / tools 的纯函数面，撞出 4 条输入边界漏洞。200 用例全绿，端到端 fuzz 全 0。

### 修复（P1）

- **`extract_usage` 遇到脏 usage 会崩**：`prompt_tokens_details` 不是 dict（网关回了数字/字符串）
  → `AttributeError`；字段值是 dict/字符串 → `int()` 抛 `TypeError`；负值原样进预算。
  现在统一 `_as_int`（挤不出整数按 0）与 `_dict_of`（非 dict 当空），并把 prompt / completion /
  reasoning clamp 到非负。
- **`sanitize` 放过非法 role 与坏 `function`**：`role` 为 `42`/`None` 时原样进历史（下次请求 400）；
  `tool_calls[].function` 是字符串时 `.get` 炸。现在 role 走白名单（非法 → `assistant`），
  `function` 非 dict 当空、`tool_calls` 非 list / 元素非 dict 一律丢弃。
- **`heal_orphan_tool_calls` 与 `verify_pairing` 对「缺失 id」的口径不一致**：heal 用空串补哨兵，
  verify 用 `?下标` 兜底，于是坏历史（provider 没给 id）heal 完仍然不自洽，resume 后永远报错。
  现在 heal 给缺失 id 分配稳定 id 并**写回 assistant**，两边对得上。

### 修复（P2）

- **`check_rewrite` 的 `keep_last_units` 只比字节**：old 尾部有两个内容相同的单元时，
  「删掉最近那个、留下更早的副本」能通过检查——最近 K 个并没有真的保留。
  新增 `_match_positions` 返回匹配位置，要求 kept 的尾部**落在最后 K 个位置**上
  （`_is_subsequence` 仍保留为它的布尔包装）。

### fuzz

`scripts/fuzz_modules.py` 八组：`invariants`（heal 幂等 / verify 自洽 / check_rewrite 的
允许与拒绝）、`parsing`（任意文本 → 三个函数不崩且形状合法）、`usage`（任意 usage → clamp）、
`journal`（坏行重建）、`env`（密钥不外传）、`output`（任意字节 → render 有界可序列化）、
`dispatch`（任意工具名/参数 → 永远 str）、`artifacts`（连续落盘不覆盖）。

- 1000 轮 × 8 组 = 8000 次断言 → **0 失败**
- 端到端回归：`fuzz_cici` 200、`fuzz_cici_deep` 300、`fuzz_http` 120、
  `fuzz_integration` 100、`fuzz_tools` 100 → 全 0

### 测试

200 用例全绿（`tests/` 未改；模块级 fuzz 的断言在 `scripts/fuzz_modules.py` 里）。


## [1.0.1] - 2026-12-09

工具层模块化（`Cici工具层v1.0.0审核.md`）：`cici/tools/__init__.py` 180 行 → 7 个文件各管一件事。
接口不变（`build` / `SPECS` / `TOOL_NAMES` / 四个工具名），200 用例全绿，基准持平。

### 重构（不碰热路径）

| 文件 | 行数 | 职责 |
|---|---|---|
| `__init__.py` | 87 | 装配：`build()` + `dispatch()` |
| `specs.py` | 76 | 四个工具的 OpenAI schema（纯数据） |
| `files.py` | 180 | `read_file` / `write_file` / `list_dir`（含路径边界） |
| `shell.py` | 143 | `exec`：进程组、超时、溢出即杀 |
| `env.py` | 49 | 子进程环境白名单（从 `output.py` 搬出） |
| `output.py` | 132 | 输出截断 / hexdump / 落盘提示（`clean_env` 保留 re-export） |
| `artifacts.py` | 53 | 超限输出落盘（`ArtifactSink`，从 `build` 的闭包里提出） |

### 性能账（同机、3 轮取最小）

| 热路径 | 1.0.0 | 1.0.1 | 变化 |
|---|---|---|---|
| `dispatch read_file` ×500 | 32.50 ms | 31.07 ms | -4.4% |
| `dispatch list_dir` ×500 | 219.10 ms | 218.75 ms | -0.2% |
| `dispatch exec(true)` ×100 | 157.51 ms | 156.75 ms | -0.5% |
| `render 20KB` ×2000 | 20.29 ms | 20.50 ms | +1.0% |
| `clean_env` ×5000 | 19.41 ms | 19.18 ms | -1.2% |

差异全在噪声内；新增的 `ArtifactSink` 只在**输出超限落盘**时被调用，不在常规路径上。

### 刻意不做

- **不把 `dispatch` 的 if 链换成注册表**：dict 查找不比字符串比较快，且会让「未知工具」
  这个默认分支变隐式——现在它是一行 `return render(...未知工具...)`，一眼看得见。
- **不拆 `files.py` 的 `resolve()`**：三个文件工具共用同一套路径边界（越界 / deny 名单），
  拆出去只是多一处 import，边界反而更难一眼看全。
- **不再给 `output.py` 加分层**：它是纯函数集合（`is_binary` / `hexdump` / `render`），
  没有状态可拆。


## [1.0.0] - 2026-12-09

**版本线重置：0.5.11 → 1.0.0。这是第一个接口冻结的稳定版，代码零改动。**

200 个测试与五套 fuzz 与 0.5.11 完全一致；`git diff 0.5.11 1.0.0` 只含版本号与文档。

### 冻结的契约（破坏任何一条 → MAJOR +1）

- `Kernel(...)` 构造参数（含 `recorder_factory`、`keep_last_units`、`strict_resume`）
- `Task` 字段（`instruction` / `workspace` / `success` / `budget` / `resume_from` / `judge_history`）
- `Budget` 字段（`steps` / `tokens` / `seconds` / `cost` / `price_*` / `meter_blind_*`）
- `Result` 字段与 `reason` 枚举（`answer` / `success` / `steps` / `budget` / `interrupted` / `fatal`）
- `dispatch(name, args) -> str` 与 `tools=[{"type": "function", "function": {...}}]` schema
- 事件 `kind` 与携带字段（含 `llm_truncated`、`record_error`、`compacted.how`）
- JSONL v1 行格式（`v` / `run_id` / `model` / `epoch` / `seq` / `step` / `t` / `kind` / `data`）
- 压缩钩子契约：`check_rewrite` 的允许集合（noop / prune / append / prune+append）与拒绝条件
- 工具层 `build(workspace, artifacts_dir, deny=...)` 与四个工具的入参

### 为什么现在到 1.0.0

`0.5.11` 已经覆盖了一个内核该有的全部运转面（循环 / 压缩 / 预算 / 记录 / 续跑 / 分发 / 观测），
六轮审核 + fuzz（24 条真 bug + 6 条债）之后没有未修的已知缺陷；200 用例 + 五套 fuzz 全绿；
模块按职责分离、依赖单向无环、热路径基准有数字。再往下改只会在这些契约里打转，
所以把版本线提到 1.0.0，用「不破坏契约」来约束后续改动。

### 兼容

- 从 0.5.x 升到 1.0.0：**无需改代码**。JSONL v1 可直接续跑。
- 0.5.x 的审核报告与补丁全部保留在 `../` 下，作为历史。


## [0.5.11] - 2026-12-09

模块化收尾（`Cici内核v0.5.10审核.md`）：把上一轮体检出的边界问题清掉，并立一条「不拿性能换结构」的红线。
200 个测试（内核 150、工具 50），基准与 0.5.10 持平。

### 重构（不碰热路径）

- **删掉重复的 `LLM` Protocol**：`kernel.py` 与 `llm.py` 各定义了一份，现在内核直接用 `llm.LLM`。
- **私有符号不再跨模块**：`_deadline` 搬回 `kernel.py`（只有它用）；`journal` 的 `_meta_of` /
  `_check_version` 转公开名（`meta_of` / `check_version`）；`kernel` 不再为兼容而 re-export
  `_is_subsequence` / `_unit_ids` / `_unit_sig` / `_unit_shape_error`。体检脚本「跨模块引用私有符号」从 7 处 → **0**。
- **每个模块都有显式 `__all__`**（events / models / usage / parsing / invariants / dispatch /
  journal / record / llm / kernel），公共面不再靠「没下划线就算公开」猜。
- **`demo.py` 移出 `cici/core/`**：`python3 -m cici.demo` 不变，但示例不再算内核的一部分。
- **存储端口可注入**：`Kernel(..., recorder_factory=...)`，默认仍是 JSONL `Recorder`。
  工厂只在 `resume` 调一次，**不在任何热路径上**——这是本次唯一新增的抽象，成本是一次函数调用。

### 性能账（同机、三次取最小）

| 热路径 | 0.5.10 | 0.5.11 | 变化 |
|---|---|---|---|
| `Kernel.run` 21 步 ×30 | 7.61 ms | 7.63 ms | +0.3% |
| `Recorder.append` ×2000（含锁 + stat） | 18.26 ms | 18.23 ms | -0.2% |
| `check_rewrite` ×200（200 单元历史） | 159.44 ms | 160.00 ms | +0.4% |
| `parse_text_calls` ×2000 | 10.29 ms | 10.40 ms | +1.1% |
| `units_of` ×2000（200 单元） | 118.05 ms | 117.46 ms | -0.5% |

两版交替跑 10 轮取最小值（`_bench` 见审核报告）。差异在测量噪声内。

### 性能坑（本轮真的踩到并修掉）

注入点第一版用 `lambda p: Recorder(p, model=self.llm.model)`——lambda 捕获 `self`，
造出 `Kernel ↔ 闭包` 引用环，大量构造/丢弃 Kernel 时只能等 GC：
`Kernel.run` 基准从 7.6 ms 涨到 8.5 ms（**+12.7%**，交替 10 轮复现，不是噪声）。
改成 `functools.partial(Recorder, model=...)`（只捕获字符串）后回到 +0.3%。
这就是「不拿性能换结构」的具体样子：**注入可以，别在构造期造引用环**。

### 性能红线（写进 `KERNEL.md`）

模块化的切法只允许落在两类位置：

1. **非热路径**：CLI、驱动、记录重建、示例、类型与 `__all__`；
2. **一次性开销**：构造/`resume`/进程启动时的工厂、协议、导入。

禁止：在「每步 / 每次工具调用 / 每个 token」路径上增加间接层、数据转换或校验。
`run_tail` 的深拷贝、`check_rewrite` 的内容指纹、`Recorder` 的锁与 `stat` 都是有意的护栏
（换正确性），但**不再往上叠模块化带来的额外成本**。


## [0.5.10] - 2026-12-09

内核模块化收尾（`Cici内核v0.5.9审核.md`）：把 `kernel.py` 之外的三块混装也拆开，
并清掉一个从 0.5.6 起就存在的重复定义。200 个测试（内核 150、工具 50）。

### 重构（不影响对外契约）

| 模块 | 行数 | 职责 |
|---|---|---|
| `parsing.py` | 229 | 宽松解析：`loose_json` / `parse_text_calls` / `tool_calls_of` / `sanitize` |
| `usage.py` | 73 | `extract_usage` + 字段候选表 |
| `llm.py` | 166 | `OpenAILLM` / `MockLLM` / `LLMError` / `call` / `answer`（只发请求） |
| `journal.py` | 120 | 读取与重建：坏行跳过、`run_id` 过滤、checkpoint 起算 |
| `record.py` | 214 | 只追加的 `Recorder`（seq 同步 + 跨进程锁） |
| `dispatch.py` | 48 | `as_tool_call` / `sentinel` / `dispatch_tool`（工具异常回填） |
| `models.py` | 116 | 数据类 + `estimate_step_cost` 纯函数 |
| `kernel.py` | 575 | `Kernel`：循环 + 压缩钩子 + 重试 + 分派调用 + 收尾 |

依赖单向无环：`kernel → {dispatch, events, invariants, llm, models, parsing, record, usage}`，
`llm → {parsing, usage}`，`record → journal`，`dispatch → invariants`。
`llm.py` / `record.py` / `kernel.py` 全部保留旧名字的 re-export，老导入路径照常可用。

### 修复

- **0.5.6 起 `_FAKE_CALL` 有重复定义**：那次修嵌套参数时保留了旧的
  `(\{.*?\})\s*\}`（40 行）并新增了 lookahead 版（47 行），后者生效、前者是死代码。
  本轮按名字抽取模块时拿到死的那份，导致 `{"name":"x","arguments":{"a":{"b":1}}}` 的
  arguments 又变空（工具不执行、模型死循环）。已删除死定义，只留 lookahead + `_scan_object`。
  教训：同一模块里同名定义会让「按名字搬代码」这类重构静默取错。

### 测试

200 用例全绿（未变），五套 fuzz 抽查：深 300 / 常规 100 / HTTP 60 / 集成 40 / 工具 40 全 0。


## [0.5.9] - 2026-12-09

内核 v0.5.8 复审（`Cici内核v0.5.8审核.md`）：清掉最后一批已知问题，并按职责拆分内核模块。
200 个测试（内核 150、工具 50）。

### 重构（不影响对外契约）

- **内核拆成三个文件**：`kernel.py` 800+ 行 → `models.py`（`Budget`/`Task`/`Result`，98 行）+
  `invariants.py`（配对 / 单元切分 / 压缩改写校验，228 行）+ `kernel.py`（只剩循环与钩子，601 行）。
  `kernel.py` 保留全部旧名字的 re-export，`from cici.core.kernel import check_rewrite, units_of`
  这类老写法照常可用；`cici/core/__init__.py` 改为从各自模块直接导入。

### 修复（P1）

- **N5 压缩器追加的消息不校验形状**：`{"content": "摘要"}`（缺 `role`）能通过 `check_rewrite`
  （内容指纹是新的），但进历史后真 provider 直接 400；`role=tool` 缺 `tool_call_id`、
  `assistant` 既无 `content` 也无 `tool_calls` 同理。现在追加单元逐条校验 role 白名单与必需字段。
- **N6 坏历史 `tool_calls` 不是 list 时崩**：手工改过 / 旧版本 / 外部工具生成的 JSONL 里
  `"tool_calls": {}` → `heal_orphan_tool_calls` 与 `verify_pairing` 遍历 dict 的 key 后 `.get` 炸
  `AttributeError`，resume 直接失败。现在 heal / units / `_unit_ids` / `sanitize` / `tool_calls_of`
  一律 `isinstance(..., list)` 防御，`verify_pairing` 明确报「不是 list」。

### 修复（P2）

- **N1 `Recorder` 多进程写同一文件时 `seq` 撞号**：0.5.8 只做了「写前比对文件大小」，两个进程
  同时写仍可能拿到同一水位。现在加跨进程锁（POSIX `flock` / Windows `msvcrt.locking`，
  锁文件 `<日志>.lock`），拿不到锁就退化为无锁（不因环境差异把记录写死）。
  3 个进程并行各写 15 条 → `seq = 1..45` 唯一。
- **N3 判据视图不落盘**：`judge_history=True` 时压缩会把 `run_tail` 一起写进 checkpoint，
  `load_state` 返回 `run_tail`，续跑时判据以快照为准——精确等于中断那一刻（含已被 prune 掉的
  早期证据），而不是拿当前历史重算。默认（`judge_history=False`）不写，避免 JSONL 体积翻倍。
- **N7 记录失败会带走整个 run**：`Kernel.close()` 之后再跑、磁盘满、只读挂载都会让
  `Recorder.append` 抛 `ValueError`/`OSError`，原来直接穿透 `run()`。现在 `_record` 捕获并
  发 `record_error` 事件（记录尽力而为，题要做完）。

### 结论（不修）

- **N2 深分页**：实测 15 MB / 18 万行文件从第 17.9 万行读 = **7.9 ms**，`read_file` 的上限本来就是
  20 MB。这条从「已知问题」降级为「已测量，不构成问题」，不做索引优化（会引入缓存失效复杂度）。

### 测试

内核 139 → 150（`tests/core/test_round6.py` 11 条）：3 进程并行写 seq 连续、`run_tail` 落盘与
续跑恢复、三种非法追加被拒（合法摘要仍过）、坏历史不崩、close 后 run 只发 `record_error`。


## [0.5.8] - 2026-12-09

把前四轮报告里挂着的「已知问题」清掉（`Cici内核v0.5.7审核.md`）。189 个测试（内核 139、工具 50）。

### 修复（P2）

- **M1 `Recorder` 无文件锁时 `seq` 撞号**：两个实例续写同一 JSONL，各自从文件里扫到同一个水位，
  于是写出两条 `seq=1`——`_rebuild` 的 `seq > ckpt_seq` 过滤会因此丢消息。
  现在每次写前比对文件大小：被别的实例追加过，就从文件尾部重取权威 `seq`（只看尾部 1 MB，
  超大行被窗口切开时全量兜底）。代价是每次写多一次 `stat`。
- **M2 `resume` 后判据看不见上一段 run 的 flag**：`run_tail` 的语义是「本次 run 新增」，
  中断续跑后「上一次已经拿到的证据」不进判据（`reason=answer`）。
  新增 `Task.judge_history`（默认 `False`，行为与 0.5.7 一致）：开启后 `run_tail` 以整段历史为种子。
  注意开启后判据会看到 `system` / 首条 `user`，system prompt 里不能写 `flag` 字样。
- **M3 缺 usage 的成本估算只用历史均值**：上下文单调变长，均值永远追不上，`meter_blind_ratio`
  的止损因此偏晚。改为与**上一步实际成本**取大（上一步是更好的下界）。
- **M4 设了 cost 预算但价格为 0 时静默失效**：`charge()` 恒 0、`meter_blind_ratio` 永不触发，
  用户以为 `--budget 2` 在管事。run 开头发一条 `budget` 事件（`step=0` + `note`）明说。

### 修复（nit）

- **M5 `_iter_lines` 手写跳过**改为 `itertools.islice`（仍要顺序扫过前 N 行——文件迭代器没有
  按行号 seek 的接口，但 C 层跳过比 Python 循环快）。

### 文档

- `KERNEL.md`：版本 0.4.3 → 0.5.8，补 24 条修复摘要、两个视图的对象解绑、`judge_history`、
  `llm_truncated` 事件、`Recorder` 并发与 `run_id` 过滤。
- `TOOLS.md`：版本 0.5.0 → 0.5.8，测试数 21 → 50。

### 测试

内核 131 → 139（`tests/core/test_round5.py` 8 条）：两个 writer 交替写 seq 连续、
外部追加后重新对齐、`judge_history` 开关两种行为、首次 run 默认视图不变、
缺 usage 估算取下界、零价格告警（有价格时不告警）。


## [0.5.7] - 2026-12-09

内核 v0.5.6 HTTP 层 / 集成 fuzz（`Cici内核v0.5.6审核.md`）。HTTP fuzz 200 次 0 逃逸、
集成 100 轮 0 失败、深 fuzz 500 + 常规 200 + 工具层 100 全绿；181 个测试（内核 131、工具 50）。

### 修复（P1）

- **K21 `OpenAILLM` 的 HTTP 层五类逃逸**：网关一旦不老实，异常就绕过 `LLMError` 直接
  打穿内核——而「模型异常退避重试后降级」完全建立在 `LLMError` 上。
  - 响应不是 UTF-8（`gzip` 压缩体也算）→ `UnicodeDecodeError`
  - 顶层是 `null` / 数组 / 字符串 → `TypeError`（原来只捕获 `KeyError`/`IndexError`）
  - `choices[0].message` 是 `null` / 字符串 → `TypeError`（`msg["_usage"] = ...`）
  - `Content-Length` 没读满、连接中途断开 → `http.client.IncompleteRead`（不是 `URLError`）

  现在：网络层统一宽捕获 → `LLMError`；`Content-Encoding: gzip` 主动解压（有些网关不看
  请求头就压）；JSON 顶层与 `choices` / `message` 逐层校验。fuzz_http 在 v0.5.6 上
  150 次撞出 **58 次逃逸**，修完 200 次 0 次。
- **K22 `HTTPError` 不 close**：每次 4xx/5xx 都泄漏一个带 socket 的 response 对象
  （`ResourceWarning: Implicitly cleaning up <HTTPError ...>`）。大量 429 重试时会攒着
  等 GC。`read()` 后 `close()`。

### 修复（P2）

- **K23 `usage` 不是 dict 时内核崩**：`chat()` 原样透出 `usage: []`，内核
  `extract_usage` 里 `raw.get` 炸 `AttributeError`。两处都防御：`chat` 归一成 `{}`，
  `extract_usage` 非 dict 也当空。
- **K24 `finish_reason == "length"` 完全不可见**：provider 因输出上限截断时，`answer`
  是半句、判据失败也没痕迹。`chat()` 带出 `_finish_reason`，内核新事件 `llm_truncated`
  （同时进 JSONL）。只留证据不自动重试——重试会把已花的 token 再花一遍，是否重来交给 driver。

### fuzz

- `scripts/fuzz_http.py`：本地假网关随机回 26 种响应（正常 / 缺 usage / usage 是数组 /
  message 是字符串或 null / 顶层 null、数组、字符串 / HTML / 非 UTF-8 / gzip 声明或不声明 /
  Content-Length 不符 / 中途断开 / 5MB padding / 400、401、404、429、500、502 / 慢响应）。
  只有一条不变量：`chat()` 要么返回 dict，要么抛 `LLMError`。
- `scripts/fuzz_integration.py`：真 `build()` 的 specs/dispatch 接进真 Kernel，
  模型随机调用 `exec/read_file/write_file/list_dir`（含 `.env`、`.ssh/id_rsa`、`../`、
  `/etc/passwd`、3MB 文件、二进制）。断言：不崩、配对自洽、单条 tool 消息 ≤ 14k 字符、
  deny 名单不泄漏、工作区外不被改、记录可重建、artifact 不覆盖。

### 测试

内核 119 → 131（`test_http_robustness.py` 8 条、`test_fuzz_round3.py` 4 条）。


## [0.5.6] - 2026-12-09

内核 v0.5.5 深 fuzz 轮（`Cici内核v0.5.5审核.md`）。深 fuzz 500 种子 + 常规 200 + 工具层 100 轮全绿；
169 个测试（内核 119、工具 50）。

### 修复（P1）

- **K17 日志尾部半截 UTF-8 让整份记录永久读不了**：`read_events` 用严格 UTF-8 解码，
  进程在写中文消息中途被杀 / 磁盘写坏一个字节，`load_state` 和 `resume` 就抛
  `UnicodeDecodeError`（不是 `FormatError`，调用方接不住）。改为 `errors="replace"`，
  坏行按 JSON 解析失败跳过——一个坏字节只丢一行，不丢整份日志。
- **K18 `_rebuild` 不校验 `run_id`，拼接日志会把别人的消息拼进历史**：日志被 `cat` 拼接、
  或被外部工具插入一行 `{"kind":"message",...}`，重建时会被当成自己的消息 →
  配对直接坏掉（fuzz 里表现为「重建比内存多一条」+ resume 后 `verify_pairing` 报错）。
  现在只收权威 `run_id` 的行（无 `run_id` 的老格式不过滤）。

### 修复（P2）

- **K19 `tools` 里 `function` 不是 dict 时构造期崩**：`(t.get("function") or {}).get(...)`
  对字符串炸 `AttributeError`。`tool_names` 改为逐项类型检查（这是外部组装的数据，
  一个手抖的 schema 不该让 `Kernel(...)` 起不来）。
- **K20 run 前 / run 之间 `report_external_usage` 的钱被丢掉**：`run()` 开头清空
  `_pending_usage`，策略在 run 之前花的钱不计入预算（`--budget 2` 变假预算）。
  改为不清空：每步只 pop 自己消费的，剩下的留给下一步 / 下一次 run。

### fuzz

新增 `scripts/fuzz_cici_deep.py`（六维加深）：畸形 `tools`、随机
`keep_last_units` / `max_calls_per_step` / `stagnation_window`、软停注入（`tool_start` 后
`request_stop`）、策略内 `report_external_usage`、resume 链（最多两次）、日志损坏注入
（半截行 / 非 UTF-8 / 外部 message 行）。

- v0.5.5 上 300 种子 → 21 条失败（K17/K18 为主）
- 修完 500 种子 + 常规 200 种子 + 工具层 100 轮 → **0 条**

### 测试

内核 112 → 119（`tests/core/test_fuzz_round2.py` 7 条）。


## [0.5.5] - 2026-12-09

内核 v0.5.4 审核 + fuzz（`Cici内核v0.5.4审核.md`）。200 个随机种子 + 工具层 100 轮 × 20 操作全绿；
162 个测试（内核 112、工具 50）。

### 修复（P0）

- **K9 哨兵落盘顺序与内存相反**：`heal_orphan_tool_calls` 的 `added` 是「插入顺序」（倒着插的），
  调用方拿它落盘 / 进判据视图，于是 JSONL 重建出来的两条哨兵与内存里正好反过来——
  「JSONL 即真相」被破坏，resume 后模型看到的历史与中断前不一致。
  fuzz seed 1028 / 1040 复现（`load_state` 重建 7 条，第 5、6 条互换）。
  现在按最终历史顺序返回。

### 修复（P1）

- **K10 `check_rewrite` 接受「重排 / 复制旧单元」**：带 `tool_call id` 的搬运会被旧 id 检查拦住，
  但纯文本消息（assistant 的叙述、user 的补充）可以随意挪到末尾或贴一份副本——
  前者破坏「历史永不重排」，后者让同一条内容在上下文里出现两遍。
  现在追加单元的内容指纹必须与旧单元全不相同（fuzz seed 1044）。
  注：`test_keep_last_units_compatible_with_prune_summary` 原来的 `compact` 在短历史时
  会重复头部单元、恰好依赖这个漏洞；已加长度门槛，测试意图（keep_last + prune+append）不变。
- **K11 `Budget(steps=None)` 抛 `TypeError` 逃出 `run()`**：`range(1, None + 1)`。
  fuzz 100 次里命中 15 次，是最高频的逃逸面。现在 `steps` 统一 `int()` 归一，
  非法值按 0 步处理（返回 `reason="steps"`）。
- **K12 provider 返回分段 content（list）时崩**：`sanitize` 原样保留 list，
  `tool_calls_of` → `parse_text_calls` → `_is_pure_call` 里 `content.strip()` 炸
  （`AttributeError: 'list' object has no attribute 'strip'`，fuzz seed 1009）。
  非 str content 不再当文本解析。

### 修复（P2）

- **K13 `resume` 空日志抛 `ValueError`**：其它错误都返回 `Result(reason="fatal")`，这条却是异常。
  现在统一。
- **K14 `request_stop` 跨 run 残留**：`_stop` 只在 `request_stop` 里置 True，从不清除；
  同一个 Kernel 实例复用（多题连跑 / 软停后改预算再跑）时，第二次 run 被上一次的标志秒杀。
  改为在 `_finish`（所有退出路径的统一出口）复位。
- **K15 多行 `Action:` 的第一条参数被后面的 Action 吞掉**：`tail = content[m.end():]`
  一路取到正文末尾，`loose_json` 取「第一个 `{` 到最后一个 `}`」→ 必然解析失败，
  第一步工具永久不执行。现在 tail 截止到下一行 `Action:`。
- **K16 记录含不可序列化字段时 run 崩**：策略往消息里塞 `datetime` / `Path` 之类，
  `Recorder.append` 的 `json.dumps` 抛 `TypeError` 直接带走整个 run。
  写入加 `default=str` 兜底（不变量 4：任何时刻 messages 可序列化）。

### fuzz

- `fuzz_cici.py`：100 / 200 个随机种子，随机 provider 行为（缺 usage、畸形 tool_calls、
  文本伪调用、400/500、list content）、随机 `before_call`（noop/prune/append/原地改/移动/重复/脏返回）、
  随机 dispatch（异常/非 str/bytes）、随机预算（含 None/0/负）、随机 recorder 与 resume。
  每次断言 9 条不变量（不逃逸、配对自洽、可序列化、发给 provider 的历史自洽、
  不含被改写内容、记录可重建、steps 不越预算）。
  v0.5.4 上跑出 27 条失败 → v0.5.5 上 200 个种子 **0 条**。
- `fuzz_tools.py`：100 轮 × 20 操作，随机工作区（敏感文件、符号链接、二进制、3MB 文件）+
  随机路径（`../`、绝对路径、`.ENV`、`credentials`、超长名）。断言不抛异常、返回 str、
  可序列化、敏感内容不泄漏、越界写不动外部文件。v0.5.4 上 3 条（修完检测误报）→ 0 条。

### 测试

内核 100 → 112（`tests/core/test_fuzz_findings.py` 12 条）。


## [0.5.4] - 2026-12-09

内核 v0.5.3 审核（`Cici内核v0.5.3审核.md`）的 K1–K6 + T1–T4 + N1。150 个测试全绿（内核 100、工具 50）。

### 修复（P0）

- **K1 压缩器原地改历史会污染判据视图**：`run()` 把同一条消息的 dict 同时塞进 `msgs` 与
  `run_tail`。`before_call` 原地改内容时 `msgs` 会按快照回滚，`run_tail` 却保留改动——
  早期拿到的 flag 被抹掉后判据再也看不见，正是 0.4.0 要防的「赢的题报成没赢」。
  `run_tail` 改为存深拷贝，两个视图从对象层面解绑。
- **K2 `before_call` 返回脏数据会让内核崩**：返回 `["不是消息"]`（非 dict 元素）时 `check_rewrite`
  抛 `AttributeError` 逃出 `run()`，违反「异常不逃逸」。现在先校验元素类型，违约即拒收并留痕。

### 修复（P1）

- **K3 伪调用 `{"name":..,"arguments":{..}}` 的嵌套参数被截断**：`_FAKE_CALL` 用非贪婪
  `\{.*?\}`，`{"a":{"b":1}}` 在第一个 `}` 处断开 → 参数解析失败、工具永不执行、模型反复重试。
  改为括号平衡扫描（`_scan_object`，带字符串转义感知）。
- **K4 `exec` 超时只杀外层 sh**：`sh -c "sleep 43"` 的子进程成孤儿、继续攥着 stdout 管道，
  reader 线程永久阻塞——一次超时泄漏一个线程 + 一个进程。POSIX 下 `start_new_session=True`
  + `killpg`，Windows 下 `taskkill /T`，超时与溢出两条分支都走 `_kill_tree`。
- **K5 重试不区分 400、也不看 `budget.seconds`**：400 参数错重试 4 次白等；一次 180s 超时 ×4
  重试 = 12 分钟，早越过秒预算。`LLMError` 带 `retryable`（4xx 只有 408/409/425/429 重试），
  重试循环内部检查截止时刻。
- **K6 provider 不给 id 时 `call_0` 跨消息重名**：同一对话里 `tool_call_id` 必须唯一，
  否则配对靠碰运气。`sanitize(msg, salt=...)`，内核每步带递增号。

### 修复（P2 / nit）

- **T1 `clean_env` 在 Windows 上丢 `SystemRoot` / `COMSPEC` / `PATHEXT` / `APPDATA`**：
  缺 `SystemRoot` 时 `cmd.exe` 展不开 `%SystemRoot%\system32`，系统命令全部找不到；
  缺 `APPDATA`/`LOCALAPPDATA` 时 pip/pytest/git 读不到用户级配置。白名单补齐，
  密钥标记剔除照旧（新增用例验证 `AWS_ACCESS_KEY_ID` 等仍被拦）。
- **T2 `Recorder` 向更高格式版本的文件追加**：本来只是「读不了」的文件被写成「永远读不了」。
  `__init__` 里先 `_check_version`，直接抛 `FormatError`。
- **T3 `read_file` 空段落分支第二次全量扫文件且不关 fd**（`ResourceWarning`）：改为 `with` 一次读完。
- **T4 两个 `build()` 绑同一 `artifacts_dir` 会互相覆盖**：序号在内存里，各自从 1 起跑。
  落地前探盘续号。
- **N1 文档**：`_track_repeat` docstring 残句（「时窗口装不下……」）补全——原句断了，代码行为是对的。
- 文档：`KERNEL.md` / `TOOLS.md` 头部版本号仍写 0.4.3 / 0.5.0，与 `__version__` 脱节（未改，留给下次整理）。

### 测试

内核 89 → 100（`tests/core/test_audit_v053.py` 11 条），工具 44 → 50
（`tests/tools/test_tools_audit_v053.py` 6 条）：判据视图与 msgs 对象解绑、原地改写不污染判据、
策略违约不逃逸、嵌套参数能真的分派、400 不重试 / 503 仍重试 / 重试不越过秒预算、
缺 id 时 id 唯一且配对自洽、高版本记录拒绝追加、超时与溢出后无残留子进程、
Windows 核心变量保留而密钥仍剔除、空段落无 fd 泄漏、artifact 不覆盖。

### 已知问题（未改，需决策）

- **`resume` 后判据看不见上一段 run 的历史**：`run_tail` 只装本次 run 新增的消息，
  中断续跑后「上一次已经拿到的 flag」不会进判据（`reason=answer`）。是否让 `run_tail`
  以历史为初始种子属于对外语义变更（`Task.success` 会开始看到 system/user），留给下一次决定。

## [0.5.3] - 2026-12-08

工具层 v0.5.1 审核（`Cici工具层v0.5.1审核.md`）的 N1–N4，全部为 nit。133 个测试全绿。

### 修复
- **N2 拒绝清单大小写敏感**：`fnmatch` 在 Linux 上区分大小写，`.ENV/`、`Credentials/`
  能绕过 `.env`/`credentials`。现在路径段与 pattern 都转小写再比。
- **N3 `except ValueError: parts = ()` 是静默绕过**：该分支只有在「p 不在 workspace 下」
  才触发，而上一行已挡掉；一旦上游重构漏过，deny 会静默失效而不是报错。
  去掉 try/except，让异常冒出来。
- **N4 默认拦 `secrets` 误伤题目**：从 `DEFAULT_DENY` 移除泛词 `secrets`——
  「找出藏在 secrets 里的密码」这类题默认就能做；要挡就用
  `build(deny=DEFAULT_DENY + ("secrets",))` 显式加。
- **写文件无大小上限**：`write_file` 加 20 MB 上限（原来模型可以让它写 200 MB 占盘）。

### 不变
- **N1 `list_dir(".")` 能看到 deny 目录名**：这是 metadata 边界，不是数据泄漏
  （看得见 `.aws/` 但读不出凭证）。不加过滤，文档记一句。

### 测试
工具层 42 → 44，新增：`test_deny_is_case_insensitive`（`.ENV`、`Credentials`）、
`test_write_file_size_cap`；`secrets` 那条改为「默认放行、显式 deny 才拦」。

## [0.5.2] - 2026-12-08

工具层 v0.5.0 审核（`Cici工具层v0.5.0审核.md`）的 N-A…N-E。131 个测试全绿（工具层 33 → 42）。

### 修复（P0）

- **N-A 拒绝清单只匹配 basename**：`.env/creds.txt`、`.aws/credentials`、`secrets/db.txt`
  全部绕过——因为 `resolve()` 只判 `p.name` 且带 `p.is_file()` 前提，目录型密钥包整块漏。
  现在按**路径段**逐段匹配，目录也拦；`DEFAULT_DENY` 补上 `.ssh` / `.aws` / `.docker` /
  `.kube` / `.gnupg` / `secrets` / `credentials`。

### 修复（P1）

- **N-B artifacts 在 workspace 外时提示是死链**：`_dump` 原来拼 `out/0001-exec.txt`，
  但 `read_file` 是相对 workspace 解析 → 模型点击不到。现在改为
  `"/abs/path/out/0001-exec.txt（工作区外，用 exec: cat 读取）"` —— 给可达的读法，不撒谎。
- **N-C `build(env_passthrough=...)` 是 dead 参数**：签名收了、函数体没用。
  直接删掉，只保留 `CICI_ENV_PASSTHROUGH=1` 一个入口（两个开关更容易搞混）。
- **N-D `build(deny=...)` 只对 write_file 生效**：read_file / list_dir 硬编码
  `DEFAULT_DENY`。现在 dispatch 三个文件工具都传 `deny`。

### 修复（nit）

- **N-E `_next_seq` 的 `^(\d{4})-`** 到 10000 号后不匹配 → 会覆盖旧 artifact。
  改成 `^(\d+)-`。

### 文档

- `REPORT.md` §2.3 测试分解按实际数修正（compaction 18、tools 42，总数 131；
  删掉不存在的「parsing 2」行）；`.env` 说明补一句「只存在本地工作树、不打进分发包」。

### 测试

工具层 33 → 42，新增 9 条：目录型密钥（`.env/`、`.aws/credentials`、`secrets/`）、
`list_dir(".env")` 也拒、正常路径不受影响、`build(deny=())` 真能放开、
内部 artifact 能 read_file 读回、外部 artifact 提示含 `exec: cat`、序号超过 9999 仍续号。

## [0.5.1] - 2026-12-08

工具层审核（`Cici工具层分析报告.md`）的 T1–T11。122 个测试全绿（工具层 21 → 33）。

### 修复（P0）

- **T1 输出溢出没有立即 kill**：reader 只 `set` 标志就返回，子进程阻塞在写管道上，
  主线程 `wait(timeout)` 等满整个 timeout——`yes` 实测 30 秒空转，
  一次就把 `budget.seconds` 吃光，进而让 deepseek 的 5 分钟缓存 TTL 过期、前缀红利率掉没。
  现在 reader 超限立即 `proc.kill()`，`yes | head -c 5M` 实测 < 1 秒返回。
- **T2 环境变量黑名单漏网**：`AWS_ACCESS_KEY_ID` / `DATABASE_URL` / `SSH_PRIVATE_KEY_DATA`
  都不含 `API_KEY`/`TOKEN`/`SECRET`，原样进了模型上下文。
  改为**白名单**（只传 PATH/HOME/LANG/PYTHON*/*_PROXY 等），黑名单只作兜底；
  调试需要时 `CICI_ENV_PASSTHROUGH=1`。
- **T3 `.env` 能被 `read_file` 直读**：`clean_env` 只管子进程环境，管不到磁盘文件。
  `resolve()` 增加默认拒绝名单：`.env` / `.env.*` / `id_rsa*` / `*.pem` / `*.key` /
  `.netrc` / `.git-credentials` / `credentials.json` 等；`build(deny=...)` 可放开。

### 修复（P1）

- **T4 `read_file` 整文件读进内存**：25 MB 文件 + `limit=3` 也会全读。
  现在先看 `st_size`，超过 20 MB 直接拒绝并提示 `exec: sed -n 'a,bp'`；正常路径改为流式逐行取。
- **T5 大目录 / 大文件截断后没有回溯路径**：`render` 新增 `art_sink`，
  输出超限且没有现成 artifact 时自动落盘并返回相对路径。`list_dir` / `read_file` 因此也有 `全量见 …`。
- **T6 二进制文件走 `read_file` 得到满屏 U+FFFD**：先读 4KB 判断 `is_binary`，走 hexdump 分支并提示用 `file`/`binwalk`/`strings`。

### 修复（一致性）

- **T8** 分隔线从 `----------------` 换成 `═══ end ═══`（diff/grep/man 输出里太常见，模型易误判输出结束）。
- **T9** `HEAD_CHARS` / `TAIL_CHARS` 命名与注释明确为**字符数**（原变量名叫 BYTES 但按字符切）。
- **T10** `write_file` 的 `mode` 非 `w|a` 时报错，不再静默当覆盖。
- **T11** `build()` 的 artifact 序号从目录里已有文件续号，第二次 build 不覆盖旧文件。
- **I4** artifact 提示改为相对路径（`artifacts/0001-exec.txt`），不再把主机绝对路径喂给模型。

### 文档

- `TOOLS.md` 新增 **§5.0 威胁模型**：`exec` 是宿主权限、不是沙箱；Cici 假定可信机器 + 自选题。
- `exec` 的工具描述同步改为「在工作区为 cwd 执行（宿主权限，不是沙箱）」。

### 测试

工具层 21 → 33 条，新增：
`test_overflow_kills_fast`（时序断言 < 4s）、`test_env_is_scrubbed`（AWS/DATABASE_URL/SSH key）、
`test_deny_secret_files`、`test_read_file_oversize_rejected`、`test_list_dir_big_writes_artifact`、
`test_read_file_binary_uses_hexdump`、`test_invalid_mode_rejected`、`test_seq_continues_across_builds`、
`test_artifact_hint_is_relative_path`、`test_symlink_escape_rejected`、`test_env_passthrough`、
`test_render_art_sink_called_on_overflow`。

## [0.5.0] - 2026-12-08

工具层落地（`cici/tools/`），**不与内核耦合**：只产出 `(specs, dispatch)`，21 条测试独立跑。

### 新增
- `cici/tools/output.py`：输出渲染的统一规则
  - 头 6KB + 尾 2KB 截断（尾部放 traceback / 最终结果，只留头会丢关键信息）
  - 二进制检测 → hexdump 前 2KB
  - 环境脱敏：删除 `CICI_*` 与 `*_API_KEY` / `*_TOKEN` / `*_SECRET` / `*_PASSWORD`
  - 统一形状：回显命令 + `exit= / 耗时 / 字节数` + 分隔线
- `cici/tools/shell.py`：`exec`
  - 逐块读 + 2MB 上限 kill（防 `yes` / `cat /dev/urandom` 打爆内存）
  - 超时 kill，默认 120s、上限 600s
  - 全量输出落 `artifacts/<seq>-exec.txt`，返回里给相对路径
- `cici/tools/files.py`：`read_file`（带行号 / 分段）、`write_file`（w|a）、`list_dir`
  - 所有路径 resolve 后必须在工作区内，越界拒绝
- `cici/tools/__init__.py`：`build(workspace, artifacts_dir)`，中文 tool schema，内部自增序号
- `scripts/demo_tools.py`：不碰内核的独立演示

### 设计
- 工具层不 import `cici.core`，内核也不需要改：`dispatch(name, args) -> str` 是唯一接口
- `dispatch` 永不抛异常：路径越界、未知工具、内部错误都渲染成字符串返回
- 命令不做白名单（CTF 需要任意命令），只记录

### 测试
`tests/tools/test_tools.py` 21 条：schema、exit 码、stderr 合并、截断（头尾都在）、
二进制 hexdump、超时 kill、cwd 锁定、环境脱敏、写读回、追加、分页、路径越界、未知工具。

全量：89 内核 + 21 工具 = **110 条，全绿**。

## [0.4.4] - 2026-12-08

### 变更（内部重构，接口不变）

按模块化要求把内核收进 `cici/core/`，为工具层 / CLI / driver 留出独立目录：

```
cici/
├── __init__.py     便利导出 + __version__（from cici import Kernel 照常可用）
├── demo.py         兼容入口 → cici.core.demo
└── core/           kernel / llm / record / events / demo
```

- `cici.core` 成为内核的唯一来源；`cici/__init__.py` 只做再导出，不写逻辑。
- 测试迁到 `tests/core/`（89 条全绿，导入路径同步更新）。
- 计划中的 `cici/tools`、`cici/cli`、`cici/drivers` 等实际开工时再建目录，不预置空壳。

分层原则（写进 `PLAN.md` §7）：

1. `core` 不知道 `tools`——内核只吃 `dispatch(name, args) -> str`
2. `tools` 不知道 `core`——只产出 `(specs, dispatch)`
3. `drivers` 负责组装（flag 判据、题型 prompt、writeup）
4. `cli` 只做参数解析与展示

### 变更（配套）
- `scripts/backup_core.sh` 归档新增 `TOOLS.md`。
- 文档内所有源码路径同步改为 `cici/core/*`。

## [Unreleased]

### 待观察
- **`write_file` 的 `append` 累计未守 size cap**：只判单次 `content`，连续 `mode=a`
  可以越过 20 MB。不严重（写到磁盘、不进 prompt、不影响前缀缓存），
  等真跑 misc 时观察到「模型反复 append 大文件」再修。

### 新增
- **`scripts/probe.py`**：对真实供应商发最少请求，落 `profile/usage_matrix.json` + `profile/cross_model.json`。
  覆盖 usage 字段路径、reasoning、tool_calls 形状、`content=None` / 空串接受度、
  thinking / reasoning_effort、并行 tool_calls、跨模型续跑。
- **`.env.example`**：五家官方端点 + 百炼聚合的配置模板（key 全 TOKEN 占位）。

### 实测（2026-12-08）

**DeepSeek 官方 `deepseek-flash`**
- usage：`prompt_tokens` / `completion_tokens` / `total_tokens` / `prompt_cache_hit_tokens` /
  `prompt_cache_miss_tokens` / `prompt_tokens_details.cached_tokens` / `completion_tokens_details.reasoning_tokens`
- 思考 token 含在 `completion_tokens` 内（completion=36、reasoning=34）→ 计费不重复加
- tool_calls 的 arguments 是 JSON 字符串，id 形如 `call_00_...`
- 调工具时 content 是空串；None 与空串历史都被接受
- thinking / reasoning_effort 生效；支持并行 tool_calls

**阿里云百炼 `qwen4-max` / `glm-5.4` / `kimi-k3.1-pro`（同一 key）**
- 三家 usage 结构完全一致：`prompt_tokens_details.cached_tokens` + `text_tokens`、
  `completion_tokens_details.reasoning_tokens`
- **没有 hit/miss 对**，`cache_miss = prompt - cached`（走 extract_usage 的 fallback）
- 思考 token 同样含在 completion 内
- **跨模型续跑通过**：qwen4-max 生成的 tool 历史被 glm-5.4 直接接受（200）

### 变更
- `extract_usage` 优先采信 `prompt_cache_miss_tokens`（DeepSeek 直接给），没有才用 `prompt - hit`。
- `USAGE_FIELD_HINTS` 增加 `bailian` 行，deepseek 行标注为实测。

### 变更（文档 / 观测）
- `_track_repeat` 与 `Kernel.__init__` 的 docstring 写明：`stagnation_window <= 1` 时
  `repeat_count` 恒为 0，等价关闭，不报错；想看到重复信号至少设 3。
- 合成 id 的 uuid salt 从 6 hex 升到 8 hex（4.3B 空间），为并行 / 长跑留余量。

## [0.4.3] - 2026-12-08

代码审核（`Cici内核v0.4.2代码审核.md`）的 F1–F4。89 个测试全绿（新增 `tests/core/test_synth_and_heal.py` 8 条）。

三条新洞的共同点：上一轮的 fix 只覆盖了最典型的一条路径。

### 修复
- **F1 合成 id 跨进程撞名**：`llm._SYNTH_SEQ` 是模块级计数器，CLI / resume 每次新进程都从 1 起，
  两个 turn 会拿到同一个 `fake_1`。`verify_pairing` 按顺序增删、检不出来，但真 provider 会当成重复调用。
  改为每个 run 生成 `uuid4` salt 拼进 id（`fake_1-<salt>`）。
- **F2 `<tool_call>` / `Action:` 回填的参数是外层 envelope**：`_as_tool_call` 直接抄 `raw`，
  而这两种语法的 `raw` 不是内层 arguments（一个是 envelope，一个带前导换行）——
  等于 R1 的 400 故障换个入口复发。改为回填**已解析的 arguments 对象**，raw 只留给重发提示。
- **F3 同一段多孤儿顺序颠倒**：`insert(pos)` 同位置连插会右推，`[c0,c1,c2]` 变成 `[c2,c1,c0]`，
  违反「顺序与 id 一致」。改为同位置组内倒序插入。
- **F4 `stagnation_window` 负数**：`deque(maxlen=-1)` 在构造时抛 ValueError，改为 `max(1, n)`。

### 测试
- `test_synth_and_heal.py` 的三组恰好是上一轮 fix 的盲区形状：
  跨 run/resume 的 id 唯一（而不是同进程连续两次）、`<tool_call>` 与 `Action:` 的参数形状、
  同一 assistant 多孤儿的顺序（而不是两个 assistant 各一个）。
- 现有 81 条全部保持绿色。

### 规范
- `VERSIONING.md` 明确：**bugfix 走 PATCH，不升 MINOR**。
  MINOR 留给引入新能力（工具层 / CLI / probe）。

## [0.4.2] - 2026-12-08

代码审核（`Cici内核v0.4.1代码审核.md`）跑出来的真 bug。81 个测试全绿（新增 `tests/core/test_regressions.py` 14 条）。

### 修复（P0）

- **R1 文本伪调用没有回填 `assistant.tool_calls`**：`tool_calls_of` 合成的 calls 直接拿去执行，
  但 `clean` 上没有 `tool_calls` 字段 → 历史里出现「tool 消息引用了一个从未声明过的 id」。
  后果：下一轮真 provider 直接 400；`verify_pairing` 让压缩永久拒收这段历史；
  JSONL 被永久污染。
  现改为在 `_record` 之前用 `_as_tool_call()` 回填（arguments 保留原文）。
  合成 id 改成全局唯一计数器（`synth_*`），同一次 run 多次伪调用不再撞名。
- **R2 `keep_last_units` 与 `prune+append` 数学互斥**：判据比的是 `new_units[-k:]`，
  而摘要压缩会在末尾追加摘要、顶掉原来的位置 → 必然违规。
  改为比 **`kept[-k:]`**（保留段尾部）：追加单元不再影响，`keep_last_units` 与
  `prune+append` 可以同时成立。

### 修复（P1）

- **R3 `Recorder.epoch` 不播种**：续写已有文件时 epoch 从 1 掉回 0 再涨回去。
  现在从 `max(文件里的 epoch)` 播种。
- **R4 自动建 Recorder 失败被静默吞掉**：用户以为续跑成功，实际一条都没落盘。
  现在返回 `Result(fatal, error="续跑的记录不可写: ...")`。
- **R5 `success` 时 `done` 写两遍**：caller 预记 + `_finish` 又记。
  现在统一在 `_finish` 写一次（含 answer / error）。
- **R6 `FormatError` 裸抛**：`load_state` 在 `_initial_messages` / `resume` 两处都包住，
  返回 `Result(fatal)`，不再把 Python 异常甩给调用方。
- **R7 `max_retries=0` 一次模型调用都不打**：改为 `max(1, n)`，0 表示「不重试但仍试一次」。

### 修复（nit）

- **N1** `events.KINDS` 补 `resume_mismatch`、移出 `checkpoint`，新增 `RECORD_ONLY_KINDS`。
- **N2** `_estimate_step_cost` 在 `cost=None` 时按字符数粗估（不再直接返回 0）。
- **N3** `MockLLM` 带 `model` 属性，跨模型续跑检测分支终于可测。
- **N4** `stagnation_window` 改用 `deque(maxlen=n)`，名实相符；`Recorder` 加 `__del__` 兜底关 fd。
- **N5** demo 脚本第 3 步改成工具调用，`flag{demo}` 现在真能走 `success` 分支（之前第 3 步就 answer 退出了）。
- **N6** `heal_orphan_tool_calls` 从「只补最后一段」改为扫全部 assistant-with-tool_calls，
  哨兵插在各自 tool 块末尾。

### 新增

- `Kernel.close()`：关闭 resume 自动建的 Recorder。
- `check_rewrite` 的拒绝原因改为收集所有 split 的失败理由再去重输出，
  不再只报第一个撞到的（原地改字节会正确报「保留部分不是旧单元的按序子集」）。

## [0.4.1] - 2026-12-08

v0.4.0 复审（`Cici内核v0.4.0复审意见.md`，收口验收）的三条小项。67 个测试全绿。

### 修复
- **压缩自己花的钱当场拦**：`report_external_usage` 并入后立刻查 `cost`。
  此前只对工具步查费用，压缩器若一次把预算顶超，下一步 `llm.chat` 已经按了——多付一步，
  与「长工具跑完立刻收尾」是同一条原则。返回 `budget, error="cost exceeded after compaction"`，步数计在压缩前。

### 变更（观测）
- `external_usage` 事件带 `cache_hit_tokens` / `reasoning_tokens`：
  外部调用命中的缓存也进 `cache_hit_rate`，否则压缩器的命中率永远不在视野里。
  记录里本来就存 `usage` 全文，这次只是把事件补齐。

### 文档
- §9 明写一条边界：`run_tail` 的范围是「本次 run 新增」，
  **跨 run 累积判据（至少两个 flag 之类）请放在 driver 的外部状态里**。
  这是设计边界不是缺口——正是它让判据切片、压缩、resume 三者能干净成立。
- §4 循环图补 cost 检查；§3.4 / §6.5 同步字段与语义。

## [0.4.0] - 2026-12-08

v0.3.0 复审（`Cici内核v0.3.0复审意见.md`）落地。65 个测试全绿。

### 修复（P0）

- **A 判据视图与模型视图分离**：新增 `run_tail`，本次 run 每条新消息同时 append 到 `msgs` 与 `run_tail`。
  判据改读 `run_tail`，压缩无权动它。
  此前 `since = len(msgs)` 是位置索引，`prune` 让列表左移后错位——**早期拿到的 flag 会被压缩吃掉**，
  且 `keep_last_units` 只保护尾部，挡不住中段被删。

### 修复（P1）

- **B 支持 `prune+append`**：摘要压缩的标准形状是「丢掉前 N 个单元 + 追加一条摘要」，
  旧判据把它 reject，压缩器只能分两个 epoch 做、缓存代价踩两遍。
  现在一次通过、一次 checkpoint、一个 epoch。
- **C 压缩后写 `checkpoint` 快照**：JSONL 是追加日志，而压缩让历史变短，
  只按 `message` 行重建会得到「压缩前 + 压缩后新写的」= 压缩白做。
  `load_messages` 改为从末尾最近 checkpoint 起算，无 checkpoint 的老文件退回原行为。

### 新增（D 小契约）

- **D1 快照比对**：调用 before_call 前 `deepcopy` 一份，判据以「快照 vs 返回值」为准。
  策略原地改同一 list 也不会被误判为 noop。
- **D2 头部单元保护**：system 与首条 user 不可删除或修改（删了模型失锚 / 丢题面）。
- **D3 `keep_last_units` 位置对齐**：new 末尾 K 位必须与 old 末尾 K 位逐字节相等，不是集合相等。
- **D4 `report_external_usage(source, usage)`**：策略内部自调 LLM 的用量必须回报，
  否则内核 cost 是错的、`--budget` 是假预算。并入 usage/cost 并写 `external_usage` 记录。
- **D5 盲区比例止损**：`Budget.meter_blind_ratio=0.3`。连续阈值防「全程无 usage」，
  比例线防「有/无/有」闪断绕过。`cache_hit_rate` 分母只算有量测的步。
- **D6 Ctrl-C 语义写清**：SIGINT handler 只置标志 + flush；`kill -9`/OOM 是唯一残余例外，
  resume 时 `heal_orphan_tool_calls` 会补哨兵。

### 变更

- `check_rewrite(old, new, keep_last_units)` 增加 keep_last 参数，`how` 值域扩到
  `noop | prune | append | prune+append`。
- `Recorder.checkpoint(msgs, step)` 新增；`load_state` 返回 `last_checkpoint_seq` / `epoch`。
- 事件/记录新增 `external_usage`、`checkpoint`（后者 Recorder-only）。
- 新增测试文件 `tests/core/test_compaction.py`（16 条）。

## [0.3.1] - 2026-12-08

### 变更（文档）
- VERSIONING.md 的里程碑表改为「已发布版本」表，只列真实存在的版本。
- 删掉预先分配给未来工作的 0.4.0 / 0.5.0 / 0.6.0 / 0.7.0：版本号等做完再定，
  预先写在文档里只会出现一堆不存在的版本，对着核对反而误导。
- KERNEL.md 缺口表的「计划」列去掉版本号，改为阶段描述（工具层 / probe / driver 侧）。

## [0.3.0] - 2026-12-08

v0.2.0 复审（`Cici内核v0.2.0复审意见.md`）落地。49 个测试全绿。

### 修复（P0：上一版把承诺写反了）
- **metering_gap 不再记 0**：缺 usage 时按「历史每步均值」估算计入成本，没有历史就按 `budget.cost / steps` 均分。
  记 0 只会低估真实花费 → 预算被静默击穿，恰好反了防超支的初衷。
- **计费盲区止损**：`Budget.meter_blind_limit`（默认 3）。连续 N 步拿不到 usage 直接
  `Result(budget, error="metering blind")`。检查点放在**落盘之后**，本步模型输出不丢，孤儿 tool_call 由 `_finish` 自愈。

### 修复（P1：声称的不变量没被强制）
- **before_call 判据从「长度」换成「内容身份」**：`check_rewrite()` 把历史切成不可分割单元
  （assistant turn + 它的全部 tool 消息），只允许 `noop` / 删除整单元（`prune`）/ 纯末尾追加（`append`）。
  长度不变但改了保留消息字节的「原地编辑」现在会被拒收——这曾是唯一能让 5.2 静默失守的路径。
- **noop 不开 epoch**：原样返回不 bump，缓存不白丢。
- **`keep_last_units`**：可选强制最近 K 个单元原样保留，压一次性删够多、把 epoch 边界的 miss 摊薄。
- **compacted / healed 落盘**：审计链补上，`read_events` 能看到「为什么凭空多出 tool 消息」。
- **resume 自动建 Recorder**：不再依赖调用方手搓，打开已有文件自动播种 `run_id / seq / epoch`。

### 新增
- `Result.cache_miss_tokens` / `cache_hit_rate` / `last_text`：
  前者用来算「红利率」暴露压缩是否把缓存压没；`last_text` 给非 answer 终态取最后一段正文。
- `extract_usage()` 强制 clamp：`cache_hit < 0` 或 `> prompt` 视为字段错配，按 0 保守计并记 `anomalies`，
  由 `metering_gap` 留痕供 `probe.py` 抓真实 schema。
- `USAGE_FIELD_HINTS`：五个 provider 的 usage 字段候选表，probe 跑完按实测修正。
- `units_of()` / `check_rewrite()` 公开，driver 可复用同样的单元切分写压缩器。

### 文档
- §3.2 承诺改口：「缺 usage 只会低估真实成本、可能超预算」，不再写「不会超支」。
- §6 加成本注脚：一次 epoch ≈ 一整轮全价 prompt，触发不讲究会让 cost 反而上升。
- §8 补齐 record kind（compacted / healed / metering_gap / success_error / resume_mismatch）。
- §9 旁注：跨模型续跑的 400 安全性依赖 `probe.py` 验证，默认放行不变。

## [0.2.1] - 2026-12-08

### 新增
- **备份脚本** `scripts/backup.sh`：`git bundle`（含全部分支与 tag，单文件可 `git clone` 恢复）
  + 文档明文 tar.gz + `git bundle verify` 校验 + 最近 10 份轮转。
  输出走 `CICI_BACKUP_DIR`，默认 `/mnt/d/piwork/_backups/Cici`（仓库外，防误删时连带源码）。
- `VERSIONING.md` 补「备份策略」一节，明确同盘备份只防误删、不防坏盘。

### 验证
- 用 bundle 实际 clone 回一份，`*.md` 齐全、tag 在、39 测试全绿。

## [0.2.0] - 2026-12-08

内核评审（`Cici内核评审意见与可行方案.md`）落地。骨架未动，只修正确性、返回顺序、
以及 resume / 压缩 / 计费与硬不变量的交界处。39 个测试全绿。

### 修复（P0，会在真实 CTF 上直接出错）
- **判据不再扫全历史**：`success` 收到的是 `msgs[since:]`，题面里的 `flag{...}` 示例不会让首步假赢（评审 #1）。
- **早退顺序重排**：判据先于预算检查；`answer` 分支也跑判据。“恰好在超支那一步拿到 flag”
  现在记 `success` 而不是 `budget`；“flag 写在纯答复里”也记 `success`（评审 #2）。
- **resume 以 JSONL 为真相**：不再重复前置 system；`instruction` 只作校验，不一致留痕，
  `strict_resume=True` 时拒绝（评审 #3）。
- **文本伪调用护栏**：只认「整条 content 是纯调用体」且「工具名在 `tools` 名单内」的伪调用。
  正文里摘录的 `{"name":"admin",...}` 不再被当真调用，堵死由此导致的永不进 answer 的死循环（评审 #4）。
- **判据异常包住**：`success_error` 事件 + 记录，不再从 `run()` 逸出，也不静默（评审 #5）。

### 新增
- **`heal_orphan_tool_calls`**：给未应答的 `tool_calls` 补哨兵 tool 消息。resume 前、
  所有退出路径（软停 / 超预算 / fatal / 中断）统一自愈，解决 0.1.0 已知缺口 #4（评审 #7）。
- **JSONL v1**：`{v, run_id, model, epoch, seq, step, t, kind, data}`。`seq` 全局单调跨 resume，
  `step` 退回循环局部语义；`run_id` / `model` 用于发现接错题；`v` 让 `load_messages` 拒绝未知格式（评审 #8）。
- **计费拆分**：`Budget.price_in_cached` + `extract_usage()` 抽取 cache_hit / reasoning。
  DeepSeek 缓存命中约 1/50 单价，不拆列会让 `--budget 2` 远早于真实账单触顶（评审 #9）。
- **`before_call` 压缩钩子**：策略外挂，内核用 `verify_pairing()` 强制自洽；长度变化即开新 epoch，
  把缓存代价记到 epoch 边界而不是默默破环 5.2（评审 #6）。
- **`max_calls_per_step`**：单步工具调用上限，剩余补哨兵（评审 #11）。
- **步后再查秒**：长工具跑完立刻收尾，不再多付一次模型调用（评审 #11）。
- **`metering_gap`**：供应商不返回 usage 时不崩、留痕、按 0 计费（评审 #12）。
- **停滞观测**：`stagnation_window>0` 时 `tool_end` 带 `repeat_count`，纯观测不决策（评审 #10）。

### 变更
- `Task.success` 签名不变，但**语义收窄为「本次 run 新增的消息」**（文档已同步）。
- `Result` 新增 `reasoning_tokens` / `cache_hit_tokens` 属性，`usage` 含 5 个字段。
- 事件从 8 种增到 12 种（`metering_gap` / `success_error` / `healed` / `compacted`）。
- `Recorder(path, run_id=None, model=None, epoch=0)`；打开已有文件时继承 `run_id` 与 `seq`。

### 未采纳
- 评审 #3 的退化描述（“resume 会双插 system”）：0.1.0 已有首条非 system 才插入的保护；
  但“JSONL 即真相、instruction 仅作校验”的方向采纳，并补上了 system 字节一致性。

## [0.1.0] - 2026-12-08

### 新增
- **内核** `cici/core/kernel.py`：单线程多轮循环，`run(Task)` / `resume(path)` / `request_stop()` 三个入口。
  只做四件事：维护历史、调模型、分派、判断停；不认识工具、不认识 CTF、不认识 flag。
- **事件协议** `cici/core/events.py`：`step_start` / `assistant` / `tool_start` / `tool_end` / `retry` / `budget` / `done` / `fatal`。
  观测回调抛异常不影响内核，工具耗时长的任务因此能显示进度。
- **预算** `Budget`：步数 / token / 秒 / 元四个维度，单点计数；费用按 `price_in` / `price_out` 折算。
  费用作为一等预算，是因为不同模型单价差 50 倍，按元比按 token 直观。
- **JSONL 记录** `cici/core/record.py`：每条消息进内存前先落盘，`load_messages` 可重建历史，支持断点续跑与回放。
- **模型层** `cici/core/llm.py`：`OpenAILLM`（OpenAI 兼容 `/chat/completions`，`extra_body` 透传各家 thinking 开关）、
  `MockLLM`（脚本化，离线测试用）、`call()` / `answer()` 消息构造器。
- **宽松解析**：`loose_json`（剥 ``` 包裹、取首尾 `{}`、单引号修复）、`parse_text_calls`
  （`<tool_call>` / `{"name":..,"arguments":..}` / `Action:` 三种文本伪调用兜底）、
  `tool_calls_of` 统一出口、`sanitize` 进历史前清洗。
- **演示** `python3 -m cici.demo`：无工具、无网络，展示事件流与异常回填。
- **测试** `tests/core/test_kernel.py`：21 用例，覆盖六条不变量（配对、只追加、丢 reasoning、可序列化、
  预算单点、异常不逃逸）与宽松解析。

### 设计决定（记录原因，避免以后重复讨论）
- 工具异常、参数非法 JSON 一律回填给模型自我修正，而不是终止——错误信息对模型是有效信号。
- 参数解析失败时**不执行**工具，避免拿着错参数去动文件。
- 历史只 append，不重排不改前缀：DeepSeek 缓存命中比未命中便宜约 50 倍，40 步循环下这是数量级差异。
- 模型调用串行、不并行：国模并行 tool_calls 支持参差，串行回填最稳。
- 内核保持非流式，流式留给 UI 层适配。
