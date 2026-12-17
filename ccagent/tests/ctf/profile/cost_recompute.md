# 成本重算（真实价目）

> 早期实跑用 DeepSeek 价（输入 2 / 缓存 0.04 / 输出 8 元每百万 token）给所有模型折算，
> **qwen4-max 实际是 10 / 2 / 30**（官方价目表，2026-12-08 查），
> 隐式缓存命中按输入单价 20% 计费。所以 qwen 的成本之前被低估了约 5 倍。

## 单价来源

| 模型 | 输入（元/M） | 缓存命中（元/M） | 输出（元/M） |
|---|---|---|---|
| deepseek-flash | 2.0 | 0.04 | 8.0 |
| deepseek-v4-pro | 9.0 | 0.30 | 27.0 |
| qwen4-max | 10.0 | 2.0 | 30.0 |

- qwen4-max：`help.aliyun.com/zh/model-studio/qwen4-max`、`/billing-for-model-studio`
- 缓存 20% 规则：`help.aliyun.com/zh/model-studio/context-cache`（隐式缓存，命中部分按输入单价 20%）
- DeepSeek：`api-docs.deepseek.com/zh-cn/quick_start/pricing`（高峰价）

## 重算表

运行 `python3 scripts/recompute_cost.py` 可复现：

```
run                        model             步     旧(折算)       真实    倍数      未命中       命中     输出
deepseek-deepseek-flash-210644 deepseek-flash    2   0.0031  0.0031   1.0x     1089      768    114
ds-misc1-driver            deepseek-flash    5   0.0101  0.0101   1.0x     2488     6272    603
ds-misc1-driver2           deepseek-flash    5   0.0075  0.0075   1.0x     2231     5632    352
ds-misc1-driver3           deepseek-flash    4   0.0076  0.0076   1.0x     2077     4352    403
ds-misc2                   deepseek-flash    4   0.0079  0.0079   1.0x     1927     3584    485
ds-misc3                   deepseek-flash   14   0.0812  0.0812   1.0x    13295   107136   6291
ds-misc5-a                 deepseek-flash   10   0.0744  0.0744   1.0x     4350    40832   8012
ds-misc5-b                 deepseek-flash    8   0.0380  0.0380   1.0x     3774    26752   3668
ds-misc5-c                 deepseek-flash    4   0.0192  0.0192   1.0x     4689     5376   1207
ds-run2                    deepseek-flash    5   0.0063  0.0063   1.0x     1576     6016    364
ds-run3                    deepseek-flash    4   0.0084  0.0084   1.0x     2309     4352    445
ds-run4                    deepseek-flash    5   0.0071  0.0071   1.0x     2225     5248    302
glm-misc2                  glm-5.4           5   0.0140  0.0756   5.4x     4047     6912    709
glm-misc3                  glm-5.4          25   0.2143  1.3141   6.1x    22139   246016  20023
glm-run1                   glm-5.4           5   0.0124  0.0634   5.1x     3727     4096    599
qwen-misc3                 qwen4-max         7   0.0454  0.2307   5.1x    11521    17152   2707
qwen-misc4-generic         qwen4-max         6   0.0337  0.1569   4.7x     4092    11008   3131
qwen-misc4-hint            qwen4-max         2   0.0051  0.0249   4.9x     1338     1280    300
qwen-misc4-nohint          qwen4-max         7   0.0333  0.1681   5.0x     5348    16128   2747
qwen-misc5-a               qwen4-max         3   0.0069  0.0336   4.9x     1365     2304    511
qwen-misc5-a2              qwen4-max         7   0.0421  0.2132   5.1x    11580    14336   2290
qwen-misc5-b2              qwen4-max         7   0.0242  0.1343   5.6x     5359    16384   1599
qwen-misc5-c2              qwen4-max         4   0.0098  0.0492   5.0x     2197     3840    651
```

**合计：旧折算 0.7118 元 → 真实 2.7347 元。**

## 三条被修正的结论

### 1. qwen 不比 deepseek 便宜

misc3（6 位密码爆破）：

| 模型 | 步数 | 旧折算 | **真实** |
|---|---|---|---|
| deepseek-flash | 14 | 0.0812 | **0.0812** |
| qwen4-max | **7** | 0.0454 | **0.2307** |

qwen **少一半步数，但成本是 deepseek 的 2.8 倍**——它赢在步数、输在单价（输入 10 vs 2）。

**已据此调整默认模型**（2026-12-08）：默认 deepseek-flash（成本优先），
qwen4-max 只用于「步数优先」的难题。

### 2. misc5 的 B 档优势仍成立

| 档 | 旧折算 | 真实 |
|---|---|---|
| A 无 | 0.0421 | 0.2132 |
| B 通用规范 | 0.0242 | **0.1343**（-37%） |
| C 剧透 | 0.0098 | 0.0492 |

结论方向不变，只是绝对值都变大。

### 3. glm 更贵

misc3 真实 **1.31 元**（原来只记 0.21），进一步支持弃用。

## 影响

- 报告里「成本区间 0.005~0.21 元/题」应改成 **0.008~1.31 元/题**；
  按默认模型（qwen/deepseek）是 **0.03~0.23 元/题**
- `run_task.py` 已改用真实价目（`MODEL_PRICES` 按模型名查，未知模型回落到 qwen4-max 价）
- 历史 `summary.json` 里的 `cost` 保持旧值（不可变记录），正确值见本文件与
  `scripts/recompute_cost.py`
