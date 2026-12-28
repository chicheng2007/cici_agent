"""cici_lite：单工具 bash、长交互式多轮对话与轻量 TUI。"""
from __future__ import annotations
import os
from pathlib import Path
from .bash import BASH_SPEC, SPECS, TOOL_NAMES, build
from .compress import Compressor
from .chat import Chat
from .events import Event
from .kernel import Kernel
from .llm import ConfigError, LLM, LLMError, MockLLM, OpenAILLM, answer, call, load_env
from .models import Budget, Result, Task
from .prompt import system_prompt
from .record import (FORMAT_VERSION, FormatError, Recorder, load_messages, load_meta,
                     load_state, read_events)
__version__='0.1.0'
def _make_llm(llm,model,base_url,api_key): return llm if llm is not None else OpenAILLM(**load_env(base_url=base_url,api_key=api_key,model=model))
def _model_name(llm,model): return model or getattr(llm,'model',None) or os.environ.get('CICI_MODEL','deepseek-flash')
def _show_event(event:Event)->None:
    if event.kind=='tool_start':
        command=event.data.get('arguments',{}).get('command','')
        print(f"⚙ {event.data.get('name','bash')} {command}",flush=True)
    elif event.kind=='retry': print(f"↻ 模型重试：{event.data.get('error','')}",flush=True)
    elif event.kind=='compacted' and event.data.get('ok') and event.data.get('how')!='noop':
        print(f"▣ 上下文已压缩：{event.data.get('before')} → {event.data.get('after')} 条",flush=True)
def _assemble(instruction,workspace,model,steps,seconds,timeout,cost,save,compress,on_event,quiet,
              llm,base_url,api_key,stream):
    backend=_make_llm(llm,model,base_url,api_key)
    name=_model_name(backend,model)
    ws=Path(workspace).resolve()
    specs,dispatch=build(ws,default_timeout=timeout)
    recorder=Recorder(save,model=name) if save else None
    def emit(event): on_event(event) if on_event is not None else (None if quiet else _show_event(event))
    kernel=Kernel(backend,dispatch,tools=specs,
        system=system_prompt(ws,tool_names=('bash',),model=name,provider='deepseek'),
        recorder=recorder,on_event=emit,stream=stream)
    if compress: Compressor(backend,trigger_units=12,keep_last_units=4).attach(kernel)
    task=Task(instruction=instruction,workspace=ws,budget=Budget(steps=steps,seconds=seconds,cost=cost))
    return kernel,task
def run(instruction:str,workspace:str|Path='.',model:str|None=None,steps:int=40,
        seconds:float|None=300,timeout:float=120,cost:float|None=None,save:str|Path|None=None,
        compress:bool=False,on_event=None,quiet:bool=False,*,llm=None,base_url:str|None=None,
        api_key:str|None=None,stream:bool=False)->Result:
    """执行一条指令；传 llm=MockLLM(...) 可完全离线运行。"""
    kernel,task=_assemble(instruction,workspace,model,steps,seconds,timeout,cost,save,compress,
                          on_event,quiet,llm,base_url,api_key,stream)
    try: return kernel.run(task)
    finally: kernel.close()
def resume(path:str|Path,workspace:str|Path='.',model:str|None=None,steps:int=40,
           seconds:float|None=300,timeout:float=120,cost:float|None=None,compress:bool=False,
           on_event=None,quiet:bool=False,*,llm=None,base_url:str|None=None,api_key:str|None=None,
           instruction:str|None=None,stream:bool=False)->Result:
    """从 JSONL 续跑，记录继续追加到原文件。"""
    kernel,task=_assemble('',workspace,model,steps,seconds,timeout,cost,path,compress,
                          on_event,quiet,llm,base_url,api_key,stream)
    try: return kernel.resume(path,task=task,instruction=instruction)
    finally: kernel.close()
__all__=['run','resume','Chat','Kernel','Task','Budget','Result','Event','Compressor','OpenAILLM','MockLLM',     'LLM','LLMError','ConfigError','load_env','call','answer','Recorder','load_messages','load_state',     'load_meta','read_events','FORMAT_VERSION','FormatError','BASH_SPEC','SPECS','TOOL_NAMES','build',     'system_prompt','__version__']
