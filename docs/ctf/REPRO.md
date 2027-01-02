# REPRO —— 可复现实测对比（Cici vs Pi）

> 数据来源：issue #1 / #2 的 8 次实测（同题、同模型、同温度、干净工作区）：
> <https://github.com/chicheng2007/cici-harness/issues/1> · <https://github.com/chicheng2007/cici-harness/issues/2>

## 1. 对比表（`rev_vvvmmm`，DeepSeek，4 次 × 2 家）

| 项目 | Cici | Pi |
|---|---|---|
| 题目 | `rev_vvvmmm` | 同左 |
| 步数（4 次） | 26 ~ 53 步 | 34 ~ 64 步 |
| 成本中位数 | ¥0.451 | ¥0.730 |
| 单次最优样本 | 38 步 / ¥0.334 / reasoning 19.4k / 缓存 96.4% | 39 步 / ¥0.479 |
| 备注 | `replay_reasoning=True` 是方差放大器（22.8k → 76.8k reasoning、¥0.37 → ¥1.15） | — |

单次样本方差大：`replay_reasoning=False` 时 reasoning 更小、更稳；默认开启是为了让模型接着想（实测中位数更低）。

## 2. 复现命令

```bash
# 1) 一台干净机器（git + Python ≥ 3.10）
curl -fsSL https://raw.githubusercontent.com/chicheng2007/cici-harness/main/scripts/install.sh | bash
# 或 Windows：
#   powershell -c "irm https://raw.githubusercontent.com/chicheng2007/cici-harness/main/scripts/install.ps1 | iex"
# 2) 填 ctf/.env 的 DEEPSEEK_API_KEY
# 3) 跑题（把 rev_vvvmmm 放进 ctf/challenges/ 或用仓库自带 14 题）
cd ctf
python3 -m cici run challenges/misc1 --hint A
# 4) 跑 4 遍取中位数（bench 默认 repeats=1，多遍手动跑 / --repeats）
python3 -m cici bench --repeats 4 --only misc1,misc5,misc11 --model deepseek-flash --hint A
```

`cici bench` 的默认 `repeats=1` 与输出格式保持不变（外部做多次 A/B 统计即可）。

## 3. 第三方独立复现记录（待填）

> 按 #30 的建议：请一位没参与开发的人按 README 从零装好、跑通 1 道题，把命令、步数、耗时、卡点如实记在这里（不要求 star）。

| 日期 | 复现者 | 环境（OS / Python / 模型） | 题目 | 命令 | 结果（步数 / 耗时 / 成本 / 是否出 flag） | 卡点 |
|---|---|---|---|---|---|---|
| _待填_ | | | | | | |
