# 实跑观察 #02：misc2（5MB 二进制找线索 + 假 flag 干扰）

> 日期：2026-12-08
> 题目：`challenges/misc2`（`data.bin` 5MB，内含干扰 KEY / 假 flag / 真 KEY / base64 载荷；`decoy.zip` 里假 flag）
> 运行：`python3 scripts/run_task.py --provider <p> --model <m> --challenge challenges/misc2 --expect '<真 flag>'`

## 结果

| 模型 | 步数 | 工具调用 | 用时 | cost（折算） | cache_hit | 思考 token |
|---|---|---|---|---|---|---|
| `deepseek-flash` | 4 | 5 | 4.4 s | 0.0079 元 | 0.65 | 133 |
| `glm-5.4` | 5 | 9 | 19.7 s | 0.0140 元 | 0.63 | 336 |

两家都拿到真 flag（判据用 `--expect` 精确匹配，排除两个假 flag）。

## 五个观察

### 1. 失败修正真的发生了（DeepSeek）

第一次 grep 写错：

```
grep -a -o -E "(KEY|PAYLOAD)[^\x00-\x1f]{0,200}" data.bin
→ grep: Invalid range end
```

下一步立刻换成 `grep -a -o -P "(KEY|PAYLOAD).{0,200}"` 并成功。
**这是第一次在真实数据里看到「拿到错误 → 改写法重试」的完整闭环**，正是内核「工具异常回填给模型」那条设计的验证。

### 2. 二进制输出被 hexdump，但模型能读懂

`grep -P` 的输出含 NUL → 工具按二进制走 hexdump：

```
00000000  4b 45 59 3d 6e 6f 74 5f  74 68 65 5f 72 65 61 6c  |KEY=not_the_real|
00000020  34 72 64 5f 32 5f 66 31  6e 64 00 0a 50 41 59 4c  |4rd_2_f1nd..PAYL|
```

DeepSeek 直接从 hexdump 里读出了 `PAYLOAD=DV8YOBNGQVAzbT1XXzFQBQcVJl0FRzswWSI=` 并硬编码进下一步。
**hexdump 分支不是"看起来专业"，是真的保住了可读性**——如果当时输出满屏 U+FFFD，这条线索就断了。

### 3. 两家都主动验证假 key

DeepSeek 在同一个 python 里同时跑两个 key：

```
k=b'k3y_h4rd_2_f1nd'      → b'flag{r34l_...}'
k2=b'not_the_real_key'    → b'c0lgg.$\x0fA\x08\\;\x00Z5|izR...'
```

glm 也一样（`for k in [b'k3y_h4rd_2_f1nd', b'not_the_real_key']`）。
**两个模型都自己做了对照实验确认哪个 key 对** —— 说明干扰设计有效，且模型有验证意识。

### 4. glm 更"探索"，DeepSeek 更"直给"

glm 的 9 次调用里包含：`file` + `xxd decoy.zip`、`strings -n 4 | grep`、`xxd head/tail`、
`grep -abo 'KEY='`（定位字节偏移）、`strings -t d`。DeepSeek 5 次就收敛。

glm 慢 4.5 倍、贵 1.8 倍，换来的是更多路径覆盖——在更难的题上可能更有优势，但简单题上是浪费。

### 5. 仍然没有触发预算 / 停滞 / 压缩

4~5 步、10K token 以内结束，`budget.seconds` / `stagnation` / `before_call` 全都没机会执行。
成本稳定在 **0.008~0.014 元**，比最初估算（1~2 元）低两个数量级。

## 结论

- 端到端链路（Kernel + tools + 真模型 + JSONL 回放）**已验证可用**
- 工具层的关键设计（截断、hexdump、错误回填、并行调用串行执行）**在真实数据里都起了作用**
- **要触发长循环，需要真正困难的题**：需要数万次尝试的爆破、需要多阶段验证的链条，或者信息不全需要推断的题

## 下一步候选

1. **造 misc3**：需要爆破（如 4 位数字 zip 密码），把 `budget.steps` 压到 25 看模型怎么应对步数耗尽
2. **开 driver**（`cici/drivers/ctf.py`）：把 flag 判据、writeup 生成、题型 prompt 从 runner 里抽出来
3. **补 CLI**：`cici run <challenge>` / `cici resume <jsonl>`
