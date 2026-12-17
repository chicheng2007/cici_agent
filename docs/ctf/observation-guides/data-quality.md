# 数据质量规则

> 来源：`step_intervals.py` 第一版算错 `qwen-misc3` 总时长（44 s vs 实际 191.8 s，差 4.3 倍）。

---

## 1. 新脚本第一次跑，必须对一条独立总量

任何从 JSONL / 日志算出来的数字，第一次跑都要跟一个**独立来源**对一遍：

| 脚本产出 | 独立对照 |
|---|---|
| 步间隔总时长 | `runs/<name>/summary.json` 的 `elapsed_s` |
| 步骤数 | `summary.json` 的 `steps` |
| token / cost | `summary.json` 的 `usage` / `cost` |
| 文件数 / 大小 | `find \| wc -l`、`du -sh` |

对不上的时候**不要改对照值，先怀疑脚本**——`step_intervals.py` 那次缺的正是「最后一步」，
而最后一步常常是最长的一步。

## 2. 边界必须显式

从事件日志算间隔，天然有三个容易漏的边界：

1. **第一个事件之前**（模型请求前的时间）算不算
2. **最后一个事件之后**（最后一次工具执行 / 模型输出）算不算
3. **`done` / `fatal` 这类终止事件**要不要封口

规则：**间隔 = 相邻 step 起点差，最后一步用 done 封口**。写脚本时把这三条写在 docstring 里。

## 3. 时间类指标优先看分布，不看均值

- 均值会把「一步 300 秒」摊平成「31 秒」，看起来安全
- 该看的是：`max`、`>阈值` 的**次数**、**连续超阈值的最大段长**

`cache_hit` 的 TTL 假设就属于这一类：**单次超 TTL 只损失一次命中，连续超才会崩**。

## 4. 反例：哪些"看起来对"的数字是假的

| 现象 | 真相 |
|---|---|
| avg 31 s，看着安全 | max 300 s，那一步之后缓存已过期 |
| 总时长 44 s | 漏了最后一步的 146 s |
| 步骤数 = 7 | 可能含 resume 前的历史步骤，要看 `steps_timed` |
| cost 0.00 | 供应商没返回 usage，走的是估算（看 `metering_gap` 事件） |
| hint 显示成文本 | 老 summary 没 `hint_name`，现在会标 `?` 而不是瞎猜 |

## 5. 转义字节别用 shell heredoc

写测试时 `b"\x00\x01"` 经 shell heredoc 会变成**真实 NUL 字节**写进 `.py` 文件，
Python 直接报 `source code string cannot contain null bytes`，而且 `grep` 看不见、很难查。

**规则**：含 `\x00` 的内容用 write 工具落盘，或事后 `read_bytes().replace(b'\x00', b'')` 清一遍。

## 6. 大文件处理一律分块

同一个「整文件读入」的坑在仓库里出现过两次（v0.7.4 审核指出这是第七次同类模式）：

| 位置 | 版本 | 修法 |
|---|---|---|
| `tools/files.py` 的 `read_file` | v0.5.1 | 20 MB 上限 + 流式逐行 |
| `cli/runner.py` 的 `scan_for_leak` | v0.7.5 | 分块扫 + 跨块边界回看 |

**规则**：任何 `read_bytes()` 的地方先问一句「这个文件会不会有几百 MB」。
分块扫描要保留 `len(needle)-1` 字节的回看窗口，否则 needle 跨块边界会漏。
