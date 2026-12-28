"""宿主与容器共用路径规则；不访问文件系统。"""
from __future__ import annotations

import unicodedata

if __package__:
    from .limits import MAX_FILES
else:
    from limits import MAX_FILES

_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'} | {
    stem + n for stem in ('COM', 'LPT') for n in '0123456789¹²³'
}


def relative_name(raw: str, *, what: str) -> str:
    if not isinstance(raw, str) or not raw or len(raw.encode('utf-8')) > 512:
        raise ValueError(f'{what}路径必须是 1–512 字节的字符串')
    name = raw.replace('\\', '/')
    for part in name.split('/'):
        if (not part or part in ('.', '..') or part.endswith((' ', '.'))
                or len(part.encode('utf-8')) > 255
                or any(c in '<>:"|?*' or unicodedata.category(c) in ('Cc', 'Cf', 'Zl', 'Zp') for c in part)
                or part.split('.', 1)[0].rstrip().upper() in _RESERVED):
            raise ValueError(f'{what}包含不支持的路径段：{part!r}')
    return name


def names_for(paths: list[str] | None, what: str) -> list[str]:
    if paths is None:
        return []
    if not isinstance(paths, (tuple, list)) or len(paths) > MAX_FILES:
        raise ValueError(f'{what}须为列表，最多 {MAX_FILES} 个文件')
    result = [relative_name(x, what=what) for x in paths]
    seen: set[str] = set()
    for name in result:
        key = unicodedata.normalize('NFC', name.casefold())
        if key in seen or any(key.startswith(x + '/') or x.startswith(key + '/') for x in seen):
            raise ValueError(f'{what}文件名重复或目录冲突：{name}')
        seen.add(key)
    return result
