"""window_tool 单测：monkeypatch 假 host，不碰真桌面。"""
from __future__ import annotations

import unittest

from cici.tools import window_tool


class FakeHost:
    def __init__(self, responder) -> None:
        self.responder = responder
        self.calls: list[tuple[str, dict]] = []

    def request(self, op, args=None, timeout=None):
        args = dict(args or {})
        self.calls.append((op, args))
        out = self.responder(op, args, self)
        if isinstance(out, Exception):
            raise out
        return out


def _node(typ, name, rect=None, pats=None, children=None, **kw):
    n = {"type": typ, "name": name, "patterns": pats or [], "children": children or []}
    if rect is not None:
        n["rect"] = rect
    n.update(kw)
    return n


def _tree(nodes=None, dlg=None, truncated=False, reason=""):
    out = {"nodes": nodes or [], "truncated": truncated}
    if reason:
        out["reason"] = reason
    if dlg:
        out["nativeDialog"] = dlg
    return out


def _sample_tree():
    return _tree([
        _node("Window", "记事本", [400, 300, 800, 600], children=[
            _node("MenuBar", "应用程序", [400, 300, 800, 30]),
            _node("Edit", "文本编辑器", [410, 330, 780, 560],
                  ["Value", "ScrollItem"], id="edit1"),
            _node("Button", "保存", [1200, 300, 80, 30], ["Invoke"]),
            _node("Pane", "工具项", [0, 0, 10, 10], repeat=12),
        ]),
    ])


class TestWindowTool(unittest.TestCase):
    def test_no_host_means_windows_only(self):
        out = window_tool._dispatch(None, None, {"action": "list"})
        self.assertIn("仅 Windows", out)

    def test_list_and_tree_rendering(self):
        def responder(op, args, host):
            if op == "list":
                return {"windows": [
                    {"hwnd": 11, "title": "记事本", "cls": "Notepad", "pid": 100,
                     "x": 10, "y": 20, "w": 800, "h": 600},
                    {"hwnd": 12, "title": "另存为", "cls": "#32770", "pid": 100,
                     "x": 0, "y": 0, "w": 400, "h": 300},
                ]}
            if op == "tree":
                t = _sample_tree()
                t["nativeDialog"] = "另存为"
                t["truncated"] = True
                t["reason"] = "nodes"
                return t
            return {}

        host = FakeHost(responder)
        out = window_tool._dispatch(host, None, {"action": "list"})
        self.assertIn("#1 hwnd=11", out)
        self.assertIn('"记事本"', out)
        self.assertIn("cls=Notepad", out)
        self.assertIn("#2 hwnd=12", out)

        out = window_tool._dispatch(host, None, {"action": "tree", "hwnd": 11,
                                                 "q": "保存"})
        self.assertIn('nativeDialog: "另存为"', out)
        self.assertIn('#1 Window "记事本" [400,300 800x600]', out)
        self.assertIn('Edit "文本编辑器" id=edit1', out)
        self.assertIn("patterns=Value,ScrollItem", out)
        self.assertIn("×12 @repeat(12)", out)
        self.assertIn("已达 120 节点 / 2.5s 预算", out)
        tree_call = [a for op, a in host.calls if op == "tree"][-1]
        self.assertEqual(tree_call.get("q"), "保存")

    def test_invoke_delta_changed_and_unchanged(self):
        trees = [
            _tree([_node("Window", "W", children=[
                _node("Button", "保存"), _node("Dialog", "另存为")])]),
            _tree([_node("Window", "W", children=[
                _node("Button", "保存"), _node("Button", "已保存")])]),
        ]

        def responder(op, args, host):
            if op == "tree":
                return trees.pop(0) if trees else _tree([])
            if op == "invoke":
                return {"ok": True, "how": "Invoke", "type": "Button", "name": "保存"}
            return {}

        host = FakeHost(responder)
        out = window_tool._dispatch(host, None, {
            "action": "invoke", "hwnd": 1, "name": "保存"})
        self.assertIn("已触发 Invoke", out)
        self.assertIn("发生变化：", out)
        self.assertIn('新增 1（Button "已保存"）', out)
        self.assertIn('消失 1（Dialog "另存为"）', out)

        same = _sample_tree()
        host2 = FakeHost(lambda op, args, h: (
            same if op == "tree" else
            {"ok": True, "how": "Invoke", "type": "Button", "name": "保存"}))
        out2 = window_tool._dispatch(host2, None, {
            "action": "invoke", "hwnd": 1, "name": "保存"})
        self.assertIn("界面树无变化", out2)

    def test_type_setval_and_paste_fallback_restores_clipboard(self):
        clip = {"v": "OLD", "ops": []}

        def responder(op, args, host):
            clip["ops"].append((op, dict(args)))
            if op == "tree":
                return _sample_tree()
            if op == "setval":
                return {"ok": False, "error": "WCU_E_NOPATTERN: no Value"}
            if op == "clip":
                if "text" in args:
                    clip["v"] = args["text"]
                    return {"ok": True}
                return {"ok": True, "text": clip["v"]}
            if op == "type":
                clip["v"] = args["text"]
                return {"ok": True, "how": "paste"}
            return {}

        host = FakeHost(responder)
        out = window_tool._dispatch(host, None, {
            "action": "type", "hwnd": 7, "name": "文件名", "text": "a.txt"})
        ops = [o for o, _ in clip["ops"]]
        self.assertIn("setval", ops)
        self.assertIn("type", ops)
        setval_args = next(a for o, a in clip["ops"] if o == "setval")
        self.assertEqual(setval_args["name"], "文件名")
        self.assertEqual(setval_args["text"], "a.txt")
        self.assertEqual(clip["v"], "OLD")       # 粘贴后恢复原剪贴板
        self.assertIn("已输入", out)
        self.assertIn("粘贴", out)

        # setval 成功时不走粘贴
        ops2 = []

        def responder2(op, args, host):
            ops2.append(op)
            if op == "tree":
                return _sample_tree()
            if op == "setval":
                return {"ok": True, "verified": True, "preview": "a.txt"}
            if op == "clip":
                return {"ok": True, "text": "x"}
            return {}

        host2 = FakeHost(responder2)
        out2 = window_tool._dispatch(host2, None, {
            "action": "type", "hwnd": 7, "name": "文件名", "text": "a.txt"})
        self.assertIn("setval", ops2)
        self.assertNotIn("type", ops2)
        self.assertIn("verified=true", out2)
        self.assertIn("a.txt", out2)

    def test_click_with_name_locates_center_then_clicks(self):
        tree = _tree([_node("Window", "W", children=[
            _node("Button", "保存", [100, 200, 80, 30], ["Invoke"])])])

        def responder(op, args, host):
            if op == "tree":
                return tree
            if op == "click":
                return {"ok": True, "x": args.get("x"), "y": args.get("y")}
            return {}

        host = FakeHost(responder)
        out = window_tool._dispatch(host, None, {
            "action": "click", "hwnd": 9, "name": "保存"})
        ops = [o for o, _ in host.calls]
        self.assertLess(ops.index("tree"), ops.index("click"))
        click_args = next(a for o, a in host.calls if o == "click")
        self.assertEqual((click_args["x"], click_args["y"]), (140, 215))
        self.assertEqual(click_args["button"], "left")
        self.assertIn("已点击", out)
        self.assertIn("Button", out)
        self.assertIn("(140,215)", out)

        # 只有 x,y → 直接点
        out2 = window_tool._dispatch(host, None, {
            "action": "click", "hwnd": 9, "x": 10, "y": 20, "button": "right"})
        self.assertIn("(10,20)", out2)
        last_click = [a for o, a in host.calls if o == "click"][-1]
        self.assertEqual((last_click["x"], last_click["y"]), (10, 20))
        self.assertEqual(last_click["button"], "right")

    def test_key_clipboard_screenshot_and_error_text(self):
        def responder(op, args, host):
            if op == "keys":
                return {"ok": True, "keys": args.get("keys")}
            if op == "clip":
                if "text" in args:
                    return {"ok": True, "set": True}
                return {"ok": True, "text": "hello"}
            if op == "shot":
                return {"ok": True, "path": args.get("path"), "w": 640, "h": 480}
            return {}

        host = FakeHost(responder)
        out = window_tool._dispatch(host, None, {"action": "key", "keys": "ctrl+c"})
        self.assertIn("已发送按键：ctrl+c", out)

        out = window_tool._dispatch(host, None, {"action": "clipboard"})
        self.assertIn("剪贴板：hello", out)
        out = window_tool._dispatch(host, None, {"action": "clipboard", "text": "new"})
        self.assertIn("已写入剪贴板", out)

        out = window_tool._dispatch(host, None, {
            "action": "screenshot", "path": "/tmp/a.png", "hwnd": 7})
        self.assertIn("截图已保存：/tmp/a.png", out)
        self.assertIn("640x480", out)

        def boom(op, args, host):
            raise RuntimeError("boom")

        out = window_tool._dispatch(FakeHost(boom), None, {"action": "list"})
        self.assertTrue(out.startswith("window: "))
        self.assertIn("RuntimeError", out)
        self.assertIn("boom", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
