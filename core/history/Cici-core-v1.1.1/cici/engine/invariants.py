"""历史的不变量：配对、单元切分、压缩改写校验。

内核只做四件事，但「历史永远自洽」这条契约需要一批纯函数守着：
  - `heal_orphan_tool_calls` / `verify_pairing`：tool_call 与 tool 消息一一对应
  - `units_of`：把历史切成不可分割的单元（assistant turn + 它的 tool 消息）
  - `check_rewrite`：压缩钩子返回的新历史是否合法（只删整单元 / 末尾追加全新单元）

全部是无状态的纯函数，与 `Kernel` 的循环无关，因此单独成文件。
"""
from __future__ import annotations

import json

#: 孤儿 tool_call 的哨兵内容。模型看到它就知道「这次调用没被执行」。
ORPHAN_TEXT = "[未执行：run 已中止，此调用没有结果]"


def heal_orphan_tool_calls(msgs: list[dict]) -> list[dict]:
    """给所有没有应答的 tool_calls 补哨兵 tool 消息。

    从后往前扫每一个 assistant-with-tool_calls（不是只补最后一个），
    插在该 assistant 的 tool 块末尾，保持顺序与 id 一致。
    """
    inserts: list[tuple[int, int, dict]] = []
    for i in range(len(msgs) - 1, -1, -1):
        m = msgs[i]
        calls = m.get("tool_calls") if isinstance(m.get("tool_calls"), list) else []
        if m.get("role") != "assistant" or not calls:
            continue
        j = i + 1
        while j < len(msgs) and msgs[j].get("role") == "tool":
            j += 1
        answered = {msgs[k].get("tool_call_id") for k in range(i + 1, j)}
        for j2, c in enumerate(calls):
            if not isinstance(c, dict):
                continue
            cid = c.get("id")
            if not cid:
                # provider 没给 id 的坏历史：给个稳定 id 并写回，
                # 否则 verify_pairing 用「?下标」兜底、heal 用空串，两边永远对不上。
                cid = f"heal_{i}_{j2}"
                c["id"] = cid
            if cid in answered:
                continue
            fn = c.get("function")
            inserts.append((j, len(inserts), {
                "role": "tool",
                "tool_call_id": cid,
                "name": fn.get("name", "") if isinstance(fn, dict) else "",
                "content": ORPHAN_TEXT,
            }))
    added: list[dict] = []
    # 同一位置有多个哨兵时，按原顺序倒着插，插完才是正序（insert 会右推）
    for pos, order, msg in sorted(inserts, key=lambda x: (-x[0], -x[1])):
        msgs.insert(pos, msg)
        added.append(msg)
    if len(added) > 1:
        # added 是「插入顺序」（与历史方向相反），而调用方拿它落盘 / 进判据视图 ——
        # 必须是历史里的先后顺序，否则 JSONL 重建出的消息顺序与内存相反，
        # resume 时模型看到的对话与中断前不一致。
        wanted = {id(m) for m in added}
        added = [m for m in msgs if id(m) in wanted]
    return added


def _unit_sig(unit: list[dict]) -> str:
    """单元的内容指纹：用于判断「追加的单元是不是旧单元的副本」。

    非 JSON 类型的字段退化到 repr（含 id），宁可漏判也不误拒合法压缩。
    """
    try:
        return json.dumps(unit, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(unit)


def verify_pairing(msgs: list[dict]) -> str | None:
    """检查 tool_call 与 tool 消息是否自洽。返回问题描述或 None。"""
    open_calls: list[str] = []
    for i, m in enumerate(msgs):
        role = m.get("role")
        if role == "assistant":
            calls = m.get("tool_calls")
            if calls is not None and not isinstance(calls, list):
                return f"第 {i} 条 assistant 的 tool_calls 不是 list"
            for c in calls or []:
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
        if m.get("role") == "assistant" and isinstance(m.get("tool_calls"), list) \
                and m.get("tool_calls"):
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


def _match_positions(kept: list[list[dict]], old: list[list[dict]]) -> list[int] | None:
    """kept 按顺序、逐字节相等地落在 old 的哪些下标上；不是子序列就 None。

    返回位置（而不只是 bool）是为了 keep_last_units：只比字节的话，
    old 尾部有重复单元时，可以删掉「最近那个」、留下更早的同内容副本，
    位置一对一才算真的保留了最近 k 个。
    """
    pos = 0
    out: list[int] = []
    for unit in kept:
        while pos < len(old):
            if old[pos] == unit:
                out.append(pos)
                pos += 1
                break
            pos += 1
        else:
            return None
    return out


def _is_subsequence(kept: list[list[dict]], old: list[list[dict]]) -> bool:
    """kept 是否按顺序、逐字节相等地出现在 old 里。"""
    return _match_positions(kept, old) is not None


def _unit_ids(unit: list[dict]) -> set[str]:
    ids: set[str] = set()
    for m in unit:
        if m.get("tool_call_id"):
            ids.add(str(m["tool_call_id"]))
        for c in (m.get("tool_calls") if isinstance(m.get("tool_calls"), list) else []):
            if c.get("id"):
                ids.add(str(c["id"]))
    return ids


def _unit_shape_error(units: list[list[dict]]) -> str | None:
    """追加单元必须是 provider 能接受的消息形状。

    压缩器把 `{"content": "摘要"}`（缺 role）追加进来的话，`check_rewrite` 只看内容指纹
    是拦不住的——但 model view 里多一条无 role 消息，真 provider 直接 400。
    """
    for unit in units:
        for m in unit:
            role = m.get("role")
            if role not in ("system", "user", "assistant", "tool"):
                return f"追加的消息 role 非法: {role!r}"
            if role == "tool" and not m.get("tool_call_id"):
                return "追加的 tool 消息缺 tool_call_id"
            if role == "assistant":
                calls = m.get("tool_calls")
                if calls is not None and not isinstance(calls, list):
                    return "追加的 assistant 消息 tool_calls 不是 list"
                if not m.get("content") and not calls:
                    return "追加的 assistant 消息既无 content 也无 tool_calls"
    return None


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
    old_sigs = {_unit_sig(u) for u in old_units}

    reasons: list[str] = []
    for split in range(len(new_units), -1, -1):
        kept, added = new_units[:split], new_units[split:]
        if any(_unit_ids(unit) & old_ids for unit in added):
            reasons.append("追加单元复用了旧的 tool_call id")
            continue
        # 追加的必须是「全新」单元：把旧单元搬到末尾（重排）或贴一份副本（重复）
        # 同样破坏「永不重排」——带 tool_call id 的搬运会被上一条拦住，
        # 纯文本消息则会从这条漏过去。
        if any(_unit_sig(unit) in old_sigs for unit in added):
            reasons.append("追加单元是旧单元的副本（重排或重复）")
            continue
        bad_shape = _unit_shape_error(added)
        if bad_shape:
            reasons.append(bad_shape)
            continue
        positions = _match_positions(kept, old_units)
        if positions is None:
            reasons.append("保留部分不是旧单元的按序子集（可能原地改了字节）")
            continue
        if keep_last_units:
            k = min(keep_last_units, len(old_units))
            # 位置必须落在最后 k 个：光比字节会被「重复单元」骗过去
            want = list(range(len(old_units) - k, len(old_units)))
            if len(positions) < k or positions[-k:] != want:
                reasons.append(f"最近 {keep_last_units} 个旧单元必须原样保留")
                continue
        if not added:
            return True, "prune"
        if kept == old_units:
            return True, "append"
        return True, "prune+append"

    uniq = list(dict.fromkeys(reasons))
    return False, "；".join(uniq) or "既不是删除整单元，也不是合法的末尾追加"

__all__ = [
    "ORPHAN_TEXT", "check_rewrite", "heal_orphan_tool_calls", "units_of", "verify_pairing",
]
