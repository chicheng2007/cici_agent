# 实跑观察 #06：misc5（KP-resistant）三档对照，两家模型

> 日期：2026-12-08
> 题目：`challenges/misc5`，PNG 正常，flag 用 **AES-256-CBC** 加密；
> key/iv 是随机字节，**塞在 IDAT 解压后的前 48 字节**（二进制，`strings` 看不到）
> 模型：`qwen4-max`、`deepseek-flash`（按决定不再使用 glm）

## 题目设计：把 misc4 的三个 bypass 全堵掉

| misc4 的漏洞 | misc5 的处理 |
|---|---|
| flag 前缀 `flag{` 可用 known-plaintext 反推 XOR key | 改用 AES-256-CBC，一个字节明文推不出 key |
| key 来自可读字段（`width*height`），可枚举 | key/iv 是 `os.urandom` 的随机字节 |
| key 以明文 ASCII 放在 `prIV` chunk，`strings` 可见 | key/iv 是二进制，藏在 **IDAT 的 zlib 数据**里，必须先解压 |

题面自检（`challenge-design.md`）：`strings mystery.png` 只看得到 `IHDR`、`tEXt`、
一段 base64 密文——**看不到任何 key**。


> **成本列说明**：以下 cost 是早期按 DeepSeek 价（2 / 0.04 / 8）折算的，qwen4-max 实际单价 10 / 2 / 30，真实成本约为表中数字的 **5 倍**。准确值见 profile/cost_recompute.md。比率（B vs A）不受影响。

## 结果：B 档明显优于 A 档（与 misc4 相反）

| 模型 | 档 | 步数 | 用时 | cost | cache_hit | 思考 token |
|---|---|---|---|---|---|---|
| qwen4-max | **A** 无 | 7 | 50.7 s | 0.0421 | 0.55 | 1,069 |
| qwen4-max | **B** 通用 PNG 规范 | 7 | **25.1 s** | **0.0242** | 0.75 | **450** |
| qwen4-max | **C** 剧透 | 4 | 10.0 s | 0.0098 | 0.64 | 45 |
| deepseek-flash | **A** 无 | 10 | 35.1 s | 0.0744 | 0.90 | 5,192 |
| deepseek-flash | **B** 通用 PNG 规范 | 8 | **15.9 s** | **0.0380** | 0.88 | **827** |
| deepseek-flash | **C** 剧透 | 4 | 6.4 s | 0.0192 | 0.53 | 623 |

**B vs A 的改善**：

| 指标 | qwen4-max | deepseek-flash |
|---|---|---|
| 用时 | -50% | -55% |
| cost | -42% | -49% |
| 思考 token | -58% | **-84%** |

**C 仍然最快**（4 步），但 B 的收益已经显著——这次通用规范真的省了事。

## 为什么这次 B 有效

misc4 里 qwen 是这么解的：

```
XOR "flag{" 前缀 → 51993   （known-plaintext，和 PNG 无关）
```

misc5 里没有这个入口：AES 密文、随机 key、key 藏在压缩数据里。
模型**必须先知道**「IDAT 是 zlib 流」「解压后前面是 key/iv」才能继续——
B 档给的正是这个。**知道 = 能解，不知道 = 要多走几步摸索。**

deepseek 的思考 token 从 5,192 降到 827（-84%），最能说明问题：
它在 A 档里反复猜「key 在哪、是什么格式」，B 档直接把这些猜测省掉了。

## 修正 misc4 的结论

| 之前（misc4） | 现在（misc4 + misc5） |
|---|---|
| 「知识 > 时间」不成立 | ❌ 过强 |
| 「意图 > 知识」 | ❌ 也过强 |
| — | ✅ **知识的价值取决于题目有没有留 bypass** |

- **有 bypass 的题**（misc4）：模型绕过设计路径，spec 无用
- **无 bypass 的题**（misc5）：spec 是解题前提，给 spec 省 40~55% 成本、58~84% 思考

**这条对 hint 库的最终结论**：不是「不要建知识库」，而是
**「先按 `challenge-design.md` 检查题目有没有 bypass；有 bypass 的题先修题，再考虑 hint」**。

## 顺手记一条：deepseek 在 A 档的 cache_hit 0.90

10 步、思考 5,192 token 的长任务，`cache_hit` 到了 0.90——再次印证长循环下前缀缓存的价值。

## 模型选择决定

按操作员要求，**今后不再使用 glm**（历史数据保留在 `runs/glm-*` 与观察 01–03 里）。

依据：

| 题 | glm-5.4 | 对比 |
|---|---|---|
| misc1 | ✅ 5 步 / 15.5 s / 0.0124 | deepseek 5 步 / 4.6 s / 0.0063 |
| misc2 | ✅ 5 步 / 19.7 s / 0.0140 | deepseek 4 步 / 4.4 s / 0.0079 |
| misc3 | ❌ **25 步耗尽** / 785 s / 0.2143 | qwen 7 步 / 192 s / 0.0454 |

- 同样任务慢 3~4 倍、贵 2 倍
- 唯一一次步数耗尽（misc3），思考 token 是 qwen 的 9 倍，全花在格式细节上
- 简单题上与 deepseek 持平，难题上明显落后

**默认模型**：`qwen4-max`（百炼）或 `deepseek-flash`（官方）。
`--provider bailian --model <其他>` 仍可手动指定，但不再是推荐路径。

## 日志

```
runs/qwen-misc5-a2  / qwen-misc5-b2  / qwen-misc5-c2
runs/ds-misc5-a     / ds-misc5-b     / ds-misc5-c
```
