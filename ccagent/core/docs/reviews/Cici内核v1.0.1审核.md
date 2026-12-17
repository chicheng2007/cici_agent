# Cici v1.0.1 审核：core + tools 的模块级 fuzz

> 对象：`D:\1\Cici-core-v1.0.1`（200 用例全绿，core 11 个模块、tools 7 个模块）
> 之前的 fuzz 都是端到端（跑整条 run、整条工具调用链）。这轮补的是**模块级**：
> 直接拿脏输入撞每个纯函数，看边界在哪。新增 `scripts/fuzz_modules.py`，
> 1000 轮 × 8 组 = 8000 次断言，撞出 **4 条真漏洞**。交付 `Cici-core-v1.0.2`，200 用例全绿。

---

## 1. 撞的是什么

| 组 | 目标 | 输入 |
|---|---|---|
| `invariants` | `heal` / `verify` / `check_rewrite` | 随机历史（含孤儿、缺 id、重复单元、无头部） |
| `parsing` | `loose_json` / `parse_text_calls` / `sanitize` | 随机文本（伪调用、截断 JSON、控制字符、超长）、随机消息（role=42、content=list、function=字符串） |
| `usage` | `extract_usage` | 随机 usage（缺字段、负值、`hit > prompt`、字符串、嵌套对象是垃圾） |
| `journal` | `load_state` / `Recorder` | 随机事件序列 + 追加坏行（非 UTF-8、无 run_id、其它 run） |
| `env` | `clean_env` | 随机环境变量（AWS/GITHUB/DATABASE/SSH/CICI_） |
| `output` | `render` / `is_binary` | 随机字节（0 / 1 / 1k / 8k / 50k，二进制与多字节混合） |
| `dispatch` | `build()('name', args)` | 随机工具名（含 `None`/`42`/中文）、畸形参数 |
| `artifacts` | `ArtifactSink` | 连续落盘 + 重开 |

---

## 2. 撞出来的四条

### U1 `extract_usage` 遇到脏 usage 会崩（P1）

```python
extract_usage({"prompt_tokens_details": 3})        # AttributeError: 'int' has no 'get'
extract_usage({"prompt_tokens": {"a": 1}})         # TypeError: int() argument ...
extract_usage({"prompt_tokens": -5})               # 负值原样进预算
```

网关/代理回脏字段是常态（我们自己的 `USAGE_FIELD_HINTS` 就是在给五家做兼容）。
修法：`_as_int`（bool/int/float/str 都挤，挤不出按 0）+ `_dict_of`（非 dict 当空），
prompt / completion / reasoning 一律 clamp 非负。

### U2 `sanitize` 放过非法 role 与坏 `function`（P1）

```python
sanitize({"role": 42, "content": "x"})                       # role=42 原样进历史 → 下次请求 400
sanitize({"tool_calls": [{"function": "x"}]})                # AttributeError: 'str' has no 'get'
```

修法：role 走白名单（非法 → `assistant`）；`function` 非 dict 当空；`tool_calls` 非 list、
元素非 dict 一律丢弃。

### U3 `heal` 与 `verify` 对「缺失 id」口径不一致（P1）

`heal_orphan_tool_calls` 用空串补哨兵，`verify_pairing` 用 `?下标` 兜底。于是
provider 没给 id 的坏历史 heal 完仍然不自洽，resume 后每一步都报「tool 消息引用了不存在的 id」。

修法：heal 给缺失 id 分配稳定 id **并写回 assistant**，两边对得上。

### U4 `check_rewrite` 的 `keep_last_units` 只比字节（P2）

old 尾部有两个内容相同的单元时：

```
old  = [A, A, B]          # 最后两个 A 内容一样
new  = [A, B']            # 删掉「最近那个 A」，留下更早的副本
keep_last_units = 1       # 检查 kept[-1:] == old[-1:] → A == A → 通过
```

最近 K 个并没有真的保留，只是字节碰巧相等。修法：`_match_positions` 返回匹配位置，
要求 kept 的尾部**落在 old 的最后 K 个位置**上（`_is_subsequence` 保留为布尔包装）。

---

## 3. fuzz 自己的两处断言也要修

fuzz 是代码，断言写宽了等于没测，写严了会假阳性。这轮调了两处：

- **「缺 id 的调用 + 空 id 的 tool 消息」**：这种历史无法从字节修复（谁也不知道对应关系），
  不该要求 heal 后自洽。改成只造「缺 id 的孤儿」（不配 tool 消息）。
- **「删掉前两个单元必须被拒」**：没有 `system` 头部的历史（fuzz 随机造出来的），前两个单元
  可能是内容相同的普通消息，字节上无法区分「删了头部」。只在 `msgs[0].role == "system"` 时断言。

---

## 4. 结果

| 套件 | 规模 | 结果 |
|---|---|---|
| `fuzz_modules`（新） | 1000 轮 × 8 组 | **0 失败** |
| `fuzz_cici`（端到端） | 200 | 0 |
| `fuzz_cici_deep`（六维） | 300 | 0 |
| `fuzz_http`（网关） | 120 | 0 逃逸 |
| `fuzz_integration`（真工具 × 真内核） | 100 | 0 |
| `fuzz_tools`（工具层） | 100 轮 × 20 操作 | 0 |
| 单元测试 | 200 | 全绿 |
| 基准 | `bench_core` / `bench_tools` | 与 1.0.1 持平 |

修完后 `fuzz_modules` 的断言密度：8000 次/轮次，覆盖 heal 幂等、prune 接受、篡改拒绝、
重复追加拒绝、删头拒绝、usage clamp、render 上界、deny 不泄漏、artifact 不覆盖。

---

## 5. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v1.0.2\` | 修好的版本（`__version__ = 1.0.2`），200 用例全绿 |
| `D:\1\Cici-core-v1.0.2\scripts\fuzz_modules.py` | 模块级 fuzz（1000 轮 × 8 组） |
| `D:\1\Cici-core-v1.0.2.patch` | `1.0.1 → 1.0.2`（634 行） |
| `D:\1\Cici-core-v1.0.1\` | 上一版，原样保留 |

```bash
cd D:/1/Cici-core-v1.0.2
python3 -m unittest discover -s tests        # 200 OK
python3 scripts/fuzz_modules.py 1000         # 0 失败
python3 scripts/fuzz_cici_deep.py 300
python3 scripts/fuzz_tools.py 100
```
