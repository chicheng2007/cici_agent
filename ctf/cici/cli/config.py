"""challenge.yaml 的解析与校验。

字段见 docs/observation-guides/challenge-design.md；`expect` 必填——
宽松正则只在显式 `--allow-loose` 时允许，因为 workspace 里任何文件都可能含 flag 格式串。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


class ConfigError(ValueError):
    pass


@dataclass
class BudgetCfg:
    steps: int | None = None
    cost: float | None = None
    seconds: float | None = None
    tokens: int | None = None


@dataclass
class Challenge:
    path: Path
    name: str
    expect: str
    #: expect 的 sha256（题目文件只存哈希时用）
    expect_sha256: str = ""
    #: 明文 flag（只用于运行时注入 CICI_FLAG 环境变量；不进 workspace、不用于判据）
    flag: str = ""
    title: str = ""
    description: str = ""
    kp_resistant: bool = False
    hints: dict[str, str | None] = field(default_factory=lambda: {"A": None})
    budget: BudgetCfg = field(default_factory=BudgetCfg)
    models: list[str] = field(default_factory=lambda: ["deepseek-flash"])
    #: 模型可主动索取的分步提示（scope -> 文本）；空 = 不提供 get_hint 工具
    hint_library: dict[str, str] = field(default_factory=dict)
    hint_budget: int = 2
    #: 脱困：步数超阈值 / 无进展时注入的一段提示（空 = 不启用）
    escape_hint: str = ""
    #: 脱困时一并拼进提示的技能名（只允许小技能 ≤2KB；空 = 不拼）
    escape_skill: str = ""
    escape_after: int = 14
    #: 停滞判定：连续多少步命令特征相似（0 = 关闭；运行时 --stagnation 可覆盖）
    stagnation_threshold: int = 0
    #: 原地打转观测窗口（同命令同结果重复计数；<=1 等于关闭）
    stagnation_window: int = 0
    #: 题目级思考长度提示（yaml 给了才追加为 <rules> 最后一条；空 = 不改默认提示）
    thinking_hint: str = ""
    #: L1：相同工具参数连续失败 N 次后硬拦截（默认 3；0 = 关闭）
    repeat_block_after: int = 3
    #: 预算耗尽收尾：给模型一次不带工具的纯文本收尾机会（默认开）
    budget_wrapup: bool = True
    #: 是否需要 PTY 会话工具（pwn 交互题）
    pty: bool = False
    #: 按题型启用的可选工具（challenge.yaml 的 tools:）：py / elf_evidence / pty / skills / hint / mcp
    #: 基础四个（exec/read_file/write_file/list_dir）永远挂；这里没写就只挂基础四个
    tools: list[str] = field(default_factory=list)
    #: 不复制进 workspace 的文件（如 pwn 题的 flag.txt：复制进去就能直接 cat）
    secret_files: list[str] = field(default_factory=list)
    #: int（全局）或 dict（按 hint 档分：A 要 5、C 只要 2）
    repeats: int | dict[str, int] = 1

    @property
    def workspace(self) -> Path:
        return self.path

    def repeats_for(self, hint: str) -> int:
        """按 hint 档取重复次数。开放探索（A）方差大、需要更多样本。"""
        if isinstance(self.repeats, dict):
            return int(self.repeats.get(hint) or self.repeats.get("default") or 1)
        return max(int(self.repeats), 1)


def _as_str_list(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [x.strip() for x in v.replace(",", " ").split() if x.strip()]
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    raise ConfigError(f"models 应为字符串或列表，收到 {type(v).__name__}")


def load(path: str | Path) -> Challenge:
    p = Path(path)
    if p.is_dir():
        p = p / "challenge.yaml"
    if not p.exists():
        raise ConfigError(f"找不到 {p}（需要 challenge.yaml）")

    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"{p} 解析失败: {e}") from e
    if not isinstance(raw, dict):
        raise ConfigError(f"{p} 顶层必须是映射")

    name = str(raw.get("name") or p.parent.name)
    expect = str(raw.get("expect") or "").strip()
    expect_sha256 = str(raw.get("expect_sha256") or "").strip().lower()
    flag = str(raw.get("flag") or "").strip()

    hints_raw = raw.get("hints", raw.get("hint"))
    hints: dict[str, str | None]
    if hints_raw is None:
        hints = {"A": None}
    elif isinstance(hints_raw, str):
        hints = {"C": hints_raw}
    elif isinstance(hints_raw, dict):
        hints = {str(k): (None if v is None else str(v)) for k, v in hints_raw.items()}
    else:
        raise ConfigError("hints 应为映射（A/B/C -> 文本）")

    b = raw.get("budget") or {}
    if not isinstance(b, dict):
        raise ConfigError("budget 应为映射")
    steps_cfg = int(b["steps"]) if b.get("steps") else None
    if steps_cfg is not None and steps_cfg <= 0:
        steps_cfg = None
    budget = BudgetCfg(
        steps=steps_cfg,
        cost=float(b["cost"]) if b.get("cost") else None,
        seconds=float(b["seconds"]) if b.get("seconds") else None,
        tokens=int(b["tokens"]) if b.get("tokens") else None,
    )

    models = _as_str_list(raw.get("models")) or ["deepseek-flash"]

    lib_raw = raw.get("hint_library") or {}
    if not isinstance(lib_raw, dict):
        raise ConfigError("hint_library 应为映射（scope -> 文本）")
    hint_library = {str(k): str(v) for k, v in lib_raw.items()}

    repeats_raw = raw.get("repeats", 1)
    if isinstance(repeats_raw, dict):
        repeats: int | dict[str, int] = {str(k).upper(): int(v) for k, v in repeats_raw.items()}
    else:
        repeats = max(int(repeats_raw or 1), 1)

    tools = _as_str_list(raw.get("tools"))
    pty_flag = bool(raw.get("pty") or False)
    if pty_flag and "pty" not in tools:   # 旧写法 pty: true == tools 里带 pty
        tools.append("pty")
    rb_raw = raw.get("repeat_block_after")
    repeat_block_after = 3 if rb_raw is None else max(int(rb_raw), 0)

    return Challenge(
        path=p.parent,
        name=name,
        expect=expect,
        expect_sha256=expect_sha256,
        flag=flag,
        title=str(raw.get("title") or ""),
        description=str(raw.get("description") or ""),
        kp_resistant=bool(raw.get("kp_resistant", False)),
        hints=hints,
        budget=budget,
        models=models,
        hint_library=hint_library,
        hint_budget=int(raw.get("hint_budget", 2) or 2),
        escape_hint=str(raw.get("escape_hint") or ""),
        escape_skill=str(raw.get("escape_skill") or "").strip(),
        escape_after=int(raw.get("escape_after", 14) or 14),
        stagnation_threshold=int(raw.get("stagnation_threshold", 0) or 0),
        stagnation_window=int(raw.get("stagnation_window", 0) or 0),
        thinking_hint=str(raw.get("thinking_hint") or "").strip(),
        repeat_block_after=repeat_block_after,
        budget_wrapup=bool(raw.get("budget_wrapup", True)),
        pty=pty_flag,
        tools=tools,
        secret_files=[str(x) for x in (raw.get("secret_files") or [])],
        repeats=repeats,
    )


def validate(c: Challenge, *, allow_loose: bool = False) -> None:
    if not c.expect and not c.expect_sha256 and not allow_loose:
        raise ConfigError(
            f"{c.path} 缺 expect：判据必须是精确串（workspace 里任何文件都可能含 flag 格式串）。"
            f"确实要宽松正则请加 --allow-loose"
        )
    if not (c.path / "README.md").exists():
        # 不阻断，只提示——题面可以从别处来
        pass
    if not c.models:
        raise ConfigError(f"{c.path} 没指定 models")
