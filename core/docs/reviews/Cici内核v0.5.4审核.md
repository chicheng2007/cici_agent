# Cici 内核 v0.5.4 审核 + fuzz 震荡

> 审核对象：`D:\1\Cici-core-v0.5.4`（`__version__ = 0.5.4`，上一轮修的 10 条）
> 手段：**手工审核 + 随机 fuzz 双轨**。fuzz 用 100~200 个种子把内核往边界上撞，
> 撞出来的每一条都回到最小复现，再修、再加回归测试。
> 结果：**8 条新问题**（P0 ×1、P1 ×3、P2 ×4），全部已修；交付 `Cici-core-v0.5.5`，**162 用例全绿**（内核 112、工具 50）。
> fuzz：v0.5.4 上 100 个种子 → 27 条失败；v0.5.5 上 200 个种子 → **0 条**。工具层 100 轮 × 20 操作 → 0 条。

---

## 0. fuzz 是怎么搭的

`scripts/fuzz_cici.py`（内核）随机化的是**内核之外的一切**：

| 维度 | 随机内容 |
|---|---|
| provider | 正常 / 缺 usage / 畸形 usage（`cache_hit > prompt`、负数）/ 400（不可重试）/ 500（可重试）/ list content / 缺 content / 带 `reasoning_content` |
| 工具调用 | id 有或无、arguments 合法 / 嵌套 / 截断 / None / 单引号 / 代码块包裹 / 缺 arguments |
| `before_call` | noop / prune 中间 / prune+摘要 / **原地改内容** / 移动末尾 / 复制旧单元 / 返回 `["bad"]` / 返回 dict / 抛异常 / 返回空 |
| dispatch | 正常 / 抛异常 / 返回 dict / None / bytes / 5KB 长文 |
| 预算 | `steps ∈ {0,1,2,5,40,None}`、`cost ∈ {None,0,1e-4,1}`、`seconds ∈ {None,0.05,1}`、`tokens`、`meter_blind_limit` |
| 记录 | 有 / 无 recorder；35% 概率再 `resume` 一次 |

每次 run 后断言 9 条不变量：run 不抛、配对自洽（`verify_pairing`）、可 JSON 序列化、
**发给 provider 的每一次历史都配对自洽且可序列化**、不含被压缩器改写的内容（`POISON` 标记）、
记录可重建（`load_state == Result.messages`）、steps 不越预算、reason 在枚举内、cost 非负。

`scripts/fuzz_tools.py`（工具层）：随机工作区（敏感文件、符号链接、二进制、3MB 文件、超长名）
+ 随机操作（`read_file` / `write_file` / `list_dir` / `exec` 白名单命令），断言不抛、返回 str、
可序列化、敏感内容不泄漏、越界写不动外部文件。

跑法：

```bash
cd D:/1/Cici-core-v0.5.5
python3 scripts/fuzz_cici.py 200      # 200 个种子
python3 scripts/fuzz_tools.py 100     # 100 轮 × 20 操作
```

---

## 摘要

| 编号 | 严重度 | 位置 | 一句话 | fuzz seed |
|---|---|---|---|---|
| K9 | **P0** | `kernel.py:169` | 哨兵 `added` 是插入顺序（反的）→ JSONL 重建的对话顺序与内存相反 | 1028, 1040 |
| K10 | P1 | `kernel.py:250` | `check_rewrite` 只拦带 `tool_call id` 的搬运；纯文本消息可以重排/复制 | 1044 |
| K11 | P1 | `kernel.py:400` | `Budget(steps=None)` → `TypeError` 逃出 `run()` | 1000+ （15/100） |
| K12 | P1 | `llm.py:77` | provider 返回 list content → `AttributeError: 'list' has no 'strip'` | 1009, 1079, 1093 |
| K13 | P2 | `kernel.py:545` | `resume` 空日志抛 `ValueError`（其它错误都是 fatal） | — |
| K14 | P2 | `kernel.py:341` | `request_stop` 的 `_stop` 从不清除 → 同一实例复用第二次 run 被秒杀 | — |
| K15 | P2 | `llm.py:157` | 多行 `Action:` 第一条的 tail 取到正文末尾 → 参数必然解析失败 | — |
| K16 | P2 | `record.py:81` | 消息里出现 `datetime` 等不可序列化字段 → `json.dumps` 抛 `TypeError` 带走 run | — |

---

## 1. P0

### K9 哨兵落盘顺序与内存相反

**现象。** 软停 / 步数用尽时，`_finish` 会给未执行的 tool_call 补哨兵并落盘：

```python
added = heal_orphan_tool_calls(msgs)   # 原地插入
for m in added:
    self._record("message", step, m)
```

`heal_orphan_tool_calls` 为了插对位置，是**倒着插**的（`sorted(key=(-pos, -order))`），
`added` 因此是「插入顺序」，与历史里的先后正好相反。落盘顺序 = 插入顺序，
于是用 `load_state` 重建出来的历史与 `Result.messages` 不一致。

**复现**（fuzz seed 1028，`load_state` 重建 7 条，第 5、6 条互换）：

```
内存: {tool_call_id: id_537, name: echo}     重建: {tool_call_id: id_716, name: look}
内存: {tool_call_id: id_716, name: look}     重建: {tool_call_id: id_537, name: echo}
```

**影响。** 违反不变量 4「JSONL 即真相」。后果是 resume 时模型看到的 tool 顺序与中断前不同；
两个哨兵内容一样时看不出来，但真实场景里一次软停可能补不同工具的哨兵（如上），
顺序错会让模型把结果对错工具。

**修法。** 插入完成后按 `id()` 在 `msgs` 里重新收集一遍，返回真正的历史顺序
（消息对象唯一，`id()` 判定不会误匹配）：

```python
wanted = {id(m) for m in added}
added = [m for m in msgs if id(m) in wanted]
```

**回归测试。** `TestHealOrder` 两条：三条 tool_call 的返回顺序为 `c1,c2,c3`；
带 recorder 时 `load_state(path)["messages"] == r.messages`。

---

## 2. P1

### K10 `check_rewrite` 放过了「重排 / 复制旧单元」

**现象。** 压缩钩子的护栏只对**带 `tool_call id`** 的单元敏感：

```python
if any(_unit_ids(unit) & old_ids for unit in added):     # 只拦带 id 的
```

纯文本单元（assistant 的叙述、user 的补充、system 摘要）没有 id，于是：

```python
old = [system, user, "早期证据", "后一句"]
new = [system, user, "后一句", "早期证据"]        # 交换 → (True, "prune+append")
new = [system, user, "早期证据", "早期证据"]      # 复制 → (True, "append")
```

**影响。** 前者破坏「历史永不重排」（0.4.0 的核心不变量之一），缓存前缀全废；
后者让同一段内容在上下文里出现两遍，模型自己也会困惑。压缩器不需要恶意，
一个「保留最近 K 条 + 收尾摘要」写得糙一点就会踩到（下一个条目就是）。

**修法。** 追加单元的**内容指纹**不得与任何旧单元相同：

```python
old_sigs = {_unit_sig(u) for u in old_units}
if any(_unit_sig(unit) in old_sigs for unit in added):
    reasons.append("追加单元是旧单元的副本（重排或重复）")
```

`_unit_sig` 用 `json.dumps(sort_keys=True)`，非 JSON 字段退化到 `repr`（宁可漏判不误拒）。

**既有测试依赖了这个漏洞。** `test_keep_last_units_compatible_with_prune_summary` 的
`compact = msgs[:2] + msgs[-2:] + [摘要]` 在历史只有 2 条时会把 `system`/`user` 再贴一遍——
v0.5.4 把它当成合法的 `append` 接受，测试因此"通过"。修法是给 compact 加长度门槛
（`len(msgs) <= 4` 原样返回），测试意图（`keep_last_units` 下 `prune+append` 仍能过）不变。

**回归测试。** `TestCompactionRejectReorder` 三条：交换拒、复制拒、正常的 `prune+append` 仍为 `prune+append`。

### K11 `Budget(steps=None)` 抛出 `TypeError`

`for step in range(1, budget.steps + 1)`，`steps=None` → `None + 1`。
fuzz 100 个种子里命中 15 次，是**最高频的逃逸面**——`Task.budget` 由外部组装，
`steps=None` 是很自然的"不限步数"写法。

修法：`total_steps = max(0, int(budget.steps or 0))`，非法值按 0 步处理（`reason="steps"`，
`steps=0`），而不是抛出去。顺带支持 `"2"` 这种字符串。

### K12 provider 返回 list content → `AttributeError`

`sanitize` 对非 str 的 `content` 原样保留（多模态 provider 会这么返回），
然后 `tool_calls_of` → `parse_text_calls` → `_is_pure_call` 里 `content.strip()` 炸：

```
AttributeError: 'list' object has no attribute 'strip'
```

fuzz seed 1009 / 1079 / 1093。修法：`_is_pure_call` 与 `parse_text_calls` 先判类型，
非 str 直接不解析（历史里仍保留原样，交给 provider 自己）。

---

## 3. P2

### K13 `resume` 空日志抛 `ValueError`

`resume` 里其它错误都返回 `Result(reason="fatal")`，只有这条 `raise ValueError`——
调用方（CLI / driver）得处理两种失败形状。统一为 fatal。

### K14 `request_stop` 跨 run 残留

`_stop` 只在 `request_stop()` 里置 True，**从不清除**。软停 → 改预算 → 再 `run()` 时，
第二次 run 在第一步就 `interrupted`，而且没有任何提示。修法：在 `_finish`（所有退出路径的
统一出口）复位。测试 `TestStopIsPerRun`：预设 stop → 第一次 interrupted → 第二次正常 `answer`。

### K15 多行 `Action:` 的第一条参数被吞

```
Action: look
{"path": "a"}
Action: read_file
{"path": "b"}
```

第一条的 `tail = content[m.end():]` 一直取到正文末尾，`loose_json` 取「第一个 `{` 到最后一个 `}`」
→ `Extra data (pos 14)` → 回填「参数不是合法 JSON」，第一步工具永久不执行。
ReAct 风格一次给两步的模型会陷入"重试 → 同样失败"。

修法：tail 截止到下一行 `Action:`（`actions[idx + 1].start()`）。

### K16 记录不可序列化 → run 被带走

策略往消息里塞 `datetime` / `Path` 这类对象（完全合法：`check_rewrite` 只比对，
不要求 JSON 化），`Recorder.append` 的 `json.dumps` 抛 `TypeError` 直接终止 run。
违反不变量 4「任何时刻 messages 可序列化」。修法：写盘加 `default=str` 兜底。

---

## 4. 已知问题（未改）

| 项 | 说明 |
|---|---|
| `Recorder` 无文件锁 | 两个 `Recorder` 同时续写同一 JSONL 时 `seq` 都从 1 起跑（实测 `[1, 1]`），`_rebuild` 的 `seq > ckpt_seq` 过滤会丢消息。单进程单题不会踩；要修得加 `flock` / 开放时重扫尾部水位 |
| `finish_reason == "length"` 被当正常 | provider 因输出上限截断时，内核不知道，`answer` 是半句、判据失败也没有痕迹。建议 `chat()` 带出 `finish_reason`，内核记一条 `llm_truncated` 事件（属事件面扩展，留给下一版） |
| `_iter_lines` 深分页 | 从 20MB 文件第 N 行读仍要顺序扫过前 N 行；流式、内存安全，只是慢 |
| `KERNEL.md` / `TOOLS.md` 版本滞后 | 头部仍写 0.4.3 / 0.5.0，与 `__version__` 脱节（VERSIONING 说版本号唯一来源是 `__init__.py`，但文档头部没跟上） |
| `run_tail` 在 resume 时为空 | 上一轮的 D1 仍未决：`resume` 后判据看不见上一段 run 的 flag |

---

## 5. 复核过、确认没问题的部分（fuzz 也没打穿）

- `_kill_tree` 的进程组 kill（上一轮修的）：fuzz 的 `exec` 白名单命令不会超时，
  但 100 轮 × 20 操作没有任何残留进程。
- 工具层路径边界：`.ENV`、`credentials`、`.ssh/id_rsa`、`sub/../../outside.txt`、
  绝对路径、300 字符长名、符号链接指向外部——100 轮里无一泄漏，越界写一个都没成。
- 输出上限：`yes` / 3MB `cat` / 二进制 256 字节全表，`render` 不超 2MB，且能落 artifact。
- 压缩护栏的其余闸门：头部保护、`keep_last_units` 对齐、旧 id 复用、`verify_pairing`
  ——fuzz 里 `before_call` 有 11 种变体，没有一次把非法历史送进 provider。
- `heal_orphan_tool_calls` 的多段插入位置（同一 assistant 多个孤儿、多个 assistant 相邻）仍然正确，
  只是返回顺序修了（K9）。

---

## 6. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v0.5.5\` | 修好的版本（`__version__ = 0.5.5`，CHANGELOG 已加条目），**162 用例全绿** |
| `D:\1\Cici-core-v0.5.5\scripts\fuzz_cici.py` | 内核 fuzz（200 种子 0 失败） |
| `D:\1\Cici-core-v0.5.5\scripts\fuzz_tools.py` | 工具层 fuzz（100 轮 × 20 操作 0 失败） |
| `D:\1\Cici-core-v0.5.4\` | 上一轮版本，原样保留 |
| `D:\1\Cici-core-v0.5.5.patch` | `0.5.4 → 0.5.5` 全量补丁 |

```bash
cd D:/1/Cici-core-v0.5.5
python3 -m unittest discover -s tests      # 162 tests OK
python3 scripts/fuzz_cici.py 200           # 0 条失败
python3 scripts/fuzz_tools.py 100          # 0 条失败
```
