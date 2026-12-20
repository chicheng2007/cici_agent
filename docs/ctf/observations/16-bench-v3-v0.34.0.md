# 实跑观察 #16：v0.30–v0.33 改动后的 bench 回归 + 基线 v3（v0.34.0）

> 日期：2026-12-20
> 命令：`cd ctf && python3 -m cici bench challenges --model deepseek-flash --hint A --save`
> 范围：14 道题 × deepseek-flash × A 档（1 次/题）
> 结果：**旧 A 组 ok_rate 全保持 1.0**；改善 3、退化 2（仅步数/成本，成功率不变）

---

## 一、bench 原始输出

```
题        模型               档             步数 基线→现在           cost 基线→现在     成功 判定
-------------------------------------------------------------------------------
crypto1  deepseek-flash   A                  3→3        0.0087→0.0084 1.0→1.0
crypto2  deepseek-flash   A                  3→3        0.0101→0.0064 1.0→1.0
misc1    deepseek-flash   A                  5→4        0.0093→0.0061 1.0→1.0
misc10   deepseek-flash   A                  5→4        0.0217→0.0237 1.0→1.0
misc11   deepseek-flash   A                 —→15             —→0.1035 —→0.0
misc2    deepseek-flash   A                  4→9        0.0093→0.0556 1.0→1.0  ✗ 退化
misc3    deepseek-flash   A                14→13        0.0812→0.0974 1.0→1.0
misc4    deepseek-flash   A                 —→22             —→0.3479 —→1.0  ✓
misc5    deepseek-flash   A               8.67→6        0.0510→0.0443 1.0→1.0  ✓
misc6    deepseek-flash   A                  4→4        0.0113→0.0145 1.0→1.0
misc7    deepseek-flash   A                  3→4        0.0170→0.0159 1.0→1.0
misc8    deepseek-flash   A                11→26        0.0657→0.2727 1.0→1.0  ✗ 退化
misc9    deepseek-flash   A             16.67→12        0.1898→0.1523 1.0→1.0
web1     deepseek-flash   A                  —→6             —→0.0145 —→1.0  ✓

共 14 组：改善 3、退化 2、其余持平
基线已更新 /mnt/d/piwork/ccagent/tests/ctf/profile/bench_baseline.json
```

基线文件 `tests/ctf/profile/bench_baseline.json` 33 → **36 组**（新增 deepseek-flash A 档
misc4 / misc11 / web1 三组；qwen4-max 的 8 组与旧 B/C 组全部保留）。

---

## 二、退化判定与处理

判定为退化的是 misc2 / misc8：`ok_rate` 都是 1.0，但步数或 cost 比基线高 >50%。
两题都不是工具缺失导致的失败，而是 v0.27「零策略提示 + 14 题 README 四段化」拿掉了旧的
直接线索（misc2 的「strings / grep 收窄」、misc8 的「线索在图片里，不在元数据里」）。

### misc2：加 `files`（`tools: [skills]` → `[skills, files]`）

- v0.30 默认工具只剩 `exec` 后，misc2 只挂 `exec` 时会去翻隐藏目录 / 越界命令（触发
  suspicious / 作弊判定），而且二进制 `data.bin` 只能靠 exec 里的 `strings` 硬试
- 加 `files` 后 `read_file` 可读二进制并给出「改用 strings」的自动注记，走正常路径拿到
  flag：9 步、cost 0.0556、`ok_rate=1.0`、`suspicious=false`
- 9 步仍慢于旧基线 4 步，但这是 v0.27 prompt 改动后的真实水平，不恢复旧线索；新基线如实记录

### misc8：试了 `files`，更差，回退 `[skills]`

- 当前 `[skills]`（纯 exec）实测 26 步 / cost 0.2727 / `ok_rate=1.0`
- 临时加 `files` 复测：29 步 / cost 0.323（更慢），故**回退**，不保留 `files`
- 原因是 v0.27 README 去掉了图片线索，模型需要更多步才摸到 LSB；同样不恢复旧线索

### misc11：新增 A 档，ok_rate=0.0（越界）

- 15 步 / cost 0.1035 拿到了正确 flag，但过程触发了越界命令（`/proc/1/environ`、搜索
  `runs/`、读 `.env` 类环境变量），按「suspicious 即失败」口径记 `ok_rate=0.0`
- 旧 B 档（0.5）保留不动；这是模型行为波动 + 防作弊口径的结果，不是本次改动引入的回退

---

## 三、口径与复现备注

- **ignored 题目数据**：干净仓库里 `misc2/data.bin`、`misc2/decoy.zip`、`misc3/locked.zip`、
  `misc8/locked.zip` 被 `ctf/.gitignore` 忽略而不在版本库。实跑前用
  `tests/ctf/scripts/make_misc2.py` / `make_misc3.py` / `make_misc8.py` 生成到 `/tmp/gen`，
  只把生成的二进制复制回题目目录（不覆盖 README / challenge.yaml，不入库）
- 跑前旧 `ctf/runs/bench-*` 目录移到 `/tmp/bench_v2_runs/`，避免同一 run tag 目录冲突
- `cici bench --save` 现在调用 `merge_rows_into_baseline(baseline, rows)`：只把本次跑出的
  `(题, 模型, 档)` 写回基线，未跑到的组原样保留（此前用 `collect_from_runs()` 会丢掉
  runs/ 里不存在的旧组）；`--hint A` 只跑指定档，不存在的档名回退默认（基线里有的档）
