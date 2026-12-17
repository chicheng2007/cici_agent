# Cici 内核 v0.5.7 审核：清账

> 对象：`D:\1\Cici-core-v0.5.7`（181 用例全绿）
> 这一轮不换新战场，而是把前四轮报告里挂着「已知问题（未改）」的六条**逐条做掉**：
> 前四条是真缺陷，后两条是文档债。`Cici-core-v0.5.8`，**189 用例全绿**，五套 fuzz 全 0。

---

## 1. 清掉的账

| 编号 | 级别 | 原来 | 现在 |
|---|---|---|---|
| M1 | P2 | `Recorder` 无文件锁：两个实例续写同一 JSONL 都从同一水位起跑，写出两条 `seq=1` | 写前比对文件大小，被外部追加过就从尾部重取水位 |
| M2 | P2 | `resume` 后判据看不见上一段 run 的 flag（`reason=answer`） | `Task.judge_history`（默认关）显式开启 |
| M3 | P2 | 缺 usage 的成本估算只用历史均值，上下文变长时系统性低估 | 与上一步实际成本取大 |
| M4 | P2 | 设了 cost 预算但价格为 0 → 静默失效 | run 开头发 `budget` 事件明说 |
| M5 | nit | `_iter_lines` 手写 `enumerate + continue` 跳过前 N 行 | `itertools.islice`（C 层跳过） |
| M6 | 文档 | `KERNEL.md` 写 0.4.3 / 89 用例，`TOOLS.md` 写 0.5.0 / 21 条 | 0.5.8 / 139 + 50 用例，补齐 24 条修复摘要与新增契约 |

---

## 2. M1：无锁也不撞 `seq`

**原来。** 两个 `Recorder` 打开同一文件，各自 `read_events` 扫到水位 0 → 都从 `seq=1` 开始写：

```
$ seqs = [1, 1]        # 两条不同的消息抢同一个序号
```

`_rebuild` 用 `seq > ckpt_seq` 过滤 checkpoint 之后的行，撞号会让其中一条被静默丢弃。

**修法。** 不加文件锁（跨平台麻烦、多进程场景也少），改成**写前比对文件大小**：

```python
def _sync_from_file(self):
    size = self.path.stat().st_size
    if size == self._size:
        return
    self.seq = max(self.seq, self._last_seq() + 1)
    self._size = size
```

`_last_seq()` 只看尾部 1 MB，倒序找第一条能解析的行；尾部 1 MB 里没有完整行
（超大 `checkpoint` 被窗口切开）才全量兜底。成本：每次写多一次 `stat`（微秒级）。

实测两个实例交替写 10 条：`seq = 1..10`，重建 10 条。

**取舍说明。** 这不是"多进程安全"的完整方案——两个进程真的并行写同一文件时，
`stat` 与 `write` 之间仍有窗口（A 读完大小、B 写入、A 写同号）。要完全消除得用 `flock`
（POSIX）/`msvcrt.locking`（Windows），或者干脆一个文件一个进程。这里解决的是更常见的
**同一进程里 resume 两次 / 交替续写**，以及"别人刚写过、我这边水位过期"。

---

## 3. M2：`Task.judge_history`

**原来。** `run_tail` 的语义是「本次 run 新增」。中断续跑时从空开始，于是：

```
run1  steps=1  → 工具输出 flag{...}，历史里有，判据当时没命中就中断了
run2  resume   → 模型说"已经拿到了"
判据看到 = [{"role":"assistant","content":"已经拿到了"}] → reason=answer
```

**修法。** `Task.judge_history: bool = False`。开启后 `run_tail` 以整段历史为种子（仍是深拷贝）：

```python
run_tail = [copy.deepcopy(m) for m in msgs] if task.judge_history \
    else [copy.deepcopy(m) for m in healed]
```

默认关的理由：开启后判据会看到 `system` 与首条 `user`，如果 system prompt 里恰好有
`flag{` 字样就会误判成功。这条写进了 `KERNEL.md`。

实测：`judge_history=False` → `answer`（判据 1 条）；`True` → `success`（判据 6 条）。

---

## 4. M3：估算取上一步做下界

**原来。** 缺 usage 时 `cost_so_far / (step - 1)`——历史均值。上下文是单调变长的，
真实成本在涨，均值永远追不上，`meter_blind_ratio` 的止损因此偏晚（预算被击穿才发现）。

**修法。** 记录每步实际成本 `_last_step_cost`，估算时取 `max(均值, 上一步)`：

```python
if step > 1 and cost_so_far > 0:
    return max(cost_so_far / (step - 1), self._last_step_cost)
```

上一步成本是比均值更好的下界；两者取大仍然保守，不会低估到记 0 的地步。

---

## 5. M4：价格没设就说出来

`Budget.cost` 设了、`price_in/price_out` 都是 0 时，`charge()` 恒 0、`meter_blind_ratio`
（`cost > 0` 才判）永不触发——`--budget 2` 完全是个摆设，而且没人知道。

**修法。** `run()` 开头一条 `budget` 事件（`step=0` + `note`），同时进 JSONL：

```
[00] budget limit='cost' note='price_in/price_out 均为 0：cost 预算不会生效'
```

没有新增事件 kind（复用 `budget`），消费端不用改。

---

## 6. M5 / M6

- `_iter_lines` 换 `itertools.islice`。**没有**解决深分页的 O(start)：文件迭代器没有按行号
  seek 的接口，要真快得上索引或 `linecache`。这是设计限制，不是债了——`KERNEL.md` 里写明。
- 文档同步：`KERNEL.md` 从 0.4.3 跳到 0.5.8，补了 24 条修复摘要、两个视图的对象解绑、
  `judge_history`、`llm_truncated` 事件、`Recorder` 并发与 `run_id` 过滤；
  `TOOLS.md` 版本与测试数跟上。

---

## 7. 验证

| 检查 | v0.5.7 | v0.5.8 |
|---|---|---|
| 单元测试 | 181 | **189**（新增 `tests/core/test_round5.py` 8 条） |
| 深 fuzz（六维） | 500 → 0 | **500 → 0** |
| 常规 fuzz | 200 → 0 | **200 → 0** |
| HTTP fuzz | 200 → 0 | **200 → 0** |
| 集成 fuzz | 100 → 0 | **100 → 0** |
| 工具层 fuzz | 100 轮 → 0 | **100 轮 → 0** |

---

## 8. 还剩什么

| 项 | 状态 |
|---|---|
| 多进程真正并行写同一 JSONL | 仍无锁；M1 只保证"过期水位"与"交替写"不撞号。要彻底解决需 `flock`，或者一进程一文件 |
| 深分页 O(start) | 设计限制（文件迭代器无行号 seek）；`_iter_lines` 已是最快的无索引实现 |
| `run_tail` 判据视图不落盘 | `judge_history` 用历史重建，不依赖落盘；如果想"断点续跑时判据精确等于中断那一刻"，得把 `run_tail` 也写进 checkpoint——收益小于复杂度，暂不做 |
| 无价格时的 cost 预算 | 现在会告警，但仍然是"不生效"。要不要按 token 折价近似，等真正有这种用法再定 |

---

## 9. 五轮累计

| 轮 | 打的是 | 修掉 |
|---|---|---|
| 1（0.5.3→0.5.4） | 内核逻辑 | K1–K6 |
| 2（0.5.4→0.5.5） | 内核逻辑（加维度） | K7–K16 |
| 3（0.5.5→0.5.6） | 配置 / 生命周期 / 磁盘 | K17–K20 |
| 4（0.5.6→0.5.7） | HTTP 层 + 集成层 | K21–K24 |
| 5（0.5.7→0.5.8） | 清已知问题 | M1–M6 |

**24 条真 bug + 6 条债**。内核从 89 用例涨到 189，五套 fuzz 脚本全部可复跑。

---

## 10. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v0.5.8\` | 最终版（`__version__ = 0.5.8`），**189 用例全绿** |
| `D:\1\Cici-core-v0.5.8.patch` | `0.5.7 → 0.5.8` 全量补丁（434 行） |
| `D:\1\Cici-core-v0.5.7\` | 上一轮交付版，原样保留（181 用例） |

```bash
cd D:/1/Cici-core-v0.5.8
python3 -m unittest discover -s tests        # 189 tests OK
python3 scripts/fuzz_cici_deep.py 500        # 0
python3 scripts/fuzz_cici.py 200             # 0
python3 scripts/fuzz_http.py 200             # 0
python3 scripts/fuzz_integration.py 100      # 0
python3 scripts/fuzz_tools.py 100            # 0
```
