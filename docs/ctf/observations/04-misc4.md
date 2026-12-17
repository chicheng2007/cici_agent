# 实跑观察 #04：misc4（损坏的 PNG 头 + 密钥派生），有/无 hint 对照

> 日期：2026-12-08
> 题目：`challenges/misc4`，`mystery.bin` 是 PNG 但前 8 字节魔数被换成 `BROKEN!!`；
> flag 藏在 `tEXt` 里，内容是 `base64(XOR(flag, str(width*height)))`，宽高在 IHDR 里
> 运行：同一模型 `qwen4-max`，两次，只差 `--hint`

## 结果：hint 让成本降 6.5 倍

| | 步数 | 用时 | cost（折算） | cache_hit | 思考 token |
|---|---|---|---|---|---|
| 无 hint | 7 | 36.6 s | 0.0333 元 | 0.75 | 1,446 |
| 有 hint | **2** | **5.9 s** | **0.0051 元** | 0.49 | 82 |

两次都成功，但路径长度差 3.5 倍、成本差 6.5 倍。

## 无 hint 的路径：先试着修，失败后换密码学

1. `ls -la; xxd mystery.bin` —— 看到 `IHDR` / `tEXt` / `IDAT`
2. **它确实尝试修 PNG 头**：

   ```python
   fixed = b'\x89PNG\r\n\x1a\n' + data[8:]
   ```

   但同一步里没解析成功（chunk 偏移算错），于是转向别的路
3. 试单字节 XOR —— 不成
4. 试可打印性筛选 —— 不成
5. **用已知明文 `flag{` 反推密钥**：

   ```python
   known = b'flag{'
   k = bytes(b[i] ^ known[i] for i in range(5))   # 得到 "51993"
   ```

6. 推断密钥长度 7、前 5 位是 `51993`
7. 枚举后两位 → 命中 `5199383`

**它没有走「修好文件再读宽高」的设计路径，而是用 known-plaintext 攻击绕过了。**
说明强模型有备用解法：即使不修复文件，也能从密文结构里推。

## 有 hint 的路径：两步

1. `list_dir` + `xxd mystery.bin`
2. 直接按 hint 的格式说明：读 IHDR 的 width/height → 算 `width*height` → base64 解码 → XOR

```
w,h = struct.unpack('>II', data[16:24])
key = str(w*h).encode()
```

一步到位。

## 结论

### 1. 「知识 > 时间」被量化了

同样的模型、同样的题，两行领域知识换来：

- 步数 7 → 2（-71%）
- 耗时 36.6 s → 5.9 s（-84%）
- 成本 0.0333 → 0.0051 元（-85%）

**这不是「会不会做」的问题，是「走多长路」的问题。** 对 prompt 设计的直接指导：
`--hint` 通道（已实现）比「加步数上限」有效得多。

### 2. 强模型有备用解法，题目设计要考虑这一点

无 hint 时它用 known-plaintext 反推密钥——这条路径**设计时没预料到**。
以后出题若要「必须修复才能解」，密钥不能简单由明文字段派生（known-plaintext 会绕过），
得让密钥依赖**不可从密文推测**的部分（比如 CRC、时间戳）。

### 3. hint 的注入位置

`--hint` 追加到 system prompt 末尾，实测被正确使用（第 2 步就按 hint 的字段偏移解析）。
说明**放在 system 里、而不是题面 instruction 里**是可行的，且不会污染 run_tail（判据不受影响）。

## 对 driver / prompt 分档的输入

| 题型 | 需要的知识 | 建议 |
|---|---|---|
| 编码链（misc1） | 无 | 不需要 hint |
| 二进制找线索（misc2） | 无 | 不需要 |
| zip 爆破（misc3） | ZipCrypto check byte 用 mtime 高字节 | **给 1 行**，能把 glm 从「25 步耗尽」拉回来（未验证） |
| 格式修复（misc4） | PNG chunk 结构 | **给 2 行，成本降 6.5 倍**（已验证） |

`cici/drivers/ctf.py: system_prompt(workspace, hint=None)` 已经是这个通道的入口。

## 日志

```
runs/qwen-misc4-nohint/   (7 步)
runs/qwen-misc4-hint/     (2 步)
```
