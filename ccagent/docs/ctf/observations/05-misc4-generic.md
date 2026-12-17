# 实跑观察 #05：misc4 三档对照（无 hint / 通用规范 / 剧透）+ 步间隔实测

> 日期：2026-12-08
> 题目：同 misc4（损坏 PNG 头 + 密钥派生）
> 三档只差 `--hint`，模型固定 `qwen4-max`

## 一、三档结果：通用知识几乎没用

| 档 | hint 内容 | 步数 | 用时 | cost | cache_hit | 思考 token |
|---|---|---|---|---|---|---|
| **A** 无 | — | 7 | 36.6 s | 0.0333 | 0.75 | 1,446 |
| **B** 通用规范 | PNG 魔数 + chunk 结构 + IHDR 字段位置 + tEXt 说明（**不提本题**） | 6 | 42.1 s | 0.0337 | 0.73 | 1,725 |
| **C** 剧透 | 上述 + 「tEXt 里是 `base64(XOR(flag, str(width*height)))`」 | **2** | **5.9 s** | **0.0051** | 0.49 | 82 |

**B ≈ A**（步数少 1，但耗时和成本反而略高）。
**C 比 A 快 6 倍**。

### 为什么 B 没用：看第 6 步的思考

```
密钥前缀 "51993"，而 IHDR 里 width=0x1337=4919、height=0x421=1057，
4919×1057=5199383，试试这个
```

它**先通过已知明文 `flag{` 反推出 `51993`**，然后才用 B 档给的 PNG 结构**验证**这个猜测。

也就是说：B 提供的知识没有让它**跳过**任何步骤，只是让它在最后一步**确认**得更快。
qwen 本身就有 known-plaintext 直觉，不需要 PNG 规范也能破。


> **成本列说明**：以下 cost 是早期按 DeepSeek 价（2 / 0.04 / 8）折算的，qwen4-max 实际单价 10 / 2 / 30，真实成本约为表中数字的 **5 倍**。准确值见 profile/cost_recompute.md。比率（B vs A）不受影响。

## 二、结论（有边界）：在这道题上，知识被 bypass 顶掉了

原假设是「知识 > 时间」。三档实测后要改口——**不是「知识无用」，是「这道题让知识非必要」**。

| 假设 | 结果 |
|---|---|
| 通用领域知识能加速 | ❌ B ≈ A |
| 剧透本题解法能加速 | ✅ C 快 6 倍 |
| 模型缺的是知识 | ❌ 它用密码分析绕过了知识依赖 |
| 模型缺的是**意图** | ✅ 知道「key 来自 width*height」后，读 IHDR 就完事 |

### 为什么 B ≈ A：因为题目留了 known-plaintext bypass

B 档第 6 步的思考顺序是决定性的：

```
XOR "flag{" 前缀    → 51993        （known-plaintext，和 PNG 无关）
猜 key 是数值      → 试 4919*1057   （这里才用到 IHDR，但只是验证）
```

misc4 同时满足：flag 前缀可预测、key 来自可读字段（`width*height`）、加密是 XOR。
**三个条件让 KP 攻击完全旁路了设计路径**，B 给的字段偏移只是「事后验证」而非「事前启发」。

所以严格说法是：**当题目设计让知识非必要时，知识就不会被用到。**

### 什么情况下结论会反过来

| 条件 | 变数 |
|---|---|
| flag 不以  开头（带 nonce） | KP 拿不到 key 前缀 |
| 密钥不从可读字段派生 | 枚举无解 |
| 用 AES / ChaCha 而非 XOR | 一个字节的明文推不出 key |
| 模型是弱模型（不会 KP 攻击） | 只能靠 spec 解析 |

**四个条件任一成立，B 档的通用 spec 就可能立刻有用**（尤其对 glm 这类在 misc3 里
是靠啃格式才走过去的模型）。要干净测「知识 > 时间」，misc5 必须是 **KP-resistant** 的，
且要**三家模型各跑三档**——单模型数据只能说明「对 qwen 而言知识不如意图」。

### 对 driver 的直接影响

`--hint` 的定位要改：

| 错误定位 | 正确做法 |
|---|---|
| 建「知识库」：`hints/png-format.md`、`hints/zipcrypto.md` | **建「意图提示」**：`hints/png-hidden-data.md`——「注意文件头可能被破坏，元数据可能藏在 tEXt」 |
| 注入规范细节 | 给**题型线索**，不给解法 |

对 llm 来说，「先怀疑头部、再怀疑元数据」这种**搜索方向**比 PNG 字段偏移有用得多。

## 三、步间隔实测（`scripts/step_intervals.py`，从旧 JSONL 算，未重跑）

| run | 步 | 总时长 | avg | **max** | >60s | >180s |
|---|---|---|---|---|---|---|
| ds-misc3 | 15 | 197.8 s | 14.1 s | **155.8 s** | 1 | 0 |
| glm-misc3 | 26 | 784.6 s | 31.4 s | **300.3 s** | 3 | **1** |
| qwen-misc3 | 8 | 190.7 s | 27.2 s | **146.3 s** | 1 | 0 |
| qwen-misc4（无 hint） | 8 | 34.6 s | 4.9 s | 15.3 s | 0 | 0 |
| misc1/2 全部 | — | < 20 s | < 5 s | < 9 s | 0 | 0 |

**第一次观察到超过 TTL 的单步：`glm-misc3` 300 秒**（`>180s` 计数 1）。

但它那次的 `cache_hit` 仍是 **0.92**——说明：
- 单步超 TTL 只让**紧随其后的那一次调用**冷启
- 25 步里只发生一次，下一步就把缓存又暖回来了
- **单次过期不致命，连续多步过期才会把 hit 率拉崩**

### 修了一个统计 bug

第一版脚本只算「相邻 step 首次事件」的间隔，**漏掉最后一步的耗时**——
而最后一步常常最长（qwen-misc3 的 146 秒爆破就在第 7 步）。

修法：用 `done` 事件的时间给最后一步封口。修完 `qwen-misc3` 的 total 从 44 s 变成 190.7 s（对上 run_task 报的 191.8 s）。

## 四、driver 一致性修正

`make_check` 与 `find_flag` 原来各有一套「从历史里找 flag」的逻辑——
`find_flag` 用正则、`make_check` 用精确匹配，**可能一个判赢、另一个抓到不同的串**（misc1 假阳就是同类问题的变种）。

现在合成一个 `_extract(tail, expect)`，两处都调它：

```python
def _extract(tail, expect): ...          # 唯一实现
def make_check(expect):                  # 判据
    return lambda tail: _extract(tail, expect) is not None
def find_flag(result, expect):           # writeup 取原文
    return _extract(result.messages, expect) or ...
```

新增测试 `test_check_and_find_agree`：`predicate(tail) == True ⟺ extract(tail) is not None`，四个用例锁死。

## 五、下一步

1. **`--hint` 改成「意图提示」**：把 `challenge-design.md` 里那张表翻写成 `hints/` 的内容（等有 2~3 道同类型题再抽，现在只有 1 个样本）
2. **misc5：真正需要知识的题**（比如协议解析），验证 B 档是不是**这类题**上才有用
3. **CLI**：现在 runner 参数已经攒到 9 个（provider/model/challenge/steps/cost/tag/expect/hint/quiet），该有子命令了
