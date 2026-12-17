# 步间隔实测（从历史 JSONL 算，未重跑）

> 数据源：`runs/*/transcript.jsonl` 的 `t` 字段
> 判定前缀缓存假设的是**相邻 step 起点差**（`steps[i+1].start - steps[i].start`），
> 它包含上一步的模型思考 + 工具执行 + 本次请求前的等待。
> 最后一步用 `done` 事件封口——第一版漏了，qwen-misc3 的 146 s 爆破就在最后一步。

```
run                                  步      总时长     avg      max  >60s  >180s
deepseek-deepseek-flash-210644       3     0.7s   0.35s    0.69s     0      0
ds-misc1-driver                      6     4.1s   0.82s    1.26s     0      0
ds-misc1-driver2                     6     3.6s   0.71s    1.05s     0      0
ds-misc1-driver3                     5     3.1s   0.77s     1.4s     0      0
ds-misc2                             5     3.4s   0.84s    1.75s     0      0
ds-misc3                            15   197.8s  14.13s  155.84s     1      0
ds-run2                              6     4.0s   0.79s    1.23s     0      0
ds-run3                              5     3.0s   0.76s     1.3s     0      0
ds-run4                              6     3.5s   0.69s    1.22s     0      0
glm-misc2                            6    18.5s   3.69s    7.98s     0      0
glm-misc3                           26   784.6s  31.38s  300.25s     3      1
glm-run1                             6    14.3s   2.86s    9.04s     0      0
qwen-misc3                           8   190.7s  27.24s  146.26s     1      0
qwen-misc4-generic                   7    40.4s   6.73s   13.35s     0      0
qwen-misc4-hint                      3     4.1s   2.03s    4.04s     0      0
qwen-misc4-nohint                    8    34.6s   4.94s   15.26s     0      0
```

## 读法

- **avg 是假信号**：25 步 avg 31 s 可能藏着「24 步 5 s + 1 步 300 s」
- **单次超 TTL 不致命**：`glm-misc3` 唯一一次 300 s，`cache_hit` 仍 0.92——
  下一步就把缓存暖回来
- **要警惕的是连续多步超 TTL**：每超一次损失一次命中，连续 M 次损失 M 次
- 目前 `>180s` 只出现过 1 次（glm-misc3），**还没有连续超的样本**——
  这是 §5.2 假设唯一没被压到的边界
- **长任务里普遍有一步 60 s+**（misc3 三家各 1 次）：gcc 编译 + 百万次爆破基本都在那一步

## 数据一致性

表中每个 run 的「总时长」都能对上 `runs/<name>/summary.json` 的 `elapsed_s`（本脚本自身的不变量）。
第一版脚本漏掉最后一步时，`qwen-misc3` 算成 44 s，而 `summary.json` 是 191.8 s——**差 4.3 倍**，
靠这条交叉验证才发现的。
