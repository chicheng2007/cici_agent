# Cici v0.7.2 CLI 修复验收

> 输入：`cli.zip`（v0.7.2 CLI 五文件） + `2026-12-09-v072-cli-fixes.md`
> 上一份：`Cici-v0.7.1-CLI审核.md`
> 方法：跑 3 组对照 probe 直接验 Q1/Q2/Q3 + 观察新缝

---

## 0. 一句结论

**修得干净、但**——两条新缝是**"fix 只打了主路径、忘了旁支"**这个模式的第四次出现：

- **X1**：Q2 把错误消息加漂亮了（"也可以用环境变量 DEEPSEEK_API_KEY 或 CICI_API_KEY 直接注入"），但**`load_env()` 根本不合并 `os.environ`**——实测 `DEEPSEEK_API_KEY=fake python3 -m cici run` 依然报缺 key。**消息撒谎**
- **X3**：Q1 修了 `aggregate()`（`--repeats ≥2` 时那个均值/std 表）里的 `hint_name`，**没改 `compare_rows()`** —— 独立跑 `cici compare` 的表 B/C 档**仍然显示 `"通用 PNG IHD"` 截断文本**、不是 B/C

这两条**性质和 v0.4→v0.5 的 F1（模块级 counter 修了同进程、没修跨进程）、v0.5→v0.6 的 misc1 §1（run_tail 挡住了 instruction、没挡工具读入）、v0.7.1 §MISC flag_of 反查依赖 writeup 正则**——**是同一个 pattern**：修主用法、旁支漏。

Q3（repeats + aggregate）✅、glm 价格 ✅、Q2 **主体** ✅。**X1/X3 各 3-4 行能改**。

---

## 1. 上一份 Q1/Q2/Q3 逐条验收

| 条目 | 报告说的 | 我实测 | 判定 |
|---|---|---|---|
| **Q1** hint_name 落到 summary + `aggregate()` 分组 | `RunSpec.hint_name="A"` + `group (model, hint_name)` | 真跑一次 `cici run challenges/m5 --repeats 2` 报 `m5-deepseek-flash-A-r0 / A-r1` — hint 名 **A** 有落到 tag、也进了 aggregate | ✅ 修（但 compare_rows 漏，见 §3） |
| **Q2** 缺 key 报错自诊断 | 说会给"绝对路径 + 变量名 + 环境变量兜底" | 实测：`模型 'deepseek-flash' 走 'deepseek'，但缺 key。 在 /tmp/v52/.env 里加一行：DEEPSEEK_API_KEY 或 CICI_API_KEY=<你的 key>（**也可以用环境变量 DEEPSEEK_API_KEY 或 CICI_API_KEY 直接注入**）` | ⚠ 前两句正确、**最后一句错**（见 §2） |
| **Q3** `repeats` 真循环 + `aggregate()` std | `--repeats` 覆盖 yaml、按 model+hint_name 报 mean ± sd | 实测：`--repeats 2` → 每个 tag 有 `-r0/-r1`；aggregate 报 `2.0 ± .0 / 0.0037 ± .0004` | ✅ 修好了 |
| glm-5.4 加进 MODEL_PRICES | 明说"查不到公开价、按 qwen-proxy 折算" | grep 到 `"glm-5.4": dict(price_in=10.0, ...)` + 注释 | ✅ 明确 proxy，比 v0.7.1 的隐式 fallback 好 |
| **Q4 --env / CICI_ENV_PATH** 留 v0.8 | 承认 | grep 到 `def load_env()` 无参数、无 flag | ⬜ 未做、有理由 |
| **Q5 provider_of 硬编** 留 v0.8 | 承认、当前 minimax 等未接不炸 | grep 到 `return "deepseek" if model.startswith("deepseek-") else "bailian"` | ⬜ 未做、有理由 |
| batch `--yes` + cost preview 留 v0.8 | 承认、报告 §5"misc5 用 run 逐组跑够" | grep 到 cmd_batch、无 preview 逻辑 | ⬜ 未做、有理由 |

**四条 misc5 前必修项**（我 v0.7.1 §6 说的）—— **两条完全修好、两条修到 80%**。

---

## 2. X1：Q2 修了一半——**消息说"可以用环境变量"，代码根本不读**

**实测**（`DEEPSEEK_API_KEY=fake-should-work-if-real python3 -m cici run …`）：

```
== m5-deepseek-flash-A-r0
  ! 模型 'deepseek-flash' 走 'deepseek'，但缺 key。
  在 /tmp/v52/.env 里加一行：DEEPSEEK_API_KEY 或 CICI_API_KEY=<你的 key>
  （也可以用环境变量 DEEPSEEK_API_KEY 或 CICI_API_KEY 直接注入）
```

**明明设了 env var、还是报缺 key**。

**根因**（`cli/runner.py:47–55`）：

```python
def load_env() -> dict[str, str]:
    env: dict[str, str] = {}                    # ← 空 dict 起手
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(...).splitlines(): ...
    return env
```

`load_env()` **完全没读 `os.environ`**——只 `if p.exists()` 时读文件、返回的 dict 只有文件里那些。所以外部 env var 无论设多少、`env.get("DEEPSEEK_API_KEY")` 恒 None → `key_for()` 返 "" → 报缺 key。

**Q2 修的是"报错消息更好看"——但为了让消息说得通、顺手加了"也可以用环境变量注入"这一句**，**没同步 `load_env` 让它真支持**。

**这是"承诺改了代码没跟上"最典型的形态**——跟 v0.2→v0.3 评审里 E "metering_gap 按 0 计费 → 承诺改成不会超支"是同构的**语义-机制漂**。

### 修法（1 行 `dict(os.environ)` 起手）

```python
def load_env() -> dict[str, str]:
    env = dict(os.environ)                       # ← 加这一行
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(...).splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()       # 文件覆盖 env（或反过来，选一个）
    return env
```

**注意语义选择**：`dict(os.environ)` + `env[k] = file_v` = **文件覆盖 env**；反过来 = **env 覆盖文件**。生产场景（CI/CD 注入）通常 env 优先、开发场景（.env 本地）通常文件优先。**我建议 env 覆盖文件**（更标准的 12-factor 语义），但要明写在 `load_env` 的 docstring 里避免"我以为 .env 优先" 的坑。

**测**：`test_env_var_wins_over_missing_dotenv`—— `DEEPSEEK_API_KEY=x python3 -m cici run …` 断 key 有。

### 或者：把消息那句改掉

如果不想改 `load_env` 的语义（比如就坚持"配置文件是唯一入口"），那消息最后一句改成实话：

> （如需环境变量注入，先 `source .env` 或在 shell 里 `export DEEPSEEK_API_KEY=…` **且** 传 `--env` 参数，v0.8 计划支持）

**两种改法都行、但当前"消息说能注入 + 代码不真注入"是最坏的第三种**。

---

## 3. X3：Q1 修了一半——`aggregate` 用了 hint_name、`compare_rows` 没改

`cli/runner.py:168–170` (`compare_rows` 函数体) 依然是：

```python
"hint": (s.get("hint") or "A")[:24].replace("\n", " ") if s.get("hint") else "A",
```

**没改**。v0.7.1 §Q1 我建议是"三处一起改：RunSpec 加 hint_name、run_once summary 里落、aggregate/compare 都改用 hint_name"。**只改了 aggregate 那一支**。

### 实测（造 3 份假 summary.json、hint_name 都写了 A/B/C 分别）

```
$ python3 -m cici compare .../a1 .../b2 .../c3

run    model       hint           结果      步   用时    cost    hit   思考
a1     deepseek    A              success   2    1.0s    0.0037  0.40     0
b2     deepseek    通用 PNG IHD   success   3    2.1s    0.0042  0.55    10
c3     deepseek    本题解法：PNGv success   1    0.4s    0.0020  0.30     5
```

B/C 档的 hint 列被截到 10 字宽、看到的是"通用 PNG IHD" / "本题解法：PNGv" —— **完全和 v0.7.1 报告说"修好了"的那个 bug 一模一样**。

### 为什么会漏

`aggregate()` 是**同一次 run 结束时的自然产物**（cmd_run 里 30 行代码之后 print）——你 v0.7.2 报告里 §1 §3 实测都直接跑 run、看到 aggregate 表格 A/B 分开了**就以为修完**。

`compare` 是**独立子命令**、跨 run 目录合并、**必须手动跑一次 `cici compare runs/...`** 才看得见。**报告里没测这一步**。

**这跟内核层"R1 修完 synthetic 回填、但只测 plain_json 一条路径、漏了 `tool_call_tag` / `Action:`"**（v0.4.1 审核）**是同一个 pattern**。修完主流程、独立命令的对称输出忘了对齐。

### 修法（1 行改 line 168 + 一条测试）

```python
"hint": s.get("hint_name") or ("A" if not s.get("hint") else "C"),
```

测：
```python
def test_compare_hint_shows_ab_c_not_text():
    """compare_rows 输出的 hint 列应该是 A/B/C 标签，不是文本前 24 字"""
    fake = {"run":"r1","model":"m","hint":"通用 spec 20 字","hint_name":"B","reason":"success",
            "steps":3,"elapsed_s":2.0,"cost":0.004,"cache_hit_rate":0.55,
            "usage":{"reasoning_tokens":5}}
    ...
    assert rows[0]["hint"] == "B"
```

### 顺带一个 DRY 建议

`aggregate(rows)` 和 `compare_rows(dirs)` 都在**读 summary + 提 `(model, hint_name, steps, cost, hit…)`**——两份代码相似但**字段名不同**（compare 用 "hint"、aggregate 用 "hint_name"）——**这就是为什么会漂**。**统一一个 helper**：

```python
def _row_from_summary(s: dict) -> dict:
    return {
        "run": s.get("run"), "model": s.get("model"),
        "hint": s.get("hint_name") or "A",   # 单一命名约定
        "reason": s.get("reason"), "steps": s.get("steps"), ...
    }

def compare_rows(dirs):   return [_row_from_summary(json.loads(...)) for ...]
def aggregate(rows):      ...
```

**一条命名统一 + 一份共用**，比"改三处保一致"稳。**内核 §12"budget 只在 kernel 一处计数"是同一个原则**——这条应该写进 `docs/observation-guides/code-hygiene.md`：**"两个函数用同一个概念时，从同一份 helper 拿，别复制字段名"**。

---

## 4. 小项

### `--dry` 不算 `repeats`

`main.py:47–49` dry 分支里 `print(f"共 {len(plan)} 组")` 只算 model × hint、**没乘 reps**。

**实测**：`ch.repeats=2`、`--repeats 3` 传进去、dry 输出"共 6 组"——**误导**：真跑 6 × 3 = 18 次；成本上限是 6 × 3 × 1.5 = 27 元——dry 里说"6 组 × 1.5 元"看着像 9 元。

**修法**（3 行）：把 `reps = args.repeats or max(ch.repeats, 1)` 移到 dry 之前：
```python
print(f"共 {len(plan)} 组 × {reps} 次 = {len(plan)*reps} 次请求，成本上限 ≈ {len(plan)*reps*ch.budget.cost:.2f} 元")
```

### `__version__ = "0.7.1"` 

`cici/__init__.py:45` 版本号还写 0.7.1、报告说 v0.7.2。**可能是这份 zip 只覆盖 cli/**、`__version__` 在完整 cici 包那边同步了——但**这份 zip 里没有那份顶层改动**、我不能确定。**如果 v0.7.2 tag 打了、CHANGELOG 有段、但代码 `__version__` 漂**，`cici --help` 显示 `Cici 0.7.1` 会让用户以为装错版本。

**检查项**：跑 `python3 -m cici --help`，看版本号字符串——**如果是 0.7.1、CHANGELOG 又 [0.7.2] 段已合 → 补一次 `__init__.py`**（我上一份 §Q5 后加的"跑 `check_version.py` 时应该抓的是这个"、v0.7.1 报告 §5 承认过这个机制、v0.7.2 又漂 = check_version 脚本没覆盖到 cli 的 zip-only 情况）。

### `flag_of()` 反查 writeup 那个契约

我 v0.7.1 审 §MISC 提过 "flag_of 从 writeup 反抓正则依赖 ```flag{...}``` 三 backtick 块契约、建议改 run_once 时直接存 summary['flag']"。

v0.7.2 **没修、也没写"知道但延后"**——`runner.py:231` 还在。不算 bug、但是**隐式契约 + 未来脆弱**。

**修法**（3 行）：
```python
# run_once 里 result 完成之后
flag = _extract(result.messages, spec.expect) or result.answer     # 判据的 extract、同 misc1 fix 里那
summary["flag"] = flag
def flag_of(s):                                                    # compare 用它
    return s.get("flag") or _legacy_writeup_scan(s)                 # 老 run 目录兼容
```

### aggregate 表列宽小 nit

报告 §1 §3 里的表：
```
model            hint   n   成功           步数             cost
------------------------------------------------------------
deepseek-flash   A      2    2    2+-0.0    0.0037+-0.0004
```

- `成功` 那一栏 "2  2" 挤一起看着像 "22"（n=2 成功=2）—— 分隔符加个空格 ` / `：`" {n} / {ok}"` 会更清楚
- **mean 是 int（`2`）+ sd 是 float（`0.0`）** —— `st.mean([2,2])` 返回 `2` int、`st.stdev` 返回 float 0.0 —— **视觉上"2+-0.0" 不像 mean±sd、更像 2 - 0.0**。修：format 用 `{mean:.1f}±{sd:.1f}` 强制小数一致。

小 nit。

### `cici compare` 相对差异那一块

实测里：
```
deepseek-flash 相对 a1:
  b2  步 +1  cost +0.0005
  c3  步 -1  cost -0.0017
```

**这个"以第一行作为基线"是隐式约定**——用户不一定知道。**建议**：`cici compare --base a1 runs/a1 runs/b2 runs/c3` 显式传基线；或者在输出里注一句"基线：a1"。

---

## 5. 我建议

按依赖度：

### misc5 前 必 修（各 ≤10 行）

1. **X3**（compare_rows 用 hint_name）—— **1 行**加 1 条测试。目前如果跑 misc5 然后 `cici compare` 看数据、**A/B/C 分不开**。
2. **X1**（load_env 里 `dict(os.environ)` 起手）—— **1 行**。目前错误消息说支持 env 变量注入、实际不支持——**用户会踩**。或者干脆删掉那句、改说"v0.8 支持"。
3. **`--dry` 算 repeats + 成本上限**——**3 行**。目前 dry 输出低估成本 3-6×。

三条**总共 ≤15 行、30 分钟**。修完 misc5 数据出来才是干净的（**不然 compare 表还得手工修**）。

### 顺路改

4. **aggregate/compare 共用 `_row_from_summary` helper**（§3 底 DRY 建议，20 行）—— 防漂，比每次"三处保一致"稳
5. `__version__` 同步到 0.7.2（`__init__.py:45` 一行）
6. `flag_of` 改成优先读 `summary["flag"]`、不再反查 writeup（3 行）

### 不做（下一轮）

- Q4 `--env` / 家目录 config（等 pip 化时）
- Q5 MODEL_TO_PROVIDER 表化（接第四家模型时）
- batch `--yes` + 成本累计（第一次 batch 多题时）

### 最后

**这条模式在四遍里出现过四次**：
- v0.4 → v0.5 F1（synthetic counter 修主路径没修跨进程）
- v0.5 → v0.6 N1（synthetic id 修同进程没修 resume）
- v0.7.1 → v0.7.2 X1（错误消息修了、代码没跟上）
- v0.7.1 → v0.7.2 X3（aggregate 改了、compare_rows 没改）

**"修完主用法没测旁支"不是粗心、是缺少一条**：**每次修字段/契约时，把所有读这份数据的入口**列一遍、**用 grep 或 IDE rename** 强制同步。**这份纪律应该写进 `docs/observation-guides/code-hygiene.md`**——我上一份也建议过一次"两个函数用同一概念时从同一份 helper 拿"，这条**同构**、可以放一起。

修完 X1/X3 之后 misc5 就能跑。**下一份输入还是那三样**：**misc5 27 组 JSONL + aggregate 表带 std + compare 表 A/B/C 分得开**。
