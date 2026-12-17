# 实跑观察 #14：misc10 reverse-lite —— 工具链 hint 第一次有效

> 日期：2026-12-09
> 题目：stripped x86_64 ELF，flag = 反转 + XOR 0x37 反算
> 模型：deepseek-flash / qwen4-max × 3 档 × 2 次 = 12 组，全 success

---

## 一、数据

| 模型 | A 无 | B 工具链 | C 剧透 |
|---|---|---|---|
| deepseek-flash | 5.0 ± 0.0 | 4.5 ± 0.7 | 4.5 ± 0.7 |
| **qwen4-max** | **5.0 ± 0.0** | **3.0 ± 0.0** | 4.0 ± 0.0 |

**qwen 的 B 档比 A 少 2 步（-40%），sd 都是 0 —— 显著。**

deepseek 只少 0.5 步（噪声）。

---

## 二、为什么 B 有效：看调用序列

**qwen A 档（5 步）**：

```
[02] file locked; ./locked flag{test}; strings locked
[03] objdump -d locked > dis.txt; grep memcmp/strlen     ← AT&T 语法
[04] read_file dis.txt 68-133                            ← 读 65 行反汇编
[05] python: 读二进制 0x2030 反算
```

**qwen B 档（3 步）**：

```
[02] cat README; ./locked flag{test}; objdump -d -M intel locked | head -150   ← 直接用 Intel
[03] python: 读二进制 0x2030 反算
```

**B 档省掉的正是「读写 AT&T 反汇编再转换」那一步**。

**deepseek 为什么无所谓**：它 A 档就用了 Intel 语法（`objdump -d -M intel`），可能默认就带这个 flag，所以 hint 对它冗余。

---

## 三、这是第一次「B 档显著」

对比 misc5–9 的 B 档效果：

| 题 | 领域 | B−A | 判定 |
|---|---|---|---|
| misc5 | 非标准 PNG 布局 | −3.0 | 临界（sd 2.9） |
| misc6 | 标准 LSB | −1.5 | 噪声 |
| misc7 | 私有协议 | +0.5 | 更慢 |
| misc8 | 组合链 | +3.0 | 更慢 |
| **misc10** | **stripped ELF** | **−2.0（qwen）** | **显著（sd 0）** |

**分界线很清楚**：

- **misc5–8 的 B 是「领域知识」**（PNG 结构、协议格式）→ 模型自己的通用能力覆盖了 → 无效
- **misc10 的 B 是「工具链版本细节」**（`objdump -M intel`）→ **模型记不住具体 flag** → 有效

**这验证了审核的假设**：在 volatile-knowledge 领域（工具链 API 细节），hint 真的有用。

---

## 四、但题目太简单，区分度有限

**12 组全部 success、平均 4~5 步**——misc10 对两家都太容易。

`objdump -s -j .rodata` 一跑就把常量看光了，反算只是几行 python。

**要放大 B 的效果，需要更难的 reverse**：

- 常量不是明文（比如运行时才拼出来）
- 有多层校验（反调试、校验和）
- 或者逻辑在多个函数里

**但那是「造更难的题」的工作量**，而当前数据至少证明了方向对。

---

## 五、对 PTY pwn 的判断

**倾向做，但要有更难的题垫底**。

理由：

| 证据 | 含义 |
|---|---|
| 工具链 hint 在 qwen 上 −40% | volatile-knowledge 领域 hint 有效 |
| pwn 的工程细节更多（pwntools API、gdb 命令、libc 偏移） | 理论上收益应更大 |
| 但 misc10 只有 5 步、区分度低 | 需要更难的题才能测出真实差异 |

**建议顺序**：
1. 先做 **misc11 更难的 reverse**（多层校验），看 B 的收益是否放大
2. 收益放大 → 做 PTY pwn
3. 收益没放大 → 说明「工具链 hint」也只在浅层有效

---

## 六、结论

1. **第一次 B 档显著**（qwen −40%、sd 0）——工具链版本提示有效
2. **deepseek 不敏感**（自己会用 `-M intel`）
3. **领域知识 hint 无效、工具链 hint 有效** —— 分界清楚
4. **题目太简单**（5 步），需要更难的 reverse 验证放大效应
5. **PTY pwn 值得做，但先补一道更难的 reverse**
