"""artifact 落盘：超限输出写到文件，返回模型能读回的路径。

两条规则：
  - 序号落在磁盘上（两个 build() 绑同一个 artifacts_dir 也不覆盖）；
  - 工作区外说清楚「用 exec: cat 读」，不拼一个不可达的伪相对路径。
"""
from __future__ import annotations

import re
from pathlib import Path


def _next_seq(artifacts_dir: Path) -> int:
    """从已有 artifact 续号：同一个 workspace 第二次 build 不覆盖旧文件。"""
    best = 0
    if artifacts_dir.exists():
        for f in artifacts_dir.iterdir():
            m = re.match(r"^(\d+)-", f.name)
            if m:
                best = max(best, int(m.group(1)))
    return best + 1



class ArtifactSink:
    """一次 build 的落盘入口：`dump(label, body) -> 显示路径`。"""

    def __init__(self, artifacts_dir: Path, workspace: Path) -> None:
        self.art = artifacts_dir
        self.ws = workspace
        self.seq = _next_seq(artifacts_dir)

    def dump(self, label: str, body: bytes) -> str:
        """落盘并返回**相对 workspace 的显示路径**（绝对路径会泄漏主机目录结构）。"""
        self.art.mkdir(parents=True, exist_ok=True)
        # 序号在内存里，两个 build() 绑同一个 artifacts_dir 时会从同一个号起跑 →
        # 后写的覆盖先写的。落地前再探一次盘。
        n = self.seq
        p = self.art / f"{n:04d}-{label}.txt"
        while p.exists():
            n += 1
            p = self.art / f"{n:04d}-{label}.txt"
        self.seq = n + 1
        p.write_bytes(body)
        try:
            return str(p.relative_to(self.ws))
        except ValueError:
            # artifacts 在 workspace 外：read_file 拿不回，只能 exec cat。
            # 与其拼一个不可达的伪相对路径，不如说清楚怎么读。
            return f"{p}（工作区外，用 exec: cat 读取）"


__all__ = ["ArtifactSink"]
