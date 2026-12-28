import asyncio,threading
from types import SimpleNamespace
import pytest
from cici_lite import Result
from cici_lite.events import Event
textual=pytest.importorskip('textual')
from cici_lite.tui import LiteTUI
from textual.widgets import Markdown,Static

class MockChat:
    def __init__(self,blocking=False):
        self.model='mock-v1'; self.rounds=0; self.on_event=None; self.calls=[]; self.stopped=False; self.resets=0
        self.kernel=SimpleNamespace(request_stop=self._stop); self.blocking=blocking; self.started=threading.Event(); self.release=threading.Event()
    def _stop(self): self.stopped=True
    def ask(self,text):
        self.calls.append(text); self.rounds+=1; self.started.set()
        if self.blocking: self.release.wait(2)
        if self.on_event: self.on_event(Event('assistant',1,{'content':f'回答 {text}'}))
        return Result(reason='answer',answer=f'回答 {text}',steps=1)
    def reset(self): self.resets+=1; self.rounds=0
    def close(self): pass

def texts(app):
    out=[str(w.render()) for w in app.query(Static)]
    out += [str(getattr(w,'source',w.render())) for w in app.query(Markdown)]
    return '\n'.join(out)

def test_submit_renders_answer_and_finish(): asyncio.run(_test_submit_renders_answer_and_finish())
async def _test_submit_renders_answer_and_finish():
    chat=MockChat(); app=LiteTUI(chat)
    async with app.run_test() as pilot:
        await pilot.click('#entry'); await pilot.press('h','i','enter'); await pilot.pause(0.2)
        shown=texts(app)
        assert '回答 hi' in shown and '· answer · 1 步' in shown and not app._busy

def test_busy_input_does_not_start_second_turn(): asyncio.run(_test_busy_input_does_not_start_second_turn())
async def _test_busy_input_does_not_start_second_turn():
    chat=MockChat(blocking=True); app=LiteTUI(chat)
    async with app.run_test() as pilot:
        await pilot.click('#entry'); await pilot.press('h','i','enter'); await pilot.pause(0.1)
        await pilot.press('n','o','enter'); await pilot.pause(0.1)
        assert len(chat.calls)==1 and '还在处理上一句' in texts(app)
        chat.release.set(); await pilot.pause(0.2)

def test_escape_interrupts_current_turn(): asyncio.run(_test_escape_interrupts_current_turn())
async def _test_escape_interrupts_current_turn():
    chat=MockChat(); app=LiteTUI(chat)
    async with app.run_test() as pilot:
        app._busy=True; await pilot.press('escape')
        assert chat.stopped and '已请求中断' in texts(app)

def test_new_clear_quit_and_event_rendering(): asyncio.run(_test_new_clear_quit_and_event_rendering())
async def _test_new_clear_quit_and_event_rendering():
    chat=MockChat(); app=LiteTUI(chat)
    async with app.run_test() as pilot:
        app._on_event(Event('tool_start',1,{'arguments':{'command':'echo hi'}}))
        app._on_event(Event('compacted',1,{'ok':True,'how':'prune'}))
        assert '⚙ bash' in texts(app) and '已压缩上下文' in texts(app)
        await pilot.click('#entry')
        for char in '/new': await pilot.press(char)
        await pilot.press('enter'); await pilot.pause()
        assert chat.resets==1 and '已开新对话' in texts(app) and '⚙ bash' not in texts(app)
        await pilot.press('ctrl+q')
