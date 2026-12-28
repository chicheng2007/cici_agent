from __future__ import annotations
import itertools,json,re
from typing import Any
_ROLES = ('system', 'user', 'assistant', 'tool')
_SYNTH_SEQ = itertools.count(1)
def _synth_id(prefix: str) -> str: return f'{prefix}_{next(_SYNTH_SEQ)}'
_FENCE = re.compile('^\\s*```(?:json|JSON)?\\s*(.*?)\\s*```\\s*$', re.S)
_TEXT_CALL = re.compile('<tool_call>\\s*(\\{.*?\\})\\s*</tool_call>', re.S)
_FAKE_CALL = re.compile('\\{\\s*"name"\\s*:\\s*"([A-Za-z_][\\w.-]*)"\\s*,\\s*"arguments"\\s*:\\s*(?=\\{)', re.S)
_ACTION_LINE = re.compile('^\\s*(?:Action|action|工具)\\s*[:：]\\s*([A-Za-z_][\\w.-]*)\\s*$', re.M)
def _scan_object(text: str, start: int) -> str | None:
    if start >= len(text) or text[start] != '{':
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None
def _unwrap(text: str) -> str:
    s = text.strip()
    m = _FENCE.match(s)
    if m:
        s = m.group(1).strip()
    if s.startswith('{') and s.endswith('}'):
        return s
    i, j = (s.find('{'), s.rfind('}'))
    if i != -1 and j > i:
        return s[i:j + 1]
    return s
def loose_json(raw: Any) -> tuple[dict, str | None]:
    if raw is None:
        return ({}, 'arguments 为空')
    if isinstance(raw, dict):
        return (raw, None)
    if not isinstance(raw, str):
        return ({}, f'arguments 类型异常: {type(raw).__name__}')
    candidates = [raw.strip(), _unwrap(raw), _unwrap(raw).replace("'", '"')]
    err = ''
    for cand in candidates:
        if not cand:
            continue
        try:
            val = json.loads(cand)
        except json.JSONDecodeError as e:
            err = f'{e.msg} (pos {e.pos})'
            continue
        if isinstance(val, dict):
            return (val, None)
        err = f'JSON 顶层不是对象: {type(val).__name__}'
    return ({}, f"JSON 解析失败: {err or '空内容'}")
def _is_pure_call(content: str) -> bool:
    if not isinstance(content, str):
        return False
    s = content.strip()
    if not s:
        return False
    if re.fullmatch('<tool_call>.*</tool_call>', s, re.S):
        return True
    if s.startswith('{') and s.endswith('}'):
        try:
            json.loads(s)
            return True
        except json.JSONDecodeError:
            pass
    m = _FENCE.match(s)
    if m:
        inner = m.group(1).strip()
        if inner.startswith('{') and inner.endswith('}'):
            try:
                json.loads(inner)
                return True
            except json.JSONDecodeError:
                return False
    if re.fullmatch('(?:Action|action|工具)\\s*[:：]\\s*[A-Za-z_][\\w.-]*\\s*\\n?\\s*\\{.*\\}', s, re.S):
        return True
    return False
def parse_text_calls(content: str, valid_names: set[str] | None=None, require_pure: bool=True) -> list[dict]:
    if not isinstance(content, str) or not content:
        return []
    if require_pure and (not _is_pure_call(content)):
        return []
    found: list[dict] = []
    for m in _TEXT_CALL.finditer(content):
        obj, err = loose_json(m.group(1))
        name = obj.get('name') or obj.get('tool') or obj.get('tool_name')
        inner = obj.get('arguments', obj.get('args', obj.get('parameters', {})))
        args, err2 = loose_json(inner) if not isinstance(inner, dict) else (inner, None)
        if name and (valid_names is None or name in valid_names):
            found.append({'id': _synth_id('text'), 'name': name, 'arguments': args, 'raw': m.group(1), 'parse_error': err or err2, 'synthetic': True})
    if found:
        return found
    for m in _FAKE_CALL.finditer(content):
        if valid_names is not None and m.group(1) not in valid_names:
            continue
        blob = _scan_object(content, m.end()) or ''
        args, err = loose_json(blob) if blob else ({}, 'arguments 不是完整 JSON 对象')
        found.append({'id': _synth_id('fake'), 'name': m.group(1), 'arguments': args, 'raw': blob, 'parse_error': err, 'synthetic': True})
    if found:
        return found
    actions = list(_ACTION_LINE.finditer(content))
    for idx, m in enumerate(actions):
        if valid_names is not None and m.group(1) not in valid_names:
            continue
        end = actions[idx + 1].start() if idx + 1 < len(actions) else len(content)
        tail = content[m.end():end]
        args, err = loose_json(tail)
        found.append({'id': _synth_id('act'), 'name': m.group(1), 'arguments': args, 'raw': tail[:200], 'parse_error': err, 'synthetic': True})
    return found
def tool_calls_of(msg: dict, valid_names: set[str] | None=None) -> list[dict]:
    out: list[dict] = []
    calls_raw = msg.get('tool_calls')
    for i, c in enumerate(calls_raw if isinstance(calls_raw, list) else []):
        fn = c.get('function') or {}
        args, err = loose_json(fn.get('arguments'))
        out.append({'id': c.get('id') or f'call_{i}', 'name': fn.get('name') or '', 'arguments': args, 'raw': fn.get('arguments'), 'parse_error': err, 'synthetic': False})
    if out:
        return out
    return parse_text_calls(msg.get('content') or '', valid_names=valid_names)
def _content_text(content):
    if content is None or isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get('text'), str):
                parts.append(part['text'])
        return ''.join(parts)
    return str(content)
def sanitize(msg: dict, salt: str='') -> dict:
    role = msg.get('role')
    if role not in _ROLES:
        role = 'assistant'
    content = _content_text(msg.get('content'))
    calls = msg.get('tool_calls')
    if not isinstance(calls, list):
        calls = []
    calls = [c for c in calls if isinstance(c, dict)]
    clean: dict[str, Any] = {'role': role}
    clean['content'] = content if content is not None else None if calls else ''
    if role == 'assistant':
        rc = msg.get('reasoning_content')
        if isinstance(rc, str) and rc:
            clean['reasoning_content'] = rc
    if calls:
        out_calls = []
        for i, c in enumerate(calls):
            fn = c.get('function')
            if not isinstance(fn, dict):
                fn = {}
            out_calls.append({'id': c.get('id') or f'call_{salt}{i}', 'type': 'function', 'function': {'name': fn.get('name') if isinstance(fn.get('name'), str) else '', 'arguments': fn.get('arguments') or '{}'}})
        clean['tool_calls'] = out_calls
    return clean
__all__ = ['loose_json', 'parse_text_calls', 'tool_calls_of', 'sanitize']
