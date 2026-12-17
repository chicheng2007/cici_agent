# 本轮工作报告：第一个失败样本与两个内核缺陷（v0.7.10）

> 日期：2026-12-09
> 版本：`v0.7.10`
> 输入：misc5-8 分析的「立刻做」第 2 条——补跑 misc5 A 档 n=5 让 t-score 过线
> 测试：166 → **168 全绿**

---

## 1. 做了什么

一条命令：

```bash
python3 -m cici run challenges/misc5 --hint A --model deepseek-flash --repeats 5 --tag m5a5
```

结果：**4 次成功、1 次异常**，顺带暴露两个内核缺陷。

| run | 结果 | 步数 | 用时 | cost |
|---|---|---|---|---|
| r0 | success | 6 | 14.7 s | 0.0299 |
| r1 | success | 7 | 38.0 s | 0.0688 |
| r2 | success | 8 | 20.3 s | 0.0403 |
| **r3** | **answer（空）** | 5 | **616.6 s** | 0.0208 |
| r4 | success | 14 | 30.6 s | 0.0504 |

**这是 36 组以来第一个失败样本**——但性质不是模型逻辑失败。

---

## 2. r3 发生了什么

逐步时间戳（从 transcript 的 `t` 算）：

```
step1 asst   1.5s  calls=2
step1 tool   0.0s
step2 asst   1.5s  calls=2
step2 tool   0.0s
step3 asst   2.6s  calls=1
step3 tool   0.0s
step4 asst   2.8s  calls=1
step4 tool   0.0s
step5 asst 608.0s  content='' calls=0     ← 10 分钟，返回空
```

- 第 1-4 步正常：解 IDAT、看 pixels、试 LSB、试 AES
- **第 5 步 API 响应 608 秒，`content=''`、无 tool_calls**
- 内核按「无 calls → answer」收尾，`answer=''`，`ok=false`

---

## 3. 缺陷 1：空答复被判成 `answer`

```python
if not calls:
    text = clean.get("content") or ""
    ... return self._finish("answer", text, ...)
```

`text=''` 也算「答完了」——**空答复不是有效答案**，上层会把它当正常收尾。

**修法**：

```python
if not calls:
    text = clean.get("content") or ""
    if not text.strip():
        self._emit("fatal", step, error="empty answer")
        return self._finish("fatal", ..., error="模型返回空答复（无 content、无 tool_calls）")
```

现在 `reason=fatal`，上层能重试或报警。

测试：`test_empty_answer_is_fatal`。

---

## 4. 缺陷 2：`metrics` 又漏了最后一步

`summary.json` 里：

```json
{"elapsed_s": 616.6, "steps_timed": 5,
 "avg_step_interval_ms": 2138.3, "max_step_interval_ms": 2857.5}
```

**总耗时 616 秒，max 间隔只有 2.8 秒**——第 5 步的 608 秒完全没进 metrics。

原因与 `step_intervals.py` 那次一模一样：**间隔算的是相邻 `step_start` 的差，最后一步的耗时在它内部，没有下一个起点封口**。

**同一个 bug 的第三次出现**：

| 位置 | 版本 | 状态 |
|---|---|---|
| `scripts/step_intervals.py` | v0.6.1 | 已修（用 `done` 事件封口） |
| `Kernel._finish` 的 metrics | v0.6.0 起 | **一直到这次才修** |

**修法**：

```python
times = list(starts) + ([time.monotonic()] if starts else [])
intervals = [round((b - a) * 1000, 1) for a, b in zip(times, times[1:])]
```

测试：`test_metrics_include_last_step`。

修完后这只 run 的 `max_step_interval_ms` 会是 608000 ms——**第一次让「单步远超 TTL」有真实数据**。

---

## 5. 统计：补到 n=8 仍不显著

| 组 | n | 步数 |
|---|---|---|
| A（m5r3 三次 + m5a5 四次成功） | 7 | 7, 7, 12, 6, 7, 8, 14 → **8.71 ± 2.87** |
| B | 3 | 5, 7, 5 → 5.67 ± 1.15 |

```
pooled sd = sqrt((6×8.24 + 2×1.32) / 8) = 2.55
SE = 2.55 × sqrt(1/7 + 1/3) = 1.76
t = (8.71 − 5.67) / 1.76 = 1.73      df=8, 临界 2.31
```

**补到 n=8 还是没让 B 显著**——这进一步支持「方向型 hint 无效」的结论，不是样本不够的问题。

（B 档没有补跑，仍 n=3；但 A 档的均值/方差已经被 8 次数据固定，B 的分母不会因为 A 变多而改善。）

---

## 6. 新发现：客户端缺总时长 watchdog

`OpenAILLM(timeout=300)` 传的是 `urllib.request.urlopen(timeout=...)`——**那是 socket 层的超时**，
不是单次请求的总时长。608 秒的响应说明：服务端在慢慢传或长时间思考，socket 一直有活动，
**客户端的 timeout 不会触发**。

**两种长步要分开看**：

| 类型 | 例子 | 应对 |
|---|---|---|
| **计算型**（可预期） | misc3 的 glm 300 s（跑爆破） | 提前分块、或调大 `exec` 超时 |
| **API 型**（不可预期） | 这次 608 s 空响应 | **需要总时长 watchdog** |

**建议**：`chat()` 外面套一个总时长上限（`signal.alarm` 或线程计时），超时直接 `LLMError` 重试。
misc 系列不会撞，但 pwn / 爆破类长任务必须有。

**未修**——它不属于 misc 系列的阻塞项，但记在 `observations/11` 里。

---

## 7. 状态

```
v0.7.10 (tag)   168 tests OK   check_version ✓
bundle 428K / snapshot 872K (117 files)
```

---

## 8. 下一步

按 misc5-8 分析的优先级：

### 立刻
- ~~`repeats` 按档~~ ✅ 已在 v0.7.7 实现（misc5 是 A5/B3/C2）
- ~~补跑 misc5 A 档 n=5~~ ✅ 本轮做了（结论：B 仍不显著）

### v0.8 前
1. **`get_hint(scope)` 内建工具**（30~40 行）：模型觉得卡时主动求助，
   保留「独立解题」评测的可观测性，顺便定义 stagnation 的真信号
2. **misc9：真难题**（需要 30+ 步、有反直觉陷阱）——
   **只有失败样本能定 stagnation 的形状**

### 可选
3. `chat()` 的总时长 watchdog（上一节）
4. misc6-8 补跑 qwen（现在只有 deepseek，覆盖不全）

---

## 9. 一点观察

这次失败样本虽然是 API 异常，但它把两个一直存在的缺陷暴露出来了：

- **空答复**：模型返回空时，agent 会「假装成功」——这个问题在任何 API 抖动时都会出现
- **metrics 漏最后一步**：和 `step_intervals.py` 那次是同一个逻辑错误，
  说明「最后一步」这个边界在代码里被漏了两次

**两个都属于「不跑就看不见」的类型**——就像审核一直说的，代码评审到这一层已经挑不出，
只有真实运行才会撞到。
