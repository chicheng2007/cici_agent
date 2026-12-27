"""历史不变量与压缩钩子应用（纯函数，不依赖 Kernel）。

内核只认这几条不变量：
  - 每个 tool_call 必有对应 tool 结果（顺序与 id 一致）
  - 压缩只能整单元删除 + 末尾追加，保留前缀逐字节不变
  - 压缩后仍要 pairing 自洽，并注入最新一份【宿主状态】
"""
from __future__ import annotations

import copy
import json

from .record import load_state

ORPHAN_TEXT = "[未执行：run 已中止，此调用没有结果]"


def heal_orphan_tool_calls(msgs: list[dict]) -> list[dict]:
    """给所有没有应答的 tool_calls 补哨兵 tool 消息。

    从后往前扫每一个 assistant-with-tool_calls（不是只补最后一个），
    插在该 assistant 的 tool 块末尾，保持顺序与 id 一致。
    """
    inserts: list[tuple[int, int, dict]] = []
    for i in range(len(msgs) - 1, -1, -1):
        m = msgs[i]
        if not isinstance(m, dict):
            continue
        calls = m.get("tool_calls")
        if m.get("role") != "assistant" or not isinstance(calls, list) or not calls:
            continue
        j = i + 1
        while j < len(msgs) and isinstance(msgs[j], dict) and msgs[j].get("role") == "tool":
            j += 1
        answered = {msgs[k].get("tool_call_id") for k in range(i + 1, j)
                    if isinstance(msgs[k], dict)}
        for c in calls:
            if not isinstance(c, dict):
                continue
            cid = c.get("id") or ""
            if cid in answered:
                continue
            inserts.append((j, len(inserts), {
                "role": "tool",
                "tool_call_id": cid,
                "name": (c.get("function") or {}).get("name", "")
                        if isinstance(c.get("function"), dict) else "",
                "content": ORPHAN_TEXT,
            }))
    added: list[dict] = []
    # 同一位置有多个哨兵时，按原顺序倒着插，插完才是正序（insert 会右推）
    for pos, order, msg in sorted(inserts, key=lambda x: (-x[0], -x[1])):
        msgs.insert(pos, msg)
        added.append(msg)
    return added


def verify_pairing(msgs: list[dict]) -> str | None:
    """检查 tool_call 与 tool 消息是否自洽。返回问题描述或 None。"""
    open_calls: list[str] = []
    for i, m in enumerate(msgs):
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "assistant":
            calls = m.get("tool_calls")
            for c in (calls if isinstance(calls, list) else []):
                if isinstance(c, dict):
                    open_calls.append(c.get("id") or f"?{i}")
        elif role == "tool":
            cid = m.get("tool_call_id")
            if cid in open_calls:
                open_calls.remove(cid)
            else:
                return f"第 {i} 条 tool 消息引用了不存在的 tool_call_id={cid}"
    if open_calls:
        return f"{len(open_calls)} 个 tool_call 没有对应 tool 消息: {open_calls[:3]}"
    return None


def units_of(msgs: list[dict]) -> list[list[dict]]:
    """把历史切成不可分割的单元：一个 assistant turn + 它的全部 tool 消息。"""
    units: list[list[dict]] = []
    i = 0
    while i < len(msgs):
        m = msgs[i]
        if m.get("role") == "assistant" and m.get("tool_calls"):
            unit = [m]
            j = i + 1
            while j < len(msgs) and msgs[j].get("role") == "tool":
                unit.append(msgs[j])
                j += 1
            units.append(unit)
            i = j
        else:
            units.append([m])
            i += 1
    return units


def _is_subsequence(kept: list[list[dict]], old: list[list[dict]]) -> bool:
    """kept 是否按顺序、逐字节相等地出现在 old 里。"""
    pos = 0
    for unit in kept:
        found = False
        while pos < len(old):
            if old[pos] == unit:
                pos += 1
                found = True
                break
            pos += 1
        if not found:
            return False
    return True


def _unit_ids(unit: list[dict]) -> set[str]:
    ids: set[str] = set()
    for m in unit:
        if m.get("tool_call_id"):
            ids.add(str(m["tool_call_id"]))
        for c in m.get("tool_calls") or []:
            if c.get("id"):
                ids.add(str(c["id"]))
    return ids


def check_rewrite(
    old_msgs: list[dict], new_msgs: list[dict], keep_last_units: int = 0
) -> tuple[bool, str]:
    """压缩钩子的合法性检查。返回 (是否接受, how)。

    how ∈ noop / prune / append / prune+append / 拒绝原因。

    允许：保留一段旧单元（逐字节相等、可跳着删整单元）+ 末尾追加若干全新单元。
    拒绝：中间插入、原地改保留字节、同时删改、追加复用旧 id、删头、破坏 keep_last。

    keep_last_units 比对的是**保留段（kept）的尾部**，不是整条新历史的尾部：
    否则「保留旧单元 + 追加摘要」这种标准压缩会被追加单元顶掉位置、必然违规。
    """
    if new_msgs == old_msgs:
        return True, "noop"

    old_units = units_of(old_msgs)
    new_units = units_of(new_msgs)
    if not new_units:
        return False, "新历史为空"

    # 头部保护：system 与首条 user 删掉 = 模型失锚或丢掉题面
    head_len = min(2, len(old_units))
    if new_units[:head_len] != old_units[:head_len]:
        return False, "头部单元（system / 首条 user）不可删除或修改"

    old_ids: set[str] = set()
    for m in old_msgs:
        old_ids |= _unit_ids([m])

    reasons: list[str] = []
    for split in range(len(new_units), -1, -1):
        kept, added = new_units[:split], new_units[split:]
        if any(_unit_ids(unit) & old_ids for unit in added):
            reasons.append("追加单元复用了旧的 tool_call id")
            continue
        if not _is_subsequence(kept, old_units):
            reasons.append("保留部分不是旧单元的按序子集（可能原地改了字节）")
            continue
        if keep_last_units:
            k = min(keep_last_units, len(old_units), len(kept))
            if kept[-k:] != old_units[-k:]:
                reasons.append(f"最近 {keep_last_units} 个旧单元必须原样保留")
                continue
        if not added:
            return True, "prune"
        if kept == old_units:
            return True, "append"
        return True, "prune+append"

    uniq = list(dict.fromkeys(reasons))
    return False, "；".join(uniq) or "既不是删除整单元，也不是合法的末尾追加"


def initial_messages(system: str, instruction: str, *, resume_from=None,
                     resume_state: dict | None = None, record=None) -> list[dict]:
    """resume_from 有历史就复用（缺 system 补一条），否则 system+instruction。

    resume_state 允许上层把已经读出的状态传入，避免为同一 transcript 再扫一遍。
    """
    if resume_from:
        state = resume_state if isinstance(resume_state, dict) else load_state(resume_from)
        msgs = state["messages"]
        if msgs:
            # JSONL 即真相：不再重复插 system；只在老格式缺 system 时补一条
            if msgs[0].get("role") != "system":
                msgs.insert(0, {"role": "system", "content": system})
                if record:
                    record("message", 0, msgs[0])
            return msgs
    msgs = [{"role": "system", "content": system}]
    if instruction:
        msgs.append({"role": "user", "content": instruction})
    if record:
        for m in msgs:
            record("message", 0, m)
    return msgs


def as_tool_call(c: dict) -> dict:
    """把合成调用规范成 assistant.tool_calls 的形状。

    arguments 用**已经解析过的对象**，不用 raw：
    `<tool_call>` 的 raw 是外层 envelope、`Action:` 的 raw 带前导换行，
    直接抄会把 envelope 当成工具参数（R1 的 400 故障换个入口复发）。
    """
    args = c.get("arguments")
    raw = args if isinstance(args, str) else json.dumps(args or {}, ensure_ascii=False)
    return {"id": c["id"], "type": "function",
            "function": {"name": c["name"], "arguments": raw}}


def apply_before_call(msgs: list[dict], step: int, *, before_call,
                      state_facts=None, keep_last_units: int = 0,
                      recorder=None, emit=None, record=None) -> list[dict]:
    """压缩钩子（契约）。

    - 钩子不改历史就 ``return msgs``（同一个对象）→ noop 快路径：不 deepcopy、
      不 check_rewrite / verify_pairing、不 emit/record compacted。
    - 钩子返回新 list **或**原地改过（结构变了）→ 才拿调用前的浅拷贝做快照深拷、
      走原有校验，通过后 recorder.checkpoint 开新 epoch。
    """
    emit = emit or (lambda *a, **k: None)
    record = record or (lambda *a, **k: None)
    if before_call is None:
        return msgs
    before = list(msgs)              # 浅拷贝：只复制引用，O(N) 不复制内容
    try:
        new_msgs = before_call(msgs)
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        emit("compacted", step, ok=False, error=err)
        record("compacted", step, {"ok": False, "error": err})
        return before
    if (new_msgs is msgs and len(before) == len(msgs)
            and all(a is b for a, b in zip(before, msgs))):
        return msgs                                  # 快路径：钩子没动历史（noop）
    if not isinstance(new_msgs, list) or not new_msgs:
        err = "before_call 必须返回非空 list"
        emit("compacted", step, ok=False, error=err)
        record("compacted", step, {"ok": False, "error": err})
        return before
    snapshot = copy.deepcopy(before)                 # 只有真要压缩才深拷贝
    ok, how = check_rewrite(snapshot, new_msgs, keep_last_units)
    if not ok:
        emit("compacted", step, ok=False, error=how)
        record("compacted", step, {"ok": False, "error": how})
        return before

    problem = verify_pairing(new_msgs)
    if problem:
        # 不接受破坏配对的历史：让模型 400 比拒绝更糟
        emit("compacted", step, ok=False, error=problem)
        record("compacted", step, {"ok": False, "error": problem})
        return before

    if how == "noop":
        emit("compacted", step, ok=True, how="noop", before=len(snapshot), after=len(snapshot))
        return before

    # C：压缩成功后注入宿主状态；旧宿主状态只留最新一条
    if state_facts is not None:
        try:
            try:
                facts = state_facts()
            except TypeError:
                facts = state_facts(step)
        except Exception:
            facts = {}
        if facts:
            try:
                body = json.dumps(facts, ensure_ascii=False)
            except Exception:
                body = str(facts)
            tail_msg = {"role": "user", "content": "【宿主状态】" + body}
            new_msgs = [
                m for m in new_msgs
                if not (isinstance(m, dict) and m.get("role") == "user"
                        and str(m.get("content") or "").startswith("【宿主状态】"))
            ] + [tail_msg]

    epoch = None
    if recorder:
        epoch = recorder.checkpoint(new_msgs, step)   # 快照 + 开新 epoch
    emit("compacted", step, ok=True, how=how, before=len(snapshot),
         after=len(new_msgs), epoch=epoch)
    record("compacted", step, {"ok": True, "how": how, "before": len(snapshot),
                               "after": len(new_msgs), "epoch": epoch})
    return new_msgs
