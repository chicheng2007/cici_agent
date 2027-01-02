"""通用事件协议 —— TUI 与后端之间的唯一契约。

核心只渲染"规范化事件"，不知道任何具体后端的业务协议；
后端输出 → 规范化事件 的翻译由适配器层（adapters/）完成。

输出方向（后端 → TUI，stdout，每行一个 JSON 对象）：
  ready      后端就绪          data: {"label": str, "workspace": str, "engine": str, "engine_version": str, "settings": {str: bool}, "tools": [str], "model": str, "endpoint": str?, "endpoint_label": str?, "models": [model_catalog]}（均可选；engine/engine_version 任何后端可发，TUI 显示在顶栏；models 是 /model 菜单的数据源）
  model_changed 模型已切换    data: {"model": str, "endpoint": str?, "endpoint_label": str?, "provider": str}（后端**校验通过后**才发；TUI 收到才更新当前模型显示，不自己写 .env）
  assistant  助手文本分片      data: {"text": str, "speaker": str?}   —— speaker 为群聊队友（如 recon#0），无则主 agent 流式回复
  tool       工具调用          data: {"name": str, "brief": str, "speaker": str?}
  status     状态/信息行       data: {"text": str}
  ask        后端询问用户      data: {"text": str, "usage": {…}?}（usage 可选：本回合 tokens 汇总）
  done       本回合结束        data: {"reason": str, "usage": {…}?}（usage 可选：prompt_tokens / completion_tokens 等）
  error      错误              data: {"text": str}
  tools      当前工具集        data: {"tools": [str]}（bridge 发出，TUI 落盘给下个会话）
  user_input 插话已插入对话    data: {"text": str}（内核 _drain_inbox 收进 inbox 后发出）
  log        原始日志          data: {"text": str}

输入方向（TUI → 后端，stdin，每行一个 JSON 对象）：
  {"type": "user", "text": "..."}   用户消息
  {"type": "cancel"}                请求取消当前回合（如何中断由后端决定）
  {"type": "budget", "steps": 60}   运行时改预算（steps/cost/seconds 任选；0/null = 不限）
  {"type": "multi", "n": 3}         设多 solver 并行（N>=2 启用；0/1 关，默认关）
  {"type": "model", "name": "qwen4-max"} 切换本会话模型（运行中生效）
  {"type": "reload_model"}          重读 .env 后重建当前模型的 LLM（/login 删端点后用）
  {"type": "mcp"}                   查询 MCP 状态（bridge 回一条 status）
  {"type": "resume", "tag": "<tag>"} 续跑已有 run（tag 是 ctf/runs/ 下的目录名，不带路径）
  {"type": "setting", "key": "self_tools", "on": true}  开关 TUI 设置（Agent 自己改工具）
  {"type": "tools", "list": ["py", "disasm"]}           替换当前工具集
  {"type": "team", "action": "spawn", "role": "recon", "task": "…"}  派队友（保留兼容；TUI 已改由主 agent 自己分派）
  {"type": "team", "action": "on" | "off"}  进入 / 退出团队模式（主 agent 自己用 team_spawn 分派）
  {"type": "team", "action": "status"}  查询团队状态（bridge 回一条 status）
  {"type": "team", "action": "cancel"}  软停所有在跑队友（团队模式保持）
  {"type": "shutdown"}              干净退出

兼容性：事件类型键可用 kind / type / event 之一；负载放 data 里或与类型键平级。
无法识别的行一律降级为 log，不丢信息。
"""
from __future__ import annotations

import json
from typing import Optional

PROTOCOL_VERSION = "1"

READY = "ready"
ASSISTANT = "assistant"
TOOL = "tool"
STATUS = "status"
ASK = "ask"
DONE = "done"
ERROR = "error"
LOG = "log"
TOOLS = "tools"
USER_INPUT = "user_input"
MODEL_CHANGED = "model_changed"

KINDS = (READY, ASSISTANT, TOOL, STATUS, ASK, DONE, ERROR, TOOLS, USER_INPUT, LOG, MODEL_CHANGED)

# 常见别名只翻译"键名"，不翻译业务语义；未命中则原样透传，仍不认识则降级 log。
_KIND_ALIASES = {
    "message": ASSISTANT, "text": ASSISTANT, "delta": ASSISTANT, "chunk": ASSISTANT,
    "output": ASSISTANT, "token": ASSISTANT,
    "tool_start": TOOL, "tool_call": TOOL, "tool_use": TOOL, "tool_result": TOOL,
    "thinking": STATUS, "info": STATUS, "notice": STATUS, "progress": STATUS,
    "question": ASK, "awaiting_input": ASK, "input_required": ASK,
    "finished": DONE, "end": DONE, "complete": DONE, "turn_end": DONE,
    "fatal": ERROR, "exception": ERROR, "fail": ERROR,
    "debug": LOG, "stderr": LOG, "stdout": LOG, "trace": LOG,
}


def normalize_line(line: str) -> Optional[dict]:
    """规范化事件；空行跳过，无法识别的行降级为 log。"""
    return parse_event(line)[1]


def parse_event(line: str) -> tuple[str, Optional[dict]]:
    """一次 JSON 解码同时返回原始类型和规范化事件，供适配器区分别名。"""
    line = line.strip()
    if not line:
        return "", None
    try:
        obj = json.loads(line)
    except ValueError:
        return "", {"kind": LOG, "data": {"text": line[:400]}}
    if not isinstance(obj, dict):
        return "", {"kind": LOG, "data": {"text": str(obj)[:400]}}
    raw = str(obj.get("kind") or obj.get("type") or obj.get("event") or "").strip().lower()
    kind = _KIND_ALIASES.get(raw, raw)
    data = obj.get("data")
    if not isinstance(data, dict):
        data = {k: v for k, v in obj.items() if k not in ("kind", "type", "event", "data")}
    return raw, {"kind": kind if kind in KINDS else LOG, "data": data}


# ---------- 输入方向编码 ----------

def encode_user(text: str) -> str:
    return json.dumps({"type": "user", "text": text}, ensure_ascii=False) + "\n"


def encode_cancel() -> str:
    return json.dumps({"type": "cancel"}, ensure_ascii=False) + "\n"


def encode_budget(steps=None, cost=None, seconds=None) -> str:
    d = {"type": "budget"}
    if steps is not None:
        d["steps"] = steps
    if cost is not None:
        d["cost"] = cost
    if seconds is not None:
        d["seconds"] = seconds
    return json.dumps(d, ensure_ascii=False) + "\n"


def encode_multi(n: int) -> str:
    return json.dumps({"type": "multi", "n": int(n)}, ensure_ascii=False) + "\n"


def encode_model(name: str) -> str:
    return json.dumps({"type": "model", "name": name}, ensure_ascii=False) + "\n"


def encode_reload_model() -> str:
    return json.dumps({"type": "reload_model"}, ensure_ascii=False) + "\n"


def encode_mcp() -> str:
    return json.dumps({"type": "mcp"}, ensure_ascii=False) + "\n"


def encode_resume(tag: str) -> str:
    return json.dumps({"type": "resume", "tag": tag}, ensure_ascii=False) + "\n"


def encode_setting(key: str, on: bool) -> str:
    return json.dumps({"type": "setting", "key": key, "on": bool(on)},
                      ensure_ascii=False) + "\n"


def encode_tools(names: list[str]) -> str:
    return json.dumps({"type": "tools", "list": [str(x) for x in names]},
                      ensure_ascii=False) + "\n"


def encode_ctf(on: bool) -> str:
    return json.dumps({"type": "ctf", "on": bool(on)}, ensure_ascii=False) + "\n"


def encode_team(role: str = "", task: str = "", action: str = "spawn") -> str:
    return json.dumps({"type": "team", "action": action, "role": role,
                       "task": task}, ensure_ascii=False) + "\n"


def encode_shutdown() -> str:
    return json.dumps({"type": "shutdown"}, ensure_ascii=False) + "\n"


def protocol_document() -> str:
    """Markdown 协议文档（--print-protocol / README 引用）。"""
    return (__doc__ or "").strip()
