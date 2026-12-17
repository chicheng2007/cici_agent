"""JSONL 存储：一个会话一个 `.jsonl`，一个 `.meta.json`。

现有行为（也是默认实现）：内核的 `Recorder` 直接写文件，读回用 `journal` 的重建逻辑。
"""
from __future__ import annotations

import json
from pathlib import Path

from .journal import load_state, read_events
from .record import Recorder


class JsonlStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # ---------- 路径
    def _jsonl(self, session_id: str) -> Path:
        return self.root / f"{session_id}.jsonl"

    def _meta(self, session_id: str) -> Path:
        return self.root / f"{session_id}.meta.json"

    # ---------- SessionStore
    def recorder(self, session_id: str, model: str | None = None):
        return Recorder(self._jsonl(session_id), model=model)

    def rows(self, session_id: str, since_seq: int = 0) -> list[dict]:
        return [r for r in read_events(self._jsonl(session_id))
                if int(r.get("seq") or 0) > since_seq]

    def messages(self, session_id: str) -> list[dict]:
        try:
            return load_state(self._jsonl(session_id))["messages"]
        except Exception:
            return []

    def meta(self, session_id: str) -> dict:
        try:
            data = json.loads(self._meta(session_id).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def set_meta(self, session_id: str, meta: dict) -> None:
        try:
            self._meta(session_id).write_text(json.dumps(meta, ensure_ascii=False),
                                              encoding="utf-8")
        except OSError:
            pass

    def sessions(self) -> list[dict]:
        out: list[dict] = []
        # 会话存在的标志：有 jsonl 或 有 meta（先 set_meta 再写事件也算）
        ids = {p.stem for p in self.root.glob("*.jsonl")}
        ids |= {p.name[: -len(".meta.json")] for p in self.root.glob("*.meta.json")}
        for sid in ids:
            m = self.meta(sid)
            out.append({"id": sid,
                        "title": m.get("title", ""),
                        "rounds": m.get("rounds", 0),
                        "last_message": m.get("last_message", ""),
                        "updated_at": m.get("updated_at", 0.0),
                        "status": m.get("status", "idle")})
        out.sort(key=lambda x: x.get("updated_at") or 0, reverse=True)
        return out

    def close(self) -> None:
        pass


__all__ = ["JsonlStore"]
