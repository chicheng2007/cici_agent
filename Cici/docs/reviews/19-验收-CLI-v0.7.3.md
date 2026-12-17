# Cici v0.7.3 CLI 实测验收

> 输入：`cli_821b6ca2.zip`（v0.7.3 CLI 层，5 文件）
> 上一份：`Cici-v0.7.3-审核-zip对不上.md`（zip 传错、只能凭报告推断）
> 方法：**5 条实测探针**，全部拿代码跑

---

## 0. 一句结论

**X1 / X3 / --tag 多档 / flag_of 存 summary / aggregate 表格式** —— 都真落地、我实测过。

但：

- **challenge.yaml 泄漏仍只挡两个文件名** —— 我 v0.7.2 §1 明确说"黑名单不够、要数据分层"、v0.7.3 报告 §3 你自己**也承认"ignore 只堵具体名"** —— 结果 v0.7.3 里**还是** `ignore_patterns("challenge.yaml","challenge.json")`。**`solution.md` / `notes.md` 实测照样被 copytree 拷进 workspace**
- **默认 tag 跨 run 撞** —— v0.7.3 §4 修的是"传 --tag 时多档撞"、我上一份 §2 讲"**默认 tag 稳定 + Recorder append 会让第二次跑混进旧 transcript**" —— **这条 v0.7.3 完全没管**、实测两次跑 `runs/m5-deepseek-flash-A/transcript.jsonl` 从 7 行变 14 行
- **新 bug · `row_from_summary` 老 summary 时 `fallback` 撒谎** —— `hint=None` 才归 A、有 hint 但没 hint_name 一律归 C；v0.7.1/v0.7.2 数据里 B 档被误标成 C

前两条是"**同一个模式第四次复发**"（修主路径、忘旁支），第三条是修主路径时**新拱出的**。

---

## 1. X1 X3 都真修（实测）

**X1 · load_env 起手合并 os.environ**（`cli/runner.py:46–60`）—— 实测通过：
```
DEEPSEEK_API_KEY 走 env 拿到的值: fake-env-value     ✅ 变量生效
```
**一个小细节**：合并条件是 `if k in env or k.endswith("_API_KEY")`——**只允许"以 _API_KEY 结尾"或"文件里已有"的 env 变量透传**。这个约束挺聪明（防污染、只拉已知语义的字段），但**没有覆盖 `CICI_PROVIDER` / `CICI_MODEL` / `CICI_BASE_URL` 这几个也常被 export 的字段**。**小 nit**、不影响 misc5 主流程。

**X3 · `row_from_summary` DRY 化**（`cli/runner.py:173–189`）—— 应用到 `compare_rows` 与 `aggregate`。字段统一走 `hint_name`。**但**这个 helper 里 `hint_name → hint` 的 fallback 有问题（见 §4）。

### **flag_of 走 summary["flag"]**（`cli/runner.py:151–170`）

新 `run_once` 里直接 `"flag": find_flag(result, spec.expect or None)` 落进 summary、`flag_of` 优先读、老 run 才反查 writeup。这是我 v0.7.2 §MISC 建议"别反查、run_once 时直接存"的原样落地。✅

### `--tag` **多档撞**（`cli/main.py:52`）+ `--dry` 算 repeats + `aggregate 表格式` 都修

`f"{args.tag}-{m}-{k}" if args.tag else ...` — 传 --tag 时不再是三档同 tag 了。**但**"默认 tag 稳定 → 跨次跑同目录 append"这个 corner 没管（见 §3）。

---

## 2. challenge.yaml 只挡了两个名——`solution.md` 泄漏

`cli/runner.py:79–88` `prepare_workspace`：

```python
shutil.copytree(src, dst,
    ignore=shutil.ignore_patterns("challenge.yaml", "challenge.json"))
```

**只挡两个具体文件名**。我 v0.7.2 §"数据分层" 明确说过这是"黑名单只堵当前观察到的字段、模式没修"。

### 实测：workspace 被拷进的东西

**P1 探针**：`challenges/m5/` 里放：
- `challenge.yaml`（expect 明文）
- `README.md`
- **`solution.md`** ← 内含 "answer is flag{SECRET_SENTINEL_DO_NOT_LEAK}"
- **`notes.md`** ← 出题者调试笔记

跑一次 `cici run`——workspace 里：
```
README.md
notes.md           ← 泄漏
solution.md        ← 泄漏，里面写着完整 flag
```

模型第一句 `read_file("solution.md")` 就交卷。**这是报告 §3 自己发现的同一个洞**、换个文件名就复现。

### 三种改法（选一到两种）

**A. 数据分层（我上一份推荐）** —— 元数据在题目外：
```
challenges/
├── m5/          # 只放给模型的：README.md + data.bin
└── meta/m5.yaml # 放 expect/hints/budget/models
```

**B. prepare_workspace 白名单** —— 只拷明确允许的：
```python
def prepare_workspace(src, dst, *, include=("README.md", "*.png", "*.bin", "data/", "*.pcap", "attachment/*")):
    ...
```
**默认拒绝**、出题者加什么给什么。**比黑名单稳得多**。

**C. 从结果反查的集成测** —— 我上一份给的：
```python
def test_workspace_never_contains_expected_flag():
    for f in ws.rglob("*"):
        if f.is_file():
            try:
                assert ch.expect not in f.read_text(errors="ignore"), f"{f}"
            except UnicodeDecodeError:  # 二进制扫 bytes 也行
                assert ch.expect.encode() not in f.read_bytes()
```
**每跑一次自动扫、含明文 expect 就 fail**。

**最低成本**：**C 立刻可加**、防未来漂；**B 是结构改进**、misc5 之前顺手做；**A 最彻底但改动大**、可以放 v0.8。

### 报告 §3 说"修完 misc5 A 档 16 步才是真实值"
—— **前提是那次跑没有其它泄漏文件**。如果 challenge 目录里塞着 dev notes 或旧 writeup，**16 步可能仍然偏乐观**。这条"从结果反查"的测跑过一次、 misc5 数据才敢说"干净"。

---

## 3. 默认 tag 跨 run 撞、Recorder 静默 append

我 v0.7.2 里 §"tag 修了多档、没修跨 run 覆盖"明确说的：同一 tag 二次跑 `mkdir(exist_ok=True)` + Recorder `mode="a"` = 静默 append。

### P5 实测证据

两次执行相同命令：
```bash
DEEPSEEK_API_KEY=fake python3 -m cici run challenges/m5 --repeats 1 --model deepseek-flash --hint A   # 第一次
DEEPSEEK_API_KEY=fake python3 -m cici run challenges/m5 --repeats 1 --model deepseek-flash --hint A   # 第二次（无 --tag）
```

结果：
```
runs/m5-deepseek-flash-A/
  transcript.jsonl  →  14 行      ← 期望 8 行左右、两次混一起
```

**两次 summary 各 1 次、aggregate 表都显示 `n/成功 1/0`**（第二次跑覆写 summary.json、第一次的 transcript 前 7 行**留在** transcript.jsonl 中）——**cici compare 拿这个目录做分析时、transcript 是双次混合的**，summary 只有最后一次。

### 为什么 v0.7.3 §4 修不到

报告 §4 只在**"三档都用同一个 --tag r2"** 那条路径修：`f"{args.tag}-{m}-{k}"`。**默认路径**（无 --tag、只有 ch.name+m+k）**仍然是稳定 tag**，`run_dir.mkdir(exist_ok=True)` 完全没变。

### 修（三行以内）

选一：
```python
# A. 加时间戳，永不撞
from datetime import datetime
tag = base + f"-{datetime.now():%m%d-%H%M%S}"

# B. 撞车时报错、让用户 --force
if run_dir.exists() and not args.force:
    raise RunnerError(f"run 目录已存在 {run_dir}；换 --tag 或加 --force")

# C. 撞车时自动加 -2 / -3
if run_dir.exists():
    i = 2
    while (ROOT/'runs'/f"{tag}-{i}").exists(): i += 1
    tag = f"{tag}-{i}"
```

**推荐 B**——**"你以为在开新跑、实际在 append 上一次"** 是最危险的静默错误。撞车**必**报错 + 让用户主动 --force。

### 顺带一条集成测

```python
def test_default_tag_never_reuses_existing_run_dir(tmp_path, monkeypatch):
    """两次 cici.run 相同 challenge/model/hint，第二次不能污染第一次"""
    s1 = runner.run_once(spec_without_tag); lines_1 = count_jsonl(s1["run_dir"])
    s2 = runner.run_once(spec_without_tag); assert s2["run_dir"] != s1["run_dir"]
```



---

## 4. `row_from_summary` fallback 撒谎（新 bug）

`cli/runner.py:173–189`：

```python
"hint": s.get("hint_name") or ("A" if not s.get("hint") else "C"),
```

**fallback 逻辑**是"没 hint_name 时、hint=None → A、hint=文本 → C"。

### P3 实测

```python
row_from_summary({"hint":"通用 PNG IHDR 结构"})     →  hint = "C"
```

**实际是 B 档**（通用 spec）。被判成 C（剧透）。

### 什么时候会踩

- v0.7.1 / v0.7.2 时代跑的旧 run 目录（那时 summary 里字段可能没 hint_name）
- 手改 summary.json 或从别处合并来的 runs/

**新跑的 misc5 不受影响**（每 run_once 都写 hint_name）。但**"从历史 runs 做 retrospective compare"** 的场景会把旧 B 全标成 C、报告结论就错。

### 修（1 行）

**保守做法：不要瞎猜、标 `?`**：
```python
"hint": s.get("hint_name") or "A" if not s.get("hint") else "?",
#        或者：
```

更明确：
```python
if s.get("hint_name"):
    hint = s["hint_name"]
elif s.get("hint") is None:
    hint = "A"
else:
    hint = "?"       # 老实说有 hint 内容但没 hint_name、分不清 B/C
```

`compare` 表里显示 "?"、aggregate 会按 "?" 分组、**用户看到会意识到"这条数据没 hint_name、可能是老 run"**。比**谎报 C** 好得多。

**测**：`test_row_from_summary_hint_fallback_when_only_content`——老数据 + hint="通用 spec" 应该给 `?`、不是 C。

---

## 5. --dry 报了 reps、没报中位

`cli/main.py:44–50`：

```python
total = len(plan) * reps
print(f"共 {len(plan)} 组 × {reps} 次 = {total} 次请求，"
      f"成本上限 ≈ {total * ch.budget.cost:.2f} 元")
```

reps 算进去了、`--dry` 输出正常。

但"成本上限"三个字**会让 misc5 首跑犹豫**——13.5 元看着多、按 misc1–4+misc5 实测均值应该在 0.5–2 元。**建议同时报中位数**（我 v0.7.2 §"其他小项 · dry 建议两个数"提过）：

```python
avg_steps = ch.recent_avg_steps or 12   # 从 runs/aggregate.md 里读同类型题目历史上均值，或默认 12
avg_cost = total * (avg_steps / ch.budget.steps) * ch.budget.cost
print(f"共 {total} 次请求 · 最坏上限 {total * ch.budget.cost:.2f} 元 · 按你历史平均估算 ≈ {avg_cost:.2f} 元")
```

**没有历史数据时的默认** 应该 = 10-15 步、不是预算上限 20 步——**否则 dry 报出的上限就是 100% 步数用完的最坏值、看着 4× 于实际**。

不改也能跑、但**第一次让同事 / 别的 agent 看 dry 输出会被"上限 13.50 元" 劝退**。

---

## 6. 建议

按依赖度：

### misc5 之前必改（各 ≤10 行）

- **§2** 加 `test_workspace_never_contains_expected_flag()` 集成测（跑题时顺带扫、发现新泄漏文件立即报错），比扩黑名单稳定得多
- **§3** 默认 tag 撞车**必须**（B 方案：mkdir(exist_ok=False) + 报错让用户 --force）—— 这条不修、misc5 每次跑都污染上一次
- **§4** row_from_summary fallback 改成 `?`（1 行）—— 老 runs 数据不再被误标 C

### 三件都可以合成一个 commit、总 30-50 行、45 分钟

### 顺手修

- **§5** --dry 加中位数估算（可选、但 misc5 首跑会感谢）
- **§1 · X1 小 nit** `if k in env or k.endswith("_API_KEY")` **可以扩到也认 `CICI_PROVIDER/CICI_BASE_URL`**（3 行）

### 一句模式点评

这条"修主路径漏旁支"的 pattern 已经是**这条线上的第六次**：

| 遍 | 现象 |
|---|---|
| v0.4 → v0.5 R1 | synthetic 回填测了 plain_json、没测 `tool_call_tag`/`Action:` |
| v0.5 → v0.6 F1 | `_SYNTH_SEQ` 同进程唯一、没测跨进程 resume |
| v0.7.1 → v0.7.2 X1 | 错误消息"能 env 注入"、代码 load_env 不真读 os.environ |
| v0.7.1 → v0.7.2 X3 | aggregate 修了、compare_rows 忘改 |
| **v0.7.2 → v0.7.3** | --tag 修了传 --tag 那条、**默认 tag 跨 run 撞**没修 |
| **v0.7.2 → v0.7.3** | prepare_workspace 修了 challenge.yaml、**solution.md/notes.md** 没修 |

**"从结果反查"的测**（`test_workspace_never_contains_expected_flag` / `test_default_tag_never_reuses_dir`）**比黑名单稳定**——**因为它们不看"你考虑到了几种文件名"、只看"实际有没有泄漏"**。这两条测加进 `tests/test_cli.py`、以后不管再加什么新泄漏源，跑一次批处理就能捕获，不用再一轮一轮审。

### 下一份输入

**misc5 KP-resistant 三档 × 三模型 × 3 repeats 的 JSONL + aggregate 表**（前提上面三条改完）。数据回来 → 讨论 v0.8 X/Y/Z 该走哪条。

**代码这条线我这次真的到此**——v0.7.3 的修复本身没问题、但同一 pattern 反复出现说明**"再审代码"这个输入方式已经边际收益见底**。跑一批数据、看看真漂在哪里，比我再挑五条 nit 有效得多。
