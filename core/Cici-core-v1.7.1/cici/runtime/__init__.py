"""运行时：会话与调度。

    rt = Runtime(llm, root="runs")
    s = rt.create()
    s.send("帮我看看工作区")
    for ev in s.events():
        ...
    s.cancel() / s.approve(call_id, True)

不做的事：HTTP/WS（前端自己接）、多 agent 编排、权限沙箱。
"""
from .policy import ApprovalPolicy
from .runtime import Runtime
from .session import Session

__all__ = ["Runtime", "Session", "ApprovalPolicy"]
