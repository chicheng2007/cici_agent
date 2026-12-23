# Cici 项目报告

> ⚠ 历史文档（v0.6.0 时点），现状见 README / CHANGELOG

> 日期：2026-12-08
> 版本：v0.6.0（内核 0.4.4 + 工具层 0.5.3 + driver 0.6.0）
> 测试：**140 条全绿**（core 89 / tools 44 / drivers 7）
> 一句话：**内核、工具、driver 三层齐了，四道自造题实跑 12 次，成本 0.005~0.21 元/题。**

---

## 1. 摘要

Cici 是一个本地运行的 CTF 解题 agent。当前已完成三层：

- **core**（内核）：循环、预算、事件、JSONL、resume、压缩钩子——不懂工具、不懂题型
- **tools**（工具层）：`exec` / `read_file` / `write_file` / `list_dir`，带截断落盘与环境脱敏
- **drivers**（场景层）：CTF 的判据、system prompt、writeup 生成

四道自造题（misc1~4）用真实 API 跑了 12 次，覆盖 DeepSeek 官方、百炼 glm-5.4、qwen4-max 三家模型。

**未完成**：CLI 入口、SIGINT 处理。

---

## 2. 已交付

### 2.1 三层架构

```
cici/
├── core/      kernel.py / llm.py / record.py / events.py / demo.py
├── tools/     __init__.py / output.py / shell.py / files.py
├── drivers/   ctf.py（判据 / prompt / writeup）
└── __init__.py + demo.py（便利导出 + 兼容入口）
```

分层原则：core 不知道 tools，tools 不知道 core，drivers 负责组装，cli 只做参数解析。

### 2.2 测试

```
tests/core/test_kernel.py         49
tests/core/test_compaction.py     18
tests/core/test_regressions.py    14
tests/core/test_synth_and_heal.py  8
tests/tools/test_tools.py         44
tests/drivers/test_ctf.py          7
--------------------------------------
合计 140，全绿
```

### 2.3 配套脚本

| 脚本 | 用途 |
|---|---|
| `scripts/run_task.py` | 跑一次真实任务（Kernel + tools + driver + JSONL + writeup） |
| `scripts/probe.py` | 探测供应商真实用法（usage 字段 / tool_calls / thinking / 跨模型） |
| `scripts/make_misc*.py` | 生成四道自造题 |
| `scripts/backup.sh` / `backup_core.sh` / `snapshot.sh` | 三层备份（bundle / 内核归档 / 版本快照） |

### 2.4 文档与归档

`PLAN.md` / `KERNEL.md` / `TOOLS.md` / `VERSIONING.md` / `CHANGELOG.md`，
`docs/reviews/`（11 份外部评审原文 + 索引）、`docs/observations/`（4 份实跑观察）、
`profile/`（usage_matrix / cross_model 实测数据）。

---

## 3. 实跑数据汇总

五道题、18 次运行，全部真 API。

| 题 | 模型 | 结果 | 步数 | 用时 | cost（折算） | cache_hit |
|---|---|---|---|---|---|---|
| misc1 base64→zip→XOR | deepseek-flash | ✅ | 5 | 4.6 s | 0.0063 | 0.79 |
| misc1 | glm-5.4 | ✅ | 5 | 15.5 s | 0.0124 | 0.52 |
| misc1（改 prompt 后） | deepseek-flash | ✅ | 4 | 3.8 s | 0.0084 | 0.65 |
| misc2 5MB 二进制 + 假 flag | deepseek-flash | ✅ | 4 | 4.4 s | 0.0079 | 0.65 |
| misc2 | glm-5.4 | ✅ | 5 | 19.7 s | 0.0140 | 0.63 |
| misc3 6 位 zip 爆破 | deepseek-flash | ✅ | 14 | 198 s | 0.0812 | 0.89 |
| misc3 | glm-5.4 | ❌ **steps** | 25 | 785 s | 0.2143 | 0.92 |
| misc3 | qwen4-max | ✅ | **7** | 192 s | **0.0454** | 0.60 |
| misc4 损坏 PNG + hint | qwen4-max（无 hint） | ✅ | 7 | 36.6 s | 0.0333 | 0.75 |
| misc4 | qwen4-max（有 hint） | ✅ | **2** | **5.9 s** | **0.0051** | 0.49 |
| misc5 AES+chunk（A 无） | qwen4-max | ✅ | 7 | 50.7 s | 0.0421 | 0.55 |
| misc5（B 通用规范） | qwen4-max | ✅ | 7 | **25.1 s** | **0.0242** | 0.75 |
| misc5（C 剧透） | qwen4-max | ✅ | 4 | 10.0 s | 0.0098 | 0.64 |
| misc5（A 无） | deepseek-flash | ✅ | 10 | 35.1 s | 0.0744 | 0.90 |
| misc5（B 通用规范） | deepseek-flash | ✅ | 8 | **15.9 s** | **0.0380** | 0.88 |
| misc5（C 剧透） | deepseek-flash | ✅ | 4 | 6.4 s | 0.0192 | 0.53 |

**真实成本（按官方价目）**：上表的 cost 列早期用 DeepSeek 价折算，qwen 被低估约 5 倍。
正确值见 `profile/cost_recompute.md`：**0.008~1.31 元/题**，总计 **2.73 元**；
按默认模型 `deepseek-flash` 是 **0.008~0.081 元/题**（qwen 则是 0.03~0.23）。

**注意**：qwen4-max 单价（10 / 2 / 30）高于 deepseek-flash（2 / 0.04 / 8），
misc3 里 qwen 少一半步数但成本是 deepseek 的 **2.8 倍**——「更快但更贵」。

**模型**：默认 **`deepseek-flash`**（成本优先，0.008~0.081 元/题）；
难题用 `qwen4-max`（步数优先，贵约 5 倍但 misc3 少一半步数）；**glm 已弃用**。

---

## 4. 六条实跑结论

### 4.1 判据会被"工具读进来的文件"假阳

misc1 第一次跑 2 步就 `success`：README 里写着「flag 格式：`flag{...}`」，
模型 `read_file` 读进历史，宽松匹配当场命中。这是「题面示例让首步假赢」的变体——
`run_tail` 挡住了 instruction，挡不住工具读入的内容。

修复：driver 的 `make_check(expect)` **默认精确匹配**，正则只作探索模式兜底。

### 4.2 hexdump 不是"看起来专业"，是真救线索

misc2 里 `grep -P` 的输出含 NUL → 工具按二进制走 hexdump。
DeepSeek 直接从 hexdump 里读出 `PAYLOAD=...`，继续解。
如果输出满屏 U+FFFD，这条线索就断了。

### 4.3 失败修正闭环真的会走

misc2 第一次 `grep` 语法错（`Invalid range end`），下一步立刻换 `grep -P`。
这是内核「工具异常回填给模型」设计在真数据里的第一次完整验证。

### 4.4 强模型会自己找优化，不磨步数

misc3 的 6 位密码：暴力解压 100 万次约 157 秒；两家成功模型都选择**写 C 校验 12 字节加密头**，
0.4 秒跑完。qwen 还自己发现「check byte 用错了」（CRC 高字节 → mtime 高字节）并 `sed -i` 修正。

### 4.5 难题放大模型差异

简易题三家都 4~5 步；需要「理解二进制格式 + 写编译型代码」的 misc3：
deepseek 14 步过、qwen 7 步过、glm 25 步 **耗尽**（思考 token 是 qwen 的 9 倍，全花在格式细节上）。

### 4.6 知识的价值取决于题目有没有留 bypass

两轮对照（同一模型、同题、只改 `--hint`）：

| 题 | 无 hint | 通用规范 | 剧透 |
|---|---|---|---|
| misc4（有 KP bypass） | 7 步 / 0.0333 | 6 步 / 0.0337（**≈ 无**） | 2 步 / 0.0051 |
| misc5（KP-resistant） | 7 步 / 0.0421 | 7 步 / **0.0242**（**-42%**） | 4 步 / 0.0098 |

misc4 里 flag 前缀可反推 XOR key，模型绕过设计路径、格式知识无用；
misc5 换成 AES + 随机 key + 藏进 IDAT，规范成了**解题前提**，
通用 hint 直接省 42~49% 成本、58~84% 思考 token。

**结论**：先按 `docs/observation-guides/challenge-design.md` 检查有没有 bypass；
有 bypass 先修题，再谈 hint。

---

## 5. 成本与缓存

- **成本比最初估算低**：原按 40 步 × 30K 估 1~2 元/题，实测 10 步上下 0.03~0.23 元（按真实价目）
- **单价差异比步数差异更影响成本**：qwen 步数少一半但单价高 5 倍，最终更贵
- **cache_hit 随步数上升**：4~5 步 0.5~0.8，14~25 步 0.89~0.92
- **步间隔已量化**：`Result.metrics` 输出 `avg_step_interval_ms` / `max_step_interval_ms`，
  这是验证「每步间隔 < TTL 才能吃前缀缓存」的唯一数据源

单步间隔实测 0.9 s（短题）~ 31 s（glm 慢思考），都远小于常见 TTL（3~5 分钟）。

---

## 6. 当前缺口

| # | 缺口 | 状态 |
|---|---|---|
| 1 | 工具层 | ✅ v0.5.3 |
| 2 | 真实模型验证 | ✅ probe + 12 次实跑 |
| 3 | **CLI 入口** | 待做（只有 `scripts/run_task.py`） |
| 4 | **SIGINT 未接管** | 待做（历史侧已由 `_finish` 的 heal 兜住） |
| 5 | 压缩策略 | 实跑 ≤25 步从未触发，暂不需要 |
| 6 | 无流式 | UI 层，暂不做 |
| 7 | 工具输出截断 | ✅ |
| 8 | resume 任意步分叉 | 按需 |
| 9 | 默认判据精确匹配 | ✅ driver 已做；CLI 应默认要求 `--expect` |
| 10 | 停滞观测抓「同命令重复」 | 三家强模型从未触发；真正该抓的是「同思路换命令」 |

---

## 7. 下一步

1. **CLI**：`cici run <challenge> [--expect ...] [--hint ...]` / `cici resume <jsonl>` / `cici probe`
2. **misc5+**：更多失败样本，用来定「停滞」到底该观测什么
3. **批量题目模式**：多题连跑时缓存需要重新 warm，成本结构不同（分析里提到的那条）

---

## 8. 命令速查

```bash
cd /mnt/d/piwork/Cici

python3 -m unittest discover -s tests          # 140 条
python3 -m cici.demo                           # 内核演示
python3 scripts/demo_tools.py                  # 工具演示

python3 scripts/make_misc.py                   # 造题（1/2/3/4）
python3 scripts/run_task.py --provider bailian --model qwen4-max \
        --challenge challenges/misc1 --expect 'flag{...}'
python3 scripts/probe.py bailian               # 探测供应商

bash scripts/backup.sh / backup_core.sh / snapshot.sh
```

`.env` 已被 `.gitignore` 忽略，key 从未进入任何提交。
