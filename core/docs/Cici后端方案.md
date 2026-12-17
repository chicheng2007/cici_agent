# Cici 后端方案

> 版本：1.7.0（`D:\1\Cici-core-v1.7.0`）　｜　277 用例　｜　4263 行
> 这是一份**给接手的人看的后端设计说明**：它为什么长这样、一次会话怎么跑、每层边界在哪、
> 哪些东西许动哪些不许动、性能账怎么算。

---

## 0. 一句话与边界

**一个可以嵌进任何后端的 agent 引擎**：一个循环、一份消息历史、一次模型调用。
它不认识具体供应商、不认识具体工具、不认识 UI。

**它不是什么**：

| 不是 | 是 |
|---|---|
| 交互式 CLI（没有 REPL） | 被你的前端/服务调用 |
| 沙箱（`exec` 是宿主权限） | 假定单租户、你信任这台机器 |
| 多 agent 框架 | 单会话单循环，多个会话可并行 |
| 完整产品 | 引擎 + 工具 + 运行时，HTTP/WS 由你接 |

---

## 1. 全景

### 1.1 分层（每层只依赖相邻的下一层）

```
┌───────────────────────────────────────────────┐
│ 你的前端 / 服务（HTTP / WebSocket / SSE）        │  ← 不在仓库里
└───────────────────────┬───────────────────────┘
                        │  send / events / approve / cancel
┌───────────────────────▼───────────────────────┐
│ cici.runtime    Session / Runtime              │  553 行
│                 session / runtime / meta /     │
│                 replay / approval / policy     │
└──────┬─────────────────────────────┬──────────┘
       │                             │
┌──────▼──────────┐        ┌─────────▼─────────┐
│ cici.tools      │        │ cici.engine        │  1686 行
│ Tool / Registry │        │ Kernel / models /  │
│ builtin 4 工具  │        │ invariants / …     │
│ 912 行          │        │ ports（LLM 协议）  │
└─────────────────┘        └─────────┬─────────┘
                                     │
                        ┌────────────▼──────────┐
                        │ cici.storage           │  635 行
                        │ store 协议 / JSONL /   │
                        │ SQLite / journal       │
                        └───────────────────────┘
                        ┌───────────────────────┐
                        │ cici.providers         │  316 行
                        │ llm（+流式）/ registry │
                        └───────────────────────┘
```

依赖方向（AST 扫过，`tests/test_layers.py` 守着）：

```
runtime    → tools, engine
providers  → engine.ports
engine     → storage
tools      → 叶子
storage    → 叶子
```

`cici/core/` 是**兼容层**（109 行、12 个 shim）：老代码的 `from cici.core.kernel import Kernel`
照样能用，全部转发到新位置（连 `_unit_ids` 这种私有名都转发）。

### 1.2 每层一句话

| 层 | 一句话 | 可以替换吗 |
|---|---|---|
| engine | 循环 + 历史不变量 + 预算 + 端口 + 默认压缩策略 | 不建议（核心） |
| providers | 把「发请求」翻译成 `chat` / `chat_stream` | 随便换（第三方模型） |
| storage | 会话记录存哪儿、怎么重建 | 随便换（JSONL / SQLite / 自己的） |
| tools | 工具协议 + 注册表 + 4 个内置工具 | 随便加 / 换 |
| runtime | 会话生命周期、事件队列、审批、多轮 | 建议用，也可自己写 |

---

## 2. 一次会话的完整时序

以 `s.send("看看工作区")` 为例（21 步的一轮）：

```
前端                Session               Kernel              存储/模型/工具
 │  send(text)        │                     │                    │
 ├───────────────────►│                     │                    │
 │                    │ 首轮：Task(instruction=text)             │
 │                    │ 多轮：append(user) + Task(history=…)    │
 │                    │ _rounds+=1 / 写 meta                     │
 │                    │ 起线程（默认）或直接跑（sync=True）        │
 │                    ├────────────────────►│ run(task)          │
 │                    │                     │ _initial_messages  │◄── store.messages
 │                    │                     │ heal 孤儿 tool_call │──► Recorder.append
 │                    │                     │ run_tail 初始化     │
 │                    │                     │                    │
 │                    │                     │ ┌─ 每一步 ──────────┐│
 │                    │                     │ │ before_call 压缩  ││──► Compressor（可选）
 │                    │                     │ │ 预算检查          ││
 │                    │                     │ │ chat / chat_stream ││──► providers
 │                    │                     │ │ 计费/usage        ││
 │                    │                     │ │ sanitize + 解析    ││
 │                    │                     │ │ 记录 message      ││──► Recorder
 │                    │                     │ │ 判据（run_tail）   ││
 │                    │                     │ │ 执行工具          ││──► dispatch
 │                    │                     │ │   └ 审批？（事件）  ││
 │                    │                     │ │ 判据 / 预算        ││
 │                    │                     │ └───────────────────┘│
 │                    │                     │ _finish：heal+done  │──► Recorder
 │                    │◄────────────────────┤ Result             │
 │                    │ 帧入队（带 seq）      │                    │
 │◄───────────────────┤ events()            │                    │
 │  {"type":"assistant_delta"…}              │                    │
 │  {"type":"tool_start"…}                   │                    │
 │  {"type":"approval_request"…} ──► approve(call_id, ok, remember) │
 │  {"type":"result", "reason":"answer"…}    │                    │
```

事件带 `seq`（来自记录的全局单调序号），所以**断线重连**能精确续上：
`events(since_seq=last)` 先回放记录行，再（如果还在跑）接实时。

---

## 3. 分层详解

## 3.1 engine（引擎）

### 3.1.1 Kernel 循环

`Kernel.run(Task) -> Result`，只做四件事：维护历史、调模型、分派、判断停。

```python
Kernel(llm, dispatch, tools=None, system=None, recorder=None, on_event=None,
       max_retries=4, retry_base=1.0, before_call=None, max_calls_per_step=None,
       stagnation_window=0, strict_resume=False, keep_last_units=0, stream=False,
       recorder_factory=None)
```

**两个视图**（0.4.0 起的核心结构）：

| 视图 | 内容 | 谁能动 |
|---|---|---|
| `msgs` | 模型视图：可被 `before_call` 压缩 | 压缩策略 |
| `run_tail` | 判据视图：本次 run 新增的每条消息，只增 | 谁都不能 |

不分离的后果：一次 prune 让 `msgs` 左移，判据再也看不见早期的 flag。
两个视图在**对象层面**也解绑（`run_tail` 存深拷贝）：策略原地改 `msgs` 里的 dict 时，
快照能回滚 `msgs`，不会污染判据。

**预算**（`Budget`）：步数 / token / 秒 / 钱，任一超限即收尾。缺 usage 时按估算计费
（**不记 0**，记 0 会让预算静默击穿）；连续 3 步没 usage 就停；估算占比过高也停。

**不变量**（`invariants.py`，纯函数）：

- `heal_orphan_tool_calls`：给没有结果的 tool_call 补哨兵（每个 assistant 都扫，不只是最后一个）
- `verify_pairing`：tool_call 与 tool 消息一一对应
- `units_of`：把历史切成不可分割的单元（assistant turn + 它的 tool 消息）
- `check_rewrite`：压缩钩子的合法性——只许删整单元、末尾追加**全新**单元、
  头部不动、最近 K 个位置对齐、配对自洽

### 3.1.2 错误语义（这是后端可靠性的根）

- 工具异常 → 回填字符串（不逃逸）；
- 模型异常 → `LLMError`（带 `retryable`：400 不重试、5xx/429 重试）；
- 网络层一切异常（含 `IncompleteRead`）→ `LLMError`；
- 记录失败 → `record_error` 事件，run 继续；
- 压缩策略违约 → 回滚快照，留 `compacted(ok=False)`；
- **`run()` 不抛异常**，永远返回 `Result`。

### 3.1.3 端口

`engine/ports.py` 只有两个名字：`LLM`（一个方法 `chat`，可选 `chat_stream`）和 `LLMError`。
**引擎只认端口，不认供应商**；适配器在 `providers/`。

### 3.1.4 默认压缩策略

`cici/compress.py` 的 `Compressor`：

```
保留  system + 首条 user（题面与锚点）
保留  最近 keep_last_units 个单元（近期线索 + 缓存红利）
中段  摘要模型压成一段 system 摘要，追加末尾
```

摘要失败 → 退化为「只删不追加」，仍然合法。摘要头部带轮次（`[前情摘要 N]`），
否则两次压缩产出的摘要逐字节相同，会被 `check_rewrite` 判成「复制旧单元」而整次回滚。

`Kernel.set_before_call(fn)` 会缓存策略的 `trigger_msgs`：消息数没到阈值时，
**连快照 deepcopy 都跳过**（快照是每步一次整条历史复制，实测 34µs/步）。

---

## 3.2 providers（模型适配器）

### 3.2.1 `OpenAILLM`

零依赖 `urllib`，OpenAI 兼容 `/chat/completions`。防的东西（都是 fuzz 撞出来的）：

| 网关发疯 | 处理 |
|---|---|
| body 不是 UTF-8 / gzip 体 | `LLMError`；声明 gzip 就解压 |
| 顶层是 `null` / 数组 / 字符串 | 逐层校验 → `LLMError` |
| `choices[0].message` 是 null / 字符串 | 同上 |
| `Content-Length` 没读满 / 连接断 | 宽捕获 → `LLMError` |
| `usage` 不是 dict | 当空 |
| 4xx / 5xx | `retryable` 标注（408/409/425/429 或 ≥500） |

### 3.2.2 流式

我们的增量协议（不是 OpenAI 原样）：

```python
{"delta": "文本增量"}
{"tool_calls": [{"index": 0, "id"?, "function": {"name"?, "arguments"?}}]}
{"usage": {...}} / {"finish_reason": "..."}
```

`Kernel(stream=True)` 时逐段消费，发 `assistant_delta`，并聚合回与 `chat()` **完全相同**的
形状（`content` / `tool_calls` / `_usage` / `_finish_reason`）——后面的 `sanitize`、配对、
记录、判据都不需要知道流式与否。

默认 `stream=False`；旧适配器只实现 `chat` 也能用。

### 3.2.3 `ProviderRegistry`

`register(name, llm)` / `get(name=None)` / `names` / `default`。
只做「名字 → 适配器」；路由、降级、限流是上层策略。

---

## 3.3 storage（存储）

### 3.3.1 协议

```python
class SessionStore(Protocol):
    def recorder(self, session_id, model=None): ...   # 满足内核 Recorder 契约
    def rows(self, session_id, since_seq=0) -> list[dict]: ...
    def messages(self, session_id) -> list[dict]: ...
    def meta(self, session_id) -> dict: ...
    def set_meta(self, session_id, meta) -> None: ...
    def sessions(self) -> list[dict]: ...             # 按 updated_at 倒序
    def close(self) -> None: ...
```

### 3.3.2 两种实现

| 实现 | 布局 | 适合 |
|---|---|---|
| `JsonlStore` | 一个会话一个 `.jsonl` + `.meta.json` | 默认、单机、可直读 |
| `SqliteStore` | `events(session_id, seq)` + `sessions` 表 | 几百个会话、查询/分页/排序 |

`Runtime(store=...)` 换存储；两套跑同一套契约测试（`tests/test_storage.py` 参数化）。

### 3.3.3 JSONL v1（冻结）

```json
{"v":1,"run_id":"…","model":"…","epoch":0,"seq":37,"step":3,
 "t":1764720000.123,"kind":"message","data":{…}}
```

- `seq` 全局单调（跨 resume），重放排序的权威；
- `epoch` 每次成功压缩 +1；
- 压缩时写一行 `checkpoint`（完整历史快照 + 可选的 `run_tail`），重建从最近的快照起算；
- 读的时候：坏行跳过（半截 UTF-8 只丢一行）、只收权威 `run_id` 的行（拼接日志不会串题）。

### 3.3.4 写入器

`Recorder`（JSONL）/ `SqliteRecorder`：`append` / `checkpoint` / `seq` / `epoch`。
每次 append 加跨进程锁（POSIX `flock` / Windows `msvcrt.locking`）+ `flush` + 与文件大小对齐
（被外部追加过就从尾部重取水位）。

这是**有意的正确性成本**（9µs/行），不是模块化开销。

---

## 3.4 tools（工具）

### 3.4.1 协议与注册表

```python
Tool(name, description, parameters, run, requires_approval=False, enabled=True)
Registry.register / unregister / enable / specs(enabled_only) / dispatch(name, args) / approval
```

三条契约：

1. `dispatch` **永远返回字符串、永远不抛**（未知/禁用一句话、非 dict 参数拒绝、异常回填、非 str JSON 化）；
2. `specs()` 只列启用中的（禁用 = 模型看不见）；
3. `requires_approval` 只是标记，审批回调由 runtime 注入。

### 3.4.2 内置四个工具

`exec` / `read_file` / `write_file` / `list_dir`（`build()` 是装配快捷方式）。

- **输出即接口**：头 6000 + 尾 2000 字符、二进制转 hexdump、超限自动落 artifact；
- **路径边界**：resolve 后必须在 workspace 内；deny 名单按路径段（`.env`、`.ssh`、`.aws`…）；
- **环境白名单**：子进程只拿到 `PATH/HOME/LANG/…`，`AWS_ACCESS_KEY_ID`、`DATABASE_URL` 之类不进上下文；
- **`exec` 杀进程组**：`start_new_session` + `killpg`，超时/溢出连孙子一起杀。

---

## 3.5 runtime（运行时）

### 3.5.1 Session

一个会话 = 一个存储条目 + 一个 Kernel + 一条事件队列（`queue.SimpleQueue`）。

```python
s.send(text, *, sync=False)          # 首轮 run / 多轮追加 user + resume
s.events(since_seq=None)             # 实时订阅 / 回放后再接实时
s.approve(call_id, ok, remember=False)
s.cancel()                           # 软停 + 释放等待中的审批
s.history() / s.meta / s.wait() / s.close()
```

- **多轮不改内核**：往记录里 append 一条 `user` 消息，再把 `history` 交给内核；
- **同一会话同时只跑一轮**（并发 `send` 直接报错，不排队）；不同会话可并行（内核无全局状态）；
- **`sync=True`**：在调用线程里跑（脚本/批量跑题用，省掉跨线程事件分发）。

### 3.5.2 事件（两条来源，都带 seq）

| 来源 | 帧 |
|---|---|
| 实时 | 内核事件（`assistant` / `tool_start` / `budget` / `assistant_delta` …）+ `approval_request` + `result` |
| 回放 | 记录行（`message` / `compacted` / `retry`…），`done` → `result`，`checkpoint` 跳过 |

### 3.5.3 审批策略

两层分开：

- `Tool.requires_approval` 决定「进不进审批通道」；
- `ApprovalPolicy.require` 决定「走通道时要不要真的打扰前端」——不在名单里的直接放行。

`remember=True` 时批准一次就把工具从名单里拿掉，**每个会话一份策略拷贝**（不串会话）。

### 3.5.4 元数据

`<id>.meta.json`（JSONL）或 `sessions` 表（SQLite）：`id / title / created_at / updated_at /
rounds / last_message / status`。读不到或坏了返回默认值——元数据坏了不能让会话打不开。

---

## 4. 关键契约（冻结，1.0.0 起）

破坏以下任一项 → MAJOR +1：

1. `Kernel(...)` 构造参数；`Task` / `Budget` / `Result` 字段与 `reason` 枚举；
2. `dispatch(name, args) -> str` 与 `tools=[{"type":"function",...}]` schema；
3. 事件 `kind` 与携带字段；
4. JSONL v1 行格式；
5. `check_rewrite` 的允许/拒绝规则；
6. `build(workspace, artifacts_dir, deny=...)` 与四个工具的入参。

**事件清单**（17 种）：

```
step_start  assistant  assistant_delta  tool_start  tool_end  retry  budget
metering_gap  success_error  healed  compacted  llm_truncated  record_error
external_usage  resume_mismatch  done  fatal
```

---

## 5. 性能模型

### 5.1 基准（同机、交替、多轮取最小）

| 基准 | 1.0.2 | 1.7.0 |
|---|---|---|
| `Kernel.run` 21 步 ×30 | 7.97 ms | **7.96 ms（-0.4%）** |
| `Recorder.append` ×2000 | 18.47 ms | 18.31 ms |
| `check_rewrite` ×200（200 单元） | 166.5 ms | 163.7 ms |
| `parse_text_calls` ×2000 | 10.91 ms | 10.68 ms |
| `dispatch read_file` ×500 | 31.7 ms | 31.9 ms |
| `render 20KB` ×2000 | 21.8 ms | 21.8 ms |

**结论：分层与目录拆分本身零成本**（差异在噪声内）。

### 5.2 runtime 层（`scripts/bench_runtime.py`）

| 场景 | 21 步一轮 |
|---|---|
| `Kernel`（无 recorder） | 0.25 ms |
| `Kernel + Recorder` | 1.09 ms |
| `Session`（异步，默认） | 5.35 ms |
| `Session(sync=True)` | **1.78 ms** |

- 异步多出的 ~4.3ms 是**跨线程事件分发**（`send` 立刻返回的代价；子线程跑 CPU 密集循环，
  主线程每次被唤醒要抢 GIL）。真实模型每步 200ms 时 <0.1%；
- 脚本 / 批量跑题用 `sync=True`，几乎零额外开销。

### 5.3 红线

模块化/重构只许切在两类位置：

1. **非热路径**：CLI、驱动、记录重建、示例、类型与 `__all__`；
2. **一次性开销**：构造 / `resume` / 进程启动。

禁止在「每步 / 每次工具调用 / 每个 token」路径上加间接层、数据转换、校验或闭包。
已经踩过的坑：注入点用 `lambda` 捕获 `self` 造引用环，让 `Kernel.run` 慢 12.7%；
`_chat_with_retry` 每步现造闭包，慢 4.1%。两者都已修。

已有的**正确性**成本不再往上叠：`run_tail` 深拷贝、`check_rewrite` 内容指纹、
`Recorder` 的锁 + flush + stat、`before_call` 快照。

---

## 6. 前端接入

### 6.1 最小 HTTP 方案（伪代码）

```python
rt = Runtime(llm, root="runs", workspace="ws",
             budget=Budget(steps=40, cost=2.0, price_in=1.0, price_out=4.0),
             policy=ApprovalPolicy(require={"exec"}, remember=True))

# 创建 / 列表
POST /sessions            -> {"id": rt.create().id}
GET  /sessions            -> rt.info()

# 发消息（立刻返回，事件走 SSE/WS）
POST /sessions/{id}/messages   {"text": "..."}   -> s.send(text)

# 事件流（SSE）：断线重连带 since_seq
GET /sessions/{id}/events?since_seq=N
    for ev in s.events(since_seq=N):
        yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

# 审批 / 取消 / 历史
POST /sessions/{id}/approve  {"call_id": "...", "allowed": true, "remember": true}
POST /sessions/{id}/cancel
GET  /sessions/{id}/history  -> s.history()
```

### 6.2 前端要处理的帧

| 帧 | 前端动作 |
|---|---|
| `assistant_delta` | 追加到当前气泡（流式） |
| `assistant` | 该轮回复定稿（含 tool_calls 时清空气泡） |
| `tool_start` / `tool_end` | 显示/收起"正在执行 <工具>" |
| `approval_request` | 弹确认框 → `approve(call_id, ok, remember)` |
| `compacted` | 可选：提示"已压缩上下文" |
| `budget` / `llm_truncated` | 提示"预算/输出到上限" |
| `result` | 一轮结束（reason: answer/success/steps/budget/interrupted/fatal） |
| `fatal` | 会话出错 |

### 6.3 并发注意

- 不同会话可并行（各一个线程，内核无全局状态）；
- 同一会话 `send` 时上一轮没结束会 `RuntimeError`——前端应禁用输入框；
- `sync=True` 只用于脚本；HTTP 服务里**不要**用（会阻塞请求线程）。

---

## 7. 运维与恢复

| 场景 | 怎么做 |
|---|---|
| 进程崩溃 | `Runtime.get(id)` 从存储重建历史；`meta` 一并恢复 |
| 中断（Ctrl-C / cancel） | 软停：当前步收尾、历史已落盘；`reason=interrupted`；可继续 `send` |
| 存储迁移 | `Runtime(store=SqliteStore("runs.db"))`；新老会话可在同一 Runtime 里读（只要 store 支持） |
| 日志排查 | JSONL 是真相：`kind` / `seq` / `step`；`compacted` 行含 `how`；`metering_gap` 行是缺 usage |
| 成本审计 | `Result.cost` / `usage`；`budget` 事件；`external_usage`（压缩等策略花的钱） |

---

## 8. 扩展点

| 想换什么 | 改哪里 |
|---|---|
| 模型供应商 | 实现 `chat(messages, tools) -> dict`（+ 可选 `chat_stream`），注册到 `ProviderRegistry` |
| 工具 | `Tool(...)` + `Registry.register`；内置包在 `tools/builtin.py` |
| 压缩策略 | 实现 `before_call(msgs) -> msgs`，或换掉 `Compressor` 的摘要提示词 |
| 存储 | 实现 `SessionStore` 六个方法，`Runtime(store=...)` |
| 审批 | `Runtime(approval=...)` 回调，或 `ApprovalPolicy` 调整名单 |
| 观测 | `Kernel(on_event=...)`；`Session` 会把事件转成 dict 帧 |

---

## 9. 已知边界与路线

| 边界 | 说明 |
|---|---|
| `exec` 是宿主权限 | 没有 chroot / namespace / 容器；多租户必须先做沙箱 |
| 单进程线程模型 | 没有分布式、没有任务队列；横向扩要自己包 |
| 无多 agent 编排 | 子任务 / 协作不在内核里 |
| 无 token tokenizer | 字符估算（`chars/4`）；预算以 provider 的 usage 为准 |
| 流式是可选能力 | `Kernel(stream=True)` + 适配器实现 `chat_stream` |

**路线**（按依赖顺序）：容器沙箱（`exec` 隔离）→ 多 agent / 子任务编排（runtime 之上）→
WebSocket 原生（现在是前端把 `events()` 转帧）。

---

## 附录 A：目录与行数（1.7.0）

```
cici/
├── engine/      1686    kernel 657 / invariants 248 / parsing 244 / compress 155 /
│                        models 126 / usage 98 / dispatch 54 / events 45 / ports 34
├── providers/   316     llm 254 / registry 51
├── storage/     635     record 219 / sqlite 139 / journal 125 / jsonl 74 /
│                        sqlite_recorder 39 / store 38
├── tools/       912     files 180 / shell 143 / output 132 / tool 125 / builtin 86 /
│                        specs 76 / artifacts 53 / env 49
├── runtime/     553     session 222 / runtime 143 / approval 70 / replay 35 /
│                        meta 34 / policy 33
└── core/        109     兼容层（12 个转发 shim）
```

## 附录 B：常用命令

```bash
cd D:/1/Cici-core-v1.7.0
python3 -m unittest discover -s tests      # 277 用例
python3 -m unittest tests.test_layers      # 分层契约（AST 扫 import）
python3 -m cici.demo                       # 事件流演示

python3 scripts/bench_core.py 3            # 引擎热路径
python3 scripts/bench_tools.py 3           # 工具热路径
python3 scripts/bench_runtime.py 15        # Session 开销（四组对照）

python3 scripts/fuzz_cici.py 200           # 端到端
python3 scripts/fuzz_cici_deep.py 500      # 配置 / 生命周期 / 磁盘
python3 scripts/fuzz_modules.py 1000       # 模块级 8 组
python3 scripts/fuzz_http.py 200           # 网关畸形响应
python3 scripts/fuzz_integration.py 100    # 真工具 × 真内核
python3 scripts/fuzz_tools.py 100          # 工具层
```

## 附录 C：版本历史（关键节点）

| 版本 | 内容 |
|---|---|
| 1.0.0 | 接口冻结 |
| 1.1.0 | 内置压缩策略 `Compressor` |
| 1.1.1 | 目录按层拆分（engine/providers/storage + 兼容层） |
| 1.2.0 | `Tool` 协议 + `Registry` |
| 1.3.1 | `runtime`（Session / Runtime）+ 分层契约测试 |
| 1.4.0 | 会话元数据 + 事件回放；runtime 内部拆分 |
| 1.5.0 | `SessionStore` 协议 + SQLite |
| 1.6.0 | 流式 + `ProviderRegistry` |
| 1.7.0 | 审批策略 + 性能账（`sync` 选项、闭包/队列优化） |
