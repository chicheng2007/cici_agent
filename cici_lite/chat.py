from __future__ import annotations
import copy,os,time
from pathlib import Path
from . import bash
from .compress import Compressor
from .kernel import Kernel
from .llm import OpenAILLM,load_env
from .models import Budget,Result,Task
from .prompt import system_prompt
from .record import Recorder,load_state
PRICE_IN=0.0
PRICE_OUT=0.0
class Chat:
    """长对话状态：每轮携带完整历史，压缩只改模型视图，JSONL 只追加。"""
    def __init__(self,*,workspace='.',llm=None,model=None,provider=None,system=None,transcript=None,
                 steps=60,cost=None,seconds=None,tool_timeout=120,compress=True,trigger_units=12,
                 keep_last_units=4,on_event=None):
        self.ws=Path(workspace).resolve()
        self.llm=llm
        self.model=model or getattr(llm,'model',None) or os.environ.get('CICI_MODEL','deepseek-flash')
        if self.llm is None: self.llm=OpenAILLM(**load_env(model=self.model))
        self.on_event=on_event
        self.transcript=Path(transcript) if transcript else None
        self.rec=Recorder(self.transcript,model=self.model) if self.transcript else None
        specs,dispatch=bash.build_bash(self.ws,artifacts_dir=self.ws/'.cici-artifacts',timeout=tool_timeout)
        self.kernel=Kernel(llm=self.llm,dispatch=dispatch,tools=specs,
            system=system or system_prompt(self.ws,tool_names=('bash',),model=self.model,provider=provider or 'deepseek'),
            recorder=self.rec,on_event=self._on_event,keep_last_units=keep_last_units)
        if compress: Compressor(self.llm,keep_last_units=keep_last_units,trigger_units=trigger_units).attach(self.kernel)
        self.budget=Budget(steps=steps,cost=cost,seconds=seconds,price_in=PRICE_IN,price_out=PRICE_OUT)
        self.messages=[]
        self.rounds=0
    def ask(self,text:str)->Result:
        text=str(text)
        if self.rounds==0:
            task=Task(instruction=text,workspace=self.ws,budget=self.budget,judge_history=True)
        else:
            user={'role':'user','content':text}
            self.messages=self.messages+[user]
            if self.rec: self.rec.append('message',0,user)
            task=Task(instruction='',workspace=self.ws,budget=self.budget,history=self.messages,judge_history=True)
        self.rounds+=1
        result=self.kernel.run(task)
        self.messages=result.messages or self.messages
        return result
    def resume_from(self,path)->None:
        state=load_state(path)
        if not state['messages']: raise ValueError(f'没有可续跑的历史: {path}')
        if self.rec: self.rec.close()
        self.messages=state['messages']
        self.rounds=max(1,sum(1 for m in self.messages if m.get('role')=='user'))
        self.transcript=Path(path)
        self.rec=Recorder(path,model=self.model)
        self.kernel.recorder=self.rec
    def _new_transcript(self)->Path:
        old=self.transcript or Path('runs')/f"lite-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
        candidate=old.with_name(f"{old.stem}-{time.strftime('%Y%m%d-%H%M%S')}{old.suffix}")
        n=1
        while candidate.exists():
            candidate=old.with_name(f'{old.stem}-{time.strftime("%Y%m%d-%H%M%S")}-{n}{old.suffix}'); n+=1
        return candidate
    def reset(self)->None:
        if self.rec: self.rec.close()
        self.messages=[]; self.rounds=0
        if self.transcript:
            self.transcript=self._new_transcript()
            self.rec=Recorder(self.transcript,model=self.model)
        else: self.rec=None
        self.kernel.recorder=self.rec
    def history(self)->list[dict]: return copy.deepcopy(self.messages)
    def _on_event(self,event)->None: self.on_event and self.on_event(event)
    def close(self)->None: self.kernel.close(); self.rec and self.rec.close()
