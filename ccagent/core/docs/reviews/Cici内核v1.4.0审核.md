# Cici v1.4.0：会话元数据 + 事件回放（先测后写，runtime 内部也拆开）

> 对象：`D:\1\Cici-core-v1.3.1`（239 用例）
> 顺序按要求：**先写测试（9 条，全红）→ 实现 → 全绿**。顺带把 `runtime` 内部按职责拆成
> 5 个文件（和 engine 一样的做法）。交付 `Cici-core-v1.4.0`，**248 用例全绿**。

---

## 1. 先写的测试

`tests/test_runtime_meta.py`（9 条，实现前全部红）：

| 组 | 断言 |
|---|---|
| Meta | 字段齐全（`id/title/created_at/updated_at/rounds/last_message/status`）、标题取首条消息截 40 字、第二轮更新 rounds 与 last_message、换一个 `Runtime` 后 `info()` 仍能读到 |
| Replay | `events(since_seq=0)` 返回记录帧（`message` / `done→result`）、`since_seq=last` 只给增量、空闲时回放完**不阻塞** |
| Info | `Runtime.info()` 列会话带元数据并按 `updated_at` 倒序、坏 `meta.json` 不让列表炸掉 |

跑第一遍是 9 个 `TypeError`（`events()` 还不收 `since_seq`），然后才动手。

---

## 2. 新增的两件事

### 会话元数据

`<id>.meta.json`，只存列表页要的东西：

```json
{"id":"m1","title":"找出 flag","created_at":1764…,"updated_at":1764…,
 "rounds":2,"last_message":"再看看 .env","status":"idle"}
```

读不到 / 坏了返回默认值——元数据坏了不能让会话打不开（`test_info_ignores_junk_meta` 钉住）。

### 事件回放

两种帧，都带 `seq`：

- **实时帧**：内核事件（`assistant` / `tool_start` / `budget` / ...）+ `approval_request` + `result`；
- **回放帧**：JSONL 记录行（`message` / `compacted` / `retry` / ...），`done` 转 `result`，`checkpoint` 跳过。

`events()` 不传参数 = 只订阅实时（原行为）；传 `since_seq`（含 0）= 先回放 `seq > n`，
如果还有轮次在跑就接实时，否则回放完直接返回。断线重连就是：

```python
for ev in s.events(since_seq=last_seen_seq):
    push(ev)
```

---

## 3. runtime 内部也拆开

| 文件 | 行数 | 职责 |
|---|---|---|
| `session.py` | 208 | 生命周期：`send` / `events` / `cancel` / `approve` / `wait` / `close` / `history` |
| `runtime.py` | 147 | 会话目录：`create` / `get` / `list` / `info` / `close` |
| `approval.py` | 67 | 审批通道：发 `approval_request`、等裁决、超时拒绝、取消时批量释放 |
| `meta.py` | 62 | 元数据读写、标题截断、轮数统计 |
| `replay.py` | 37 | JSONL 记录行 → 前端帧 |

依赖同样是单向的：`session → meta / replay / approval`，`runtime → session`。
`tests/test_layers.py` 的包级断言不受影响（包内互相 import 不算跨层）。

---

## 4. 验证

| 检查 | 结果 |
|---|---|
| 单元测试 | **248 全绿**（内核 161、工具 63、运行时 19、架构 5） |
| 架构测试 | 5 条通过（包级依赖仍只指向下一层） |
| `python3 -m cici.demo` | 正常 |

---

## 5. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v1.4.0\` | `__version__ = 1.4.0`，248 用例全绿 |
| `D:\1\Cici-core-v1.4.0.patch` | `1.3.1 → 1.4.0`（700 行） |
| `D:\1\Cici-core-v1.3.1\` | 上一版，原样保留 |

```bash
cd D:/1/Cici-core-v1.4.0
python3 -m unittest discover -s tests     # 248 OK
python3 -m unittest tests.test_layers     # 分层契约
```

下一步（之前排的）：`storage` 接口化 + SQLite（多会话查询/分页），然后 `providers` 注册表与流式。
