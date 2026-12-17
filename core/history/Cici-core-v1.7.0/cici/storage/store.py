"""会话存储接口。

runtime 只认这几个方法，具体实现可换（`JsonlStore` / `SqliteStore`）。
放在 storage 层、不依赖任何其它包——它是叶子。

    store = SqliteStore("runs.db")
    rt = Runtime(llm, store=store)          # runtime 拿到的就是鸭子类型，不 import storage

`recorder(session_id, model)` 返回的对象要满足内核的 `Recorder` 契约：
`append(kind, step, data)` / `checkpoint(msgs, step, run_tail=None)` / `seq` / `epoch` / `close()`。
"""
from __future__ import annotations

from typing import Protocol


class SessionStore(Protocol):
    #: 给内核用的写入器（每个会话一个）
    def recorder(self, session_id: str, model: str | None = None): ...

    #: 记录行（按 seq 升序），`since_seq` 之后
    def rows(self, session_id: str, since_seq: int = 0) -> list[dict]: ...

    #: 重建后的消息历史
    def messages(self, session_id: str) -> list[dict]: ...

    #: 会话元数据（标题 / 轮数 / 时间 / 状态）
    def meta(self, session_id: str) -> dict: ...

    def set_meta(self, session_id: str, meta: dict) -> None: ...

    #: 全部会话（按 updated_at 倒序）
    def sessions(self) -> list[dict]: ...

    def close(self) -> None: ...


__all__ = ["SessionStore"]
