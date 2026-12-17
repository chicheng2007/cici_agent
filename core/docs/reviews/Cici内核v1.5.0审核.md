# Cici v1.5.0：存储接口化 + SQLite

> 对象：`D:\1\Cici-core-v1.4.0`（248 用例）
> 之前 JSONL 是唯一实现，读端绑死 `load_state`。这轮把「会话怎么存」抽成协议，加一个 SQLite 实现，
> runtime 通过注入使用（**不 import storage 包**）。交付 `Cici-core-v1.5.0`，**258 用例全绿**。

---

## 1. 接口

`cici/storage/store.py`（叶子层，不依赖任何其它包）：

```python
class SessionStore(Protocol):
    def recorder(self, session_id, model=None): ...   # 满足内核 Recorder 契约
    def rows(self, session_id, since_seq=0) -> list[dict]: ...
    def messages(self, session_id) -> list[dict]: ...  # 从 checkpoint + 增量重建
    def meta(self, session_id) -> dict: ...
    def set_meta(self, session_id, meta) -> None: ...
    def sessions(self) -> list[dict]: ...              # 按 updated_at 倒序
    def close(self) -> None: ...
```

两种实现，同一套测试（`tests/test_storage.py` 参数化）：

- `JsonlStore(root)`：一个会话一个 `.jsonl` + `.meta.json`（默认，行为与 1.4.0 一致）；
- `SqliteStore(path)`：`events(session_id, seq)` 复合主键 + `sessions` 表，
  `rows(since_seq)` 走主键前缀索引；写入器 `SqliteRecorder` 实现内核的
  `append / checkpoint / seq / epoch / close`。

```python
from cici.storage.sqlite import SqliteStore
rt = Runtime(llm, store=SqliteStore("runs.db"))   # 默认 JsonlStore("runs/")
```

---

## 2. 顺带解决的一个结构问题

`Session` 以前多轮靠 `Kernel.resume(path)`——**内核必须能从文件读历史**，SQLite 就接不上。
现在 `Task` 多了一个字段：

```python
Task(instruction="", history=[...])      # 外部直接把历史交给内核；与 resume_from 二选一
```

`Kernel._initial_messages` 优先用 `task.history`（不碰文件），`resume_from` 保留给 CLI 场景。
`Session._loop` 统一走 `kernel.run(task)`，不再分叉。

---

## 3. 模块化

storage 现在是 7 个文件，每块一句话：

| 文件 | 行数 | 职责 |
|---|---|---|
| `store.py` | 38 | `SessionStore` 协议（唯一规格） |
| `jsonl.py` | 74 | JSONL 实现（默认） |
| `sqlite.py` | 139 | SQLite 门面（连接 / 建表 / 读写） |
| `sqlite_recorder.py` | 39 | SQLite 写入器（内核 `Recorder` 契约） |
| `record.py` | 219 | JSONL 写入器 |
| `journal.py` | 125 | 读取与重建（`_rebuild` 被两种实现共用） |

依赖仍在包内单向：`jsonl → journal + record`、`sqlite → journal + sqlite_recorder`；
`storage` 不依赖任何其它 cici 包（`test_layers.py` 断言）。`runtime` 从 `engine` 拿
`JsonlStore`（默认），不 import `cici.storage`。

---

## 4. 验证

| 检查 | 结果 |
|---|---|
| 单元测试 | **258 全绿**（内核 161、工具 63、运行时 19、架构 5、存储 10） |
| 两种 store 的契约 | 同一套 8 条断言 + 2 条 Runtime 集成（含重开恢复） |
| 架构测试 | 5 条通过（storage 仍是叶子，runtime 不碰 storage） |
| `python3 -m cici.demo` | 正常 |

---

## 5. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v1.5.0\` | `__version__ = 1.5.0`，258 用例全绿 |
| `D:\1\Cici-core-v1.5.0.patch` | `1.4.0 → 1.5.0`（970 行） |
| `D:\1\Cici-core-v1.4.0\` | 上一版，原样保留 |

```bash
cd D:/1/Cici-core-v1.5.0
python3 -m unittest discover -s tests     # 258 OK
python3 -m unittest tests.test_storage    # 两种实现同一套契约
```

下一步：`providers` 注册表 + 流式（`engine.ports` 加可选 `chat_stream`，`Kernel` 检测到就发
`assistant_delta` 事件）。
