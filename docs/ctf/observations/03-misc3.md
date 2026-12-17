# 实跑观察 #03：misc3（6 位数字密码 zip 爆破）

> 日期：2026-12-08
> 题目：`challenges/misc3`（`locked.zip`，6 位数字密码，包内 128 KB 填充）
> 运行：`python3 scripts/run_task.py --provider <p> --model <m> --challenge challenges/misc3 --steps N --cost 3.0 --expect '<真 flag>'`

## 结果：三家，两个成功，一个步数耗尽

| 模型 | 结果 | 步数 | 用时 | cost（折算） | cache_hit | 思考 token | artifacts |
|---|---|---|---|---|---|---|---|
| `deepseek-flash` | ✅ success | 14 | 198 s | 0.081 元 | 0.89 | 3,364 | 2 |
| `glm-5.4`（25 步上限） | ❌ **steps** | 25 | 785 s | 0.214 元 | 0.92 | 12,675 | 1 |
| `qwen4-max`（45 步上限） | ✅ success | **7** | 192 s | **0.045 元** | 0.60 | 1,375 | 1 |

**qwen4-max 最优**：步数最少、成本最低、用时和 deepseek 持平。
**glm-5.4 25 步内没解出**，这是第一次真正触发 `reason=steps`。

---

## 一、qwen4-max 的路径（7 步）

1. `list_dir` —— 看工作区
2. `cat README.md` + `zipfile` 元信息（`flag_bits=0x9` → 加密，`compress_type=8` → deflate）
3. 解析本地头：

   ```
   flags=9  meth=8  mtime=0xa9c2  crc=0xa834874d
   12 字节加密头 = b5e9a2e42ebe312604cd9ef6
   ```

4. `write_file crack.c` —— 只解 12 字节头做校验，`target = 0xa8`（**错**，它拿 CRC 高字节当 check byte）
5. `gcc -O3 -o crack crack.c && time ./crack` → 跑出 **27,087 字节、全量候选**（等于没过滤）
6. 用 `zipfile` 验证 → **「无输出」**（一个都没通过）
7. **自我修正**：`sed -i 's/target = 0xa8/target = 0xa9/' crack.c`（check byte 应是 **mtime 高字节 0xa9**，不是 CRC 高字节）
   → 重跑 → 3,886 个候选 → 逐个 `zipfile` 验证 → **PASSWORD: 738194**

**关键：它在一个命令里同时完成了「改参数 → 重编译 → 重跑 → 候选验证 → 输出 flag」**，146 秒。

---

## 二、DeepSeek 的路径（14 步）

同样的思路，但过程更曲折：

1. 探环境（`which 7z unzip zipinfo python3 john`、`zipinfo -v`）
2. 写 `brute.c`（也是只校验 12 字节头）
3. `gcc -O2` 跑 → 3886 个候选 → `zipfile` 验证**全失败**
4. 写测试 zip、对比实现、找 bug（3 步）
5. 修正 C 代码重跑 → 738194
6. 解出 131 KB flag.txt，确认末尾 flag

**代价**：多花 7 步调试（198 s vs 192 s 其实差不多，但 token 和调用数翻倍）。

---

## 三、glm-5.4 的路径（25 步，未完成）

它也识别出 ZipCrypto，但卡在格式细节上，逐条记录：

- 第 13 步：**工具名幻觉** `calls=['exec_command']`（工具叫 `exec`）→ 内核返回「未知工具：exec_command」→ 它自行改回
- 第 19 步：发现 data-descriptor zip 的本地头 CRC 为 0，真 CRC 在数据描述符里
- 第 21 步：压缩包有注释，EOCD 扫描出错
- 第 24 步：数据描述符的 check byte 到底用哪个

每步都在构造测试 zip 验证假设，25 步用完仍未收敛。**思考 token 12,675（qwen 的 9.2 倍），全花在格式细节上。**

---

## 四、五个观察

### 1. 长循环下缓存红利显著

| 运行 | 步数 | cache_hit |
|---|---|---|
| misc1 | 4~5 | 0.65~0.79 |
| misc2 | 4~5 | 0.63~0.65 |
| misc3 deepseek | 14 | **0.89** |
| misc3 glm | 25 | **0.92** |
| misc3 qwen | 7 | 0.60 |

步数越长命中越高（前缀稳定、只 append）。qwen 只有 7 步，缓存还没来得及积累。

### 2. 成本仍然极低

25 步、288K token 也只有 **0.21 元**。最初按 40 步估的 1~2 元，实际差一个数量级。

### 3. 难题放大模型差异

| 题 | deepseek | qwen | glm |
|---|---|---|---|
| misc1（5 步内） | ✅ 5 步 | — | ✅ 5 步 |
| misc2（5 步内） | ✅ 4 步 | — | ✅ 5 步 |
| misc3（需逆向） | ✅ 14 步 | ✅ 7 步 | ❌ 25 步耗尽 |

简单题三家都过；需要「理解二进制格式 + 写编译型代码」的题，差距拉开到「成/不成」。

### 4. 工具层表现稳定

- 14 步里 2 个 artifact（8369B / 8217B，正好卡在 8 KB 截断边界），模型能 `read_file` 读回
- qwen 直接读了 `artifacts/0001-exec.txt` 拿全量候选（`run_task.py` 的路径提示被它正确使用）
- glm 的 `exec_command` 幻觉被「未知工具」回填兜住，没有崩
- 没有 deny 误伤（题目无密钥文件）

### 5. 两家成功模型都采用了「写 C 校验加密头」而不是暴力解压

100 万次全量解压（每次 128 KB）约 157 秒；只校验 12 字节头则 0.4 秒。
**模型自己找到了这个优化**——说明「爆破」类题目在强模型面前不是「磨步数」，而是「看它会不会想到优化」。

---

## 五、未验证 / 下一步

1. **glm 是能力不足还是步数不够**：25 步耗尽，45 步能否解出未知（约 0.3~0.4 元）
2. **`stagnation` 没有观察点**：三家都没有重复同样的命令
3. 抽 driver（`cici/drivers/ctf.py`）：把 flag 判据、writeup、题型 prompt 从 runner 抽出来
4. 补 CLI：`cici run <challenge>` / `cici resume <jsonl>`

## 附：日志位置

```
runs/ds-misc3/transcript.jsonl + artifacts/
runs/glm-misc3/transcript.jsonl + artifacts/
runs/qwen-misc3/transcript.jsonl + artifacts/
runs/*/summary.json
```
