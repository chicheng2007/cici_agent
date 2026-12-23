"""防打转守卫：L1 重复失败拦截 / L2 阶段复核 / L3 命令相似停滞。

三个小状态机不依赖 Kernel；内核持有它们并把事件/记录/配置传进来。
"""
from __future__ import annotations

import json
import re
import statistics
from collections import Counter, deque

#: 命令特征提取时忽略的高频词（Python 关键字、常用模块名之外的功能词）
SIG_STOP = {
    "import", "from", "print", "open", "read", "write", "file", "for", "while",
    "def", "return", "with", "as", "if", "else", "elif", "try", "except",
    "python", "python3", "bin", "usr", "echo", "cat", "the", "and", "not",
    "true", "false", "none", "self", "len", "str", "int", "bytes",
}


def call_sig(c: dict) -> tuple[str, str]:
    args = c.get("arguments")
    try:
        a = json.dumps(args or {}, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        a = str(args)
    return (str(c.get("name") or ""), a)


def looks_failed(c: dict, result: str) -> bool:
    """失败判定：参数错 / 工具抛异常 / 结果头 400 字内有 exit=N 且 N != 0。"""
    if c.get("parse_error"):
        return True
    if not isinstance(result, str):
        return False
    if result.startswith("工具执行失败:"):
        return True
    m = re.search(r"\bexit=(-?\d+)", result[:400])
    return bool(m and int(m.group(1)) != 0)


def cmd_signature(c: dict) -> set[str]:
    """命令的「特征词」集合：去掉数字、路径、变量名，只留关键词。

    misc9 的 20 步都是「python3 -c 里 from Crypto.Cipher import AES」的变体——
    参数 hash 全不同（脚本名 t.py → t19.py），但关键词高度重合。
    """
    args = c.get("arguments") or {}
    # 只认命令类参数；read_file 的 {"path": ...} 不算命令（否则会把文件读取当成"尝试"）
    cmd = args.get("command") or args.get("cmd") or args.get("script")
    if not isinstance(cmd, str) or not cmd.strip():
        return set()
    words = re.findall(r"[A-Za-z_][A-Za-z_0-9]{2,}", cmd)
    return {w.lower() for w in words if w.lower() not in SIG_STOP}


class RepeatGuard:
    """L1：相同工具+参数连续失败 N 次后硬拦截。"""

    def __init__(self, after: int = 3) -> None:
        self.after = max(0, int(after or 0))
        self.counts: dict[tuple[str, str], int] = {}

    def reset(self) -> None:
        self.counts.clear()

    def blocked(self, c: dict) -> str | None:
        if not self.after:
            return None
        n = self.counts.get(call_sig(c), 0)
        if n >= self.after:
            return (f"工具未执行：相同工具参数（{c.get('name')}）已连续失败 {n} 次。"
                    "不要原样重复；先检查环境/参数/前置条件，或改变假设后再试。")
        return None

    def note(self, c: dict, result: str) -> None:
        if not self.after:
            return
        k = call_sig(c)
        if looks_failed(c, result):
            self.counts[k] = self.counts.get(k, 0) + 1
        else:
            self.counts.pop(k, None)      # 成功一次就清零


class StageReview:
    """L2：每 N 次工具结果做一次阶段复核；返回提示文本，消息与 record 由内核做。"""

    def __init__(self, every: int = 8) -> None:
        self.every = max(0, int(every or 0))
        self.window: deque = deque(maxlen=self.every or 1)
        self.tool_results = 0
        self.last_review_at = 0

    def reset(self) -> None:
        self.window.clear()
        self.tool_results = 0
        self.last_review_at = 0

    def note(self, c: dict, result: str) -> None:
        if not self.every:
            return
        self.tool_results += 1
        self.window.append((call_sig(c), looks_failed(c, result)))

    def review(self, step: int) -> str | None:
        if not self.every or len(self.window) < self.every:
            return None
        if self.tool_results - self.last_review_at < self.every:
            return None
        self.last_review_at = self.tool_results
        keys = [k for k, _ in self.window]
        dup = max(Counter(keys).values(), default=0)
        fails = sum(1 for _, failed in self.window if failed)
        if dup < 3 and fails < 4:
            return None
        return (
            f"【阶段复核】最近 {len(self.window)} 次工具调用："
            f"重复 {dup}、失败 {fails}。先用一句话写清「当前假设 / 已排除 / "
            "下一步最小验证动作」，再继续。"
        )


class Stagnation:
    """L3 / 重复观测：命令特征相似度 + 同命令同结果重复计数 + escape 用的 streak。"""

    def __init__(self, *, window: int = 0, threshold: int = 0,
                 similarity: float = 0.3) -> None:
        self.window = max(0, int(window or 0))
        self.threshold = max(0, int(threshold or 0))
        self.similarity = similarity
        self.recent: deque[str] = deque(maxlen=max(1, self.window))
        self.recent_sigs: list[set[str]] = []
        self.streak = 0
        self.last_tool = ""

    def repeat_count(self, c: dict, result: str) -> int:
        """原地打转的观测：最近 stagnation_window 次里，同工具+同参数+同结果出现几次。

        `stagnation_window < 2` 时窗口装不下第二次出现，repeat_count 恒为 0
        —— 等价于关闭该观测，不报错。想真看到重复，至少设 3。
        """
        if not self.window:
            return 0
        key = f"{c['name']}:{hash(json.dumps(c.get('arguments'), sort_keys=True, ensure_ascii=False))}:{hash(result)}"
        self.recent.append(key)
        n = sum(1 for k in self.recent if k == key)
        return n if n >= 2 else 0

    def note(self, c: dict, step: int, *, sig_fn=cmd_signature,
             escape_enabled: bool = False, emit=None, record=None) -> int:
        """维护「命令特征连续相似」的步数，必要时 emit stagnation 事件。

        `streak` 无论开关都会更新（escape 钩子要用），
        `threshold` 只控制是否 emit 事件。
        """
        emit = emit or (lambda *a, **k: None)
        record = record or (lambda *a, **k: None)
        if not self.threshold and not escape_enabled:
            return 0
        self.last_tool = str(c.get("name") or "")
        sig = sig_fn(c)
        if not sig:
            self.recent_sigs.clear()
            self.streak = 0
            return 0
        self.recent_sigs.append(sig)
        keep = max(self.threshold or 0, 6)
        self.recent_sigs = self.recent_sigs[-keep:]
        if len(self.recent_sigs) < 2:
            self.streak = 1
            return 0
        sims = []
        for a, b in zip(self.recent_sigs, self.recent_sigs[1:]):
            union = len(a | b) or 1
            sims.append(len(a & b) / union)
        if statistics.median(sims) >= self.similarity:
            self.streak += 1
        else:
            self.streak = 1
        if self.threshold and self.streak >= self.threshold:
            emit("stagnation", step, streak=self.streak)
            record("stagnation", step, {"streak": self.streak})
            return self.streak
        return 0
