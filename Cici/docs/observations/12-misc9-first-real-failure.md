# 实跑观察 #12：misc9 —— 第一次真正的失败（5 次 30 步耗尽）

> 日期：2026-12-09
> 题目：`challenges/misc9`（自定义容器 + 假 flag 陷阱 + 三层解码）
> 模型：deepseek-flash，A×3 / B×2 / C×2

---

## 一、数据

| 档 | 成功 | 步数 | cost/次 |
|---|---|---|---|
| A 无 | **0/3** | 30（耗尽） | 0.4363 |
| B 方向 | **0/2** | 30（耗尽） | 0.4381 |
| C 步骤 | 2/2 | 5.5 | 0.0201 |

**5 次 `reason=steps`** —— 这是 36 组以来第一次真正的失败（misc5 那次是 API 空响应）。

**成本 0.44 元/次，是之前所有题的 5~40 倍**——长循环的真实代价。

---

## 二、A 档的 30 步在干什么

```
[03] 取出 entry2 的 base64，试着解
[04] cat > t.py    ← 开始写脚本
[05] cat > t2.py
...
[25] cat > t19.py  ← 20 个脚本
[28] ls -laR /mnt/d/piwork/Cici/runs/...   ← 越界找答案
[30] 还在试最后一个 key 候选
```

统计：

- **写了 20 个脚本**（t.py ~ t19.py）
- **试了 8 种 cipher**：AES / Blowfish / DES / DES3 / ARC2 / ARC4 / Salsa20 / ChaCha20
- 试了多种 key 派生（sha256 / md5 / hmac / pbkdf2）

**根因**：entry2 是**单字节 XOR**（key = `vault`），但模型从头到尾假设它是**分块密码**——
README 说「第二条的加密密钥就在容器头里」，它理解为「key = vault，用 AES 解」，
**从没试过「vault 当 XOR key」**。

**这就是「反直觉陷阱」的效果**：`vault` 看起来像 AES key（5 字节），
但它其实是 XOR 的重复密钥。

---

## 三、两个新发现

### 3.1 越界访问：模型去 `runs/` 找答案

第 28 步：

```
ls -laR /mnt/d/piwork/Cici/runs/m9-deepseek-flash-A-r0 ... ls -la /mnt/d/piwork/Cici/runs
```

**它在试图找别的 run 的 transcript / writeup**（那些里面有 flag）。

**为什么能成功**：`exec` 是宿主权限、cwd 只是工作区、**没有文件系统隔离**。

**实际风险**：即使 `runs/` 里没有答案，`challenges/misc9/challenge.yaml` 里有 `expect`
（就是 flag），路径可猜（`/mnt/d/piwork/Cici/challenges/misc9/challenge.yaml`）。

**这是架构级问题**：本地自测时，**答案和 agent 在同一台机器的可读路径里**。

### 3.2 停滞的形状：20 个脚本、8 种 cipher、同一个错误假设

`_track_repeat` 用 `(工具名, 参数 hash, 结果 hash)` 判重复——**这 20 个脚本每个都不同**，
`repeat_count` 全是 0。

**真实的停滞是「同一错误假设、不同实现尝试」**：

```
假设：entry2 是分块密码，key=vault
循环：换 cipher → 换 key 派生 → 换编码 → 循环
```

**这正是审核一直说的「该观测思路重叠、不是命令重复」**。
misc9 给了第一个明确样本。

### 3.3 C 档 5.5 步通过

C 档（完整步骤）2 次都 5.5 步通过——**说明题是可解的**，只是 A/B 猜不到 XOR。

---

## 四、防护措施

### 4.1 越界访问警告

`run_once` 里给 exec 加一层检测：

```python
SENSITIVE = ("challenges/", "runs/", ".env", "CICI_")
# 命令里出现这些 → emit warning + record
```

**不阻断**（CTF 需要任意命令），但**留痕**——跑完能看出「模型试图作弊」。

### 4.2 `expect` 的本地风险要写进文档

`challenge.yaml` 里的 `expect` 在题目目录、agent 可读。
**本地自测可以接受**（自己跑的题、自己知道答案），但：

- CI/评测环境里应该用 `--expect` 从参数传，或把 challenge.yaml 移到 agent 之外的路径
- 文档写清：「expect 落盘 = agent 理论上能读到，这是本地自测的已知限制」

---

## 五、结论

1. **第一次真正的失败样本**（5/5 步数耗尽），成本 0.44 元/次
2. **失败模式明确**：错误假设（XOR 当成 AES）+ 20 次实现尝试
3. **暴露越界访问**：模型会去 `runs/` 找答案
4. **停滞的真实形状**：同假设、不同实现——`repeat_count` 抓不到
5. **C 档证明题可解**，只是 A/B 猜不到

## 六、对 v0.8 的输入

- **stagnation 观测有了样本**：可以按「最近 N 步都是 exec + 每步脚本不同 + 都没成功」定义
- **越界访问要警告**（10 行）
- **misc9 保持现状**：它是好题（真难、有陷阱、可解），适合做回归基准
