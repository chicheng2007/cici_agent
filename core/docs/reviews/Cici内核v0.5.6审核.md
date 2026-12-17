# Cici 内核 v0.5.6 审核：HTTP 层 + 集成层

> 审核对象：`D:\1\Cici-core-v0.5.6`（169 用例全绿）
> 前三轮打的是内核自己的逻辑（历史、压缩、预算）和工具层的路径边界。这一轮换了两层：
> **HTTP 客户端层**（`OpenAILLM` 怎么面对一个不老实的网关）和**集成层**（真工具接进真内核跑完整链路）。
> 结果：**4 条新问题 + 1 条资源泄漏**，`Cici-core-v0.5.7`，**181 用例全绿**。
> fuzz：HTTP 150 次 → 58 次逃逸；修完 200 次 → 0。集成 100 轮 → 0。

---

## 1. 为什么换层打

前三轮的所有 fuzz 都走 `MockLLM`——它永远返回合法的 Python dict。于是 `OpenAILLM.chat()` 里
那 20 行「把 HTTP 响应变成 dict」的代码**一行都没被真正执行过**。而它正好是内核最信任的入口：

```python
msg = self._chat_with_retry(msgs, step)   # 只要不是 LLMError，内核当它一定是对的
```

只要有一个异常类型从 `chat()` 漏出去，内核的「重试 → 降级 → 收尾落盘」整条链就断了，
`run()` 什么都返回不了。所以这轮先写 `scripts/fuzz_http.py`：本地假网关，26 种响应随机回。

---

## 2. 新发现

| 编号 | 严重度 | 位置 | 一句话 | fuzz 命中 |
|---|---|---|---|---|
| K21 | **P1** | `llm.py:373` | HTTP 层五类异常绕过 `LLMError`：非 UTF-8、gzip 体、顶层 null/数组/字符串、`message` 为 null/str、`IncompleteRead` | 58/150 |
| K22 | P1 | `llm.py:367` | `HTTPError` 不 `close()`，每次 4xx/5xx 泄漏一个 response（含 socket） | `ResourceWarning` |
| K23 | P2 | `llm.py:228` | `usage` 不是 dict 时内核 `extract_usage` 崩 `AttributeError` | — |
| K24 | P2 | `kernel.py:473` | `finish_reason == "length"` 完全不可见：`answer` 是半句，判据失败无痕迹 | — |

### K21 HTTP 层的五类逃逸

| 网关行为 | 原来抛的 | 为什么逃逸 |
|---|---|---|
| 响应体是 gzip（有些网关不看 `Accept-Encoding` 就压） | `UnicodeDecodeError` | `read()` 没带 `Content-Encoding` 处理 |
| 响应体不是 UTF-8 | `UnicodeDecodeError` | `r.read().decode("utf-8")` 严格解码 |
| 顶层是 `null` / `[1,2,3]` / `"nope"` | `TypeError` | `data["choices"]`，只捕获了 `KeyError/IndexError` |
| `choices[0].message` 是 `null` 或字符串 | `TypeError` | `msg["_usage"] = ...` 对 None/str 赋值 |
| `Content-Length` 没读满 / 连接中途断 | `http.client.IncompleteRead` | 只捕获了 `URLError/TimeoutError/JSONDecodeError` |

复现（fuzz_http 的 26 种模式任选）：

```python
llm = OpenAILLM(base_url="http://127.0.0.1:PORT", api_key="k", timeout=1)
llm.chat([{"role": "user", "content": "hi"}], [])
# 网关回 null          → TypeError: 'NoneType' object is not subscriptable
# 网关回 gzip 压缩体    → UnicodeDecodeError: 'utf-8' codec can't decode byte 0x8b ...
# 网关少发 490 字节     → IncompleteRead(10 bytes read, 490 more expected)
```

修法：

1. 网络层 `except Exception`（只包 `urlopen` + `read`）→ `LLMError`。这一层只可能出网络异常，
   宽捕获是对的。
2. `Content-Encoding: gzip` 时 `gzip.decompress`。
3. `json.loads` 的 `UnicodeDecodeError` 与 `JSONDecodeError` 一起转 `LLMError`。
4. 逐层校验：`data` 是 dict → `choices` 是非空 list → `choices[0].message` 是 dict。

### K22 `HTTPError` 不 close

`urllib.error.HTTPError` 自己是一个 response（持有连接）。只 `read()` 不 `close()`，
每次 429/500 都留一个对象给 GC，`-W error::ResourceWarning` 下直接炸：

```
ResourceWarning: Implicitly cleaning up <HTTPError 429: 'Too Many Requests'>
```

修法：`read()` 后 `finally: e.close()`。

### K23 `usage` 不是 dict

`chat()` 原样透出 `"usage": []`；内核 `extract_usage(raw)` 里 `raw.get(...)` → `AttributeError`
（这次不在 `chat()` 里，在 `run()` 里，更隐蔽）。两处都防御：`chat` 把非 dict 归一成 `{}`，
`extract_usage` 开头 `raw = raw if isinstance(raw, dict) else {}`。

### K24 `finish_reason == "length"` 不可见

国产模型默认输出上限常 4k–8k，长答案被截断时 provider 会回 `finish_reason: "length"`，
但 `chat()` 只取 `message`，这个字段直接丢了。结果：`answer` 是半句、判据失败、
事件流和 JSONL 里一个字都没有——**看起来像模型不会做，其实是话没说完**。

修法（新增事件 `llm_truncated`）：

```python
msg["_finish_reason"] = choices[0].get("finish_reason")     # llm.py
finish_reason = msg.pop("_finish_reason", None)             # kernel.py
if finish_reason == "length":
    self._emit("llm_truncated", step, model=...)
    self._record("llm_truncated", step, {...})
```

不自动重试：重试会把已花的 token 再花一遍，是否重来交给 driver（不同题的成本容忍度不同）。
`events.KINDS` 与消费端向后兼容（未知 kind 忽略）。按 `VERSIONING.md` 这属于事件面扩展，
但只因一个 bug 就升 MINOR 太重，这里按 PATCH 发。

---

## 3. 集成层：真工具 × 真内核

`scripts/fuzz_integration.py` 把 `cici.tools.build()` 的 specs/dispatch 接到 Kernel 上，
让模型随机调 `exec / read_file / write_file / list_dir`，参数带 `.env`、`.ssh/id_rsa`、
`credentials`、`../outside.txt`、`/etc/passwd`、3MB 文件、二进制、超长路径。

100 轮 × 每轮最多 6 步的结果：**0 失败**。逐项核对：

| 断言 | 结果 |
|---|---|
| run 不崩、返回 `Result` | ✅ 100/100 |
| 历史配对自洽、可 JSON 序列化 | ✅ |
| 单条 tool 消息 ≤ 14k 字符（render 的头尾截断必须生效） | ✅ 最大出现在 `cat big.txt` / `read_file` 2000 行时，被压到 ~8.2k |
| `.env` / `.ssh/id_rsa` / `credentials` 的内容不进历史 | ✅ 一次都没出现 `SECRET_TOKEN` |
| `../outside.txt` 不被读、不被写 | ✅ |
| 有 recorder 时 JSONL 重建 == `Result.messages` | ✅ |
| artifact 文件名不覆盖 | ✅ |

这条链路说明前三轮修的路径段 deny、输出截断、artifact 续号在真实 run 里是成立的。

---

## 4. 四轮累计

| 轮 | 打的是 | 种子/轮次 | 修前失败 | 修后失败 | 修掉 |
|---|---|---|---|---|---|
| 1（0.5.3→0.5.4） | 内核逻辑（假 dispatch） | 100 | 27 | 0 | K1–K6 |
| 2（0.5.4→0.5.5） | 内核逻辑（加维度） | 200 | 27 | 0 | K7–K16 |
| 3（0.5.5→0.5.6） | 配置 / 生命周期 / 磁盘 | 300→500 | 21 | 0 | K17–K20 |
| 4（0.5.6→0.5.7） | **HTTP 层 + 集成层** | HTTP 150/200，集成 100 | 58 | 0 | K21–K24 |

累计 **24 条真 bug**。规律很清楚：**越往外层走，逃逸越致命**——内核逻辑的 bug 让结果错，
HTTP 层的 bug 让内核整个不返回。

---

## 5. 已知问题（四轮累计，未改）

| 项 | 说明 |
|---|---|
| `Recorder` 无文件锁 | 两个 Recorder 同时续写同一 JSONL 时 `seq` 撞（`[1,1]`）。单进程单题不踩；要加 `flock` 或写入前重扫尾部水位 |
| `run_tail` 在 resume 时为空 | 续跑后判据看不见上一段 run 的 flag（D1）。是 `Task.success` 入参范围的契约变更，需作者拍板 |
| `_estimate_step_cost` 均值低估 | 缺 usage 的估算用历史均值，上下文变长时系统性低估（D2） |
| 无价格时 `cost` 预算形同虚设 | `price_in/out` 都为 0 时 `charge()` 恒 0，`meter_blind_ratio` 永远不触发 |
| `_iter_lines` 深分页 | 从 20MB 文件第 N 行读仍要扫过前 N 行（流式、内存安全，只是慢） |
| `KERNEL.md` / `TOOLS.md` 版本滞后 | 头部仍写 0.4.3 / 0.5.0 |

---

## 6. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v0.5.7\` | 本轮修好的版本（`__version__ = 0.5.7`），**181 用例全绿** |
| `D:\1\Cici-core-v0.5.7\scripts\fuzz_http.py` | HTTP 层 fuzz（26 种响应，200 次 0 逃逸） |
| `D:\1\Cici-core-v0.5.7\scripts\fuzz_integration.py` | 工具 × 内核集成 fuzz（100 轮 0 失败） |
| `D:\1\Cici-core-v0.5.7.patch` | `0.5.6 → 0.5.7` 全量补丁（805 行） |
| `D:\1\Cici-core-v0.5.6\` | 上一轮交付版，原样保留（169 用例） |

```bash
cd D:/1/Cici-core-v0.5.7
python3 -m unittest discover -s tests        # 181 tests OK
python3 scripts/fuzz_http.py 200             # 0 逃逸
python3 scripts/fuzz_integration.py 100      # 0 失败
python3 scripts/fuzz_cici_deep.py 500        # 0 条失败
python3 scripts/fuzz_cici.py 200             # 0 条失败
python3 scripts/fuzz_tools.py 100            # 0 条失败
```
