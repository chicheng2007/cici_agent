# Cici

> 模块化的 agent 引擎：一个循环、一份消息历史、一次模型调用。
> 不绑定供应商、不绑定工具、不绑定 UI。当前版本 **1.7.1**，接口已冻结。

Cici 只做四件事：**维护历史、调模型、分派工具、判断停**。
它不认识 CTF，不认识 flag，不认识具体工具——那些都在外面。

```
你的 UI / 服务
      ↓ 事件流（16 种 kind）
   Kernel  ← 你注入的：LLM、dispatch、tools、before_call、Recorder
      ↓
  JSONL 运行记录（可回放、可续跑）
```

---

## 它不是什么

- **不是交互式 CLI**：没有 REPL、没有多轮对话循环。一次 `run(Task)` 一个任务，跑完返回 `Result`。
- **不是沙箱**：`exec` 以宿主权限执行（见「边界」）。
- **不是框架**：没有 runtime、没有会话管理、没有 HTTP 层。这些是你要在外面搭的。

它是一块可以塞进任何后端的**引擎**。

---

## 最小示例（离线，零依赖）

```python
from cici import Budget, Kernel, MockLLM, Task, answer, call

def dispatch(name, args):
    return "flag{demo}" if name == "look" else f"未知工具 {name}"

kernel = Kernel(
    llm=MockLLM([call("look", {"path": "."}), answer("找到了：flag{demo}")]),
    dispatch=dispatch,
    tools=[{"type": "function",
            "function": {"name": "look", "description": "看一眼",
                         "parameters": {"type": "object", "properties": {}}}}],
)

result = kernel.run(Task(instruction="看看工作区", budget=Budget(steps=5)))
print(result.reason, result.answer, result.cost)
# answer 找到了：flag{demo} 0.0
```

跑现成的演示：

```bash
python3 -m cici.demo
```

---

## 接真实模型 + 内置工具

```python
from pathlib import Path

from cici import Budget, Compressor, Kernel, OpenAILLM, Recorder, Task
from cici.tools import build

tools, dispatch = build(workspace=Path("challenge"),
                        artifacts_dir=Path("runs/r1/artifacts"))
llm = OpenAILLM(base_url="https://api.deepseek.com",
                api_key="TOKEN", model="deepseek-chat")

with Recorder("runs/r1.jsonl", model=llm.model) as rec:
    kernel = Kernel(llm=llm, dispatch=dispatch, tools=tools, recorder=rec,
                    on_event=lambda e: print(e), keep_last_units=4)
    # 长题必备：历史超过 12 个单元就把中段压成摘要
    kernel.set_before_call(Compressor(
        OpenAILLM(base_url="https://api.deepseek.com", api_key="TOKEN", model="deepseek-flash"),
        trigger_units=12, keep_last_units=4))

    result = kernel.run(Task(
        instruction="找出 flag",
        budget=Budget(steps=40, cost=2.0, price_in=1.0, price_out=4.0),
        success=lambda tail: any("flag{" in str(m.get("content")) for m in tail),
    ))

print(result.reason, result.answer, f"¥{result.cost:.4f}")
```

断点续跑（`kill -9` 之后也能接着跑）：

```python
kernel.resume("runs/r1.jsonl", task=Task(instruction="找出 flag", judge_history=True))
```

---

## 运行时（1.3.0）

前端要的「会话」在这里：

```python
from cici import Budget, OpenAILLM, Runtime

rt = Runtime(OpenAILLM(base_url="...", api_key="TOKEN", model="deepseek-chat"),
             root="runs", workspace="challenge",
             budget=Budget(steps=40, cost=2.0, price_in=1.0, price_out=4.0))

s = rt.create()                    # 新会话；rt.get("id") 打开已有会话（从磁盘恢复历史）
s.send("帮我找 flag")
for ev in s.events():              # {"type": "assistant" | "tool_start" | "approval_request" | ...}
    push(ev)                       #   前端转成 SSE / WebSocket 帧
s.send("再看看 .env")              # 多轮：追加 user 消息再续跑
s.approve(call_id, True)           # 审批（exec 默认需要）；s.cancel() 中断
s.history()                        # 消息列表
s.meta                             # {"id","title","rounds","updated_at","status",...}
rt.info()                          # 会话列表（按更新时间倒序）

# 断线重连：先回放 seq > n 的记录行，再接实时
for ev in s.events(since_seq=last_seq):
    push(ev)
```

`Runtime.list()` / `info()` 列出会话；`approval=` 可以直接注入外部裁决回调，
不注入就走 `approval_request` 事件等前端。

审批策略（1.7.0）：

```python
from cici.runtime import ApprovalPolicy
rt = Runtime(llm, policy=ApprovalPolicy(require={"exec", "write_file"}, remember=True))
s.approve(call_id, True, remember=True)   # 本会话后续同类工具不再问
```

`Tool.requires_approval` 决定「进不进通道」，`ApprovalPolicy.require` 决定「问不问」；
不在名单里的只读工具直接放行。每个会话一份策略拷贝，「记住」不串会话。

> ⚠️ **审批默认 fail-open**：`Tool.requires_approval` 只是标记位，真正拦截靠上层注入
> `approval` 回调（`Runtime(approval=...)` 或 `Session` 的事件等待）。
> 直接用 `Registry + Kernel` 而不注入回调 = **直接执行**（`exec` 能 `rm -rf $HOME`）。
> 需要"没回调就拒绝"的语义，就在自己的 dispatch 外包一层。

脚本 / 批量跑题时用 `s.send("...", sync=True)`：在调用线程里跑，省掉跨线程事件分发
（一轮 21 步：异步 5.3 ms、同步 1.8 ms、裸内核 1.1 ms）。`scripts/bench_runtime.py` 能量它。

存储可换（1.5.0）：

```python
from cici.storage.sqlite import SqliteStore
rt = Runtime(llm, store=SqliteStore("runs.db"))   # 默认是 JsonlStore("runs/")
```

`SessionStore` 协议只有六个方法（`recorder` / `rows` / `messages` / `meta` / `set_meta` /
`sessions`），两种实现跑同一套测试。

## 目录分层

```
cici/
├── engine/        循环与纯逻辑（1586 行）
│   ├── kernel.py       Kernel：run / resume / 钩子 / 重试 / 收尾
│   ├── models.py       Budget / Task / Result
│   ├── invariants.py   配对、单元切分、check_rewrite（压缩护栏）
│   ├── parsing.py      loose_json / parse_text_calls / sanitize
│   ├── usage.py        各家 usage 字段 → 统一形状
│   ├── dispatch.py     tool_call → 字符串（异常回填）
│   ├── events.py       16 种事件
│   ├── ports.py        LLM Protocol + LLMError（引擎只认端口）
│   └── compress.py     默认压缩策略
├── providers/     模型适配器（llm.py：OpenAI 兼容 + Mock）
├── storage/       存储（SessionStore 协议 + 两种实现）
│   ├── store.py     SessionStore 协议
│   ├── jsonl.py     JSONL 实现（默认）
│   ├── sqlite.py    SQLite 实现
│   ├── sqlite_recorder.py  SQLite 写入器
│   ├── record.py    JSONL 写入器
│   └── journal.py   读取与重建
├── tools/         工具层：Tool 协议 + Registry + 内置 exec/read_file/write_file/list_dir
├── runtime/       会话运行时（1.4.0 内部拆分）
│   ├── session.py   生命周期 + 事件生成器
│   ├── runtime.py   会话目录（create / get / list / info）
│   ├── meta.py      <id>.meta.json（标题 / 轮数 / 时间）
│   ├── replay.py    记录行 → 前端帧（重连用）
│   ├── approval.py  审批通道（事件等待 / 超时 / 取消释放）
│   └── policy.py    审批策略（哪些问、记不记）
└── core/          兼容层：老的 cici.core.* 全部转发到上面三个包
```

依赖严格单向，**每层只和相邻的下一层交互**：

```
runtime    → tools, engine
providers  → engine.ports
engine     → storage
tools      → （叶子）
storage    → （叶子）
```

`tests/test_layers.py` 用 AST 扫 import 守着这条：runtime 里出现 `cici.storage` 就红。

---

## 核心概念

### Task / Result

```python
Task(instruction, workspace=Path("."), success=None, budget=Budget(),
     resume_from=None, judge_history=False)

Result(reason, answer, messages, steps, usage, cost, error)
# reason ∈ answer / success / steps / budget / interrupted / fatal
```

`success(tail)` 拿到的是**判据视图**（`run_tail`）：本次 run 新增的每条消息，压缩无权动它。
`judge_history=True` 时以整段历史为种子（续跑场景：上一段 run 已经拿到的 flag 不在「本次新增」里）。

### 预算

```python
Budget(steps=40, tokens=None, seconds=None, cost=None,
       price_in=0.0, price_out=0.0, price_in_cached=None,
       meter_blind_limit=3, meter_blind_ratio=0.3)
```

四个维度，任一超限即收尾。缺 `usage` 时按估算计费（**不记 0**，记 0 会让预算静默击穿），
连续 3 步没有 usage 就停（`meter_blind_limit`）；估算占比过高也停（`meter_blind_ratio`）。
`price_*` 单位是「元 / 百万 token」。

### 事件流

`on_event` 每步吐事件（`Event(kind, step, data)`）：

```
step_start  assistant  tool_start  tool_end  retry  budget  metering_gap
success_error  healed  compacted  llm_truncated  record_error
external_usage  resume_mismatch  done  fatal
```

UI、日志、监控都只需要消费事件，不用碰内核内部。

### 压缩

`before_call(msgs) -> msgs` 是钩子，内核强制校验它的输出（只许删整单元、末尾追加全新单元、
头部不动、最近 K 个位置对齐、配对自洽）。`Compressor` 是默认策略：

```
system + 首条 user          永远保留
最近 keep_last_units 个单元   永远保留
中段                        摘要模型压成一段 system 摘要，追加末尾
```

摘要失败退化为「只删不追加」，不会把 run 弄崩。压缩自己的 token 通过 `report_external_usage`
计入预算。

### 运行记录

JSONL，一行一个事件，`seq` 全局单调。压缩时写完整 `checkpoint` 快照，重建从最近的快照起算。
坏行跳过（半截 UTF-8 只丢一行）、按 `run_id` 过滤（日志被拼接也不会串题）。

```python
from cici import load_messages, load_state
msgs = load_messages("runs/r1.jsonl")
state = load_state("runs/r1.jsonl")      # 含 meta / seq_high / epoch / run_tail
```

---

## 扩展点

| 想换什么 | 注入什么 |
|---|---|
| 模型 | `llm`：实现 `chat(messages, tools) -> dict`；想要流式再加一个 `chat_stream` |
| 流式 | `Kernel(..., stream=True)`：有 `chat_stream` 就逐 token 发 `assistant_delta` |
| 工具 | `tools=[schema]` + `dispatch(name, args) -> str`；用 `cici.tools.build()` / `make_registry()` / 自己写 |
| 压缩策略 | `kernel.set_before_call(fn)`，或 `Compressor(...).attach(kernel)` |
| 存储 | `recorder_factory=Callable[[Path], Recorder]`（默认 JSONL） |
| 观测 | `on_event=Callable[[Event], None]` |

`Kernel` 本身没有任何全局状态，多个实例可以并行跑（每实例一份历史）。

---

## 工具层

```python
from cici.tools import build, SPECS, TOOL_NAMES

specs, dispatch = build(workspace=Path("challenge"),
                        artifacts_dir=Path("runs/artifacts"),   # 可选，默认 <ws>/.cici-artifacts
                        deny=())                                # 可选，覆盖默认拒绝名单
```

| 工具 | 用途 | 参数 |
|---|---|---|
| `exec` | 执行 shell 命令（宿主权限） | `command`, `timeout` |
| `read_file` | 带行号读文本，可分段 | `path`, `start_line`, `limit` |
| `write_file` | 写/追加，自动建目录 | `path`, `content`, `mode` |
| `list_dir` | 列目录 | `path` |

输出统一走 `render()`：头 6000 + 尾 2000 字符、二进制转 hexdump、超限自动落 artifact。
`exec` 的环境变量走白名单（`AWS_ACCESS_KEY_ID` 之类不会进上下文）。

工具是可插拔的（1.2.0）：

```python
from cici.tools import Registry, Tool, make_registry

reg = make_registry(Path("challenge"), approval=lambda tool, args: ask_user(tool, args))
reg.register(Tool("nmap", "扫端口", {"type": "object", "properties": {}},
                  run=lambda a: my_nmap(a), requires_approval=True))
reg.enable("write_file", False)          # 关掉某个工具
kernel = Kernel(llm, reg.dispatch, tools=reg.specs())
```

`dispatch` 永远返回字符串、永远不抛；`specs()` 只列启用中的；审批回调没注入时 `exec` 直接放行
（与 1.1.x 行为一致）。

---

## 稳定性

**1.0.0 起冻结**，破坏以下任一项 → MAJOR +1：

- `Kernel(...)` / `Task` / `Budget` / `Result` 的字段与 `reason` 枚举
- `dispatch(name, args) -> str` 与 `tools=[{"type": "function", ...}]` schema
- 事件 `kind` 与携带字段
- JSONL v1 行格式（`v/run_id/model/epoch/seq/step/t/kind/data`）
- `check_rewrite` 的允许/拒绝规则
- `build(workspace, artifacts_dir, deny=...)` 与四个工具的入参

`cici.core.*` 是兼容层，老导入路径永远可用；新代码请直接用 `cici.engine` / `cici.providers` / `cici.storage`。

**性能红线**：模块化不许落在热路径上（每步 / 每次工具调用）。已有的 `run_tail` 深拷贝、
`check_rewrite` 内容指纹、`Recorder` 的 `flock` + `stat` 是有意的正确性成本，不再往上叠。

---

## 测试与 fuzz

```bash
python3 -m unittest discover -s tests      # 277 用例
python3 -m cici.demo

python3 scripts/bench_core.py 3            # 热路径基准
python3 scripts/bench_tools.py 3
python3 scripts/fuzz_cici.py 200           # 内核端到端
python3 scripts/fuzz_cici_deep.py 500      # 配置 / 生命周期 / 磁盘
python3 scripts/fuzz_modules.py 1000       # 模块级 8 组
python3 scripts/fuzz_tools.py 100          # 工具层
python3 scripts/fuzz_http.py 200           # 网关畸形响应
python3 scripts/fuzz_integration.py 100    # 真工具 × 真内核
```

---

## 边界

- **`exec` 是宿主权限**：能读整个文件系统、能联网，不是沙箱。假定你信任这台机器、
  只跑自己选的题；不要当多租户服务。
- **流式是可选的**：`Kernel(stream=True)` + 适配器实现 `chat_stream` 才有 `assistant_delta`；
  `OpenAILLM` 默认 `chat` 仍是整段返回。
- **没有 runtime**：多会话、并发调度、审批、取消这些要么你自己包，要么等 `cici.runtime`。
  当前 `request_stop()` 只能软停（当前步收尾、历史已落盘、可 `resume`）。

---

## 路线

1. ~~`tools/tool.py` + `registry.py`：Tool 协议 + 注册表~~（1.2.0）
2. ~~`runtime/`：`Session` / `Runtime`~~（1.3.0）
3. `providers/` 注册表与流式；`storage/` 接口与 SQLite 实现
4. 多 agent 编排、容器沙箱（`exec` 目前是宿主权限）

---

## 版本与变更

- `CHANGELOG.md`：每次改动一行一句话说清为什么
- `KERNEL.md`：内核契约（循环、两个视图、事件、JSONL、续跑、压缩护栏）
- `TOOLS.md`：工具层设计
- `VERSIONING.md`：版本规则
