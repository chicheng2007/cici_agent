# Cici 内核 v0.5.5 深 fuzz 轮

> 审核对象：`D:\1\Cici-core-v0.5.5`（162 用例全绿的上一轮交付版）
> 手段：在上一轮 fuzz 的基础上**加六个维度**再撞 —— 畸形 `tools`、随机压缩参数、
> 软停注入、策略内调模型、resume 链、日志损坏注入。
> 结果：**4 条新问题**（P1 ×2、P2 ×2），全部已修；`Cici-core-v0.5.6`，**169 用例全绿**。
> fuzz 计数：v0.5.5 上 300 种子 → 21 条失败；v0.5.6 上 **500 种子 0 条** +
> 常规 200 种子 0 条 + 工具层 100 轮 × 20 操作 0 条。

---

## 1. 这一轮加了什么

上一轮的 `scripts/fuzz_cici.py` 已经覆盖 provider 撒谎、压缩器违约、预算边界。
这一轮补的是**"内核之外的另一种输入"**——配置、策略生命周期、磁盘：

| 维度 | 随机内容 |
|---|---|
| `tools` schema | 正常 / `function` 是字符串 / 元素是 `None`、`42`、`"str"` / 空名 / 空列表 |
| 压缩参数 | `keep_last_units ∈ {0,1,2,4}`、`max_calls_per_step ∈ {None,1,2}`、`stagnation_window ∈ {0,2,3}` |
| 软停 | `tool_start` 事件后按 15% 概率 `request_stop()`（专打 heal 哨兵与落盘路径） |
| 策略内调模型 | `before_call` 里 20% 概率 `report_external_usage(...)`（压缩器自己花钱） |
| resume 链 | 50% resume 一次，其中 25% 再 resume 一次 |
| 日志损坏 | 30% 往 JSONL 尾部追加：非 UTF-8 字节 / 半截 JSON / 无 `run_id` 的合法 message 行 / 空行 |

跑法：

```bash
cd D:/1/Cici-core-v0.5.6
python3 scripts/fuzz_cici_deep.py 500     # 六个维度全开
```

---

## 2. 新发现

| 编号 | 严重度 | 位置 | 一句话 |
|---|---|---|---|
| K17 | P1 | `record.py:111` | 日志尾部半截 UTF-8 → `load_state` / `resume` 抛 `UnicodeDecodeError`，整份记录永久读不了 |
| K18 | P1 | `record.py:157` | `_rebuild` 不看 `run_id`，拼接/外部插入的行会被拼进历史，配对直接坏 |
| K19 | P2 | `kernel.py:349` | `tools[].function` 不是 dict 时 `Kernel(...)` 构造期 `AttributeError` |
| K20 | P2 | `kernel.py:426` | run 前 / run 之间 `report_external_usage` 的钱被 `run()` 开头的清空丢掉 |

### K17 日志尾部半截 UTF-8 让整份记录永久读不了

`read_events` 用严格的 `read_text(encoding="utf-8")`。进程在写一条**中文**消息中途被杀
（或磁盘写坏一个字节），文件尾留下半截 UTF-8：

```python
with path.open("ab") as fh:
    fh.write(b"\xff\xfe broken bytes\n")
load_state(path)     # UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff ...
Kernel(...).resume(path)   # 同样抛出，不是 Result(fatal)
```

后果比"丢一行"严重得多：整份日志从此不可读，续跑彻底断了；而且 `UnicodeDecodeError`
不是 `FormatError`，`resume` 的 `except FormatError` 接不住，直接逃给调用方。

修法：`errors="replace"`。坏字节变 `U+FFFD`，该行 JSON 解析失败被跳过——
**一个坏字节只丢一行**。`Recorder.__init__`、`load_state`、`load_meta` 走同一入口，一起修好。

### K18 `_rebuild` 不校验 `run_id`

`_rebuild` 只看 `kind == "message"`，不看 `run_id`。于是：

- 日志被 `cat a.jsonl b.jsonl` 拼接（两次 run）→ 两份历史混成一份；
- 外部工具/脚本往日志里插一行 `{"kind":"message","data":{"role":"tool"}}` → 被当成本次 run 的消息。

fuzz 里的表现是「重建比内存多一条」+ `resume` 后 `verify_pairing` 报
`第 N 条 tool 消息引用了不存在的 tool_call_id`（ghost 行没有对应 assistant）。

修法：`_rebuild` 先取权威 `run_id`（`_meta_of` 的第一条），只保留同 `run_id` 的行；
没有 `run_id` 的老格式不参与过滤，保持兼容。

### K19 畸形 `tools` 让 `Kernel(...)` 起不来

```python
Kernel(..., tools=[{"type": "function", "function": "not-a-dict"}])
# AttributeError: 'str' object has no attribute 'get'
```

`tool_names` 的集合推导里 `(t.get("function") or {}).get("name")` 假定 `function` 是 dict。
`tools` 是外部组装的（driver / 配置 / 另一个模型生成的 schema），一个手抖不该让内核构造失败。
修法：逐项类型检查（非 dict、`function` 非 dict、名字非 str 一律跳过）。

### K20 run 前 / run 之间 `report_external_usage` 的钱被丢掉

`run()` 开头 `self._pending_usage = []`。策略在 `run()` 之前（driver 预处理、上一题收尾）
花掉的钱直接消失：

```python
k.report_external_usage("preprocess", {"prompt_tokens": 1000, "completion_tokens": 100})
r = k.run(...)          # cost 只算本次 run 的，1000 token 没进预算
```

修法：不再清空。每步只 `pop` 自己消费的，剩下的留给下一步 / 下一次 run——
这正是 `report_external_usage` 的语义（"策略内部调 LLM，必须回报"），没有理由按 run 边界丢弃。

---

## 3. 修完的验证

| 检查 | v0.5.5 | v0.5.6 |
|---|---|---|
| 单元测试 | 162 | **169**（新增 `tests/core/test_fuzz_round2.py` 7 条） |
| 深 fuzz（六维） | 300 种子 → 21 条失败 | **500 种子 → 0 条** |
| 常规 fuzz | 200 种子 → 0 条 | **200 种子 → 0 条** |
| 工具层 fuzz | 100 轮 × 20 操作 → 0 条 | **100 轮 × 20 操作 → 0 条** |
| `python3 -m cici.demo` | 正常 | 正常 |

---

## 4. 已知问题（三轮累计，未改）

| 项 | 说明 |
|---|---|
| `Recorder` 无文件锁 | 两个 Recorder 同时续写同一 JSONL 时 `seq` 都从 1 起跑（`[1,1]`）。单进程单题不踩；要修得加 `flock` 或 append 前重扫尾部水位 |
| `finish_reason == "length"` 无感知 | provider 因输出上限截断时内核不知道，`answer` 是半句、判据失败无痕迹。需在 `chat()` 带出 `finish_reason` + 新事件（事件面扩展，留给下一版） |
| `run_tail` 在 resume 时为空 | 续跑后判据看不见上一段 run 的 flag（D1）。是 `Task.success` 入参范围的契约变更，需作者拍板 |
| `_estimate_step_cost` 均值低估 | 缺 usage 的估算用历史均值，上下文变长时系统性低估（D2） |
| 无价格时 `cost` 预算形同虚设 | `price_in/out` 都为 0 时 `charge()` 恒 0，`meter_blind_ratio` 永远不触发 |
| `_iter_lines` 深分页 | 从 20MB 文件第 N 行读仍要扫过前 N 行（流式、内存安全，只是慢） |
| `KERNEL.md` / `TOOLS.md` 版本滞后 | 头部仍写 0.4.3 / 0.5.0 |

---

## 5. 三轮 fuzz 累计战果

| 轮 | 种子 | v_n 失败 | v_n+1 失败 | 修掉的 bug |
|---|---|---|---|---|
| 第一轮（v0.5.3→0.5.4） | 100 | 27 | 0 | K1–K6（判据视图污染、策略违约崩、伪调用嵌套、进程组、重试、id 撞名） |
| 第二轮（v0.5.4→0.5.5） | 200 | 27 | 0 | K7–K16（哨兵顺序、重排/复制、steps=None、list content、软停残留、记录序列化） |
| 第三轮（v0.5.5→0.5.6） | 300 / 500 | 21 | 0 | K17–K20（坏字节日志、run_id 过滤、畸形 tools、跨 run 用量） |

三轮下来，**"随机输入 + 不变量断言"撞出的 20 条里，没有一条是 fuzz 自己能修的**——
每一条都要回到最小复现、判断是"内核该守的"还是"调用方该守的"。真正值钱的不是种子数，
是那 9 条不变量（不逃逸 / 配对自洽 / 可序列化 / 每次发给 provider 的历史自洽 /
不含被改写内容 / 记录可重建 / 步数不越预算 / cost 非负 / reason 在枚举内）。

---

## 6. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v0.5.6\` | 本轮修好的版本（`__version__ = 0.5.6`，169 用例全绿） |
| `D:\1\Cici-core-v0.5.6\scripts\fuzz_cici_deep.py` | 六维深 fuzz（500 种子 0 失败） |
| `D:\1\Cici-core-v0.5.6.patch` | `0.5.5 → 0.5.6` 全量补丁（582 行） |
| `D:\1\Cici-core-v0.5.5\` | 上一轮交付版，原样保留（162 用例） |
| `D:\1\Cici内核v0.5.4审核.md` | 上一轮报告（fuzz 方法论与第一轮 K9–K16） |

```bash
cd D:/1/Cici-core-v0.5.6
python3 -m unittest discover -s tests        # 169 tests OK
python3 scripts/fuzz_cici_deep.py 500        # 0 条失败
python3 scripts/fuzz_cici.py 200             # 0 条失败
python3 scripts/fuzz_tools.py 100            # 0 条失败
```
