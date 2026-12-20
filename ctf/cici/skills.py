"""技能（skills）：可复用的解题套路 / 工作流。

一个技能就是一份 Markdown，带极简 frontmatter：

    ---
    name: reverse-lite
    when: 拿到 stripped ELF，需要反汇编
    tags: 逆向, elf
    ---
    1. `objdump -d -M intel <bin> | head -200`
    2. `.rodata` 里找常量表
    3. 反算

模型通过一个 `skill` 工具用它（不带 name 列目录，带 name 取正文）：

    skill()              -> 名字 + when + tags（不返回正文，省 token）
    skill(name)          -> 正文（注入上下文一次）

设计取舍：

- **不自动注入**。技能是"模型自己判断用不用"的，而不是每次都塞进 prompt——
  否则 20 个技能会把上下文吃光（misc5–8 的 hint 实验已经证明：静态给方向没有收益）。
- **正文只在调用时进上下文**，且用 `skill(name)` 的返回值带进去，天然留在历史里。
- 技能目录可以是引擎根下的 `skills/`，也可以由 `--skills-dir` 指定；`load_skills(dirs)` 支持多目录，
  后加载的目录同名覆盖先加载的（如 `[内置 skills/, ~/.cici/skills/]` → 用户技能优先）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

#: 单份技能正文最多这么大（防止有人把整本书塞进来）
MAX_BODY = 32 * 1024

_FRONT = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.S)


@dataclass
class Skill:
    name: str
    when: str = ""
    tags: list[str] = field(default_factory=list)
    body: str = ""
    path: Path | None = None

    def summary(self) -> str:
        bits = [self.name]
        if self.when:
            bits.append(f"— {self.when}")
        if self.tags:
            bits.append(f"[{', '.join(self.tags)}]")
        return " ".join(bits)


def _parse_front(text: str) -> tuple[dict[str, str], str]:
    """解析极简 frontmatter：只认 `key: value` 单行，不引 YAML（少一个依赖点）。"""
    m = _FRONT.match(text)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip().lower()] = v.strip()
    return meta, m.group(2)


def load_skill_file(path: Path) -> Skill | None:
    """读一份技能。坏文件返回 None（不打断整次加载）。"""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    meta, body = _parse_front(text)
    if not body.strip():
        return None

    tags = [t.strip() for t in re.split(r"[,，]", meta.get("tags", "")) if t.strip()]
    name = meta.get("name") or path.stem
    return Skill(
        name=name,
        when=meta.get("when", ""),
        tags=tags,
        body=body.strip()[:MAX_BODY],
        path=path,
    )


def _as_dirs(root) -> list[Path]:
    if not root:
        return []
    if isinstance(root, (str, Path)):
        return [Path(root)]
    try:
        return [Path(d) for d in root if d]
    except TypeError:
        return []


def load_skills(root: Path | str | None) -> list[Skill]:
    """扫描一个或多个目录下的 *.md，按名字排序；目录不存在就跳过。

    多目录时按传入顺序加载，后面的同名技能覆盖前面的（调用方传 [内置, 用户] 即用户优先）。
    """
    merged: dict[str, Skill] = {}
    for d in _as_dirs(root):
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.md")):
            s = load_skill_file(f)
            if s:
                merged[s.name] = s
    return sorted(merged.values(), key=lambda s: s.name)


def load_all_skills(dirs) -> list[Skill]:
    """load_skills 的多目录别名（语义同：后加载的目录同名覆盖前面的）。"""
    return load_skills(dirs)


class SkillBook:
    """技能集合 + 两个工具的实现。"""

    def __init__(self, skills: list[Skill], dirs: list[Path | str] | None = None):
        self.skills = {s.name: s for s in skills}
        #: 记住加载目录：reload() 重新 load_skills(self.dirs)（用户目录优先的 dirs 顺序由调用方给）
        self.dirs: list[Path] = [Path(d) for d in (dirs or [])]

    def reload(self) -> None:
        """重新加载 self.dirs（agent 刚写的 skill 下一次调用就能看到）。"""
        if self.dirs:
            self.skills = {s.name: s for s in load_skills(self.dirs)}

    def __bool__(self) -> bool:
        return bool(self.skills)

    def __len__(self) -> int:
        return len(self.skills)

    def listing(self) -> str:
        """只给名字/场景/标签——绝不给正文。"""
        if not self.skills:
            return "（没有可用的技能）"
        lines = [f"共 {len(self.skills)} 个技能（用 skill(name) 取正文）："]
        for s in self.skills.values():
            lines.append(f"- {s.summary()}")
        return "\n".join(lines)

    def get(self, name: str) -> str:
        s = self.skills.get(name)
        if s is None:
            avail = ", ".join(self.skills) or "无"
            return f"没有这个技能：{name}。可用的有：{avail}"
        head = f"# 技能：{s.name}"
        if s.when:
            head += f"\n适用场景：{s.when}"
        return f"{head}\n\n{s.body}"


