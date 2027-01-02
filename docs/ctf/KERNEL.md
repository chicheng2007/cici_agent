# Cici 内核文档

> 版本：ctf v0.62.0（2026-12-31）
> 对应代码：`cici/core/kernel.py`、`cici/core/context.py`、`cici/core/guards.py`、`cici/core/llm.py`、`cici/core/events.py`、`cici/core/record.py`
> 测试：`tests/ctf/unit`（629 用例，其中 `unit/core` 166；`cd ctf && python3 -m unittest discover -s ../tests/ctf/unit`）

**0.4.3 相对 0.4.2**：代码审核（`Cici内核v0.4.2代码审核.md`）的 F1–F4。三条都是上一轮 fix 只覆盖主路径：
合成 id 跨进程撞名、`<tool_call>` / `Action:` 两条语法把 envelope 当参数、同一段多孤儿顺序颠倒。

**0.4.2 相对 0.4.1**：代码审核（`Cici内核v0.4.1代码审核.md`）跑出来的真 bug。
最关键的一条：**文本伪调用没有回填到 `assistant.tool_calls`**，导致历史里出现孤儿 `tool_call_id`——
真 provider 直接 400，且会让压缩永久拒收那段历史。

**0.4.1 相对 0.4.0**：第四遍复审的三条小项——压缩自己花的钱当场兜住、外部用量事件带缓存/思考字段、跨 run 累积判据的边界写清楚。

**0.4.0 相对 0.3.1**：把「压缩启用之后必须回头补的账」补齐。
- **两个视图**：`msgs`（模型视图，可压缩）与 `run_tail`（判据视图，只增），压缩不再吃判据。
- **prune+append**：支持「丢前段 + 末尾追加摘要」，一次只开一个 epoch。
- **checkpoint**：压缩时写完整快照，`load_messages` 从最近快照起重建，压缩不会白做。
- 小契约：快照比对（原地改也认）、头部单元保护、追加不许复用旧 id、`keep_last_units` 位置对齐、`report_external_usage`、盲区比例止损。

---

## 0. 模块布局 & 唯一装配点

```
cici/
├── core/        kernel / llm / events / record（内核本体）
│   ├── kernel.py   循环 / 分派 / 计费 / solved / 收尾（只留壳与薄委托）
│   ├── context.py  历史不变量（heal / verify / units / check_rewrite）+ 压缩应用 apply_before_call + 初始消息
│   ├── guards.py   L1 RepeatGuard / L2 StageReview / L3 Stagnation + call_sig / looks_failed / cmd_signature
│   └── llm.py / events.py / record.py
├── drivers/     general（通用提示词、回答判据与摘要规则）、ctf（判据 / prompt / writeup / 脱困）、compact（上下文压缩）、assemble（Kernel 唯一装配点）
├── tools/       工具层
├── cli/         runner / bridge/（protocol / tools / workspace / session）/ chat / main / multi / bench / config / probe
├── providers.py 模型供应商 / 密钥 / 上下文窗口 / 价格知识（无 CLI 依赖）
├── skills.py    技能加载 / 热载
└── mcp.py       MCP 接线
```

**`Kernel` 构造只允许在 `drivers/assemble.py` 里**：`build_kernel()` 统一挂压缩器、`state_facts` 与
`compactor.on_usage`；`swap_llm()` 同步换模型后的 `kernel.llm` / `compactor.llm` / `context_tokens`；
runner / bridge / chat / main 只传 `Assemble` 开关，不再各自手写一份参数子集。

---

## 1. 内核是什么

一个循环 + 一份消息历史 + 一次模型调用。

**内核只做四件事**：维护历史、调模型、分派、判断停。

**内核不做的事**（刻意排除）：

| 不做 | 由谁做 |
|---|---|
| 认识具体工具 | 外部 `dispatch` 函数 |
| 认识 CTF / flag / 题型 | driver（`Task.success`） |
| 做计划、拆任务、编排 CoT | 模型 |
| 组装 prompt / 压缩策略 | driver |
| 管理并发、调度超时 | 工具层 |
| 截断工具输出 | 工具层（默认实现必须带） |

**两个视图，是 0.4.0 最重要的结构**：

```
msgs      模型视图：可被 before_call 压缩，管上下文长度与缓存
run_tail  判据视图：本次 run 每条新消息都 append，压缩无权动它
```

不分离的后果：一次 `prune` 让 `msgs` 左移，`msgs[since:]` 位置索引错位，
**早期已经拿到的 flag 会被压缩吃掉**，判据再也看不见 —— 等于把赢的题错报成没赢。

---

## 2. 快速上手

```python
from cici import Kernel, Task, Budget, OpenAILLM, Recorder

def dispatch(name: str, args: dict) -> str:
    return args.get("text", "") if name == "echo" else f"未知工具 {name}"

kernel = Kernel(
    llm=OpenAILLM(base_url="https://api.deepseek.com", api_key="TOKEN", model="deepseek-flash"),
    dispatch=dispatch,
    tools=[{
        "type": "function",
        "function": {"name": "echo", "description": "回显",
                     "parameters": {"type": "object", "properties": {"text": {"type": "string"}}}},
    }],
    on_event=lambda e: print(e),
    keep_last_units=4,      # 压缩时最近 4 个单元必须原样（缓存红利兜底）
)

with Recorder("runs/demo.jsonl", model="deepseek-flash") as rec:
    kernel.recorder = rec
    result = kernel.run(Task(
        instruction="把 hello 回显给我",
        budget=Budget(steps=10, cost=0.5, price_in=1.0, price_out=4.0,
                      price_in_cached=0.02, meter_blind_limit=3),
        success=lambda tail: any("flag{" in str(m.get("content", "")) for m in tail),
    ))

print(result.reason, result.answer, result.cost, result.cache_hit_rate)
```

演示：`python3 -m cici.demo`。

---

## 3. 数据结构

### 3.1 Task

```python
@dataclass
class Task:
    instruction: str
    workspace: Path = Path(".")
    success: Callable[[list[dict]], bool] | None = None   # 收到的是 run_tail
    budget: Budget = Budget()
    resume_from: Path | None = None
```

`success(run_tail)`：**只看本次 run 新增的消息**，与压缩无关；题面 instruction 永远不在其中。

> ⚠️ **但 `run_tail` 包含工具读入的一切文本**：模型 `read_file(README)` / `exec grep "flag{"` 都会把文件内容带进来。
> 所以题面示例、干扰 flag、二进制里的假串都可能让宽泛子串匹配**假阳**（misc1 实跑第一次就撞了：
> 2 步就 success，因为 README 里写了 `flag{...}` 被工具读进了历史）。
> **driver 侧默认判据应是精确匹配**（`cici/drivers/ctf.py: make_check(expect)`），
> 正则只作“不知道具体 flag”的探索模式兜底。

### 3.2 Budget

```python
@dataclass
class Budget:
    steps: int | None = None               # None = 不限步数
    tokens: int | None = None
    seconds: float | None = None
    cost: float | None = None
    price_in: float = 0.0
    price_out: float = 0.0
    price_in_cached: float | None = None   # None = 与 price_in 相同
    meter_blind_limit: int = 3             # 连续缺 usage 的止损阈值，0 = 不限
    meter_blind_ratio: float = 0.3         # 估算成本占比超过它 → metering unreliable
```

`steps=None`（默认）表示不限步数。主循环每轮重读 `budget.steps`，因此运行时可以修改
（bridge 的 `{"type":"budget"}` / TUI `/step`），下一步生效、不打断当前步。
`Kernel(budget_wrapup=True)`（默认）在 steps/tokens/cost/seconds 撞线时先做一次纯文本收尾（见 §4）。

计费：`((prompt-cache_hit)*price_in + cache_hit*price_in_cached + completion*price_out) / 1e6`。

**缺 usage 时按估算计费，不是 0**：有历史用「累计成本 / 已用步数」，无历史用 `budget.cost / steps`。
两条止损线：

- **连续线**：连续 `meter_blind_limit` 步没有 usage → `Result(budget, error="metering blind")`
- **比例线**：累计估算成本 > `meter_blind_ratio × cost`（且已有真实用量）→ `Result(budget, error="metering unreliable")`
  这条防「有/无/有」的闪断绕过连续阈值。

口径：**缺 usage 只会低估真实成本，可能超预算**，所以必须有止损，不要说成「不会超支」。

### 3.3 Result

```python
@dataclass
class Result:
    reason: str      # answer | success | steps | budget | interrupted | fatal
    answer: str | None
    messages: list[dict]   # 模型视图（压缩后的最终态）
    steps: int
    usage: dict      # prompt / completion / cache_hit / cache_miss / reasoning / total
    cost: float
    error: str | None
```

属性：`ok`、`reasoning_tokens`、`cache_hit_tokens`、`cache_miss_tokens`、
`cache_hit_rate`（**只统计有量测的步，盲区步不进分母**）、`last_text`（最后一条有内容的 assistant 正文）。

| reason | answer | 可续跑 |
|---|---|---|
| `answer` | 正文 | — |
| `success` | 正文或 None | — |
| `steps` / `budget` | 收尾文本（wrapup 成功）或 **None**（取 `last_text`） | 是 |
| `interrupted` / `stalled` / `fatal` | **None**（取 `last_text`） | 是 |

### 3.4 Event

| kind | 携带字段 | 时机 |
|---|---|---|
| `step_start` | （resume 时 `resumed_from`, `messages`） | 每步开始 |
| `assistant` | `content`, `tool_calls`, `synthetic` | 模型回话后 |
| `tool_start` | `name`, `arguments` | 工具执行前 |
| `tool_end` | `name`, `chars`, `error`, `repeat_count` | 工具执行后（`repeat_count>0` = 原地打转；`stagnation_window<=1` 时恒 0，即关闭） |
| `tool_blocked` | `name`, `args` | L1：相同工具+参数连续失败达到 `repeat_block_after`，本次未执行（v0.32.0） |
| `retry` | `attempt`, `delay`, `error` | 模型调用失败将重试 |
| `budget` | `limit`(`seconds`/`tokens`/`cost`/`wrapup_failed`), `used` / `error` | 预算超限；收尾调用失败（`wrapup_failed`） |
| `metering_gap` | `streak`, `estimated_cost` 或 `reason` | 缺 usage / 字段错配 |
| `success_error` | `error` | 判据抛异常 |
| `solved` | `answer` | 命中 success（交互式只标记+广播，不结束会话） |
| `healed` | `count` | 补齐孤儿 tool_call |
| `compacted` | `ok`, `how`, `before`, `after`, `epoch`, `error` | 压缩处理结果 |
| `external_usage` | `source`, `cost`, `cache_hit_tokens`, `reasoning_tokens` | 策略回报的内部用量 |
| `resume_mismatch` | `problems`, `strict` | 续跑校验不一致 |
| `awaiting_input` | `text`, `usage`（v0.56.0：回合累计 tokens） | 交互式模型答完、等待用户下一句 |
| `done` | `reason`, `answer`, `cost`, `usage`（v0.56.0：回合累计 tokens） | 结束 |
| `fatal` | `error` | 不可恢复 |

`checkpoint` 只是记录 kind（Recorder 写，内核不 emit）。

> `stagnation_window`：漂动窗口大小。`<= 1` 时窗口装不下第二次出现，`repeat_count` 恒为 0
> （等价关闭、不报错，容易误以为失效）；想真看到重复信号至少设 3。
>
> 防打转守卫实现位于 `cici/core/guards.py`：L1 `RepeatGuard`（相同工具+参数连续失败硬拦截）、
> L2 `StageReview`（每 N 次工具结果做一次阶段复核）、L3 `Stagnation`（命令特征相似度 streak +
> 同命令同结果 `repeat_count`）；`kernel.py` 上的同名方法都是薄委托。

---

## 4. 循环

```
msgs = [system] + ([user] 若首次运行)
run_tail = []                      ← 判据视图，只增
heal_orphan_tool_calls(msgs) → 落盘 + healed（resume 与首跑共用）

while budget.steps is None or step < budget.steps:   # 每轮重读；运行时改下一步生效
    ├─ request_stop?                 → interrupted
    ├─ before_call(msgs)?            → 快照比对（内容身份），合格则 checkpoint + 开 epoch
    ├─ 并入 report_external_usage 的用量
    ├─ cost 超限?（压缩自己花的钱当场拦）→ _budget_stop
    ├─ 超 seconds?                   → _budget_stop
    ├─ emit step_start
    ├─ msg = llm.chat(...)           → 失败退避重试，尽则 fatal
    ├─ usage 抽取 / 计费（缺 usage → 估算 + 两条止损线）
    ├─ clean = sanitize(msg)
    ├─ record + append 到 msgs 与 run_tail
    ├─ calls = tool_calls_of(clean, valid_names)
    ├─ emit assistant
    ├─ 盲区止损（连续 / 比例）        → budget
    │
    ├─ 无 calls：
    │     success(run_tail)? → success（正文带 flag 也走这里）
    │     否则               → answer
    │
    ├─ 有 calls：逐条执行（软停 / max_calls_per_step 时剩余补哨兵，同时进两个视图）
    │
    ├─ success(run_tail)?            → success      ← 判据先于预算
    ├─ tokens / cost / seconds 超限?  → _budget_stop
    └─ 长工具跑完再查一次秒        → _budget_stop

自然结束 → _budget_stop("steps")；所有退出路径 → _finish：heal + 落盘 done
```

**预算耗尽收尾（v0.35.0，对齐 prtseek worker.go:156）**：`steps` / `tokens` / `cost` / `seconds`
撞线时不再直接 `_finish`，而是 `_budget_stop` 注入一条【宿主】提示（「预算即将耗尽…」）后以
`tools=[]` 调一次模型，让模型用纯文本收拾已确认结论（候选 flag / 已验证 / 已排除 / 阻塞点）。
收尾正文进 `msgs` 与 `run_tail`；若命中 `success` 判据则 `reason="success"`，否则仍按
`steps`/`budget` 结束但 `answer` 为收尾文本。只做一次（`_wrapped`），交互式（带 `inbox`）不做；
`budget_wrapup=False` 可关；收尾调用抛 `LLMError` 不影响退出并 emit
`budget(limit="wrapup_failed")`。

**运行中替换基础系统提示（`set_system(text)`，v0.53.0）**：把 `msgs[0]`（system）的 base 换成新文本（`self.system = text`、`_sys_base = text`、`_sys_suffix_applied = None` 强制下次重写），与 `set_system_suffix` 叠加成 `新 base + "\n\n" + suffix`；供 TUI `/ctf` 在通用提示与 CTF 提示间切换。

**运行中系统规则（`set_system_suffix(extra)`，v0.52.0）**：系统提示词在会话开始时固定，
但某些模式（如团队模式队长职责）需要在运行中切换。`kernel.set_system_suffix(extra)` 只记录
`system_suffix`（`extra.strip()`，`""` = 撤销）；下一步调模型前 `_sync_system_suffix(msgs)`
检测到变化时，把 `msgs[0]["content"]`（system）改写成
`原 system + "\n\n" + suffix`（撤销则还原为原 system）。首次应用时记下 `_sys_base`，
之后反复开/关/换规则都基于这份原名拼接，不会重复拼接；只在规则变化的步骤改写一次前缀，
代价是前缀缓存失效一次（模式切换不频繁，可接受）。不动 `_initial_messages`，recorder
不重记 `msgs[0]`；`resume` 从 transcript 读到的旧 system 会在新 kernel 应用 suffix 时再次拼上；
`run()` 开头重置 `_sys_base` / `_sys_suffix_applied`。CTF bridge 用它承载
`TEAM_SYSTEM_RULES`（`/settings` 开 Agent Team、`/team on` 设置，`/team off` / 关设置清空）。

**顺序上的四个刻意**：

1. **判据先于预算早退**：赢在超支那一步要记 `success`。
2. **盲区止损在落盘之后**：本步输出不丢，历史仍能续跑。
3. **长工具后再查一次秒**：不为下一轮工具步多付模型调用（v0.35.0 起仅允许一次纯文本 wrapup）。
4. **判据读 `run_tail`，不读 `msgs`**：压缩不能吃掉成绩。

---

## 5. 六条不变量

> 实现位于 `cici/core/context.py`（`heal_orphan_tool_calls` / `verify_pairing` / `units_of` /
> `check_rewrite` / `apply_before_call`）；`cici/core/kernel.py` 顶部 re-export 旧名。

### 5.1 每个 tool_call 必有配对 tool 消息

模型返回 `tool_calls` 后，内核为每个 call 追加 `{"role":"tool","tool_call_id":<id>}`，顺序与 id 一致，即使工具崩溃。

**文本伪调用要回填**：模型把调用写在 `content` 里时，`tool_calls_of` 合成的 calls 会在
`_record` 之前写回 `assistant.tool_calls`。
不回填的话，历史里会出现「tool 消息引用了一个从未声明过的 id」——
下一轮真 provider 直接 400，`verify_pairing` 也会让压缩永久拒收这段历史。

两个细节：

- **id 跨进程唯一**：每个 run 生成一个 `uuid4` salt 拼进合成 id（`fake_1-<salt>`）。
  `llm` 层的计数器是**进程内**的，CLI / resume 每次都是新进程，只靠计数器会撞名，
  而 `verify_pairing` 按顺序增删、检不出「两个 turn 用同一个 id」。
- **arguments 用解析后的对象，不用 raw**：`<tool_call>` 的 raw 是外层 envelope、
  `Action:` 的 raw 带前导换行，直接抄会把 envelope 当成工具参数。

**退出时统一自愈**：`heal_orphan_tool_calls()` 从后往前扫**每一个** assistant-with-tool_calls
（不是只补最后一段），把哨兵插在各自的 tool 块末尾。
同一段里多个孤儿按原顺序插入（`insert` 会右推，所以组内倒序插），保证 tool 消息顺序与
`tool_calls` 数组一致。写 `healed` 记录 + 事件。
`request_stop`、`max_calls_per_step`、超预算、fatal、SIGINT 全部走同一条路径。

> 测试：`test_tool_call_pairing`、`test_multi_call_stop_heals_orphans`、`test_heal_orphan_tool_calls`、`test_heal_recorded_as_tool_message`

### 5.2 历史只追加，前缀永不变

`msgs` 只 append；例外有二：`before_call` 压缩（受 §6 内容身份校验约束）与
`set_system_suffix` 仅改写 `msgs[0]`（system）的受控前缀（v0.52.0；只在运行中规则变化时改一次，
其余历史消息不动）。
判据视图 `run_tail` 完全不受压缩影响。

> 测试：`test_append_only`、`test_inplace_edit_rejected`、`test_noop_before_call_keeps_epoch`、`test_tail_survives_compaction`

### 5.3 reasoning 不进历史

> 测试：`test_reasoning_not_in_history`、`test_reasoning_tokens_metered`

### 5.4 任何时刻历史可序列化

JSONL 即真相；压缩时写 `checkpoint` 快照，重建从最近快照起算。

> 测试：`test_resume_from_jsonl`、`test_seq_stable_across_resume`、`test_checkpoint_written_on_next_epoch`、`test_load_messages_prefers_checkpoint`、`test_resume_after_prune_history_equivalent`

### 5.5 预算单点计数

> 测试：`test_steps_exhausted`、`test_cost_budget`、`test_cache_priced_billing`、`test_usage_missing_not_zero`、`test_metering_overspend_guard`、`test_blind_accumulated_ratio_stop`、`test_external_usage_reported_charged`

### 5.6 异常不逃逸

工具异常回填、非法参数不执行、模型异常退避重试、判据异常留痕、观测异常吞掉。
`max_retries` 是「额外重试次数」，`0` 表示不重试但**仍打一次**（内部 `max(1, n)`）。
记录格式过新（`FormatError`）也归到 `Result(fatal)`，不是裸异常。

> 测试：`test_tool_exception_fed_back`、`test_bad_json_arguments_not_executed`、`test_retry_then_success`、`test_fatal_after_retries`、`test_success_exception_contained`

---

## 6. 上下文压缩钩子（before_call）

> 校验与压缩应用实现在 `cici/core/context.py`（`apply_before_call` / `check_rewrite` /
> `verify_pairing`），内核经同名薄委托 `_apply_before_call` 调用。

```python
Kernel(..., before_call=f, keep_last_units=K)
```

### 6.1 引用语义

内核在调用前 `copy.deepcopy` 一份快照，**判据永远以「快照 vs 返回值」为准**。
策略可以原地改 `msgs` 再返回同一个 list，也可以返回新 list，两种都合法。
（否则 `new is old` 会让 `==` 恒真，所有压缩都被误判成 `noop`。）

### 6.2 允许的四种结果

`check_rewrite(snapshot, new, keep_last_units)` 把历史切成**不可分割单元**
（assistant turn + 它的全部 tool 消息），按内容身份比对：

| how | 条件 | 动作 |
|---|---|---|
| `noop` | 逐条完全相等 | 接受，**不开 epoch**（缓存不白丢） |
| `prune` | new 是 old 单元序列的严格子序列 | 接受，写 checkpoint + 开 epoch |
| `append` | 旧单元全保留，只在末尾追加新单元 | 同上 |
| `prune+append` | 保留一段旧单元 + 末尾追加若干全新单元 | 同上，**一次一个 epoch** |
| 拒绝 | 中间插入 / 原地改保留字节 / 同时删改 / 复用旧 id / 删头 / 破坏 keep_last | 拒收，用原历史 + `compacted{ok:false}` |

`prune+append` 是**摘要压缩的标准形状**（丢掉前 20 个单元 + 追加一条 `[前情摘要]`）。
不认它，压缩器只能分两个 epoch 做，等于把 §6.4 的缓存代价踩两遍。

**硬约束**：

- `units_of(msgs)[0]`（system）与 `[1]`（首条 user）**永不可删、不可改**——删了模型失锚或丢题面。
- 追加单元的 `tool_call id` 不得复用旧 id（否则配对错乱）。
- `keep_last_units=K`：**保留段（kept）的末尾 K 位**必须与 old 的末尾 K 位逐字节相等。
  注意不是 `new` 的末尾——否则「保留旧单元 + 末尾追加摘要」这种标准压缩会被追加单元顶掉位置、必然违规。
- 返回值必须通过 `verify_pairing()`。
- 抛异常 → `compacted{ok:false}`，保持原历史。

### 6.3 检查点

每次成功压缩：`Recorder.checkpoint(new_msgs, step)` → 写一行完整历史快照 + `epoch += 1`。
重建时 `load_messages` 从末尾最近的 checkpoint 起算，再叠加其后 seq 更大的 `message` 行。
没有 checkpoint 的老文件退回「全部 message 行」，兼容 0.2/0.3 的记录。

没有它，压缩后再 resume 会重建出「压缩前 + 压缩后新写的」，等于压缩白做。

### 6.4 成本注脚

**压缩不是免费的：一次 epoch ≈ 一整轮全价 prompt。**
用 `Result.cache_hit_rate` 盯住：红利率掉下来，说明压缩在赔钱。
建议触发阈值放在 `prompt_tokens` 的高分位，而不是每步都试。

### 6.5 策略内部调模型

如果压缩器自己调 LLM（生成摘要），必须调用：

```python
kernel.report_external_usage("compact", usage_dict)
```

否则内核报告的 cost 是错的，`--budget 2` 就是假预算。内核会把这份用量并入
`usage_total`、`cost`，并写 `external_usage` 记录（事件带 `cache_hit_tokens` / `reasoning_tokens`，
所以外部调用命中的缓存也进 `cache_hit_rate`）。

**并入之后立刻查 `cost`**：压缩一旦把预算顶超，当步就停，不再付一次模型调用。

### 6.6 ctf 侧接入（runner / bridge / chat）

- `drivers.compact.Compactor` 作为 `before_call`，窗口由 `providers.context_window_for(model, base_url, api_key)` 取
  （`CICI_CONTEXT_WINDOW` → `CONTEXT_TOKENS` → 探端点 `/models`·`/props`·`/health`×0.8 → 128K 兜底；v0.57.0）；
  压缩成功后 `state_facts` 用共用 `compact.state_facts_of(kernel, step, cwd)` 注入宿主状态
  （`step / cwd / solved / failed_routes`）。
- `runner` / `bridge` / `chat` 都挂 `compactor.on_usage = kernel.report_external_usage`。
- `bridge` 的 `/model` 切换或重建 LLM 时同步 `compactor.llm` 与 `compactor.context_tokens`；
  `_forward_event` 把 `compacted` 转成 `status`（`上下文已压缩：before → after 条` / `压缩未生效`）。
- `/resume` 重建 kernel 时为新 `llm` 创建新 `Compactor` 并挂上。

> 测试：`test_prune_plus_summary_append_ok`、`test_prune_then_edit_still_rejected`、
> `test_added_unit_cannot_reuse_old_id`、`test_head_unit_never_pruned`、
> `test_before_call_mutates_by_ref_ok`、`test_keep_last_units_position`、
> `test_broken_pairing_rejected`、`test_good_compaction_accepted`、
> `test_state_facts_of_kernel_fields_and_cap`、`test_kernel_compactor_state_facts_and_compacted_status`

---

## 7. dispatch 契约

```python
def dispatch(name: str, args: dict) -> str | Any
```

1. **同步、阻塞**，内核单线程单任务。
2. 返回字符串最好；非字符串会被 `json.dumps`。
3. 抛异常可以，内核捕获成文本；别抛 `SystemExit`。
4. **不要自己管预算**；错误信息要留给模型。
5. **输出要自己截断落盘**（1M 上下文也扛不住 `binwalk` 几 MB）。

文本伪调用护栏：只认「整条 content 是纯调用体」且「工具名在 `tools` 名单内」。

> 测试：`test_fake_text_call_detected`、`test_json_in_answer_not_executed`、`test_unknown_tool_name_not_synthetic`

---

## 8. 记录格式（JSONL v1）

```json
{"v":1,"run_id":"a1b2c3","model":"deepseek-flash","epoch":0,
 "seq":37,"step":3,"t":1764720000.123,"kind":"message","data":{...}}
```

| 字段 | 含义 |
|---|---|
| `v` | 格式版本；读到更新的 → `FormatError` |
| `run_id` | 同文件续写时继承 |
| `model` | 产生该行的模型 |
| `epoch` | 每次成功压缩 +1；打开已有文件时从 `max(epoch)` 播种 |
| `seq` | 全局单调，跨 resume 递增，重放排序的权威 |
| `step` | 本次 run 的循环局部计数 |

`kind`：`message`、`checkpoint`、`retry`、`fatal`、`metering_gap`、`success_error`、`solved`、
`healed`、`compacted`、`external_usage`、`resume_mismatch`、`done`。

`checkpoint.data.msgs` 是完整历史快照；`message` 行是增量。

**恢复会话（v0.52.2）**：CLI 与 bridge 通过 `load_state(path, include_internal=True)` 单遍重建消息，同时取得全文件最大 epoch 和 seq。`Recorder` 续写和 `Kernel.resume` 复用此次扫描；`load_state(path)` 默认仍只返回五个字段。`load_meta` 只读到首条带 run_id 的记录。

**打开已有 transcript 只扫高水位（v0.52.1）**：`Recorder` 构造时走 `_scan_metadata(path)` 只取
meta（第一条带 `run_id` 的行）/ `max(epoch)` / `max(seq)`，不再全量 `read_events`（大 transcript 启动
不随全量增长）；`read_events()` 本身改为逐行流式读（返回值不变）。

> 测试：`test_seq_stable_across_resume`、`test_compacted_recorded`、`test_heal_recorded_as_tool_message`

---

## 9. 续跑语义

```python
kernel.resume(path, task=None, instruction=None, strict=None) -> Result
```

- **JSONL 即真相**：从最近 checkpoint（没有就全部 message 行）重建，含 system，不重复前置。
- 载入后先 `heal_orphan_tool_calls`，孤儿调用不会导致 400。
- **自动建 Recorder**：调用方没传时同路径新建，继承 `run_id`、播种 `seq`/`epoch`。
  建失败**不静默**：直接 `Result(fatal, error="续跑的记录不可写: ...")`——
  用户以为续跑成功但磁盘没写，下一次断线整段增量全丢，比报错严重得多。
- 内核持有的 Recorder 由内核负责关：`kernel.close()`。
- 校验：`v` 太新 → `FormatError`；`model` / `instruction` 不一致 → `resume_mismatch`（默认留痕，`strict` 时 fatal）。
- `run_tail` 在 resume 后从空开始累积（只统计本次 run 新增）。
- 跨模型续跑的 400 安全性依赖 `probe.py` 验证（不同 tokenizer / 消息格式）。
- **`run_tail` 的范围是「本次 run 新增」，这是设计边界不是缺口**：
  若判据需要跨 run 累积（「至少两个 flag」「完成 5 步动作」），请把持久计数器放在 driver 外部状态里
  （如工作区一个 `progress.json`）并在 `success` 里读取。内核刻意不为跨 run 判据提供视图——
  正是这一点让 §3.1 / §6 / §9 三者能干净成立。

> 测试：`test_resume_no_double_system`、`test_resume_rejects_other_challenge`、`test_resume_autocreates_recorder_and_seeds_seq`

---

## 10. 模型层（`llm.py`）

`OpenAILLM(base_url, api_key, model, extra_body=None, temperature=None, timeout=180)`
统一 `POST /chat/completions` + Bearer；`extra_body` 透传各家 thinking 开关；失败转 `LLMError`。

| 函数 | 作用 |
|---|---|
| `loose_json(raw)` | dict 直通 → 剥 ``` → 取首尾 `{}` → 单引号修复 |
| `_is_pure_call(content)` | 整条 content 是否纯调用体 |
| `parse_text_calls(content, valid_names, require_pure=True)` | 文本伪调用兜底 + 白名单 |
| `tool_calls_of(msg, valid_names)` | 统一出口 |
| `extract_usage(raw)` | 统一 usage + clamp + `anomalies` |
| `sanitize(msg)` | 进历史前清洗 |

`extract_usage` clamp：`cache_hit < 0` 或 `> prompt` → 按 0 计（保守）并记 `anomalies`，
由 `metering_gap` 留痕。`USAGE_FIELD_HINTS` 是五家字段候选表，probe 后按实测修正。

#### 实测 1：DeepSeek 官方（2026-12-08，`tests/ctf/profile/usage_matrix.json`）

- usage 字段：`prompt_tokens` / `completion_tokens` / `total_tokens` /
  `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens` /
  `prompt_tokens_details.cached_tokens` / `completion_tokens_details.reasoning_tokens`
- **思考 token 已包含在 `completion_tokens` 里**（实测 completion=36、reasoning=34）
  → 计费只按 completion 算，不要重复加 reasoning
- `tool_calls[].function.arguments` 是 JSON 字符串，id 形如 `call_00_...`
- 模型调工具时 `content` 是空字符串（不是 None）；历史里 None 与空串两种都被接受
- 支持并行 `tool_calls`（实测一次返回 2 个）—— 内核仍串行执行、按顺序回填
- `thinking: {"type": "enabled"}` 与 `reasoning_effort: "high"` 均生效，响应带 `reasoning_content`

#### 实测 2：阿里云百炼聚合（`qwen4-max` / `glm-5.4` / `kimi-k3.1-pro`）

三家字段**完全一致**：

```
{prompt_tokens, total_tokens, completion_tokens,
 prompt_tokens_details: {cached_tokens, text_tokens[, image_tokens]},
 completion_tokens_details: {reasoning_tokens}}
```

- **没有 `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens` 对**，只有 `cached_tokens`
  → `cache_miss = prompt - cached`（`extract_usage` 的 fallback 路径）
- 思考 token 同样已含在 `completion_tokens` 内
- 同样：调工具时 content 是空串；None 与空串历史都接受；支持并行 tool_calls；
  `thinking` / `reasoning_effort` 透传均生效
- **跨模型续跑验证通过**：`qwen4-max` 生成的 `assistant(tool_calls) + tool` 历史
  直接喂给 `glm-5.4`，返回 200（`tests/ctf/profile/cross_model.json`）
  → 同平台内换模型 resume，至少消息结构层面不会被拒

未验证：MiniMax 官方直连、以及跨 tokenizer 差异更大的组合（如 DeepSeek ↔ GLM 直连）。
填上对应 key 后跑 `python3 tests/ctf/scripts/probe.py <provider>` 即可。

> 测试：`loose_json` ×4、`test_tool_call_tag`、`test_sanitize_keeps_tool_calls`、`test_extract_usage_variants`、`test_cache_hit_over_prompt_clamped`

---

## 11. 已知缺口（v0.44.4）

原 v0.6.0 列出的内核侧缺口已基本清零：

| # | 项 | 状态 |
|---|---|---|
| 1 | 工具层 | 完成（`cici/tools/`：`exec` 基础 + `files` / `py` / `elf_evidence` / `disasm` / `http` / `session` / `skill` / `get_hint` / MCP 按需） |
| 2 | 真实模型验证 | 完成（`probe` 覆盖 DeepSeek + 百炼三家；跨模型 resume 已验证） |
| 3 | CLI 入口 | 完成（9 个子命令：run / chat / bridge / batch / compare / report / resume / bench / probe） |
| 4 | SIGINT | CLI 主线程执行单任务时，默认 Ctrl+C 请求软停，收尾后终止批次（退出码 130）；不覆盖自定义信号处理器 |
| 5 | 压缩策略 | 完成（`drivers.compact.Compactor` 已接 runner / chat / bridge；`state_facts` 注入） |
| 6 | 流式 | 完成（默认 SSE 流式，`CICI_STREAM=0` 可关；`CICI_STREAM_IDLE_TIMEOUT` 空闲超时） |
| 7 | 工具输出截断 | 完成（头 50KB + 尾 10KB，2000 行上限，env `CICI_TOOL_HEAD_CHARS/TAIL_CHARS` 可调，全量落 artifact） |
| 8 | resume 只能从末尾续 | 按需（当前按 JSONL 追加续跑 / checkpoint 重建） |
| 9 | 默认判据必须精确匹配 | 完成（`make_check(expect)`；CLI 用 challenge.yaml 的 `expect`，宽松匹配需显式 `--allow-loose`） |
| 10 | 停滞观测 | 完成（L1 `RepeatGuard` / L2 `StageReview` / L3 `Stagnation` + 脱困；`tests/ctf/unit/core/test_guards.py`） |

当前 CTF agent 的剩余缺口（沙箱 / 多 agent / flag 提交 / 评测数据等）见 [`GAPS.md`](GAPS.md)。

---

## 12. 测试覆盖（164 用例）

`tests/ctf/unit/core/`（`cd ctf && python3 -m unittest discover -s ../tests/ctf/unit/core`）：

```
tests/ctf/unit/core/test_kernel.py                 77 条：主循环 / 预算 / 判据 / resume / before_call / 计量 / 审计 / 解析 / 交互 / 畸形输入
tests/ctf/unit/core/test_compaction.py             18 条：判据视图、prune/append 形状、checkpoint、契约与计量
tests/ctf/unit/core/test_regressions.py            14 条：伪调用配对、keep_last 兼容、记录修复、resume 加固、demo
tests/ctf/unit/core/test_guards.py                 10 条：L1 RepeatGuard / L2 StageReview / L3 Stagnation / call_sig / looks_failed / cmd_signature
tests/ctf/unit/core/test_synth_and_heal.py          8 条：合成 id 唯一、参数形状、孤儿顺序、构造守卫
tests/ctf/unit/core/test_context.py                 6 条：initial_messages / as_tool_call / apply_before_call / state_facts
tests/ctf/unit/core/test_repeat_block.py            6 条：L1 相同工具参数连续失败硬拦截 + 配置
tests/ctf/unit/core/test_stage_stall.py             4 条：L2 阶段复核 + stalled
tests/ctf/unit/core/test_budget_wrapup.py           4 条：预算耗尽收尾
tests/ctf/unit/core/test_interactive_solved.py      3 条：交互式 solved 不退出
tests/ctf/unit/core/test_state_facts.py             3 条：压缩后注入宿主状态
tests/ctf/unit/core/test_system_suffix.py           4 条：set_system_suffix 运行中追加/撤销/resume（v0.52.0）
tests/ctf/unit/core/test_record_scan.py             3 条：_scan_metadata 与全量一致 / 缺文件与 _safe_int / Recorder 续写继承高水位（v0.52.1）
tests/ctf/unit/drivers/test_general.py              9 条：通用提示词/is_general_prompt/answer_check（用户输入与工具输出不算）/SUMMARY_PROMPT（v0.52.3）
tests/ctf/unit/core/test_set_system.py              4 条：set_system 运行中替换基础系统提示 / 空串忽略 / 与 suffix 叠加（v0.53.0）
```

其余内核相关测试分布在 `tests/ctf/unit/`（kernel 薄委托 / assembly / compact / bridge / chat 等）
与 `tests/ctf/legacy/`（373 条历史穷尽测试）。
