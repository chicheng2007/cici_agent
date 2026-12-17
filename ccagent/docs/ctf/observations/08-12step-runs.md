# 实跑观察 #08：两个 12 步 outlier 为什么绕路

> 日期：2026-12-09
> 输入：`runs/m5r3-qwen4-max-A-r2/`、`runs/m5r3-deepseek-flash-A-r2/`
> 目的：misc5 的 A 档 sd 2.9~3.5，两次撞到「12 步」而其余是 6~7 步——
> 是随机噪声，还是有个确定的绕法？

---

## 一、两个 run 的调用序列

### qwen4-max A-r2（12 步，98.2 s，0.3452 元）

```
01 list_dir / file + ls
02 read_file README / xxd + strings
03 python: 解 IDAT → pixels.bin（chunk 循环）
04 python: from Crypto.Cipher import AES  → 用 px[:32], px[32:48] 当 key/iv  → 解不开
05 python: 数 pixels.bin 里非零字节的位置 → 想定位偏移
06 python: 再试 AES，换 ct 来源
07 python: 再试，换 data=px[:48]
08 python: 重新解析 IDAT，手动算 offset
09 python: from PIL import Image  → 打不开/像素对不上
10 python: 再解一遍 IDAT，打印 chunk 边界
11 python: 读 raw.bin，用 raw[1:49] 当 key/iv  → 还是不对
12 python: 终于解开
```

### deepseek-flash A-r2（12 步，48.0 s，0.0909 元）

```
01 list_dir / file + ls
02 read_file README / xxd
03 python: 解 IDAT → chunks
04 python: 再解一遍（换实现）
05 python: 看 pixels.bin 前 64 字节与非零位置
06 python: AES 解密，用 pixels 不同偏移
07 python: 按 8 字节一簇打印 pixels，找 key 边界
08 python: 枚举偏移解 AES
09 python: 重新解析 PNG chunk
10 python: PIL 打开
11 python: 再解 IDAT
12 python: 成功
```

---

## 二、它们在绕什么

**绕的是「IDAT 解压后数据布局」**，不是密钥。

题目（misc5）的设计是：

```
IDAT 的 zlib 数据 = [key(32B)][iv(16B)][像素数据]
```

**但正常的 PNG 里，IDAT 解压后就是像素数据**（每行 1 字节 filter + width×3 字节 RGB），
不该有任何前缀。模型的第一反应是「解压后直接当像素」：

- `px[:32]` 拿到的是像素的一部分（如果没跳 filter 字节）或 key 的错位部分
- 有几次它试 `raw[1:49]`——**多跳了 1 字节**，那是把「第一行的 filter 字节」也当成了偏移

所以它反复试 `px[:32]` / `raw[1:49]` / 各种偏移，**直到某一次恰好对上**。

**这是「数据布局假设错」导致的穷举，不是「密钥猜错」。**

---

## 三、这对 stagnation 观测的启示

内核有 `_track_repeat`，用 `(工具名, 参数 hash, 结果 hash)` 判断「原地打转」。
但这两个 run 里 **每次都调了不同的偏移量**，`repeat_count` 永远是 0——
**它抓不到这种「同一错误假设、不同参数」的循环**。

审核之前说过：「该观测的不是命令重复，是**思路重叠**」。
这份数据是这个判断的第一个具体样本：

| 观测方式 | 能否抓到这两个 run |
|---|---|
| `repeat_count`（同命令同结果） | ❌ 参数每次都不同 |
| 命令的语义相似度（都是「AES 解密 + 试偏移」） | ✅ 能 |
| 连续 N 步都是 `exec python3` 且都失败 | ✅ 能（更粗糙但够用） |

**一个便宜的近似**：最近 N 步的（工具名 + 是否成功 + 命令前 30 字符的相似度）。
但按审核的说法，**先攒够失败样本再定形状**——misc5 全过、没有真正的失败样本。

---

## 四、对 A 档高方差的解释

- 如果第一次就试对偏移 → 6~7 步（A 档另外两次）
- 如果一开始认定「IDAT 解压后是纯像素」→ 要试几轮偏移 → 12 步

**这不是抽样噪声，是「一次二分」**：对或不对，取决于模型第一次的布局假设。
所以 A 档的分布是双峰（6-7 / 12），不是正态——**`sd` 在这里的意义有限，
应该看「是否有 12 步这种情况」**。

这也意味着 **`repeats=5` 对 A 档可能还是不够**——如果「撞上错误假设」的概率是 1/3，
5 次里撞 1~2 次很正常。要更稳的话，得先让题目本身不那么「靠猜布局」
（比如 key 放在单独的 chunk 里，而不是塞在 IDAT 前缀）。

---

## 五、对 misc6 的设计建议

misc5 的「key 藏在 IDAT 前缀」有两个问题：

1. **违反 PNG 规范直觉**（模型默认解压后是像素），导致它试错而不是推理
2. **正确的布局只要一次试对就完事**，所以是「运气题」而非「知识题」

misc6 如果想让「知识」真的有用，应该：

- 把 key 放进**合法的私有 chunk**（`tEXt` 之外的 `prIV`），但**用二进制 + 混淆**（不是明文 hex）
- 或者用**标准的 LSB steg**（每像素低 bit），这样「知道 LSB steg 存在」是解题前提、
  不是「猜偏移」

这样 B 档（意图提示「注意像素低 bit」）才能显著优于 A 档，而不是被布局猜测的方差淹没。
