# 代码卫生三条纪律

> 来源：同一个 bug 在项目里反复出现三次之后总结。

---

## 1. 新脚本第一次跑，必须对一条独立总量

**事故**：`step_intervals.py` 把 `qwen-misc3` 总时长算成 44 s，实际 191.8 s（差 4.3 倍）——
靠 `summary.json` 的 `elapsed_s` 才发现。

**规则**：任何从日志/JSONL 算出来的数字（总时长、步数、成本、文件数），
第一次跑都要跟一个**独立来源**对一遍：

| 脚本产出 | 独立对照 |
|---|---|
| 步间隔总时长 | `summary.json` 的 `elapsed_s` |
| 步骤数 | `summary.json` 的 `steps` |
| token / cost | `summary.json` 的 `usage` / `cost` |
| 文件数 | `find \| wc -l` |

对不上时**先怀疑脚本，别改对照值**。

---

## 2. 修一个问题时，grep 同 pattern 全项目扫一遍

**事故**：「相邻差没算最后一个元素」这个 bug 出现了三次：

| 位置 | 版本 |
|---|---|
| `scripts/step_intervals.py`（现 `tests/ctf/scripts/`） | v0.6.1 |
| `Kernel._finish` 的 metrics | v0.7.10 |
| （如果没人扫，还会有第三处） |

**每次都是「修了当前这一处、别处同样的写法没动」。**

**规则**：修完一个 bug，用它的**语义模式**（不是字面量）全项目扫一遍。例：

```bash
# 相邻差分
grep -rn 'zip(.*\[1:\])' --include='*.py' .
# 手工 last/prev 迭代
grep -rn '\b(prev|last)\s*=' --include='*.py' .
```

**最近一次扫描结果**（v0.7.10 后）：全项目只有两处 `zip(times, times[1:])`——
`kernel.py:754` 和 `step_intervals.py:49`，**都已显式封口**。

---

## 3. 相邻差 / 滑动窗口必须显式处理「最后一个元素」

**规则**：写 `zip(xs, xs[1:])` 时，先问一句**「xs 的最后一个元素代表什么」**。

两种正确写法：

```python
# A. 数据本身就是时间点序列（含终点）
times = starts + [end_now]          # 先补终点
intervals = [b - a for a, b in zip(times, times[1:])]

# B. 循环里自己管首个/末个
for i in range(len(xs) - 1):
    ...
```

**错的写法**：`[b - a for a, b in zip(starts, starts[1:])]` —— 最后一个 start 之后的耗时永远丢失。

**为什么容易错**：这个 bug 不会崩、不会报错，只让数字偏小——
而**最后一个元素往往是最长的那段**（最后一步是模型调用、编译、爆破）。

---

## 附：三种「看起来对」的数字

| 现象 | 真相 |
|---|---|
| avg 31 s，看着安全 | max 300 s，那一步之后缓存已过期 |
| 总时长 44 s | 漏了最后一步的 146 s |
| `max_step_interval_ms: 2857` | 实际那一步跑了 608 s |
