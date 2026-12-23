"""window 工具：Windows 桌面窗口操控（UIA，经常驻 PowerShell 后端）。

只由 /settings 的 computer_use 开关控制（默认关）；仅 Windows。
动作：list / focus / tree / invoke / click / type / key / clipboard / screenshot。
invoke/click/type/key 成功后自动做轻量 tree 前后对比（delta）。
"""
from __future__ import annotations

import time
from collections import Counter
from pathlib import Path

from . import win_host
from .registry import BuildContext, Registry

SNIPPET = "操控 Windows 桌面窗口（列窗口/读控件树/触发控件/点击/输入/按键/剪贴板/截图）"
GUIDELINES = [
    "window 动作：list / focus / tree / invoke / click / type / key / clipboard / screenshot。",
    "先 list 拿 hwnd，再 tree 看控件（name/type）；优先 invoke / type（setval），click 用于无 Invoke 的控件。",
    "invoke/click/type/key 会附界面树 delta（发生变化 / 界面树无变化）；无变化时先 focus 再试或换 invoke。",
]

ACTIONS = ("list", "focus", "tree", "invoke", "click", "type", "key",
           "clipboard", "screenshot")
MAX_BYTES = 6000

SPEC = {"type": "function", "function": {
    "name": "window",
    "description": (
        "操控 Windows 桌面窗口（UI Automation）：列窗口 / 切前台 / 读控件树 / 触发控件 / "
        "点击 / 输入文本 / 按键 / 剪贴板 / 截图。仅 Windows；需在 /settings 打开 Computer Use。"
        "动作：list（列可见窗口，拿 hwnd）、focus（按 hwnd 或 title 切前台）、"
        "tree（读控件树，可 q 子串过滤，预算 120 节点/深度 8/2.5s）、"
        "invoke（按 name/contains/type/nth 触发控件）、click（按 name 定位控件中心点击，或直接 x,y）、"
        "type（按 name 用 ValuePattern 写值，失败或无 name 走剪贴板粘贴并恢复原剪贴板）、"
        "key（如 ctrl+c / enter / alt+f4）、clipboard（不带 text 读，带 text 写）、"
        "screenshot（存 PNG 到 path）。invoke/click/type/key 后会自动附界面树前后对比（delta）。"
        "注意：会真实移动鼠标/键盘并操作前台窗口；截图只看屏幕矩形，窗口被遮挡时不保证内容。"),
    "parameters": {"type": "object", "required": ["action"], "properties": {
        "action": {"type": "string", "enum": list(ACTIONS), "description": "动作"},
        "hwnd": {"type": "integer", "description": "窗口句柄（list 返回）"},
        "title": {"type": "string", "description": "按标题子串找窗口（未给 hwnd 时）"},
        "name": {"type": "string", "description": "控件 Name（精确）"},
        "contains": {"type": "string", "description": "控件 Name 包含子串"},
        "type": {"type": "string", "description": "控件类型，如 Button / Edit（ControlType）"},
        "nth": {"type": "integer", "description": "第几个匹配（0 起，默认 0）"},
        "text": {"type": "string", "description": "type 的文本 / clipboard 要写入的内容"},
        "keys": {"type": "string", "description": "key 的按键串，如 ctrl+c / enter / alt+f4"},
        "x": {"type": "integer", "description": "click 的屏幕 x（无 name 时）"},
        "y": {"type": "integer", "description": "click 的屏幕 y（无 name 时）"},
        "button": {"type": "string", "enum": ["left", "right"], "description": "click 按键"},
        "path": {"type": "string", "description": "screenshot 保存的 PNG 路径"},
        "q": {"type": "string", "description": "tree 的 focus 子串（只保留命中节点及祖先链）"},
        "max": {"type": "integer", "description": "tree 节点上限（默认 120）"},
        "depth": {"type": "integer", "description": "tree 最大深度（默认 8）"},
    }}}}


def _clean(s, limit: int = 120) -> str:
    text = " ".join(str(s if s is not None else "").split())
    if len(text) > limit:
        text = text[:limit - 1] + "…"
    return text.replace('"', "'")


def _cap(text: str, limit: int = MAX_BYTES) -> str:
    """按 UTF-8 字节数截断到 <= limit（默认 6KB）。"""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    keep = raw[:max(0, limit - 80)]
    return keep.decode("utf-8", "ignore").rstrip() + "\n…（已截断）"


def _render_list(res: dict) -> str:
    wins = (res or {}).get("windows") or []
    if not isinstance(wins, list) or not wins:
        return "window: 没有可见窗口"
    lines: list[str] = []
    for i, w in enumerate(wins[:40], 1):
        if not isinstance(w, dict):
            continue
        title = _clean(w.get("title"), 80)
        cls = _clean(w.get("cls"), 40)
        try:
            rect = [int(w.get(k) or 0) for k in ("x", "y", "w", "h")]
        except (TypeError, ValueError):
            rect = [0, 0, 0, 0]
        lines.append(
            f'#{i} hwnd={w.get("hwnd")} "{title}" cls={cls} pid={w.get("pid")} '
            f"[{rect[0]},{rect[1]} {rect[2]}x{rect[3]}]")
    return "\n".join(lines) if lines else "window: 没有可见窗口"


def _render_tree(tree: dict, max_nodes: int = 120, budget_s: float = 2.5) -> str:
    if not isinstance(tree, dict):
        tree = {"nodes": tree if isinstance(tree, list) else []}
    nodes = tree.get("nodes") or []
    lines: list[str] = []
    dlg = tree.get("nativeDialog")
    if dlg:
        lines.append(f'nativeDialog: "{_clean(dlg)}"')
    counter = [0]

    def walk(node, depth):
        if not isinstance(node, dict):
            return
        counter[0] += 1
        idx = counter[0]
        d = depth
        try:
            if "depth" in node and node.get("depth") is not None and not node.get("children"):
                d = int(node.get("depth"))
        except (TypeError, ValueError):
            pass
        indent = "  " * max(0, d)
        t = _clean(node.get("type") or "?")
        name = _clean(node.get("name") or "")
        parts = [f'{indent}#{idx} {t} "{name}"']
        aid = node.get("id")
        if aid not in (None, ""):
            parts.append(f"id={_clean(aid, 60)}")
        rect = node.get("rect")
        if isinstance(rect, (list, tuple)) and len(rect) >= 4:
            try:
                rx, ry, rw, rh = [int(v) for v in rect[:4]]
                parts.append(f"[{rx},{ry} {rw}x{rh}]")
            except (TypeError, ValueError):
                pass
        pats = node.get("patterns") or []
        if pats:
            parts.append("patterns=" + ",".join(_clean(p, 30) for p in pats))
        if node.get("password"):
            parts.append("password")
        try:
            rep = int(node.get("repeat") or 0)
        except (TypeError, ValueError):
            rep = 0
        if rep >= 2:
            parts.append(f"×{rep} @repeat({rep})")
        lines.append(" ".join(parts))
        for ch in (node.get("children") or []):
            walk(ch, depth + 1)

    for n in (nodes if isinstance(nodes, list) else [nodes]):
        walk(n, 0)
    if tree.get("truncated"):
        reason = str(tree.get("reason") or "").strip()
        note = f"（已达 {max_nodes} 节点 / {budget_s:g}s 预算"
        if reason:
            note += f"，{reason}"
        note += "：树已截断）"
        lines.append(note)
    return "\n".join(lines)


def _collect_counts(tree: dict) -> Counter:
    counts: Counter = Counter()

    def walk(node):
        if not isinstance(node, dict):
            return
        key = (str(node.get("type") or ""), str(node.get("name") or ""))
        try:
            rep = int(node.get("repeat") or 1)
        except (TypeError, ValueError):
            rep = 1
        counts[key] += max(1, rep)
        for ch in (node.get("children") or []):
            walk(ch)

    if isinstance(tree, dict):
        for n in (tree.get("nodes") or []):
            walk(n)
    return counts


def _diff_text(before: dict, after: dict) -> str:
    b = _collect_counts(before)
    a = _collect_counts(after)
    added = a - b
    removed = b - a
    if not added and not removed:
        return "界面树无变化（动作可能未生效：切到前台再试 / 换 invoke）"

    def fmt(counter: Counter) -> str:
        items = []
        for (typ, name), _cnt in list(counter.items())[:5]:
            items.append(f'{typ or "?"} "{_clean(name, 60)}"')
        if len(counter) > 5:
            items.append(f"…等 {len(counter)} 种")
        return ", ".join(items)

    parts = []
    if added:
        parts.append(f"新增 {sum(added.values())}（{fmt(added)}）")
    if removed:
        parts.append(f"消失 {sum(removed.values())}（{fmt(removed)}）")
    return "发生变化：" + "、".join(parts)


def _find_node(tree: dict, *, name=None, contains=None, typ=None, nth=0):
    if not isinstance(tree, dict):
        return None
    want_name = str(name) if name not in (None, "") else None
    want_contains = str(contains).lower() if contains not in (None, "") else None
    want_type = str(typ).lower() if typ not in (None, "") else None
    if want_type:
        want_type = want_type.replace("controltype.", "")
    matches: list[dict] = []

    def walk(node):
        if not isinstance(node, dict):
            return
        nm = str(node.get("name") or "")
        ok = True
        if want_name is not None and nm != want_name:
            ok = False
        if ok and want_contains is not None and want_contains not in nm.lower():
            ok = False
        if ok and want_type and str(node.get("type") or "").lower() != want_type:
            ok = False
        if ok:
            matches.append(node)
        for ch in (node.get("children") or []):
            walk(ch)

    for n in (tree.get("nodes") or []):
        walk(n)
    if not matches:
        return None
    try:
        i = int(nth or 0)
    except (TypeError, ValueError):
        i = 0
    if i < 0:
        i = 0
    if i >= len(matches):
        i = len(matches) - 1
    return matches[i]


def _target_desc(args: dict) -> str:
    parts = []
    for k in ("name", "contains", "type", "nth"):
        v = args.get(k)
        if v not in (None, ""):
            parts.append(f"{k}={v}")
    return " ".join(parts) or "(未给控件参数)"


def _resolve_hwnd(host, args: dict, *, required: bool = True):
    hwnd = args.get("hwnd")
    if hwnd not in (None, ""):
        try:
            return int(hwnd)
        except (TypeError, ValueError):
            raise win_host.WinError(f"WCU_E_ARG: hwnd 必须是整数：{hwnd!r}")
    title = str(args.get("title") or "").strip()
    if title:
        w = win_host.find_window(host, title=title)
        return int(w.get("hwnd"))
    if not required:
        return None
    # 没给 hwnd/title：只有一个可见窗口时就用它
    try:
        wins = (host.request("list") or {}).get("windows") or []
    except Exception:
        wins = []
    if len(wins) == 1 and isinstance(wins[0], dict):
        return int(wins[0].get("hwnd"))
    raise win_host.WinError("WCU_E_ARG: 需要 hwnd 或 title（先用 action=list 看窗口）")


def _light_tree(host, hwnd) -> dict | None:
    if hwnd is None:
        return None
    try:
        res = host.request("tree", {"hwnd": int(hwnd), "max": 60, "depth": 5})
        return res if isinstance(res, dict) else None
    except Exception:
        return None


def _delta_append(text: str, host, hwnd, before: dict | None) -> str:
    if before is None or hwnd is None:
        return text
    after = _light_tree(host, hwnd)
    if after is None:
        return text
    return text + "\n" + _diff_text(before, after)


def _payload(args: dict, hwnd: int, extra: tuple[str, ...] = ()) -> dict:
    out: dict = {"hwnd": int(hwnd)}
    for k in ("name", "contains", "type", "nth") + extra:
        v = args.get(k)
        if v not in (None, ""):
            out[k] = v
    return out


def _paste(host, text: str) -> dict:
    """剪贴板粘贴并恢复原剪贴板（PS 端也会保存/恢复；这里兜底保证 old 值回来）。"""
    old = None
    had_old = False
    try:
        r = host.request("clip", {})
        if isinstance(r, dict) and "text" in r:
            old = r.get("text")
            had_old = True
    except Exception:
        pass
    try:
        res = host.request("type", {"text": text})
    finally:
        if had_old:
            try:
                host.request("clip", {"text": "" if old is None else str(old)})
            except Exception:
                pass
    return res if isinstance(res, dict) else {"ok": True}


def _run(host, ctx, action: str, args: dict) -> str:
    if action == "list":
        return _render_list(host.request("list"))

    if action == "focus":
        hwnd = _resolve_hwnd(host, args)
        res = host.request("focus", {"hwnd": hwnd})
        if res.get("ok") is False:
            return f"window: 切换前台失败（hwnd={hwnd}）"
        fg = _clean(res.get("fg") or "", 80)
        return f"前台：{fg or f'hwnd={hwnd}'}"

    if action == "tree":
        hwnd = _resolve_hwnd(host, args)
        try:
            mx = int(args.get("max") or 120)
        except (TypeError, ValueError):
            mx = 120
        try:
            dp = int(args.get("depth") or 8)
        except (TypeError, ValueError):
            dp = 8
        payload = {"hwnd": hwnd, "max": mx, "depth": dp}
        if args.get("q"):
            payload["q"] = str(args["q"])
        res = host.request("tree", payload)
        text = _render_tree(res, max_nodes=mx)
        return text or "（空控件树）"

    if action == "invoke":
        if not any(args.get(k) not in (None, "") for k in ("name", "contains", "type")):
            return "window: invoke 需要 name / contains / type"
        hwnd = _resolve_hwnd(host, args)
        before = _light_tree(host, hwnd)
        res = host.request("invoke", _payload(args, hwnd))
        if res.get("ok") is False:
            return f"window: invoke 失败：{res.get('error') or '未知错误'}"
        how = res.get("how") or "Invoke"
        typ = _clean(res.get("type") or args.get("type") or "控件", 40)
        nm = _clean(res.get("name") or args.get("name") or args.get("contains") or "", 80)
        text = f'已触发 {how}：{typ} "{nm}"'
        return _delta_append(text, host, hwnd, before)

    if action == "click":
        button = str(args.get("button") or "left")
        has_target = any(args.get(k) not in (None, "") for k in ("name", "contains", "type"))
        if not has_target:
            if args.get("x") is None or args.get("y") is None:
                return "window: click 需要 name/contains/type，或 x 与 y"
            try:
                cx, cy = int(args["x"]), int(args["y"])
            except (TypeError, ValueError):
                return "window: click 的 x / y 必须是整数"
            try:
                hwnd = _resolve_hwnd(host, args, required=False)
            except Exception:
                hwnd = None
            before = _light_tree(host, hwnd)
            res = host.request("click", {"x": cx, "y": cy, "button": button})
            if res.get("ok") is False:
                return f"window: click 失败：{res.get('error') or '未知错误'}"
            text = f"已点击 ({cx},{cy})（{button}）"
            return _delta_append(text, host, hwnd, before)
        hwnd = _resolve_hwnd(host, args)
        before = _light_tree(host, hwnd)
        target = _find_node(before or {}, name=args.get("name"), contains=args.get("contains"),
                            typ=args.get("type"), nth=args.get("nth"))
        if target is None:
            p = {"hwnd": hwnd, "max": 120, "depth": 8}
            q = args.get("name") or args.get("contains")
            if q:
                p["q"] = str(q)
            try:
                full = host.request("tree", p)
            except Exception:
                full = None
            if isinstance(full, dict):
                if before is None:
                    before = full
                target = _find_node(full, name=args.get("name"),
                                    contains=args.get("contains"),
                                    typ=args.get("type"), nth=args.get("nth"))
        if target is None:
            return f"window: 找不到控件 {_target_desc(args)}（先用 action=tree 看控件）"
        rect = target.get("rect")
        if not (isinstance(rect, (list, tuple)) and len(rect) >= 4):
            return f"window: 控件 {_target_desc(args)} 没有位置（rect）"
        try:
            rx, ry, rw, rh = [int(v) for v in rect[:4]]
        except (TypeError, ValueError):
            return f"window: 控件 {_target_desc(args)} 的 rect 无效"
        cx, cy = rx + rw // 2, ry + rh // 2
        res = host.request("click", {"x": cx, "y": cy, "button": button})
        if res.get("ok") is False:
            return f"window: click 失败：{res.get('error') or '未知错误'}"
        nm = _clean(target.get("name") or "", 80)
        typ = _clean(target.get("type") or "控件", 40)
        text = f'已点击：{typ} "{nm}" 中心 ({cx},{cy})（{button}）'
        return _delta_append(text, host, hwnd, before)

    if action == "type":
        text = args.get("text")
        text = "" if text is None else str(text)
        hwnd = _resolve_hwnd(host, args)
        before = _light_tree(host, hwnd)
        has_target = any(args.get(k) not in (None, "") for k in ("name", "contains", "type"))
        detail = ""
        if has_target:
            res = None
            try:
                res = host.request("setval", _payload(args, hwnd, extra=("text",)))
            except Exception:
                res = None
            if isinstance(res, dict) and res.get("ok"):
                verified = "true" if res.get("verified") else "false"
                detail = f'已输入（setval，verified={verified}）：{_clean(text, 40)}'
                preview = res.get("preview")
                if preview not in (None, ""):
                    detail += f" · 当前值：{_clean(preview, 80)}"
                return _delta_append(detail, host, hwnd, before)
        res = _paste(host, text)
        if res.get("ok") is False:
            return f"window: 输入失败：{res.get('error') or '未知错误'}"
        detail = f"已输入（粘贴）：{_clean(text, 40)}"
        return _delta_append(detail, host, hwnd, before)

    if action == "key":
        keys = str(args.get("keys") or "").strip()
        if not keys:
            return "window: key 需要 keys（如 ctrl+c / enter / alt+f4）"
        try:
            hwnd = _resolve_hwnd(host, args, required=False)
        except Exception:
            hwnd = None
        before = _light_tree(host, hwnd)
        res = host.request("keys", {"keys": keys})
        if res.get("ok") is False:
            return f"window: 按键失败：{res.get('error') or '未知错误'}"
        detail = f"已发送按键：{_clean(keys, 40)}"
        return _delta_append(detail, host, hwnd, before)

    if action == "clipboard":
        if "text" in args and args.get("text") is not None:
            t = str(args["text"])
            res = host.request("clip", {"text": t})
            if res.get("ok") is False:
                return f"window: 剪贴板失败：{res.get('error') or '未知错误'}"
            return f"已写入剪贴板（{len(t)} 字）"
        res = host.request("clip", {})
        t = str(res.get("text") or "")
        return "剪贴板：" + (_clean(t, 2000) if t else "（空）")

    if action == "screenshot":
        path = str(args.get("path") or "").strip()
        if not path:
            base = Path(ctx.artifacts_dir) if ctx is not None else Path(".")
            path = str(base / f"window-{time.strftime('%Y%m%d-%H%M%S')}.png")
        payload = {"path": path}
        if args.get("hwnd") not in (None, ""):
            try:
                payload["hwnd"] = int(args["hwnd"])
            except (TypeError, ValueError):
                return f"window: hwnd 必须是整数：{args.get('hwnd')!r}"
        res = host.request("shot", payload)
        if res.get("ok") is False:
            return f"window: 截图失败：{res.get('error') or '未知错误'}"
        out_path = res.get("path") or path
        return (f"截图已保存：{out_path}（{res.get('w', '?')}x{res.get('h', '?')}；"
                "窗口被遮挡时不保证内容）")

    return "window: 未知 action（可用：" + " / ".join(ACTIONS) + "）"


def _dispatch(host, ctx, args: dict) -> str:
    args = args if isinstance(args, dict) else {}
    if host is None:
        return "window: 仅 Windows 支持（且需在 /settings 打开 Computer Use）"
    action = str(args.get("action") or "").strip().lower()
    if action not in ACTIONS:
        return "window: 未知 action（可用：" + " / ".join(ACTIONS) + "）"
    try:
        out = _run(host, ctx, action, args)
    except win_host.WinUnsupported:
        return "window: 仅 Windows 支持"
    except win_host.WinError as e:
        return f"window: {e}"
    except Exception as e:
        return f"window: {type(e).__name__}: {e}"
    return _cap(str(out))


def register(reg: Registry, ctx: BuildContext) -> None:
    host = None
    try:
        host = win_host.get_host()
    except Exception:
        host = None
    ctx.extras["win_host"] = host
    reg.add("window", SPEC, lambda args: _dispatch(host, ctx, args or {}))
