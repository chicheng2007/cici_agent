# 本轮工作报告：CLI 验收修复（v0.7.3）

> 日期：2026-12-09
> 版本：`v0.7.3`
> 输入：`Cici-v0.7.2-CLI修复验收.md`（审核）
> 测试：153 → **156 全绿**

---

## 0. 修了五条：审核两条 + 自查三条

| 条目 | 来源 | 影响 |
|---|---|---|
| **X1** `load_env()` 不读 `os.environ` | 审核 | 报错消息说支持环境变量注入，实际不支持 |
| **X3** `compare_rows()` 没跟着改 | 审核 | `cici compare` 的 hint 列仍显示文本 |
| **`--dry` 不算 repeats** | 审核 | 成本低估 3~6 倍 |
| **`challenge.yaml` 进 workspace** | **自查** | 模型读到 `expect`（答案），一步交卷 |
| **`--tag` 多组写同一目录** | **自查** | 三档 transcript 混在一起 |

后两条比前三条严重得多——**它们是「数据不可信」，前三条是「显示不好看」**。

---

## 1. X1：报错消息撒谎

**审核实测**：`DEEPSEEK_API_KEY=fake python3 -m cici run …` 依然报缺 key。

**根因**：

```python
def load_env() -> dict[str, str]:
    env: dict[str, str] = {}     # ← 空 dict 起手，从不读 os.environ
    ...
```

v0.7.2 为了让错误消息「说得通」，加了「也可以用环境变量注入」这句，
但没同步让 `load_env` 真支持——**典型的「承诺改了、代码没跟上」**。

**修法**：

```python
env: dict[str, str] = {}          # .env 先读
...
env.update({k: v for k, v in os.environ.items()
            if k in env or k.endswith("_API_KEY")})   # 环境变量覆盖
```

优先级：**环境变量 > .env**（12-factor，CI 注入的 secret 直接生效）。

**验证**：

```
env 注入生效: from-env
文件里的 key 仍在: True
无关变量不混入: True
```

---

## 2. X3：只改了 aggregate、没改 compare

v0.7.2 我把 `hint_name` 加进了 `aggregate()` 的分组，但 `compare_rows()` 里那行
`(s.get("hint") or "A")[:24]` 原封不动。

**为什么漏**：报告里的实测都跑 `cici run`（看的是 aggregate 表），**没跑过独立的 `cici compare`**。

**修法**（审核建议的 DRY）：

```python
def row_from_summary(s: dict) -> dict:
    return {"run": ..., "model": ..., "hint": s.get("hint_name") or ..., ...}

def compare_rows(dirs):  return [row_from_summary(...) for ...]
def aggregate(rows):     for raw in rows: r = row_from_summary(raw)
```

**一个字段名约定 + 一份共用**——之前 compare 用 `hint`（内容）、aggregate 用 `hint_name`，
两个概念同名不同义，漂过一次。

**验证**：

```
$ cici compare runs/.../A runs/.../B runs/.../C
misc5-deepseek-flash-A   deepseek-flash   A   success   2  2.4s  0.0028  0.78  36
misc5-deepseek-flash-B   deepseek-flash   B   success   2  3.7s  0.0025  0.78   0
misc5-deepseek-flash-C   deepseek-flash   C   success   2  2.8s  0.0047  0.43  11

基线：misc5-deepseek-flash-A（下面每一行都相对它）
```

---

## 3. 自查 bug 1：`challenge.yaml` 泄露答案

**现象**：misc5 第一次用 CLI 跑，deepseek **2 步就 success**——
而之前用 `scripts/run_task.py` 跑同一道题是 10 步。

**日志**：

```
CALL read_file : {"path": "challenge.yaml"}
```

`challenge.yaml` 里有 `expect: flag{aes_chunk_h1dd3n_0k}`，就是答案。
`shutil.copytree(src, ws)` 把它一起复制进了 workspace。

**修法**：

```python
def prepare_workspace(src, dst):
    shutil.copytree(src, dst,
                    ignore=shutil.ignore_patterns("challenge.yaml", "challenge.json"))
```

**修正后的真实数据**（deepseek-flash × misc5）：

| 档 | 步数 | cost | 对比 |
|---|---|---|---|
| A 无 hint | **16** | 0.1098 | 基线 |
| B 通用规范 | **4** | 0.0177 | **-84%** |
| C 剧透 | **3** | 0.0085 | -92% |

之前测到的是「10 步 vs 8 步」，因为旧 runner 没把 yaml 拷进去、但题目也换了；
现在这道是 KP-resistant 版本，A 档要真正摸索 16 步。

---

## 4. 自查 bug 2：`--tag` 多组覆盖

```python
base = args.tag or f"{ch.name}-{m}-{k}"
tag = base + (f"-r{r}" if reps > 1 else "")
```

`--tag r2` 跑三档 → 三个 tag 全是 `r2` → **同一个 transcript.jsonl 被 append 三次**。

**修法**：

```python
base = f"{args.tag}-{m}-{k}" if args.tag else f"{ch.name}-{m}-{k}"
```

---

## 5. 其他小改

| 项 | 改动 |
|---|---|
| `--dry` 成本 | `共 6 组 × 1 次 = 6 次请求，成本上限 ≈ 9.00 元`（原来只说「6 组」） |
| aggregate 格式 | `2+-0.0` → `2.0±0.0`；`n` 与成功数用 `1/1` 分隔 |
| `flag_of()` | `run_once` 直接存 `summary["flag"]`，不再反查 writeup 的三反引号块 |
| compare 基线 | 输出里注明「基线：xxx（下面每一行都相对它）」 |

---

## 6. 新增测试（153 → 156）

```
test_load_env_merges_os_environ     X1：环境变量真能注入
test_compare_rows_uses_hint_name    X3：compare 的 hint 列是 A/B/C
test_challenge_yaml_not_copied      workspace 不含答案文件
```

---

## 7. 现在的状态

```
v0.7.3 (tag)   156 tests OK   check_version ✓
bundle 368K / snapshot 744K (96 files)
```

CLI 六命令可用，`run` 的 workspace 逻辑可信（不泄露答案），`compare`/`aggregate`
显示一致，`--repeats` 能出均值±标准差。

---

## 8. 下一步

审核和我都指向同一件事：**跑那 18 组**。

```bash
python3 -m cici run challenges/misc5 --repeats 3
```

2 模型 × 3 档 × 3 次，约 1~3.6 元。

那张表能回答三个问题：

1. 「知识 > 时间」能否干净证（现在只有「在有 bypass 的题上不能证」）
2. 强模型（qwen/deepseek）与弱模型的 hint 敏感度差异
3. **单次方差是否盖过组间差** —— 决定 v0.8 要不要默认 `repeats=3`

其中第 3 条已经有苗头：misc1 `--repeats 2` 时 cost 是 `0.0037±0.0004`，
步数 `2±0.0`；misc5 A 档单次 16 步、B 档 4 步——**差 12 步，大概率不是噪声**，
但得用 3 次的标准差确认。
