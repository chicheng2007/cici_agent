from __future__ import annotations
import threading
from textual.app import App,ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Input,Markdown,Static
class LiteTUI(App):
    CSS='''
    #topbar { height: 1; background: $primary; color: $text; padding: 0 1; }
    #log { height: 1fr; padding: 0 1; }
    #entry { dock: bottom; height: 3; }
    #status { dock: bottom; height: 1; color: $text-muted; }
    .user { color: $accent; margin-top: 1; }
    .tool { color: $warning; }
    .system { color: $text-muted; }
    '''
    BINDINGS=[Binding('escape','interrupt',show=False),Binding('ctrl+q','quit',show=False)]
    def __init__(self,chat,*,title='Cici Lite'): super().__init__(); self.title=title; self.chat=chat; self._busy=False; self.chat.on_event=self._emit_event
    def compose(self)->ComposeResult: yield Static('',id='topbar'); yield VerticalScroll(id='log'); yield Input(placeholder='说点什么… /help',id='entry'); yield Static('Enter 发送 · Esc 中断 · Ctrl+Q 退出',id='status')
    def on_mount(self)->None: self._topbar(); self._sys(f'Cici Lite 已就绪（模型 {self.chat.model} · bash）'); self._focus()
    def _focus(self): self.query_one('#entry',Input).focus()
    def _topbar(self): busy=' · 处理中…' if self._busy else ''; self.query_one('#topbar',Static).update(f'Cici Lite · {self.chat.model} · {getattr(self.chat,"rounds",0)} 轮{busy}')
    def _log(self,text,classes='system'): log=self.query_one('#log',VerticalScroll); log.mount(Static(text,classes=classes)); log.scroll_end(animate=False)
    def _sys(self,text): self._log(text,'system')
    def _log_user(self,text): self._log(f'你> {text}','user')
    def _log_assistant(self,text):
        if not text: return
        log=self.query_one('#log',VerticalScroll); log.mount(Markdown(text)); log.scroll_end(animate=False)
    def _emit_event(self,event): self.call_from_thread(self._on_event,event)
    def _on_event(self,event):
        get=event.get if isinstance(event,dict) else lambda key,default=None:getattr(event,key,default) if key=='kind' else event.data.get(key,default)
        kind=get('kind') or get('type')
        if kind=='tool_start':
            args=get('arguments',{}); command=args.get('command','') if isinstance(args,dict) else str(args)
            self._log(f'⚙ bash  {command[:80]}','tool')
        elif kind=='assistant': self._log_assistant(str(get('content','') or ''))
        elif kind=='compacted' and get('ok',True) and get('how')!='noop': self._sys('· 已压缩上下文')
        elif kind=='fatal': self._sys(f"✗ {get('error','模型错误')}")
    async def on_input_submitted(self,message:Input.Submitted):
        text=(message.value or '').strip(); message.input.value=''
        if not text: return
        if text.startswith('/'):
            self._command(text); return
        if self._busy:
            self._sys('· 还在处理上一句（Esc 可中断）'); return
        self._log_user(text); self._busy=True; self._topbar()
        threading.Thread(target=self._run_turn,args=(text,),daemon=True).start()
    def _run_turn(self,text):
        result=None
        try: result=self.chat.ask(text)
        except Exception as exc: self._emit_event({'kind':'fatal','error':str(exc)})
        finally: self.call_from_thread(self._turn_done,result)
    def _turn_done(self,result): self._busy=False; result is not None and self._sys(f'· {result.reason} · {result.steps} 步 · ¥{result.cost:.4f}'); self._topbar(); self._focus()
    def action_interrupt(self):
        if self._busy:
            self.chat.kernel.request_stop(); self._sys('· 已请求中断（当前步收尾后生效）')
    def _command(self,text):
        command=text[1:].strip().lower()
        if command in ('exit','quit'): self.exit()
        elif command=='new':
            self.chat.reset(); self.query_one('#log',VerticalScroll).remove_children(); self._sys('已开新对话')
        else: self._sys('/help  /new  /exit')
