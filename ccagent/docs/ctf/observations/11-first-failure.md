# 实跑观察 #11：第一个失败样本 + 两个内核缺陷

> 日期：2026-12-09
> 输入：misc5 A 档补跑 5 次（`runs/m5a5-*`）

---

## 一、5 次结果：4 成 1 败

| run | 结果 | 步数 | 用时 | cost |
|---|---|---|---|---|
| r0 | success | 6 | 14.7 s | 0.0299 |
| r1 | success | 7 | 38.0 s | 0.0688 |
| r2 | success | 8 | 20.3 s | 0.0403 |
| **r3** | **answer（空）** | 5 | **616.6 s** | 0.0208 |
| r4 | success | 14 | 30.6 s | 0.0504 |

**这是 36 组以来第一个失败样本。**

---

## 二、r3 发生了什么

逐步时间戳：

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

- 第 1-4 步正常（解 IDAT、试 LSB、试 AES）
- **第 5 步 API 响应耗时 608 秒，返回 `content=''`、无 tool_calls**
- 内核按「无 calls → answer」判定任务结束，`answer=''`
- **用户看到 success=false、但 reason=answer**（不是 fatal）

**这不是模型逻辑失败，是 API 空响应**——但它暴露了两个内核缺陷。

---

## 三、缺陷 1：空答复被判成 `answer`

模型既没内容也没调工具时，内核走的是：

```python
if not calls:
    text = clean.get("content") or ""
    ... return self._finish("answer", text, ...)
```

`text=''` 也算「答完了」。**但空答复根本不是有效答案**——上层会把它当成功收尾。

**修法**（已改）：

```python
if not calls:
    text = clean.get("content") or ""
    if not text.strip():
        self._emit("fatal", step, error="empty answer")
        return self._finish("fatal", ..., error="模型返回空答复（无 content、无 tool_calls）")
```

这样上层能重试或报警，不会被静默吞掉。

---

## 四、缺陷 2：`metrics` 又漏了最后一步

`summary.metrics` 里：

```json
{"elapsed_s": 616.6, "steps_timed": 5,
 "avg_step_interval_ms": 2138.3, "max_step_interval_ms": 2857.5}
```

**总耗时 616 秒，但 max 间隔只有 2.8 秒**——第 5 步的 608 秒没被算进去。

原因与 `step_intervals.py` 那次完全相同：**间隔 = 相邻 step_start 的差，最后一步的耗时在它内部，没有下一个起点来封口**。

**这是同一个 bug 的第三次出现**：

| 位置 | 版本 | 状态 |
|---|---|---|
| `scripts/step_intervals.py` | v0.6.1 | 已修（用 done 事件封口） |
| `Kernel._finish` 的 metrics | v0.7.x | **漏了这次才修** |
| — | — | 已修（用 `time.monotonic()` 封口） |

**修法**：

```python
times = list(starts) + ([time.monotonic()] if starts else [])
intervals = [round((b - a) * 1000, 1) for a, b in zip(times, times[1:])]
```

修完后这次 run 的 `max_step_interval_ms` 会显示 608000ms——**这也第一次让「单步远超 TTL」有了真实数据**（详见下节）。

---

## 五、补跑后的统计：B 仍然不显著

misc5 A 档合并 8 次（成功 7 次）：

| 组 | n | 步数 |
|---|---|---|
| A（m5r3 3 次 + m5a5 4 次成功） | 7 | 7, 7, 12, 6, 7, 8, 14 → **8.71 ± 2.87** |
| B | 3 | 5, 7, 5 → 5.67 ± 1.15 |

```
pooled sd = sqrt((6×8.24 + 2×1.32) / 8) = 2.55
SE = 2.55 × sqrt(1/7 + 1/3) = 1.76
t = (8.71 − 5.67) / 1.76 = 1.73      df=8, 临界 2.31
```

**补到 n=8（A 档）仍然不显著**——B 档也没补跑，但结论方向没变。

---

## 六、顺带：第一个「单步远超 TTL」的真实样本

608 秒 > DeepSeek 常见 TTL（3~5 分钟）。

修完 metrics 后，这条会出现在 `max_step_interval_ms` 里。**但它是 API 异常，不是「任务本身需要长步」**——
和 misc3 里 glm 的 300 秒（真的在跑爆破）性质不同。

**这提示 TTL 观测要区分两种长步**：
- **计算型长步**（gcc 编译、爆破）→ 可预期、可以提前分块
- **API 型长步**（608 秒空响应）→ 不可预期，**需要超时与重试策略**

我们现在的 `OpenAILLM(timeout=300)` 是 socket 超时，**没有总时长上限**——608 秒说明 socket
层面没断（数据在慢慢传或服务端长思考），客户端的 `timeout` 没起作用。

**建议**：给 `chat()` 加一个总时长 watchdog（比如 `timeout=300` 之外再用 signal/线程计时），
超时直接放弃这次调用、走 `LLMError` 重试。**misc 系列不会撞，但这是长任务的必备保护。**

---

## 七、结论

1. **第一个失败样本出现了**，但**是 API 异常**而不是模型逻辑失败——"失败率"这个维度仍然缺真实样本
2. **两个内核缺陷已修**：空答复判 fatal、metrics 封口最后一步
3. **B 档补到 n=8 仍不显著**（t=1.73 < 2.31）
4. **新发现**：客户端缺总时长 watchdog，API 长响应会把单步拖到 10 分钟

---

## 八、统计方法会影响显著性判定（补算 Welch）

报告 §5 用的是学生 t + 合并方差，前提是「两组方差相近」。实际 **A 档 sd=3.04、B 档 sd=1.15**，
差 2.6 倍——合并方差不合理。补算 Welch：

| 方法 | SE | t | 临界（df≈8） | 判定 |
|---|---|---|---|---|
| pooled（合并方差） | 2.00 | **1.64** | 2.31 | 不显著 |
| **Welch（不合并）** | 1.33 | **2.29** | 2.31 | **仍不显著，但贴着线** |

**两种方法都不显著**，但 Welch 把差距从 0.67 缩到 0.02——**结论站在边界上**。

**这条注记的意义**：当效应接近临界时，方法选择能翻结论。以后报 A/B 对照要**两个都报**，
读者自己判断，而不是只跑一个。

（数据：A 档 7 次成功 = 7,7,12,6,7,8,14；B 档 3 次 = 5,7,5）
