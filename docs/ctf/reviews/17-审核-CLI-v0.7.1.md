# Cici v0.7.1 CLI 审核

> 输入：`cici_26e4de49.zip`（v0.7.1，2284→3159 行含 CLI 875）+ `2026-12-09-v071-cli.md`
> 上一份：`Cici下一步计划.md` §2 列的"CLI 一天可交付"清单 + §misc5 建议

---

## 0. 一句结论

**CLI 骨架是好的**——6 子命令、challenge.yaml 结构、`--dry / --allow-loose / --hint` 过滤都在、`scripts/` 与 `cli/` 走同一份 `run_once`。上一份 §2 的建议**基本 1:1 落地**。

但跑起来有 **2 条真 bug + 1 条被拖延的关键实验 + 1 条我上份 key 分析里的建议没做 + 1 条架构隐患**：

| # | 类型 | 现象 |
|---|---|---|
| **Q1** | Bug | `compare` 表里 hint **显示的是文本、不是 A/B/C**——因为 summary 存 `spec.hint`（=hint 内容），没存 hint 名 |
| **Q2** | Bug | `batch` 无 key 时报 `bailian 没有 key`——**provider 显示的是内部名、不是"哪个模型走不通"**，实际是 `QWEN_API_KEY` 那行没读到 |
| **Q3** | 我上份 misc5 §加一条实验 | `repeats` 解析了但没使用 —— 决定评测可信度的**方差数据一个都拿不到**，misc5 之前应该做掉 |
| **Q4** | 我上一份 key 分析直接说过 | `load_env()` 硬编码 `ROOT / ".env"`、**没有 `--env` 或 `CICI_ENV_PATH`** —— pip install / 换部署环境就崩 |
| **Q5** | 结构性 | `provider_of(model)` 是硬编两分支 `deepseek / 其他= bailian`，未来接 minimax / 硅基流动会**静默错乱** |

外加 batch 无 cost preview（§5 承认了、不改就等着被误扣钱），`glm-5.4` 不在 `MODEL_PRICES` 里走 qwen 兜底（不算 bug、但**报告里的 cost 数字**得说明"按 qwen 折算"）。

---

## 1. 上一份计划 §2 落地对照

| 上一份计划 | 现状 | 备注 |
|---|---|---|
| `run / batch / resume / compare / report` 五命令 | ✅ 都在 | 且加了 `probe`（合理迁入） |
| `--dry` | ✅ | 打印 6 组计划不真跑（我实测确认） |
| `challenge.yaml` 严格字段（`name/expect/kp_resistant/hint/budget/models/repeats`） | ✅ 一字不差 | 但 `hint` 支持"str→当成 C 档、dict→多档"两种写法，兼容 |
| `expect` 必填（我 misc1 分析的 driver 侧解法） | ✅ `validate()` 硬拦、`--allow-loose` 才放行 | **从"文档约束"变成"运行时约束"**，好 |
| 单一实现（run_task.py / probe.py 是薄壳、逻辑在 cli/runner） | ✅ 报告 §1 明说 | 防漂 |
| CLI 修了 `scripts/probe.py --help` 触发真探测那个坑 | ✅ 报告 §4 说了 | 实测 `cici probe --help` 正常退出 |
| **`--env <path>`**（我在上一份 key 回答里说的） | ❌ 未做 | 见 Q4 |
| **同 model+hint 跑 K 次看方差**（我 misc5 §加一条实验 明说） | ❌ `repeats` 解析但不使用（§5 承认） | 见 Q3 |
| **batch 前打印总预算 + `--yes` 确认** | ❌ 未做 | 见 §5 |

**该做的都做了、只是没做全**——骨架对了 80%、剩下三个缺口都不是设计问题、是"先跑起来再补"的取舍。**Q1/Q2/Q3 建议 misc5 之前修**。

---

## 2. Q1/Q2 是真 bug（各 10 行能修）

### Q1 · `compare` 表里 hint 显示文本、不是 A/B/C

**根因**：`cmd_run` (`main.py:57`) 里 `plan = [(m, k, v) for m in models for k, v in hints.items()]`，**k 是 hint 名（A/B/C）、v 是内容**——但传给 `RunSpec(hint=v, ...)` 的只是 v、**k 被丢了**。

于是 `run_once` 写 `summary["hint"]` = **文本**；`compare_rows` (`runner.py:153–155`)：

```python
"hint": (s.get("hint") or "A")[:24].replace("\n", " ") if s.get("hint") else "A"
```

- **A 档**（hint=None）→ `or "A"` → 显示 A（正好对）
- **B/C 档**（hint="通用 PNG spec…"）→ 截 24 字 → 显示 `"通用 PNG spec…"[:24]`

报告 §3.3 那个表**恰好只举了三个 A 档对**、看不出来；跑三档就会看到 B/C 列全是**文本前缀**。

**修法**（3 处 ≤10 行）：

```python
# runner.py RunSpec 加
    hint_name: str = "A"

# run_once summary 加
    "hint_name": spec.hint_name,

# main.py cmd_run 传
    runner.RunSpec(..., hint=v, hint_name=k, ...)

# compare_rows 用
    "hint": s.get("hint_name") or ("A" if not s.get("hint") else "C"),
```

跑一次三档，`compare` 输出的 hint 列应该是 `A / B / C`。

---

### Q2 · batch 无 key 时报错只说 provider 名、用户不知道往哪填

**实测**：
```
== t1-qwen4-max-A
  ! bailian 没有 key，检查 .env
```

**"bailian" 是内部枚举、用户不知道它 = 需要 `QWEN_API_KEY`**；而且"检查 .env"没告诉用户是**哪个 .env**（ROOT/.env 的绝对路径他不知道）。

**修法**（3 行，让错误消息**自诊断**）：

```python
def key_for(provider: str, env: dict) -> tuple[str, list[str]]:
    ...
    return "", tried_var_names

def run_once(spec):
    key, tried = key_for(provider, env)
    if not key:
        raise RunnerError(
            f"模型 {spec.model!r} 走 {provider!r} 但缺 key —— "
            f"在 {ROOT/'.env'} 里加 {' 或 '.join(tried)}"
        )
```

**报错消息只报内部术语 = 用户看半天不知道要写啥**。Q1 是数据漂、Q2 是可运维性。

---

## 3. Q3：repeats 不做，misc5 数据不能定案

报告 §5 承认"`repeats` 解析未使用、等批跑数据够了再做"。**这条应该反过来**：

**为什么 misc5 之前必须做**：

- **单次数字（比如 B 比 A 少 3.6 秒、cost 持平）在方差面前没意义**
- qwen/deepseek 温度默认、同 prompt 两次跑差异可到 ±2 步 / ±30% cost（v0.6.0 §3 修 bug 时已经看到"同 tag 二次跑结果不同"这种）
- **misc4 三档的 B ≈ A 观察**——B 只比 A 少 1 步、cost 持平；如果各跑 3 次、B 均值可能就是 A + 0.5 —— **方向能翻**

上一份 misc5 分析 §加一条实验 我列了这条、当时说**没有方差数据的 A/B 表不能定案**——这是**同一个逻辑**延伸到 v0.7.1。

### 具体做法（30 行、misc5 之前）

```python
# cli/main.py cmd_run 的循环外层
for m in models:
    for k, v in hints.items():
        for r in range(max(ch.repeats, 1)):
            tag = f"{ch.name}-{m}-{k}" + (f"-r{r}" if ch.repeats > 1 else "")
            s = runner.run_once(runner.RunSpec(..., tag=tag, hint_name=k, ...))

# cli/runner.py 加聚合
def aggregate(rows: list[dict]) -> dict:
    """按 (model, hint_name) 分组，报 n / mean(steps) / stdev / mean(cost)"""
    from collections import defaultdict
    import statistics as st
    g = defaultdict(list)
    for r in rows: g[(r["model"], r.get("hint_name","A"))].append(r)
    out = {}
    for k, rs in g.items():
        n = len(rs)
        steps = [r["steps"] for r in rs]
        costs = [r["cost"] for r in rs]
        out[k] = dict(n=n,
                      steps_mean=st.mean(steps),
                      steps_sd=st.stdev(steps) if n>=2 else 0,
                      cost_mean=st.mean(costs),
                      cost_sd=st.stdev(costs) if n>=2 else 0,
                      ok_count=sum(1 for r in rs if r["reason"]=="success"))
    return out
```

**代价**：一组三档 × 三模型 × 3 次 = 27 请求，按 misc4 数据估 ≈ **8 元**。上一份 misc5 预算 20 元覆盖得住。

**产出**：misc5 报告里那张表**每一格带 std**。B - A 是显著或噪声、一目了然。

**不做这个的话，上一份 misc4 那个 -85% 数字仍然只是"一次快照的对比"**——我在 misc5 分析里 §1 说的"要 KP-resistant 才能干净证"、**"repeats 也是干净证的必要条件"**。

---

## 4. Q4/Q5：我上一份 key 分析里的建议

### Q4 · `load_env()` 硬编码 `ROOT/.env`

我上一份 key 流向分析里明说过：**"CLI 建议加 `--env <path>` 或 `CICI_ENV_PATH`"**。

**v0.7.1 现状**（`cli/runner.py:17, 39–49`）：

```python
ROOT = Path(__file__).resolve().parent.parent.parent

def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            ...
    return env
```

**dev checkout 里可以**（ROOT 从 `__file__` 反算、cwd 无关）。**三个部署场景炸**：

1. **`pip install ./Cici`**：ROOT = site-packages 目录、没 `.env` → 完全找不到 key
2. **家目录 `~/.config/cici/.env`**（跨项目共用）→ 无入口
3. **CI/CD secret 注入到 `os.environ`** → **代码根本不读真 os.environ**（只读文件）—— 这个尤其反直觉。`core/llm.py:280` 那句 `os.environ.get("CICI_API_KEY","")` 是**第二道兜底**、但只在**类实例构造时**用 api_key=None 才走；一旦 `run_once` 从 load_env 拿到 "" 就直接报错、走不到 llm 兜底

**修法**（一次到位，20 行）：

```python
def load_env(path: Path | None = None) -> dict[str, str]:
    env = dict(os.environ)                     # 先给真 env 变量一份
    env_path = (path
                or (Path(v) if (v := os.environ.get("CICI_ENV_PATH")) else None)
                or ROOT / ".env")
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env
```

`main.py` 加一条全局 `--env`：

```python
ap.add_argument("--env", help="指定 .env 路径（默认 CICI_ENV_PATH→ROOT/.env）")
```

各 cmd 里 `env = runner.load_env(Path(args.env) if args.env else None)`。

---

### Q5 · `provider_of(model)` 硬编两分支

```python
def provider_of(model: str) -> str:
    return "deepseek" if model.startswith("deepseek-") else "bailian"
```

**语义**：**任何非 `deepseek-` 开头 = 百炼**。未来接 minimax 原生 / 硅基流动 / openrouter / GLM 原生 —— 全部被塞进 bailian → 拿 QWEN_API_KEY 打到 dashscope 请求 minimax-m4 → **静默错乱**。

上一份 misc5 分析里我明确说 **v0.7 不接新模型**（三家分层够）——所以**短期不炸**；但一旦接、这个 bug 就埋着。

**修法**（表化 + 未知报错）：

```python
MODEL_TO_PROVIDER = {
    "deepseek-flash": "deepseek", "deepseek-v4-pro": "deepseek",
    "qwen4-max": "bailian", "glm-5.4": "bailian",         # ← glm 现在也缺
    "kimi-k3.1-pro": "bailian",
}
def provider_of(model: str) -> str:
    if model in MODEL_TO_PROVIDER: return MODEL_TO_PROVIDER[model]
    raise RunnerError(f"未知模型 {model!r}，加进 MODEL_TO_PROVIDER")
```

**关键**：**未知模型 raise、不静默兜 bailian**。

顺带：MODEL_PRICES 里也**缺 `glm-5.4`** → 走 qwen 兜底 → 报告 §3 里所有 glm 的 cost 数字是 qwen-proxy 折算 → **不是 glm 的实付成本**。**misc5 之前顺手加一行**（跑 `cici probe glm-5.4` 拿真 usage 或抄百炼价目）。

---

## 5. 其他小项 / batch 安全性

### §5 承认的 batch 无 cost preview

我上一份 §batch 也建议加 `--yes`。**这条不做、下一次批跑很可能意外花 5-10 元**。上一份 misc5 我建议 27 组 = 8 元、batch 一按就飞。

**最小修法**（20 行）：

```python
def cmd_batch(args):
    ...
    plan = [(ch, m, k, r) for ch in dirs_ch for m in models(ch)
            for k in ch.hints for r in range(ch.repeats)]
    total_max = sum(ch.budget.cost for _, ch_m, _, _ in plan)  # 最坏值
    print(f"计划跑 {len(plan)} 组、若全跑满最坏成本 ≈ {total_max:.2f} 元")
    if args.dry or (total_max > 1.0 and not args.yes):
        print("加 --yes 真跑"); return 0
```

**默认 preview、`--yes` 才真跑**——与单题 `run` 的语义区别开（单题 1.5 元、批 5-15 元、风险不对等）。

---

### 其它小项

- **`flag_of()` 从 writeup 反查 flag 用正则** `` ```\n(flag\{...\})\n``` `` —— **依赖 writeup 用三 backtick 块包 flag**。这个契约在 `docs/` 里没写、改 writeup 格式就**静默坏**。**更好的做法**：`run_once` 时**已知 expect** 就直接记进 `summary["flag"]="flag{...}"`——不用反查。或者 writeup 里加个 `<flag>...</flag>` 标签更稳。
- **`--quiet` 在 batch/compare/report 里没定义**、只在 `run` 和 `resume` 里有 —— **参数不对称**。
- **`cmd_report` 说"完整重生成需要 Result"** 用户看懵——**其实**：`load_messages(run_dir/"transcript.jsonl")` 就能重建 Result、调 `write_writeup(run_dir, result, ...)`。**这个不是不能、只是当前偷懒**。
- **compare 表里 hit 精度 `:.2f`、cost `:.4f`** — 同行不同精度、丑。都 `:.4f` 或者 `:.3f` 一致。
- **`_print_event` 里"done/fatal/budget"三合一分支** — 报告 §3.2 里 misc1 输出只贴了 `[02] ['read_file','read_file']`（两个 tool_calls 在同一步）没贴 done 那行——**看起来 done 打了但混在了下一段的 `→ success` 前缀里**，不是真漏；只是输出格式让"每步"没边界。加一条 `\n` 分隔或 `═══ end ═══` 与 tools 对齐风格。**这条纯审美、不改也行**。

### 一句话：CLI 骨架 8/10、运维细节 4/10

`main.py 240 行` + `runner.py 189 行` + `config.py 118 行`（+ probe.py 313 行迁入）—— **结构合理、每个子命令都能跑通**（我实测 6 组 dry 都对）。但**错误消息、方差、部署路径**这三类细节明显是"跑通就好"的粒度。misc5 前修 Q1/Q2/Q3、misc5 之后修 Q4/Q5/batch preview 就好。

---

## 6. 建议动作

按依赖度和"到 misc5 前必须做"的紧迫度：

### misc5 之前（各 ≤30 分钟）

- **Q1** hint_name 落到 summary + compare 用 hint_name 显示（10 分钟）
- **Q3** `repeats` 真循环 + compare 加 std 列（30 分钟）—— **这条不做、misc5 数据没法定案**
- **Q2** run_once 错误消息给绝对路径 + 具体 env 变量名（10 分钟）
- **加 `glm-5.4` 到 MODEL_PRICES**：跑 `cici probe bailian --model glm-5.4` 或直接抄百炼价目（10 分钟）—— misc3/mis4 报告里 glm cost 数字都是 qwen-proxy

### misc5 之后 / v0.8

- **Q4** `--env` 与 `CICI_ENV_PATH`（等 pip 化时做）
- **Q5** `MODEL_TO_PROVIDER` 表化、未知模型 raise（接第四家时做）
- **batch `--yes` + 累计 cost preview**（第一次 batch 多题时做）
- **`max_consecutive_over_ttl` / `cold_call_cost_delta` 补进 `Result.metrics`**（v0.6.1 §我建议过的，misc5 报告"单次过 TTL 不致命"要更硬数据时才需要）

### 我下一份想看的输入

**misc5 三档 × 三模型 × 3 repeats = 27 组 JSONL + aggregate 表带 std 一列**。

那张表能同时回答三件事：
- **"知识 > 时间"能不能干净证**（v0.6.1 分析 §1 那条）——现在只有"在 KP bypass 存在的题上不能证"这个说法
- **弱模型（glm） vs 强模型（qwen）对 hint 敏感度分布有没有差别** —— 决定 hint 库是给谁用的
- **单次方差能不能盖过 hint 组间差** —— 决定 v0.8 是不是要**默认 repeats=3**（如果是、CLI 里 `repeats` 默认从 1 改到 3）

### 最后

**这条线从 v0.1 → v0.7.1、11 轮评审、200+ 编号问题、代码从 0 → 3159 行、测试从 21 → 150**——**质量曲线一直在往"细节更细、幅度更小"的方向收敛**。v0.7.1 这次的 Q1/Q2/Q3/Q4/Q5 全都是"看到就修" 型、不是"再审才能挖出来"型——**这就是代码层的收敛信号**。

**下一轮的输入应该是 `runs/` 目录里的 JSONL、不是 zip**。misc5 的 27 组数据出来、那张 aggregate 表填上，我们就能真正讨论 v0.8 该做什么。**再送代码 zip 我可能就要挑"日志时间戳精度不够"这种 nit 了——那条线走到头了**。
