# Cici 内核文档

> 版本：1.6.0（2026-12-09）
> 模块（按层，单向依赖，无环）：`cici.engine`（循环 / 数据类 / 不变量 / 解析 / 用量 / 分派 / 事件 /
> 端口 / 压缩策略）→ `cici.storage`；`cici.providers` → `cici.engine.ports`；
> `cici.runtime`（Session / Runtime）→ `tools` / `engine`；**每层只依赖相邻的下一层**；
> `cici.core` 是兼容层（转发到上述三个包）
> 测试：`tests/`（161 内核用例 + 63 工具用例 + 10 运行时用例，`python3 -m unittest discover -s tests`）
> fuzz：`scripts/fuzz_cici.py`、`fuzz_cici_deep.py`、`fuzz_http.py`、`fuzz_integration.py`、`fuzz_tools.py`

**1.0.0**：0.5.11 的接口冻结版（无代码改动）。冻结清单见 `CHANGELOG.md` 的 `[1.0.0]` 条目。

**0.5.8 相对 0.4.3**：四轮审核 + fuzz（`Cici内核v0.5.3/0.5.4/0.5.5/0.5.6审核.md`）的 24 条修复。
重点：判据视图与模型视图**对象解绑**（压缩器原地改也污染不到判据）、HTTP 层异常一律转 `LLMError`、
`exec` 杀进程组、压缩护栏拦「重排/复制旧单元」、`Recorder` 无锁也不撞 `seq`、
日志坏字节/拼接行不再毁历史、`finish_reason=length` 留痕（`llm_truncated`）、
续跑判据可选用整段历史（`Task.judge_history`）。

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

两个视图在**对象层面**也必须解绑：`run_tail` 存深拷贝。否则 `before_call` 原地改
`msgs` 里的 dict 时，`msgs` 会被快照回滚、`run_tail` 却留着改动 —— 判据被污染且无法回滚。

`Task.judge_history=True` 时 `run_tail` 以整段历史为种子（续跑场景：上一段 run 已经拿到的
flag 不在「本次新增」里）。默认关，行为与 0.4.x 一致；开启后判据会看到 `system`/首条 `user`，
所以 system prompt 里不能写 `flag` 字样。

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

### 3.2 Budget

```python
@dataclass
class Budget:
    steps: int = 40
    tokens: int | None = None
    seconds: float | None = None
    cost: float | None = None
    price_in: float = 0.0
    price_out: float = 0.0
    price_in_cached: float | None = None   # None = 与 price_in 相同
    meter_blind_limit: int = 3             # 连续缺 usage 的止损阈值，0 = 不限
    meter_blind_ratio: float = 0.3         # 估算成本占比超过它 → metering unreliable
```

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
| `steps` / `budget` / `interrupted` / `fatal` | **None**（取 `last_text`） | 是 |

### 3.4 Event

| kind | 携带字段 | 时机 |
|---|---|---|
| `step_start` | （resume 时 `resumed_from`, `messages`） | 每步开始 |
| `assistant` | `content`, `tool_calls`, `synthetic` | 模型回话后 |
| `assistant_delta` | `delta` | 流式增量（`Kernel(stream=True)` 且适配器实现了 `chat_stream`） |
| `tool_start` | `name`, `arguments` | 工具执行前 |
| `tool_end` | `name`, `chars`, `error`, `repeat_count` | 工具执行后（`repeat_count>0` = 原地打转；`stagnation_window<=1` 时恒 0，即关闭） |
| `retry` | `attempt`, `delay`, `error` | 模型调用失败将重试 |
| `budget` | `limit`(`seconds`/`tokens`/`cost`), `used` / `note` | 预算超限；`step=0` 且带 `note` = 配置警告（如价格为 0 时 cost 预算不生效） |
| `metering_gap` | `streak`, `estimated_cost` 或 `reason` | 缺 usage / 字段错配 |
| `success_error` | `error` | 判据抛异常 |
| `healed` | `count` | 补齐孤儿 tool_call |
| `compacted` | `ok`, `how`, `before`, `after`, `epoch`, `error` | 压缩处理结果 |
| `external_usage` | `source`, `cost`, `cache_hit_tokens`, `reasoning_tokens` | 策略回报的内部用量 |
| `llm_truncated` | `model` | 模型输出被 provider 截断（`finish_reason=length`）；只留证据，不自动重试 |
| `resume_mismatch` | `problems`, `strict` | 续跑校验不一致 |
| `done` | `reason`, `answer`, `cost` | 结束 |
| `fatal` | `error` | 不可恢复 |

`checkpoint` 只是记录 kind（Recorder 写，内核不 emit）。

> `stagnation_window`：漂动窗口大小。`<= 1` 时窗口装不下第二次出现，`repeat_count` 恒为 0
> （等价关闭、不报错，容易误以为失效）；想真看到重复信号至少设 3。

---

## 4. 循环

```
msgs = [system] + ([user] 若首次运行)
run_tail = []                      ← 判据视图，只增
heal_orphan_tool_calls(msgs) → 落盘 + healed（resume 与首跑共用）

for step in 1..budget.steps:
    ├─ request_stop?                 → interrupted
    ├─ before_call(msgs)?            → 快照比对（内容身份），合格则 checkpoint + 开 epoch
    ├─ 并入 report_external_usage 的用量
    ├─ cost 超限?（压缩自己花的钱当场拦，不再付一次模型调用）
    ├─ 超 seconds?                   → budget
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
    ├─ tokens / cost / seconds 超限?  → budget
    └─ 长工具跑完再查一次秒

自然结束 → steps；所有退出路径 → _finish：heal + 落盘 done
```

**顺序上的四个刻意**：

1. **判据先于预算早退**：赢在超支那一步要记 `success`。
2. **盲区止损在落盘之后**：本步输出不丢，历史仍能续跑。
3. **长工具后再查一次秒**：不多付一次模型调用。
4. **判据读 `run_tail`，不读 `msgs`**：压缩不能吃掉成绩。

---

## 5. 六条不变量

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

`msgs` 只 append；唯一例外是 `before_call`，受 §6 内容身份校验约束。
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

> 测试：`test_prune_plus_summary_append_ok`、`test_prune_then_edit_still_rejected`、
> `test_added_unit_cannot_reuse_old_id`、`test_head_unit_never_pruned`、
> `test_before_call_mutates_by_ref_ok`、`test_keep_last_units_position`、
> `test_broken_pairing_rejected`、`test_good_compaction_accepted`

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

`kind`：`message`、`checkpoint`、`retry`、`fatal`、`metering_gap`、`success_error`、
`healed`、`compacted`、`external_usage`、`resume_mismatch`、`done`、`llm_truncated`。

并发：`Recorder` 不加文件锁，但每次写前比对文件大小，被别的实例追加过就从尾部重取 `seq` 水位，
两个实例交替写同一文件也不会撞号。重建按**权威 `run_id`** 过滤，拼接进来的其它 run 的行会被忽略。

`checkpoint.data.msgs` 是完整历史快照；`message` 行是增量。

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

#### 实测 1：DeepSeek 官方（2026-12-08，`profile/usage_matrix.json`）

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
  直接喂给 `glm-5.4`，返回 200（`profile/cross_model.json`）
  → 同平台内换模型 resume，至少消息结构层面不会被拒

未验证：MiniMax 官方直连、以及跨 tokenizer 差异更大的组合（如 DeepSeek ↔ GLM 直连）。
填上对应 key 后跑 `python3 scripts/probe.py <provider>` 即可。

> 测试：`loose_json` ×4、`test_tool_call_tag`、`test_sanitize_keeps_tool_calls`、`test_extract_usage_variants`、`test_cache_hit_over_prompt_clamped`

---

## 11. 已知缺口（v0.4.0）

| # | 缺口 | 影响 | 计划 |
|---|---|---|---|
| 1 | 没有任何真实工具 | 干不了活 | 工具层（下一个能力项） |
| 2 | 没发过真实模型请求 | thinking 参数、usage 字段、跨模型 400 全未验证 | `probe.py` |
| 3 | 无 CLI 入口 | 只能 `-m cici.demo` | 跟工具层一批 |
| 4 | SIGINT 未接管 | 历史侧由 `_finish` 的 heal 兜住；`kill -9`/OOM 是唯一残余例外，resume 时也会补哨兵 | 信号处理：置标志 + flush |
| 5 | ~~压缩策略未实现~~ | 1.1.0 起 `cici/compress.py` 提供默认策略（头 + 最近 K + 摘要） | 已实现 |
| 6 | 无流式 | 长任务看不到增量 | UI 层 |
| 7 | 工具输出截断归工具层 | 现在无防护 | 工具层必须带默认实现 |
| 8 | `resume` 只能从末尾续 | 不能从任意步分叉 | 按需 |

---

## 12. 模块划分与性能红线

`cici/core` 按职责分文件（模块图见文首）：`models`（数据）/ `invariants`（历史护栏）/
`parsing`（宽松解析）/ `usage`（计费字段）/ `dispatch`（工具分派）/ `journal`（读取重建）/
`record`（写入器）/ `llm`（HTTP 后端）/ `kernel`（循环与钩子）。

切分只允许落在两类位置：

1. **非热路径**：CLI、驱动、记录重建、示例、类型注解与 `__all__`；
2. **一次性开销**：构造 / `resume` / 进程启动。

禁止在「每步 / 每次工具调用 / 每个 token」路径上增加间接层、数据转换、校验或闭包。

基准：`scripts/bench_core.py`。改动前后各跑一次（两版交替、随机顺序、多轮取最小），
差异必须落在噪声内。已经踩过的坑：注入点用 `lambda p: ... self.llm ...` 捕获 `self`，
`Kernel` 与闭包成环、只能等 GC，`Kernel.run` 实测慢 12.7%；换成
`functools.partial(Recorder, model=...)`（只捕获值）后回到 +0.3%。

已有的**正确性**成本不属于"模块化预算"，不再往上叠：`run_tail` 深拷贝、`check_rewrite`
的内容指纹、`Recorder` 的 `flock` + `stat`、`before_call` 的快照比对。

## 13. 测试覆盖（139 用例）

```
tests/core/test_kernel.py
  TestLoop        10 条：配对、异常回填、非法参数、伪调用、reasoning、只追加、单步上限
  TestBudget      9 条：步数/费用/缓存计价/思考 token/缺 usage/软停/重试/超时
  TestSuccess     5 条：判据切片、题面不误触发、正文 flag、赢在超支步、判据异常
  TestResume      6 条：重建、不双插 system、跨题拒绝、seq 稳定、重放、heal
  TestBeforeCall  2 条：配对破坏拒收、合法压缩通过
  TestMetering    3 条：缺 usage 不记 0、盲区止损、字段错配 clamp
  TestAudit       7 条：原地改拒收、noop 不减 epoch、compacted/healed 落盘、answer=None、
                        resume 自动播种、keep_last 强制执行
  TestParsing     7 条：宽松解析 ×4、文本标签、sanitize、usage 变体
tests/core/test_compaction.py
  TestTailView    2 条：判据视图不被压缩影响、只增不减
  TestShapes      6 条：prune+append、改字节仍拒、旧 id 复用拒、头部保护、单元切分、noop
  TestCheckpoint  3 条：checkpoint 落盘、优先 checkpoint 重建、压缩后 resume 等价
  TestContracts   3 条：原地改识别、keep_last 位置对齐、外部用量计费
  TestMeteringLines 4 条：比例止损、红利率分母、压缩超支当场停、外部用量事件字段
tests/core/test_regressions.py
  TestSyntheticPairing   3 条：伪调用回填后配对自洽、合成 id 唯一、resume 后仍自洽
  TestKeepLastCompat     3 条：keep_last>0 时 prune+append 仍通、仍拦尾部被删、直接调用
  TestRecordFixes        4 条：epoch 播种、done 只记一次、FormatError→fatal、max_retries=0 仍打一次
  TestResumeHardening    3 条：Recorder 不可写→fatal、跨模型检测、多段孤儿全补
  TestDemoPath           1 条：demo 真能走到 success
tests/core/test_synth_and_heal.py
  TestSyntheticIdDurability 2 条：跨 run 唯一、resume 后不撞旧 id
  TestSyntheticArgsShape    3 条：`<tool_call>` 回填内层参数、`Action:` 无前导空白、plain JSON 不变
  TestHealOrder             2 条：同一 assistant 多孤儿按序、多 assistant 按序
  TestConstructorGuards     1 条：负数 stagnation_window 不炸
```
