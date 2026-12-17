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

模型通过两个工具用它：

    list_skills()        -> 名字 + when + tags（不返回正文，省 token）
    use_skill(name)      -> 正文（注入上下文一次）

设计取舍：

- **不自动注入**。技能是"模型自己判断用不用"的，而不是每次都塞进 prompt——
  否则 20 个技能会把上下文吃光（misc5–8 的 hint 实验已经证明：静态给方向没有收益）。
- **正文只在调用时进上下文**，且用 `use_skill` 的返回值带进去，天然留在历史里。
- 技能目录可以是引擎根下的 `skills/`，也可以由 `--skills-dir` 指定。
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


def load_skills(root: Path | str | None) -> list[Skill]:
    """扫描目录下的 *.md，按名字排序。目录不存在就返回空。"""
    if not root:
        return []
    d = Path(root)
    if not d.is_dir():
        return []
    out: list[Skill] = []
    for f in sorted(d.glob("*.md")):
        s = load_skill_file(f)
        if s:
            out.append(s)
    out.sort(key=lambda s: s.name)
    return out


class SkillBook:
    """技能集合 + 两个工具的实现。"""

    def __init__(self, skills: list[Skill]):
        self.skills = {s.name: s for s in skills}

    def __bool__(self) -> bool:
        return bool(self.skills)

    def __len__(self) -> int:
        return len(self.skills)

    def listing(self) -> str:
        """只给名字/场景/标签——绝不给正文。"""
        if not self.skills:
            return "（没有可用的技能）"
        lines = [f"共 {len(self.skills)} 个技能（用 use_skill(name) 取正文）："]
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


#: 两个工具的 schema（由 tools.build 挂上）
SKILL_SPECS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "list_skills",
            "description": "列出可用的技能（只给名字和适用场景，不含正文）。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "use_skill",
            "description": (
                "取一个技能的完整步骤。先 list_skills 看有哪些，"
                "只在当前任务确实匹配它的 when 时调用。"
            ),
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string", "description": "技能名"}},
                "required": ["name"],
            },
        },
    },
]
