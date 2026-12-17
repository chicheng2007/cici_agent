# Cici 内核 v0.5.3 审核

> 审核对象：`D:\1\Cici-core-v0.5.3`（`__version__ = 0.5.3`，CHANGELOG 到 0.5.3）
> 基线：`python3 -m unittest discover -s tests` → **133 用例全绿**（Python 3.14，WSL）
> 覆盖面：`cici/core/{kernel,llm,record,events,demo}.py`、`cici/tools/{__init__,files,shell,output}.py`，
> 共 2,011 行（不含测试）；`tests/` 六个文件逐条读过，用来判断"哪些点已经有护栏、哪些是测试的盲区"。
> 结论：**12 条**（P0 ×2、P1 ×4、P2 ×4、待决策 ×2）。其中 10 条已修，修完的版本在
> `D:\1\Cici-core-v0.5.4`，**150 用例全绿**（内核 89→100、工具 44→50）。

---

## 摘要

| 编号 | 严重度 | 位置 | 一句话 |
|---|---|---|---|
| K1 | **P0** | `kernel.py:374,470,503,513` | `run_tail` 与 `msgs` 共享同一个 dict：压缩器原地改写被拒后，判据视图回滚不了 → 赢的题报成没赢 |
| K2 | **P0** | `kernel.py:613` | `before_call` 返回非 dict 元素 → `AttributeError` 逃出 `run()`，违反「异常不逃逸」 |
| K3 | P1 | `llm.py:32` | `_FAKE_CALL` 非贪婪正则把嵌套参数截断 → 工具永不执行、模型死循环重试 |
| K4 | P1 | `shell.py:65,81` | 超时/溢出只 `kill(sh)`，孙子进程成孤儿并攥着管道 → 每次超时泄漏一个线程 + 一个进程 |
| K5 | P1 | `kernel.py:655`、`llm.py:25` | 400 参数错也重试 4 次；重试期间不检查 `budget.seconds`（180s × 4 = 12 分钟） |
| K6 | P1 | `llm.py:241` | provider 不给 id 时，同一对话里每条消息都叫 `call_0`（`tool_call_id` 必须唯一） |
| T1 | P2 | `output.py:24` | `clean_env` 在 Windows 上丢掉 `SystemRoot`/`COMSPEC`/`PATHEXT`/`APPDATA` → 子进程里系统命令找不到、pip/git 读不到用户配置 |
| T2 | P2 | `record.py:46` | `Recorder` 不校验格式版本，往 v2 文件追加 v1 行：把「读不了」变成「永远读不了」 |
| T3 | P2 | `files.py:108-116` | `read_file` 空段落分支第二次全量扫文件且不关 fd（`ResourceWarning`） |
| T4 | P2 | `tools/__init__.py:116` | 两个 `build()` 绑同一 `artifacts_dir` 时序号各从 1 起跑，互相覆盖 |
| D1 | 待决策 | `kernel.py:368` | `resume` 续跑后判据看不见上一段 run 里的 flag |
| D2 | 待决策 | `kernel.py:706` | 缺 usage 的估算用「历史均值」，上下文变长时系统性低估 |

---

## 1. P0

### K1 `run_tail` 与 `msgs` 共享 dict，压缩失败后判据视图被污染

**现象。** `Kernel.run()` 把**同一个 dict 对象**同时放进两个视图：

```python
# kernel.py:457-470
clean = sanitize(msg)
msgs.append(clean)
run_tail.append(clean)          # 同一个对象
```

`before_call` 原地改（`m["content"] = ...`）时，`_apply_before_call` 用快照比对拒绝、
返回 `snapshot`，`msgs` 被换成干净副本——**但 `run_tail` 里的条目指向的还是被改过的那个 dict**。
判据视图被压缩器改掉，而且没有任何回滚路径。这正是 0.4.0 花大力气分开两个视图要防的那件事：
「早期已经拿到的 flag 会被压缩吃掉，等于把赢的题错报成没赢」。

**复现**（原仓库，实测 `reason=answer`）：

```python
from cici import Kernel, Task, Budget, MockLLM, call, answer

n = []
def dispatch(name, args):
    n.append(1)
    return "flag{early_half}" if len(n) == 1 else "flag{late_half}"

def poison(msgs):                       # 策略原地改，不是换新 dict
    for m in msgs:
        if m.get("role") == "tool" and "early_half" in str(m.get("content")):
            m["content"] = "（抹掉）"
    return msgs

def success(tail):
    blob = " ".join(str(m.get("content")) for m in tail)
    return "flag{early_half}" in blob and "flag{late_half}" in blob

k = Kernel(MockLLM([call("look", {}), call("look", {}), answer("ok")]),
           dispatch, before_call=poison, retry_base=0)
r = k.run(Task(instruction="x", budget=Budget(steps=5), success=success))
print(r.reason)          # 原版：answer（判据没看到 early_half）
                         # 期望：success
```

磁盘历史里 `flag{early_half}` 还在（`msgs` 回滚成功），只有判据视图丢了——所以从 JSONL
根本看不出来，只有成绩突然变差。

**根因。** 两个视图在对象层面没解绑。`copy.deepcopy(msgs)` 只保护了 `msgs` 自己。

**修法。** `run_tail` 存深拷贝（4 处：healed、每步 assistant、tool 结果、软停哨兵）。
消息体是字符串，deepcopy 成本可以忽略；换来的是「压缩器怎么改都碰不到判据」。

```python
run_tail.append(copy.deepcopy(clean))
```

**回归测试。** `tests/core/test_audit_v053.py::TestTailNotShared` 两条：一条断言压缩器原地
改写后 `reason == "success"`，一条直接断言 `run_tail` 与 `msgs` 的 `id()` 集合不相交。

**为什么原测试没抓到。** `test_inplace_edit_rejected` 用的是 `[dict(m) for m in msgs]`
（换新 dict），`test_before_call_mutates_by_ref_ok` 改的是 list 不是 dict——恰好绕开了共享对象。

---

### K2 `before_call` 返回脏数据会让内核崩

**现象。**

```python
Kernel(MockLLM([answer("ok")]), dispatch, before_call=lambda msgs: ["不是消息"]).run(...)
# AttributeError: 'str' object has no attribute 'get'
```

异常从 `run()` 里抛出来，`Result` 都不返回。文件头写着不变量 6「异常不逃逸」，这里漏了：
`_apply_before_call` 只校验了「是 list」「非空」，没校验元素类型，`check_rewrite` →
`units_of` 直接 `m.get(...)`。

**修法。** 在 `check_rewrite` 之前加元素类型校验，违约按「压缩失败」处理：拒收 + 回滚 +
`compacted(ok=False)` 留痕。策略的 bug 不应该把内核带走，而且静默 `except` 更糟——
那会让压缩器写坏历史后仍然生效。

**回归测试。** `TestBadPolicyContained` 两条（非 dict 元素、非 list 返回值），断言
`reason == "answer"` 且有失败事件。

---

## 2. P1

### K3 伪调用的嵌套参数被截断

**现象。** 整条正文就是调用体时（`_is_pure_call` 为真），`{"name":"x","arguments":{...}}`
这条语法用非贪婪 `\{.*?\}` 抓参数：

```python
_FAKE_CALL = re.compile(r'\{\s*"name"\s*:\s*"([A-Za-z_][\w.-]*)"\s*,\s*"arguments"\s*:\s*(\{.*?\})\s*\}', re.S)
```

`{"name":"echo","arguments":{"a":{"b":1}}}` 抓到的是 `{"a":{"b":1}` → JSON 解析失败 →
`_safe_dispatch` 判 `parse_error`，**工具不执行**，回填「参数不是合法 JSON，请重新调用」。
模型于是再写一遍同样的调用……死循环直到步数用完。单层参数没事，所以随手测不出来。

`<tool_call>` 那条语法不受影响（后面锚着 `</tool_call>`，正则引擎会回溯扩展），
只有 `_FAKE_CALL` 有这问题。

**修法。** 正则只定位 `"name" + "arguments":` 的起点，参数边界交给括号平衡扫描
`_scan_object()`（带字符串转义感知）。返回的 `raw` 也是完整对象，日志可回放。

**回归测试。** `TestFakeCallNesting` 两条：解析结果逐键相等；以及真的被 `dispatch` 执行
（断言 `seen == [("echo", {"a": {"b": 1}})]`）。

### K4 `exec` 超时只杀外层 sh

**现象。** `sh -c "sleep 43"` 里 sh 只是外壳。`proc.kill()` 杀 sh 之后：

```python
$ ps -eo pid=,args= | grep ' sleep 43'
408 sleep 43          # 还活着
```

孙进程继续持有 stdout 管道，reader 线程阻塞在 `read()` 上，`t.join(2)` 超时后线程残留
（daemon），`proc.stdout.close()` 也没真的断开。一次超时 = 泄漏一个进程 + 一个线程；
CTF 里 `nmap` / `sqlmap` / `python solve.py` 都属这一类，长跑内核会越攒越多。

**修法。** 单独开进程组，杀就杀一组：

```python
_spawn_kwargs():  POSIX → {"start_new_session": True}
                  Windows → {"creationflags": CREATE_NEW_PROCESS_GROUP}
_kill_tree(proc): POSIX → os.killpg(os.getpgid(proc.pid), SIGKILL)
                  Windows → taskkill /F /T /PID <pid>
                  fallback → proc.kill()
```

超时分支与溢出分支都改走 `_kill_tree`。父进程已退出时进程组仍可能存在，所以不等 `poll()`。

**副作用说明。** `start_new_session=True` 让子进程脱离控制终端——本来就没有 PTY，
`stdin=DEVNULL`、输出走管道，没有可感知变化；换来的是 Ctrl-C 不会再漏传进工具子进程。

**回归测试。** `TestProcessTreeKill` 两条（超时、溢出各一），用 `ps -eo pid=,args=` 精确匹配
`args == "sleep 41"`（避免匹配到命令行里带这个字符串的测试进程自己）。

### K5 重试不区分 400、也不看 `budget.seconds`

**现象。** 两个都是"等"：

- `400 invalid tool schema` 会重试 4 次，白等 1+2+4=7 秒并且多打 4 次请求；
- `budget.seconds=0.5`、每次请求 180s 超时时，重试循环完全不看秒预算——实测
  `reason=fatal` 用了 3.01s，而预算只有 0.5s；真实 180s 超时就是 12 分钟。

**修法。** `LLMError` 带 `retryable`（默认 True，向后兼容）：

```python
retryable = e.code in (408, 409, 425, 429) or e.code >= 500
```

`_chat_with_retry(msgs, step, deadline)` 每轮开头检查截止时刻，sleep 前也检查一次
（宁可不重试，也不越过秒预算）。内核对 `LLMError` 的处理顺序不变。

**回归测试。** `TestRetryDiscipline` 三条：400 只试 1 次；503 仍重试且第 2 次成功；
秒预算 0.6s 下总耗时不超 1.5s、尝试次数 ≤ 2。

### K6 provider 不给 id 时 `call_0` 跨消息重名

**现象。** `sanitize()` 用 `f"call_{i}"` 补 id，`i` 是**消息内**下标。
两条都没有 id 的 tool_call 会得到同一个 `call_0`：

```
[('call', 'call_0'), ('tool', 'call_0'), ('call', 'call_0'), ('tool', 'call_0')]
```

`verify_pairing` 的 `open_calls.remove(cid)` 会"按顺序"配平，所以自检是过的——
但同一对话里 `tool_call_id` 必须唯一，真 provider 的回放/续跑语义都会含糊；
0.4.3 的 F1 只解决了**跨进程**撞名（`_synth_salt`），同一次 run 内没解决。

**修法。** `sanitize(msg, salt="")`，内核每步传 `f"{salt}_{next(self._call_uid)}_"`：
`salt` 仍保跨进程唯一，递增号保同 run 内跨消息唯一。缺省 `salt=""` 时行为与原来一致，
不影响直接调 `sanitize` 的测试。

**回归测试。** `TestIdUniqueness`：无 id 两条消息跑完，assistant 侧 id 无重复、
`sorted(call_ids) == sorted(tool_ids)`、`verify_pairing` 为 `None`。

---

## 3. P2 / nit

### T1 `clean_env` 在 Windows 上丢核心变量

白名单只有 POSIX 思路（`PATH/HOME/LANG/...`）。Windows 上子进程缺 `SystemRoot` 时，
`cmd.exe` 展不开 `%SystemRoot%\system32`，系统命令全部找不到；缺 `APPDATA`/`LOCALAPPDATA`
时 pip/pytest/git 读不到用户级配置；缺 `COMSPEC`/`PATHEXT` 时批处理与扩展名解析都不稳。
项目本身就跑在 Windows 上，这条是实际会踩的。

补进白名单：`SYSTEMROOT`、`SYSTEMDRIVE`、`WINDIR`、`COMSPEC`、`PATHEXT`、`PROGRAMDATA`、
`PROGRAMFILES`、`COMMONPROGRAMFILES`、`PROCESSOR_*`、`NUMBER_OF_PROCESSORS`、`APPDATA`、
`LOCALAPPDATA`、`USERPROFILE`、`HOMEDRIVE`、`HOMEPATH`。`_SECRET_MARKERS` 的剔除顺序不变，
新增用例验证 `AWS_ACCESS_KEY_ID`/`DATABASE_URL`/`SSH_PRIVATE_KEY_DATA`/`GITHUB_TOKEN` 仍被拦。

### T2 `Recorder` 向更高格式版本追加

`load_state` 有 `_check_version`，`Recorder.__init__` 没有。打开一个 v2 格式的记录文件时
不报错，直接追加 v1 行——文件里出现 `v ∈ {1, 99}`，之后 `load_state` 永远 `FormatError`。
本来只是"这个内核读不了"，被写成了"谁都读不了"。修法：`__init__` 里先 `_check_version(existing)`。

### T3 `read_file` 空段落分支

```python
total = sum(1 for _ in p.open("r", ...))     # 第二次全量扫；文件对象没关
```
20k 行文件从末尾读一次，实测 `ResourceWarning`。改成 `with` 一次读完。
同时删掉二进制分支里 `if size <= MAX_READ_FILE_BYTES else head` 的冗余判断
（上一行已经 return 了超限文件，这个条件恒真）。

### T4 两个 `build()` 绑同一 `artifacts_dir` 会互相覆盖

`state = {"seq": _next_seq(art)}` 是 build 时算一次的内存计数。两次 build 各从 1 起跑，
第二次写的 `0001-exec.txt` 覆盖第一次（实测只剩 1 个文件）。落地前探盘续号，成本一次 `exists()`。

### N1 `_track_repeat` docstring 残缺

```
         时窗口装不下第二次出现， 恒为 0
```
句子断了（应该是「窗口 = 1 时装不下第二次出现，恒为 0」）。代码行为是对的，只补文档。

### 其它 nit（未改，记录在案）

- `Result.cache_hit_rate` 注释说"只统计有用量测的**步**"，实现是 token 加权（`hit/(hit+miss)`）。
- `budget` 事件的 `step` 归属：压缩超支那次用的是下一步的 `step`，但该步模型还没发。
- `_iter_lines(p, start, limit)` 从大文件中间读时仍要顺序扫过前 `start` 行；流式、内存安全，
  但 20MB 文件深分页会慢。想快得上 `linecache` 或 `f.seek` 索引，收益不大。

---

## 4. 待决策（未改）

### D1 `resume` 后续跑，判据看不见上一段 run 的 flag

`run_tail` 的语义是「本次 run 新增」，`resume` 时从空开始。所以：

```
run1  steps=1  → 工具输出 flag{...}（历史里有，判据当时没命中就中断了）
run2  resume   → 模型说"已经拿到了"
判据看到 = [{"role":"assistant","content":"已经拿到了"}] → reason=answer
```

实测如此。中断续跑是长题的常态，"上一段已经拿到的 flag"不进判据等于每次续跑都要模型
再复述一遍。两个方案：

1. **`run_tail` 以历史为初始种子**（`resume` 时 `run_tail = deepcopy(msgs)`）。语义变成
   「跑到现在看到的全部」，`Task.success` 会开始看到 `system`/首条 `user`——如果 system
   prompt 里恰好有 `flag{` 字样，会误判成功。
2. **保持"本次新增"**，在 `resume` 文档里写明"续跑题必须让模型重新吐出证据"，driver 侧
   在续跑前自己判一次历史。

这属于对外契约变更（`Task.success` 的入参范围），留给下一版决定；本轮只在 CHANGELOG 里记下。

### D2 缺 usage 的估算在长上下文里系统性低估

`_estimate_step_cost` 用 `cost_so_far / (step - 1)`（历史均值）。上下文是单调变长的，
真实成本在涨，均值永远追不上——`meter_blind_ratio` 的止损因此偏晚。
更保守的做法是用**最近一步**的估算或按 prompt 字符数折算，但会牺牲稳定性（噪声大）。
当前实现不算错（方向保守、不会记 0），只是不够保守，先记下。

**附带一条**：`price_in/price_out` 都是 0（默认）时 `charge()` 恒 0，`Budget.cost` 完全
不起作用，`meter_blind_ratio` 也永远不触发（`cost > 0` 为假）。要么在 `Kernel` 里对
「设了 cost 预算但没设价格」告警一次，要么在文档里把这条写死。

---

## 5. 复核过、确认没问题的部分（下轮不用重复审）

- `check_rewrite` 四道闸：头部 2 单元保护、`_is_subsequence`（可跳删、不可改字节）、
  `keep_last_units` 对**保留段尾部**对齐、追加单元不得复用旧 id。`split` 从大到小尝试，
  先接受"最大保留"，语义正确。
- `verify_pairing`：多 tool / 乱序 / 引用不存在 id 都能报出来；压缩后必须先过它。
- `heal_orphan_tool_calls`：从后往前扫**每个** assistant（不是只补最后一个），
  同位置多哨兵靠 `(-pos, -order)` 排成原序；`_finish` 统一收口，所有退出路径都落盘。
- `checkpoint` + `_rebuild`：按 `seq > ckpt_seq` 过滤，`epoch` 从文件播种，跨 resume 单调；
  `done` 只在 `_finish` 写一次。
- `sanitize`：`reasoning` / `_usage` / 私有字段一律不进历史；`content=None` + `tool_calls`
  的 OpenAI 形状正确。
- `extract_usage`：`cache_hit > prompt` / `< 0` 一律 clamp 到 0 并记 `anomalies`
  （"拿错字段比没字段更贵"的判断是对的）。
- `files.resolve`：`resolve()` 之后再判 `workspace in p.parents`，符号链接逃逸拦得住；
  拒绝清单按**路径段**且大小写不敏感，`.env/creds.txt`、`.AWS/credentials` 都拦。
- `output.render`：头 6000 + 尾 2000 字符、二进制走 hexdump、超限自动落 artifact，
  且截断判定与重叠无关（字符数 > 8000 时才可能截断，`head`/`tail` 不会重叠）。
- 工具层威胁模型写得很清楚（`exec` = 宿主权限、不是沙箱），没有过度承诺。

---

## 6. 交付物

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v0.5.3\` | 原样保留，未动一行 |
| `D:\1\Cici-core-v0.5.4\` | 修好的版本（`__version__ = 0.5.4`，CHANGELOG 已加条目），**150 用例全绿** |
| `D:\1\Cici-core-v0.5.3-fix.patch` | `diff -ruN` 全量补丁（807 行，含两个新增测试文件），可逐条审阅 |
| `D:\1\Cici内核v0.5.3审核.md` | 本文件 |

验证命令：

```bash
cd /d/1/Cici-core-v0.5.4 && python3 -m unittest discover -s tests        # 150 tests OK
python3 -m cici.demo                                                   # 事件流 + JSONL 正常
python3 -m unittest tests.core.test_audit_v053 tests.tools.test_tools_audit_v053 -v
```

补丁涉及的文件：`cici/core/{kernel,llm,record}.py`、`cici/tools/{__init__,files,shell,output}.py`、
`cici/__init__.py`（版本号）、`CHANGELOG.md`，新增
`tests/core/test_audit_v053.py`、`tests/tools/test_tools_audit_v053.py`。
