from __future__ import annotations
import argparse,signal,sys,threading,time
from pathlib import Path
from . import __version__
from .chat import Chat
from .jsonl import run_jsonl
from .llm import ConfigError
def parser(): p=argparse.ArgumentParser(prog='python -m cici_lite',description='单工具 bash · 长交互式多轮对话 · 自动压缩 · JSONL 续聊'); p.add_argument('task',nargs='?',help='一句话任务；省略则进入 REPL'); p.add_argument('--workdir',default='.',help='bash 工作区，默认 .'); p.add_argument('--model',default=None,help='模型名，默认 CICI_MODEL 或 deepseek-flash'); p.add_argument('--steps',type=int,default=60,help='每轮最大步数，默认 60'); p.add_argument('--cost',type=float,default=None,help='每轮成本预算'); p.add_argument('--seconds',type=float,default=None,help='每轮秒数预算'); p.add_argument('--tool-timeout',type=float,default=120,help='bash 默认超时，默认 120，最大 600'); group=p.add_mutually_exclusive_group(); group.add_argument('--compress',dest='compress',action='store_true',help='自动压缩（默认）'); group.add_argument('--no-compress',dest='compress',action='store_false',help='关闭自动压缩'); p.set_defaults(compress=True); p.add_argument('--continue',dest='continue_from',metavar='FILE',help='从 JSONL 接着聊'); p.add_argument('--transcript',metavar='FILE',help='记录路径，默认 runs/lite-<时间>.jsonl'); p.add_argument('--tui',action='store_true',help='使用可选 Textual TUI'); p.add_argument('--jsonl',action='store_true',help='JSONL over stdio 协议（给 cici_hub 当子进程驱动；不打印人类可读输出）'); p.add_argument('--version',action='version',version=f'cici_lite {__version__}'); return p
def print_event(event)->None:
    if event.kind=='tool_start':
        args=event.data.get('arguments',{}); command=args.get('command','') if isinstance(args,dict) else str(args)
        print(f'⚙ bash  {command[:80]}',flush=True)
    elif event.kind=='assistant' and event.data.get('content'):
        print(event.data['content'],flush=True)
    elif event.kind=='compacted' and event.data.get('ok') and event.data.get('how')!='noop':
        print('· 已压缩上下文',flush=True)
    elif event.kind=='retry': print(f"↻ {event.data.get('error','模型重试')}",flush=True)
def soft_stop_handler(chat,state):
    """第一次 SIGINT 软停本轮；同轮第二次退出 REPL。"""
    def handler(signum,frame):
        state['count']+=1
        if state['count']==1:
            chat.kernel.request_stop(); print('\n· 已请求中断（当前步收尾后生效）；再按一次退出',flush=True)
        else: raise KeyboardInterrupt
    return handler
def default_transcript()->Path: return Path('runs')/f"lite-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
def make_chat(args):
    transcript=None if args.continue_from else (Path(args.transcript) if args.transcript else default_transcript())
    chat=Chat(workspace=args.workdir,model=args.model,transcript=transcript,steps=args.steps,cost=args.cost,
        seconds=args.seconds,tool_timeout=args.tool_timeout,compress=args.compress,on_event=print_event)
    if args.continue_from: chat.resume_from(args.continue_from)
    return chat
def finish(result,chat): print(f'· {result.reason} · {result.steps} 步 · ¥{result.cost:.4f} · 上下文 {len(chat.messages)} 条',flush=True)
def repl(chat)->int:
    try:
        import readline  # noqa: F401
    except ImportError: pass
    status=0
    print('Cici Lite · /help 查看命令 · Ctrl+C 软停本轮 · Ctrl+D 退出')
    while True:
        try: text=input('你> ').strip()
        except EOFError: print(); break
        except KeyboardInterrupt: print('\n· /exit 退出'); continue
        if not text: continue
        if text.startswith('/'):
            command=text[1:].strip().lower()
            if command in ('exit','quit'): break
            if command=='new': chat.reset(); print(f'· 已开新对话（{chat.transcript}）')
            else: print('/help  /new  /exit')
            continue
        state={'count':0}; previous=None; installed=threading.current_thread() is threading.main_thread()
        if installed:
            previous=signal.getsignal(signal.SIGINT); signal.signal(signal.SIGINT,soft_stop_handler(chat,state))
        try:
            result=chat.ask(text); finish(result,chat)
            if result.reason=='fatal': status=1
        except KeyboardInterrupt: print('\n· 已退出当前对话'); break
        finally:
            if installed: signal.signal(signal.SIGINT,previous)
    return status
def main(argv=None)->int:
    args=parser().parse_args(argv)
    try: chat=make_chat(args)
    except ConfigError as e: print(e,file=sys.stderr); return 2
    except Exception as e: print(f'{type(e).__name__}: {e}',file=sys.stderr); return 1
    try:
        if args.jsonl:
            return run_jsonl(chat)
        if args.tui:
            try:
                from .tui import LiteTUI
            except ImportError:
                print('未安装 Textual：pip install textual',file=sys.stderr); return 2
            LiteTUI(chat).run(); return 0
        if args.task:
            result=chat.ask(args.task); finish(result,chat); return 0 if result.ok else 1
        return repl(chat)
    finally:
        path=chat.transcript; chat.close()
        if path and not args.jsonl: print(f'· transcript: {path}')
if __name__=='__main__': raise SystemExit(main())
