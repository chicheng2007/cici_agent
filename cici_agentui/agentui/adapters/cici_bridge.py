"""cici bridge 适配器：接 ctf/cici/cli/bridge.py 的 JSONL over stdio 协议。

cici bridge 的事件种类名与通用协议有交集（assistant / tool_start / fatal /
finished …），但负载字段不同，必须在这里翻译成 protocol 规范化事件：

  cici bridge 输出                              规范化事件
  ------------------------------------------    ------------------------------------
  {"kind":"assistant","data":{"content":...}}   assistant  data:{"text": ..., "speaker"?: ...}
  {"kind":"tool_start","data":{"name","arguments"}}  tool  data:{"name","brief", "speaker"?: ...}
  {"kind":"fatal","data":{"error":...}}         error      data:{"text": ...}
  {"kind":"awaiting_input","data":{"text"}}     ask        interface 不再重复展示
  {"kind":"finished","data":{...汇总...}}       丢弃（内核 done 已经结束过回合）
  {"kind":"user_input",...}                     丢弃（界面已渲染用户消息）

reasoning / step_start / tool_end(无错) / finished / user_input 丢弃。

输入方向：{"type":"user","text"}、{"type":"exit"}、{"type":"cancel"}、{"type":"multi","n":N}、{"type":"resume","tag":"…"}。
cancel 是软停：bridge 调 kernel.request_stop()，当前模型调用/工具跑完这一步后内核发
done(reason="interrupted")、桥发 finished 并退出——本次 bridge 会话结束，要继续聊
需 /restart 重连新会话。
"""
from __future__ import annotations

import json
from typing import Optional, Sequence

from .. import protocol
from .subprocess_jsonl import SubprocessJsonlBackend

_BRIEF_LIMIT = 100


def _raw_kind(line: str) -> str:
    try:
        obj = json.loads(line)
    except (json.JSONDecodeError, ValueError):
        return ""
    if not isinstance(obj, dict):
        return ""
    return str(obj.get("kind") or obj.get("type") or obj.get("event") or "").strip().lower()


def _brief(arguments: object, limit: int = _BRIEF_LIMIT) -> str:
    """工具参数 → 单行摘要（给 UI 的 tool 行用）。"""
    if arguments is None:
        return ""
    if isinstance(arguments, str):
        text = arguments
    else:
        try:
            text = json.dumps(arguments, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            text = str(arguments)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def translate_line(line: str) -> Optional[dict]:
    """cici bridge 的一行输出 → protocol 规范化事件。纯函数，便于单测。

    应忽略的行（空行、桥汇总 finished、回显的 user_input、无正文的 assistant
    等）返回 None。
    """
    evt = protocol.normalize_line(line)
    if evt is None:
        return None
    kind = evt["kind"]
    data = evt["data"]
    raw = _raw_kind(line)

    # 桥只发汇总，内核自己的 done 才是回合结束信号
    if raw == "finished":
        return None
    # 界面已经渲染过用户消息，避免重复
    if raw == "user_input":
        return None
    # 该步只是模型调用开始，没有展示价值
    if raw == "step_start":
        return None
    # 思考文本：内核只给 200 字预览，进 TUI 是灰字噪音，不展示
    if raw == "reasoning":
        return None
    if raw == "tool_end":
        if data.get("error"):
            return {"kind": protocol.STATUS, "data": {
                "text": f"工具 {data.get('name', '?')} 参数解析失败: {data['error']}",
            }}
        return None

    if kind == protocol.ASSISTANT:
        content = data.get("text")
        if content is None:
            content = data.get("content")
        text = "" if content is None else str(content)
        if not text:
            return None
        out = {"kind": protocol.ASSISTANT, "data": {"text": text}}
        spk = str(data.get("speaker") or "").strip()
        if spk:
            out["data"]["speaker"] = spk      # 群聊队友发言（如 verify#0）→ App 走 _append_member
        return out

    if kind == protocol.TOOL:
        name = str(data.get("name") or "?")
        brief = data.get("brief")
        if brief is None:
            brief = _brief(data.get("arguments"))
        out = {"kind": protocol.TOOL,
               "data": {"name": name, "brief": str(brief).strip()}}
        spk = str(data.get("speaker") or "").strip()
        if spk:
            out["data"]["speaker"] = spk      # App 在行首加 ◆ verify#0
        return out

    if kind == protocol.ERROR:
        text = data.get("text") or data.get("error") or ""
        return {"kind": protocol.ERROR, "data": {"text": str(text)}}

    if kind == protocol.ASK:
        # awaiting_input 的 text 是上一段回复的截断预览，完整回复已经通过
        # assistant 展示过；这里只负责把界面切到"等待输入"状态，不再重复输出。
        return {"kind": protocol.ASK, "data": {"text": ""}}

    if kind == protocol.READY:
        if "label" not in data and data.get("model"):
            data = {**data, "label": f"cici · {data['model']}"}
        return {"kind": kind, "data": data}

    return evt


class CiciBridgeBackend(SubprocessJsonlBackend):
    """启动 cici bridge 子进程，并把它的输出翻译成规范化事件。

    argv 例如 ``["python", "-m", "cici", "bridge", "--workdir", "./work"]``
    （cwd 指向能 import 到 ``cici`` 的目录，即仓库的 ``ctf/``）。
    """

    def __init__(
        self,
        argv: Sequence[str],
        cwd: Optional[str] = None,
        env: Optional[dict] = None,
        label: Optional[str] = None,
    ):
        super().__init__(argv, cwd=cwd, env=env, label=label or "cici")
        # 内核每个 step 发一条完整 assistant（不是增量），同一回合里多条之间补空行
        self._turn_has_text = False

    def send(self, text: str) -> None:
        self._turn_has_text = False
        super().send(text)

    def cancel(self) -> None:
        # v0.17.0 起 cici bridge 认 {"type":"cancel"}：软停当前回合，随后会话结束
        super().cancel()          # = 写 {"type":"cancel"}
        self._emit({"kind": protocol.STATUS, "data": {
            "text": "已请求中断：bridge 在当前步结束后停下并退出（/restart 可重连）",
        }})

    def _shutdown_line(self) -> str:
        return json.dumps({"type": "exit"}, ensure_ascii=False) + "\n"

    def _translate_line(self, line: str) -> Optional[dict]:
        evt = translate_line(line)
        if evt is None:
            return None
        if evt["kind"] == protocol.ASSISTANT:
            if self._turn_has_text:
                evt["data"]["text"] = "\n\n" + evt["data"]["text"]
            self._turn_has_text = True
        elif evt["kind"] in (protocol.ASK, protocol.DONE, protocol.ERROR):
            self._turn_has_text = False
        return evt
