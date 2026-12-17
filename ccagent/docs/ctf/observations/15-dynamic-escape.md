# 实跑观察 #15：动态脱困有效 —— misc9 从 3/0 变 3/3

> 日期：2026-12-09
> 题目：misc9（容器 + 假 flag 陷阱，A 档原本 30 步耗尽）
> 机制：跑到第 8 步注入一次「第 2 条是 XOR，不是 AES」

---

## 一、结果

| | 步数 | cost/次 | 成功率 |
|---|---|---|---|
| **无脱困**（v0.7.12 基线） | 30（耗尽） | 0.4363 | **0/3** |
| **有脱困**（escape_after=8） | **16.7 ± 1.5** | **0.1898** | **3/3** |

**成本 -57%、成功率 0% → 100%。**

三次都在 **step 8** 注入、都在 15~18 步收工：

```
-r0: success 18步 0.1741 元 | escape 1 次 @ step 8
-r1: success 17步 0.2081 元 | escape 1 次 @ step 8
-r2: success 15步 0.1872 元 | escape 1 次 @ step 8
```

---

## 二、为什么这次有效，而静态 hint 无效

对比之前的数据：

| 方式 | misc5-8 | misc9 | 结论 |
|---|---|---|---|
| **静态 B 档**（一开始就给方向） | 无效 / 有害 | 无效（30 步耗尽） | 模型不缺方向 |
| **静态 C 档**（一开始给完整步骤） | 有效（-17~57%） | 有效（5.5 步） | 但≈剧透 |
| **动态脱困**（卡住后给一条关键提示） | — | **有效（-57%）** | 时机对了 |

**差别只在「什么时候给」**：

- 第 1 步给「第 2 条是 XOR」→ 模型会想「为什么要专门告诉我这个？可能有别的」→ 可能忽略或误用
- 第 8 步（已经试了 3 种 cipher 都失败）给 → **模型正在找这个答案** → 立刻用上

**这印证了审核的判断**：hint 的效果取决于「模型当下是否需要它」，不是内容本身。

---

## 三、实现

```python
def make_escape(hint_text, *, after_steps=14, stuck_after=3, cost_ratio=0.6):
    """三条信号任一命中 → 注入一次（只注入一次）。"""
    injected = False
    def hook(state):
        nonlocal injected
        if injected: return None
        hit = (state["stuck"] >= stuck_after
               or state["step"] >= after_steps
               or (state["budget_cost"] and state["cost"] > state["budget_cost"] * cost_ratio
                   and state["step"] > 8))
        if not hit: return None
        injected = True
        return f"【提示】{hint_text}"
    return hook
```

- 内核每步开始调 `escape_after(state)`，返回文本就追加一条 `user` 消息
- **只进模型视图，不进判据视图**（`run_tail` 不受影响）
- `_stuck_streak` 无论 `stagnation_threshold` 开不开都维护（escape 要用）
- 异常吞掉，不影响循环

配置：

```yaml
escape_hint: "第 2 条是单字节异或（密钥 vault），不是 AES——先试 XOR"
escape_after: 8
```

CLI：`--no-escape` 关闭。

---

## 四、对 get_hint 的补充判断

v0.7.15 做了 `get_hint`（模型主动要），实测模型**没用**（它没卡住，17 步自己解了）。

现在有了动态脱困的数据：

| 机制 | 触发方 | misc9 效果 |
|---|---|---|
| `get_hint` | 模型主动 | 未触发（模型没求助） |
| **动态脱困** | **系统判断** | **有效（-57%）** |

**结论**：**系统判断「该给了」比模型自己判断更可靠**——至少对 deepseek。

原因可能是：模型不知道自己「正在绕圈」（它在 30 步里一直以为下一次就对了）；外部看命令序列才看得出来。

---

## 五、局限

1. **阈值是题目相关的**：`escape_after=8` 是按 misc9 的 A 档调出来的。换题要重设（或用 `stuck_after=3` 那条通用信号）
2. **只有一道题验证**：misc5–8 的 A 档本来 4~11 步就过，不会触发逃逸；要验证普适性需要更多「有失败样本」的题
3. **注入内容仍是「答案的一部分」**——如果评测目标是独立解题，要在结果里标注 `escaped: true`

**建议**：`summary.json` 加 `escaped` 字段（是否注入过），bench 分列汇报。

---

## 六、数据小结

| 项 | 值 |
|---|---|
| 新增 | `escape_after` 钩子（kernel）+ `make_escape`（driver）+ `escape_hint`/`escape_after`（config） |
| 实测 | misc9 A 档 3 次：3/3 成功、16.7±1.5 步、0.19 元/次 |
| 对比 | 无脱困：0/3、30 步、0.44 元/次 |
| 成本 | 0.57 元（3 次） |
