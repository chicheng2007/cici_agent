from __future__ import annotations
import json
ORPHAN_TEXT = '[未执行：run 已中止，此调用没有结果]'
def heal_orphan_tool_calls(msgs: list[dict]) -> list[dict]:
    inserts: list[tuple[int, int, dict]] = []
    for i in range(len(msgs) - 1, -1, -1):
        m = msgs[i]
        calls = m.get('tool_calls') if isinstance(m.get('tool_calls'), list) else []
        if m.get('role') != 'assistant' or not calls:
            continue
        j = i + 1
        while j < len(msgs) and msgs[j].get('role') == 'tool':
            j += 1
        answered = {msgs[k].get('tool_call_id') for k in range(i + 1, j)}
        for j2, c in enumerate(calls):
            if not isinstance(c, dict):
                continue
            cid = c.get('id')
            if not cid:
                cid = f'heal_{i}_{j2}'
                c['id'] = cid
            if cid in answered:
                continue
            fn = c.get('function')
            inserts.append((j, len(inserts), {'role': 'tool', 'tool_call_id': cid, 'name': fn.get('name', '') if isinstance(fn, dict) else '', 'content': ORPHAN_TEXT}))
    added: list[dict] = []
    for pos, order, msg in sorted(inserts, key=lambda x: (-x[0], -x[1])):
        msgs.insert(pos, msg)
        added.append(msg)
    if len(added) > 1:
        wanted = {id(m) for m in added}
        added = [m for m in msgs if id(m) in wanted]
    return added
def _unit_sig(unit: list[dict]) -> str:
    try:
        return json.dumps(unit, sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        return repr(unit)
def verify_pairing(msgs: list[dict]) -> str | None:
    open_calls: list[str] = []
    for i, m in enumerate(msgs):
        role = m.get('role')
        if role == 'assistant':
            calls = m.get('tool_calls')
            if calls is not None and (not isinstance(calls, list)):
                return f'第 {i} 条 assistant 的 tool_calls 不是 list'
            for c in calls or []:
                open_calls.append(c.get('id') or f'?{i}')
        elif role == 'tool':
            cid = m.get('tool_call_id')
            if cid in open_calls:
                open_calls.remove(cid)
            else:
                return f'第 {i} 条 tool 消息引用了不存在的 tool_call_id={cid}'
    if open_calls:
        return f'{len(open_calls)} 个 tool_call 没有对应 tool 消息: {open_calls[:3]}'
    return None
def units_of(msgs: list[dict]) -> list[list[dict]]:
    units: list[list[dict]] = []
    i = 0
    while i < len(msgs):
        m = msgs[i]
        if m.get('role') == 'assistant' and isinstance(m.get('tool_calls'), list) and m.get('tool_calls'):
            unit = [m]
            j = i + 1
            while j < len(msgs) and msgs[j].get('role') == 'tool':
                unit.append(msgs[j])
                j += 1
            units.append(unit)
            i = j
        else:
            units.append([m])
            i += 1
    return units
def _match_positions(kept: list[list[dict]], old: list[list[dict]]) -> list[int] | None:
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
def _is_subsequence(kept: list[list[dict]], old: list[list[dict]]) -> bool: return _match_positions(kept, old) is not None
def _unit_ids(unit: list[dict]) -> set[str]:
    ids: set[str] = set()
    for m in unit:
        if m.get('tool_call_id'):
            ids.add(str(m['tool_call_id']))
        for c in m.get('tool_calls') if isinstance(m.get('tool_calls'), list) else []:
            if c.get('id'):
                ids.add(str(c['id']))
    return ids
def _unit_shape_error(units: list[list[dict]]) -> str | None:
    for unit in units:
        for m in unit:
            role = m.get('role')
            if role not in ('system', 'user', 'assistant', 'tool'):
                return f'追加的消息 role 非法: {role!r}'
            if role == 'tool' and (not m.get('tool_call_id')):
                return '追加的 tool 消息缺 tool_call_id'
            if role == 'assistant':
                calls = m.get('tool_calls')
                if calls is not None and (not isinstance(calls, list)):
                    return '追加的 assistant 消息 tool_calls 不是 list'
                if not m.get('content') and (not calls):
                    return '追加的 assistant 消息既无 content 也无 tool_calls'
    return None
def check_rewrite(old_msgs: list[dict], new_msgs: list[dict], keep_last_units: int=0) -> tuple[bool, str]:
    if new_msgs == old_msgs:
        return (True, 'noop')
    old_units = units_of(old_msgs)
    new_units = units_of(new_msgs)
    if not new_units:
        return (False, '新历史为空')
    head_len = min(2, len(old_units))
    if new_units[:head_len] != old_units[:head_len]:
        return (False, '头部单元（system / 首条 user）不可删除或修改')
    old_ids: set[str] = set()
    for m in old_msgs:
        old_ids |= _unit_ids([m])
    old_sigs = {_unit_sig(u) for u in old_units}
    reasons: list[str] = []
    for split in range(len(new_units), -1, -1):
        kept, added = (new_units[:split], new_units[split:])
        if any((_unit_ids(unit) & old_ids for unit in added)):
            reasons.append('追加单元复用了旧的 tool_call id')
            continue
        if any((_unit_sig(unit) in old_sigs for unit in added)):
            reasons.append('追加单元是旧单元的副本（重排或重复）')
            continue
        bad_shape = _unit_shape_error(added)
        if bad_shape:
            reasons.append(bad_shape)
            continue
        positions = _match_positions(kept, old_units)
        if positions is None:
            reasons.append('保留部分不是旧单元的按序子集（可能原地改了字节）')
            continue
        if keep_last_units:
            k = min(keep_last_units, len(old_units))
            want = list(range(len(old_units) - k, len(old_units)))
            if len(positions) < k or positions[-k:] != want:
                reasons.append(f'最近 {keep_last_units} 个旧单元必须原样保留')
                continue
        if not added:
            return (True, 'prune')
        if kept == old_units:
            return (True, 'append')
        return (True, 'prune+append')
    uniq = list(dict.fromkeys(reasons))
    return (False, '；'.join(uniq) or '既不是删除整单元，也不是合法的末尾追加')
__all__ = ['ORPHAN_TEXT', 'check_rewrite', 'heal_orphan_tool_calls', 'units_of', 'verify_pairing']
