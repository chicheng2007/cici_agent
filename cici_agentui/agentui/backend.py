"""Backend 抽象接口 —— TUI 核心只依赖这里。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable

# 规范化事件回调（protocol.normalize_line 的输出）。
# 可能在后台线程被调用；UI 层负责切回主线程（见 app.BackendMsg）。
EventHandler = Callable[[dict], None]


class Backend(ABC):
    """通用后端接口。实现只负责把后端输出翻译成规范化事件。"""

    label: str = "backend"

    @abstractmethod
    def start(self, on_event: EventHandler) -> None:
        """启动后端并注册事件回调。启动失败可抛异常。"""

    @abstractmethod
    def send(self, text: str) -> None:
        """发送一条用户消息。"""

    @abstractmethod
    def cancel(self) -> None:
        """请求取消当前回合（尽力而为，不强制杀进程）。"""

    def set_budget(self, steps=None, cost=None, seconds=None) -> None:
        """请求后端调整运行时预算（尽力而为；默认 no-op，支持的后端覆盖）。"""

    def set_multi(self, n: int) -> None:
        """请求后端设多 solver 并行数（0/1 关；默认 no-op，支持的后端覆盖）。"""

    def set_model(self, name: str) -> None:
        """请求后端切换当前会话模型（默认 no-op，支持的后端覆盖）。"""

    def reload_model(self) -> None:
        """请求后端重读 .env 后重建当前模型的 LLM（默认 no-op，支持的后端覆盖）。"""

    def resume(self, tag: str) -> None:
        """请求后端切到已有 run 续跑（runs/<tag>；默认 no-op，支持的后端覆盖）。"""

    def set_setting(self, key: str, value: bool) -> None:
        """请求后端改一个 TUI 设置（如 self_tools；默认 no-op，支持的后端覆盖）。"""

    def set_tools(self, names: list[str]) -> None:
        """请求后端替换当前工具集（默认 no-op，支持的后端覆盖）。"""

    def query_mcp(self) -> None:
        """查询后端 MCP 状态（结果经 status 事件回来；默认 no-op，支持的后端覆盖）。"""

    def team_spawn(self, role: str, task: str) -> None:
        """派一个队友（默认 no-op，支持的后端覆盖）。"""

    def team_status(self) -> None:
        """查询团队状态（默认 no-op）。"""

    def team_off(self) -> None:
        """软停所有在跑队友（默认 no-op）。"""

    def set_ctf(self, on: bool) -> None:
        """切换 CTF 模式（CTF 提示词 + 工具集；默认 no-op，支持的后端覆盖）。"""

    def team_mode(self, on: bool) -> None:
        """进入/退出团队群聊模式（默认 no-op）。"""

    def team_cancel(self) -> None:
        """软停所有在跑队友（团队模式保持；默认 no-op）。"""

    @abstractmethod
    def shutdown(self) -> None:
        """干净关闭后端，不应长时间阻塞。"""
