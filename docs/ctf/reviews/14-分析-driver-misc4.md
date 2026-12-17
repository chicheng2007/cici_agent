# v0.6.0 driver + metrics + misc4 分析

> 输入：`2026-12-08-v060-driver-misc4.md`
> 前置：`misc1-3-实跑观察-分析.md`（我给的五步排序）
> 方法：**核对每一条是否按排序落地 + 从 misc4 数据里挑出报告本身没说破的两个东西**

---

## 0. 一句结论

**三件事全部落地，misc4 数据完全证成 §5 假设**。但两处需要单独抽出来讲：

1. **misc4 -85% cost 的构成**分不清 —— 报告里那个 hint 太接近"剧透"、不是"通用知识"，"知识 > 时间"这个命题**还没被干净地证成**（misc4-B 的粒度问题在下节 §1）
2. **misc4 的意外发现（已知明文攻击绕过设计路径）本身比 §4 主结论更重要** —— 这条应该独立成一份"misc 题设计检查表"（§2）

metrics 加了、但**样本不足以证 §5.2 假设的上界**——**avg_interval** 不如 **max_interval** 有信息量（§3）。

driver 一处小结构建议：`make_check` 与 `find_flag` 逻辑重复（§4）。

---

## 1. misc4 A/B 数据里"知识"和"剧透"混在一起

报告 §4 说：

> **有 hint**：`list_dir` + `xxd` → 直接按格式读 IHDR 算 key → 解密。一步到位。

从"一步到位"这个描述看，**hint 说的是"这题里 PNG 头被改了 + IHDR 里 width/height 是 key"** —— 那**几乎是答案**、不是"知识"。**测出的 -85% cost 里有多少来自"通用 PNG 结构知识"、多少来自"剧透本题设计意图"，从这份数据分不开**。

**"知识 > 时间"这个命题本身值得信**，但要**干净地证它**，对照实验需要三档、不是两档：

| 组 | prompt 内容 | 假设 |
|---|---|---|
| **A** | 无 hint（当前） | 基线，qwen 7 步 |
| **B** | **只给通用 spec**（"PNG: 8-byte magic `89 50 4E 47 0D 0A 1A 0A`, IHDR 在 offset 16，前 4 字节 width、次 4 字节 height、bit-depth/color-type…"，10-20 行，**完全不提本 puzzle**） | 通用领域知识能省多少步 |
| **C** | 直接给本题解（当前用的 hint） | 剧透能省多少步，作为**上界**参考 |

**判定规则**：
- **B 显著优于 A** → 通用 spec 值得建 hint 库（`hints/png-format.md` 之类）
- **B 无改进、只有 C 有** → **领域 spec 不够用、模型缺的是"这题的意图"** → hint 库价值只是"提示谜题类型"、不是"注入知识"、设计思路完全不同

从 §4 无 hint 时 qwen 3-4 步就用**已知明文攻击绕过 IHDR 结构**看，我猜 **B 也不会显著优于 A** —— qwen 已经有 cryptanalysis 直觉、不需要 PNG 结构就破。**这条若成立**，"知识 > 时间"命题**本身是错的**、真相是**"给意图 > 给一切"** —— driver 要给的是 `--expect`（精确 flag、不剧透方法） + "look for hidden data in files"（类型提示），**不是** "PNG IHDR struct is…"。

misc5 建议就按这三档跑，一次到位；misc4 的 B 档留个位、misc5 补上。

---

## 2. misc4 最大价值不在 A/B 数字、在那条"绕过设计路径"的发现

报告 §4 §"两条路径 → 无 hint" 自己写到：

> 它绕过了设计路径——这本身是个有价值的发现：强模型有备用解法，以后出题若要求「必须修复才能解」，密钥不能简单由明文字段派生。

**这条比 §4 主结论（-85% cost）更值钱**。展开一下：

qwen **没走你设计的路线**"魔数坏 → 修 → 读 IHDR → 算 key"，而是走：

```
1. XOR ct[i] XOR "flag{"        → 得到 key[0..4]   （known-plaintext）
2. 猜 key 长度 = 7（反推自 tEXt 载荷长度）
3. 枚举后两位 → 命中
```

**这是 textbook 的经典密码分析动作**：给定"看起来是 XOR + 明文有已知前缀" → 立刻反推 key 前缀。qwen **不看 PNG 结构**就能破，因为**flag 前缀 `flag{` 本身就是已知明文**。

这条应该独立成一份 **"misc 题设计自检 4 条"**（放 `docs/observation-guides/challenge-design.md`）：

### 出题者自检

1. **题目想让模型练什么能力？**（例：读 IHDR）—— 先写下答案
2. **有没有绕过这个能力就能拿到 flag 的路径？** 逐个尝试：
   - **known-plaintext 攻击**：flag 前缀 `flag{` 已知 → XOR key 前 5 字节立刻可得 → 若 key 是从可预测字段（`w*h` / `mtime`）派生，整段 key 就解出来了。→ **本 misc4 就是这种**
   - **常见 flag 格式反推**：`flag{` / `CTF{` / `D33D` 等字面串去异或
   - **短枚举 key**：若密钥是 `int * int` 这类简单派生，猜几个常见组合
   - **strings / 明文可搜**：flag 若藏在**未压缩区域**（stored-deflate 边界、chunk padding），`strings | grep flag` 直接出
3. **堵漏**（示例）：
   - flag 用**随机 key + AES / ChaCha** 而非 XOR；key 从 KDF 派生、不来自题目字段
   - **去掉可预测前缀**：flag 存的时候先加个随机 nonce 前缀 `flag{<rand>_...}` 里 rand 不可猜
   - **别把 flag 藏进 tEXt 明文段**（misc4 就是这么藏的，太易被 grep）
4. **跑一次 qwen / deepseek / glm 各一遍**——三家都绕过 → 题测不到目标能力，重设计

**misc1 §"判据假阳变种"就是同类问题的一个变种**——"题目里出现 `flag{` 字面串"**污染了判据**；**"flag 前缀可预测 + 密钥派生可猜"**污染了**评测目标本身**。前者内核 §3.1 修了一半、driver 侧 `--expect` 修另一半；后者**没人修**——**misc1–4 你已经手工识别两次**，值得抽成固定 checklist 而不是每次现场想。

---

## 3. metrics 现在只测了 avg，但决定 §5.2 假设能不能撑的是 max

§3 那表给了 `avg_step_interval_ms` 和 `max_step_interval_ms` 两个字段——但**只有 max 决定 §5.2 前缀缓存能不能吃到**。**avg 是"看起来安全"的假信号**。

一个 25 步的任务 `avg=31 s` 可能藏着 "24 步 5 s + 1 步 500 s（gcc+爆破）"那样极端不均。前 24 步的缓存到 25 步开始时已过期 → **第 25 步整段 prompt 全价重发**。avg 31 s 看着没事、**max 500 s 才是决定命脉的**。

从你三条实测数据看：

| 运行 | avg | max |
|---|---|---|
| misc1 deepseek | 891 ms | 1,304 ms |
| misc4 qwen（v0.6.0 metrics） | 5,347 ms | **15,261 ms** |
| misc3 qwen（报告 §2 手算） | ~27 s | **~146 s**（step 5 write→sed→gcc→run→verify） |

**misc3 qwen 单步 146 s 已经在'接近危险区'**（DeepSeek TTL 通常说 3–5 min = 180–300 s）。misc3 相邻一步间隔可能 146 + 5 = **> 150 s**，**再多一步长任务**（比如爆破位数提到 8 位 = 10^8 尝试，10× 慢）就可能撞线 → 缓存崩。**但 misc3 的 metrics 数据没被记**（v0.6.0 才加）。

**建议**：

1. **§5.2 的推论要用 max 断言**、不用 avg：文档明写"如果 `max_step_interval_ms > provider_ttl_ms`，从这一步起缓存归零、cost 阶跃上升"。
2. **misc1–3 用 v0.6.0 重跑一遍带 metrics**（9 组：3 题 × 3 家；**或直接 read 老 JSONL 里的 `t` 字段手算间隔填进现有 metrics 表**——**不用重烧钱**）。**要填满 max 分布**——**目前样本 max 最大只有 146 s**，撑不起 §5.2 上界。
3. **可选加一条 metric**：`steps_over_ttl_count` —— 步间隔超过某档（60 / 120 / 300 s）的**次数**。这是判断"缓存崩过几次"最直接信号，比 avg / max 都 actionable。

**misc3 §4 §1 "步数越长命中越高（0.65 → 0.92）"** 这条推论——如果 §5.2 假设的上界成立是**因为**"每步间隔都在 TTL 内"；一旦 max > TTL，长任务反而 hit 掉下去。**目前样本没测到这个边界**——**"misc 题设计"里塞一道"每步都是长任务"（如 8 位 zip 爆破，20 分钟一步）**能补上这个数据点。

---

## 4. driver 里一个小的结构选择

报告 §2 表里：

| 函数 | 作用 |
|---|---|
| `make_check(expect=None)` | 给了 expect 就精确子串匹配；没给才用严格正则兜底 |
| `find_flag(result, expect=None)` | 从最终答复或历史里捞 flag 原文（success 时 answer 常为 None） |

**这两个函数做的是非常相似的事**——从 run_tail / messages 里找到那个符合判据的 flag 串。**但报告写"两个入口分别接收 expect 参数"** —— 有**代码重复 / 一致性风险**：

- `make_check` 判成功用严格 regex 或 expect 匹配
- `find_flag` 从历史里找 flag 原文 —— **用什么 regex？和 make_check 是同一份吗？**
- **不一致场景**：如果 `find_flag` 用宽松 regex `flag\{[^}]+\}` 而 `make_check` 用严格版 → **判据不成立但 `find_flag` 抓到"疑似 flag"** → writeup 报告里出现"其实模型没赢、你抓了个假 flag"。**这种坑 misc1 §1 已经踩过一次**。

**建议**（一次改 15 行）：**`make_check` 返回 (predicate, extract) 两个闭包、共享同一份逻辑**：

```python
def make_check(expect: str | None = None):
    def extract(tail):
        for m in reversed(tail):
            c = str(m.get("content") or "")
            if expect and expect in c:
                return expect
            m2 = STRICT_RE.search(c)
            if m2:
                return m2.group(0)
        return None
    def predicate(tail):
        return extract(tail) is not None
    return predicate, extract
```

`find_flag(result)` 就变成 `_, extract = make_check(expect); return extract(result.messages)`。测试 `test_find_flag_matches_check_outcome`（`predicate(tail) == True ⟺ extract(tail) is not None`）——**一条测试锁死两个入口一致**。

---

## 5. 我建议的下一步（微调版）

按信息量和依赖度：

1. **`docs/observation-guides/challenge-design.md`**（§2 那份"misc 题设计自检 4 条"落成文档，30 分钟）—— **misc5 之前需要**，misc5 若还要"避免绕过"就得按这个 checklist 出题。
2. **misc5 三档对照**（§1：A 无 / B 通用 spec / C 剧透）—— 用**同一模型**跑一次，成本 <0.1 元、40 分钟。**这条数据出来之前"知识 > 时间"命题还没被干净证明**——misc4 只证到 70 分。misc5 的目标是**"如果是意图 > 知识，那 hint 库应该设计成什么"**。
3. **misc1–3 补 max_interval 数据**（§3）—— **不用重烧钱，从老 JSONL 手算 `t` 差即可**，两小时把表填上。**这条决定 §5.2 假设的边界在哪里**。
4. **driver `make_check/find_flag` 合成一份**（§4）—— 15 行。
5. **CLI `cici run <challenge>`**（misc5 之前需要，但 misc5 单一实验用 runner 也够；先 misc5、后 CLI）。

### 明确这一轮不做

- **停滞观测的重新设计**（我 §2 提过"应该抓假设漂移、不是重复命令"，但需要 misc4-6 至少 5 组**失败样本**才能定形状，misc3 glm 一条不算独立样本 —— 别急着写代码）
- **批量题目模式**（§3 我上份分析里提过：多题并发 → 每题 warm-up miss → cost 结构和单题长跑不同 —— 等 misc5 的 max_interval 数据出来再估）
- **更多模型**（三家已经拉开差距、再多家不会给新信息）

### 我对 v0.6.0 这一轮的总评

**排序全部消化、misc4 数据把 §5 假设证到 80 分**（还差 §1 那个 B 档才能 100）、**misc4 意外发现"绕过设计路径"这条比主结论更值千金**、driver 抽得合理、metrics 加了。**这份迭代的质量比前 10 轮都好**——因为输入是观察、不是猜。

**下一份你想给我的输入**：**misc5 的三档 JSONL + misc1–3 手算的 max_interval 表** —— 那种数据能定 driver 的 hint 库到底该装什么、也能给 §5.2 假设画完上界。**别再送代码 zip 了**。
