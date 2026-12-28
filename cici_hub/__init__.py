"""cici_hub —— Cici 控制面（本地 daemon）。

职责：登记 / 启停被管理的 agent 会话子进程（ctf bridge / cici_lite --jsonl）、SSE 事件总线、
批量任务队列（jobs）、只读扫描所有 Cici 产物、聚合统计、治理（并发上限 / 空闲回收 / 超时）与通知。
表现层由 cici_agentui（--adapter hub）复用。
"""
__version__ = "0.3.1"
