"""通用选择菜单单测（纯单元，无 App）：渲染窗口 / 移动 / 输入协议。"""
from __future__ import annotations

from agentui.menus import SUGGEST_VISIBLE, Menu, suggest_window


def _label(i: int, item, hi: bool) -> str:
    return f"{'[#7dd3fc]›[/]' if hi else ' '} {i + 1}. {item}"


def test_render_scroll_window_and_hint():
    m = Menu("demo", [f"item{i}" for i in range(9)], _label, idx=8)
    lines = m.render().splitlines()
    assert lines[0] == "[dim]  ↑ 还有 3 条[/]"
    assert len(lines) == 1 + SUGGEST_VISIBLE + 1   # 上提示 + 6 行窗口 + hint
    assert not any("↓ 还有" in ln for ln in lines)
    assert lines[-1] == m.hint
    assert "9. item8" in lines[-2] and "›" in lines[-2]
    assert "4. item3" in lines[1] and "›" not in lines[1]


def test_move_wraps_around():
    m = Menu("demo", [1, 2, 3], _label)
    m.move(-1)
    assert m.idx == 2
    m.move(1)
    assert m.idx == 0
    m.move(1)
    assert m.idx == 1


def test_handle_enter_and_number_pick():
    m = Menu("demo", ["a", "b", "c", "d", "e"], _label, idx=2)
    assert m.handle("") == "pick"
    assert m.idx == 2
    m.idx = 0
    assert m.handle("3") == "pick"
    assert m.idx == 2


def test_handle_bad_number_and_cancel_callback():
    called = []
    m = Menu("demo", ["a", "b"], _label, on_cancel=lambda: called.append(1))
    assert m.handle("99") == "bad"
    assert called == []
    assert m.handle("q") == "cancel"
    assert called == [1]
    assert m.handle(" 取消 ") == "cancel"
    assert called == [1, 1]


def test_handle_raw_fallback():
    caught = []
    m_raw = Menu("demo", ["a"], _label, on_pick=caught.append, raw_fallback=True)
    assert m_raw.handle("mytag") == "raw"
    assert caught == []                     # handle 只判定，不调用 on_pick
    assert m_raw.handle("99") == "bad"      # 数字仍优先按编号判断
    m_plain = Menu("demo", ["a"], _label)
    assert m_plain.handle("mytag") == "none"
    assert m_plain.handle("3") == "bad"
    assert m_plain.handle("1") == "pick"


def test_empty_items_render_and_move_safe():
    m = Menu("demo", [], _label)
    assert m.render() == ""
    m.move(1)
    m.move(-1)
    assert m.idx == 0
    assert m.handle("") == "none"
    assert m.handle("1") == "none"


def test_suggest_window():
    assert suggest_window(9, 8, SUGGEST_VISIBLE) == (3, 6)
    assert suggest_window(9, 0, SUGGEST_VISIBLE) == (0, 6)
    assert suggest_window(9, 3, SUGGEST_VISIBLE) == (0, 6)
    assert suggest_window(3, 2, SUGGEST_VISIBLE) == (0, 3)
    assert suggest_window(0, 0, SUGGEST_VISIBLE) == (0, 0)
    assert suggest_window(9, 8, 0) == (0, 0)


def test_menu_defaults_and_custom_hint():
    m = Menu("demo", ["a"], _label)
    assert m.raw_fallback is False
    assert m.close_on_pick is True
    assert m.visible == SUGGEST_VISIBLE
    assert m.hint == "↑↓ 移动 · Enter/数字 选择 · q/Esc 取消"
    s = Menu("settings", ["k"], _label, close_on_pick=False, hint="自定义 hint")
    assert s.render().splitlines()[-1] == "自定义 hint"
