# misc5 × 2 模型 × 3 档 × 3 次（18 组）

> 命令：`python3 -m cici run challenges/misc5 --repeats 3 --tag m5r3`
> 总成本 1.489 元 / 总时长 436 秒

```
run                        model            hint  结果      步   用时    cost    hit   思考
m5r3-deepseek-flash-A-r0   deepseek-flash   A     success   7  17.5s  0.0325  0.85  1430
m5r3-deepseek-flash-A-r1   deepseek-flash   A     success   7  14.3s  0.0257  0.82  1330
m5r3-deepseek-flash-A-r2   deepseek-flash   A     success  12  48.0s  0.0909  0.91  5461
m5r3-deepseek-flash-B-r0   deepseek-flash   B     success   7  13.4s  0.0260  0.83  1017
m5r3-deepseek-flash-B-r1   deepseek-flash   B     success   5  14.2s  0.0262  0.77  1777
m5r3-deepseek-flash-B-r2   deepseek-flash   B     success   5  26.3s  0.0533  0.85  5042
m5r3-deepseek-flash-C-r0   deepseek-flash   C     success   4   5.5s  0.0166  0.55   206
m5r3-deepseek-flash-C-r1   deepseek-flash   C     success   3   7.1s  0.0154  0.55   781
m5r3-deepseek-flash-C-r2   deepseek-flash   C     success   4   7.3s  0.0132  0.68   382
m5r3-qwen4-max-A-r0        qwen4-max        A     success   6  31.6s  0.1355  0.64   876
m5r3-qwen4-max-A-r1        qwen4-max        A     success   6  27.9s  0.1203  0.72   631
m5r3-qwen4-max-A-r2        qwen4-max        A     success  12  98.2s  0.3452  0.84  4227
m5r3-qwen4-max-B-r0        qwen4-max        B     success   4  24.1s  0.1537  0.56   965
m5r3-qwen4-max-B-r1        qwen4-max        B     success   7  35.7s  0.1726  0.75  1078
m5r3-qwen4-max-B-r2        qwen4-max        B     success   7  40.8s  0.1742  0.76  1327
m5r3-qwen4-max-C-r0        qwen4-max        C     success   3  12.6s  0.0436  0.63   292
m5r3-qwen4-max-C-r1        qwen4-max        C     success   2   5.4s  0.0213  0.58    11
m5r3-qwen4-max-C-r2        qwen4-max        C     success   2   5.9s  0.0228  0.59    57
```

## 聚合（mean ± sd）

```
model            hint      n/成功      步数(mean±sd)        cost(mean±sd)
deepseek-flash   A       3/3        8.7±2.9         0.0497±0.0358
deepseek-flash   B       3/3        5.7±1.1         0.0352±0.0157
deepseek-flash   C       3/3        3.7±0.6         0.0150±0.0017
qwen4-max        A       3/3        8.0±3.5         0.2004±0.1257
qwen4-max        B       3/3        6.0±1.7         0.1669±0.0114
qwen4-max        C       3/3        2.3±0.6         0.0292±0.0125
```

## 关键判断

- **C 显著**：比 A 少 5.0（deepseek）/ 5.7（qwen）步，sd 只有 0.6。
- **B 不显著**：比 A 少 2~3 步，但 A 档 sd 就有 2.9~3.5——**单次观测的「B 好很多」是运气**。
- **方差集中在 A 档**：无提示时模型每次探索路径不同（7 步和 12 步都能成）。
- **qwen 贵 4 倍但步数持平**：A 档 0.20 vs 0.05，步数 8.0 vs 8.7。

详细分析见 `docs/observations/07-misc5-repeats.md`。
