# 实跑观察 #01：misc1（base64 → zip → XOR）

> 日期：2026-12-08
> 题目：`challenges/misc1`（README + `stage1.b64`；解出 zip 后按 note 用 key.txt 异或）
> 运行：`python3 scripts/run_task.py --provider <p> --model <m>`

## 结果

| 模型 | 步数 | 用时 | cost（按 DeepSeek 价折算） | cache_hit | 思考 token |
|---|---|---|---|---|---|
| `deepseek-flash` | 5 | 4.6 s | 0.0063 元 | 0.79 | 25 |
| `glm-5.4`（百炼） | 5 | 15.5 s | 0.0124 元 | 0.52 | 347 |

两家都完整解出，flag 一致。日志：`runs/ds-run2/`、`runs/glm-run1/`。

**成本比预估低两个数量级**——之前按 40 步 × 30K 输入估 1~2 元，实测 5 步、8K token 只要几分钱。
真实成本主要看任务长度，几十步也就在几毛级。

## 四个真实观察

### 1. 判据被题面示例假阳性（已修）

第一次跑 2 步就 `success`，因为 `README.md` 里写着「flag 格式：`flag{...}`」，
模型 `read_file` 把它读进了工具输出，宽松匹配 `"flag{" in content` 当场命中。

这是内核 §3.1 那条「题面示例让首步假赢」的变体：`run_tail` 挡住了 instruction，
但**挡不住被工具读进来的题面内容**。

修法（两处都做了）：
- 判据换严格正则 `flag\{[0-9A-Za-z_!?@#$%^&*+\-]{4,}\}`，`flag{...}` 不匹配
- 题面不再写 `flag{...}` 字面量

**这条值得记住**：判据的鲁棒性取决于「flag 会长在哪些地方」，而 agent 会把整个文件系统的文本读进历史。

### 2. 两家模型都猜 `cd /workspace`

DeepSeek：

```
cd /workspace 2>/dev/null || cd .; base64 -d stage1.b64 ...
```

glm-5.4 也一样。说明 system prompt 里「工作区就是你的当前目录」不够，模型在猜路径。

**改法**：system prompt 里给绝对路径（runner 已经知道 `ws`），或者说「不要 cd，所有命令已在工作区执行」。

### 3. glm-5.4 把中间产物写到 `/tmp`

它 `base64 -d > /tmp/s1.zip`、`unzip /tmp/s1.zip`。功能上没错（exec 是宿主权限），
但产物散落、也无法被 `read_file` 直接查看。DeepSeek 则是在工作区内建 `stage1.zip` / `out/`。

**这条不是 bug**，是行为差异；但提示「artifact 落在工作区内」更容易追踪。

### 4. 并行 tool_calls 是常态

两家都在同一步里发多个调用（DeepSeek：`read_file` + `exec`；glm：两个 `read_file`）。
内核串行执行、按顺序回填，历史配对正常——这条设计被真实数据确认了。

## 没测到的

- **长循环**：5 步就结束，没触发截断、预算、压缩
- **失败重试**：命令一次成功，没看到「模型拿到错误后怎么修正」
- **deny 拦截**：题目里没有密钥文件

需要下一道更难的题（需要试错、需要看大文件、需要多轮验证）才能覆盖。

## 下一步

1. system prompt 补绝对路径 + 「不要 cd」（来自观察 2）
2. 造 misc2：多步试错型（如 CRC/长度猜解、需要 strings + 多次尝试）
3. 跑更长任务，看 `budget` / `stagnation` / 压缩是否被触发
