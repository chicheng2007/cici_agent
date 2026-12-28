from __future__ import annotations
import os, re, signal, subprocess, threading, time
from pathlib import Path
from typing import Callable
DEFAULT_TIMEOUT=120
MAX_TIMEOUT=600
MAX_MEM_BYTES=2*1024*1024
MAX_LINES=2000
MAX_BYTES=50*1024
TAIL_BYTES=10*1024
HEXDUMP_BYTES=2048
_SEPARATOR='═══ end ═══'
BASH_SPEC={
    'type':'function',
    'function':{
        'name':'bash',
        'description':(
            'Execute bash commands (ls, grep, find, etc.). '
            'Runs in the workspace directory with /bin/bash. '
            'For long output, only the tail is shown (results/errors are at the end); '
            'full output is saved to a file when truncated.'
        ),
        'parameters':{
            'type':'object',
            'properties':{
                'command':{'type':'string','description':'The bash command to execute'},
                'timeout':{'type':'integer','description':'Timeout in seconds (optional, default 120, max 600)'},
            },
            'required':['command'],
        },
    },
}
SPECS=[BASH_SPEC]
TOOL_NAMES=('bash',)
ENV_ALLOW_PREFIX=(
    'PATH','HOME','LANG','LC_ALL','LC_CTYPE','TERM','USER','USERNAME','SHELL','TMP','TMPDIR','TEMP',
    'XDG_','PYTHON','EDITOR','PAGER','NODE_','GOPATH','GOROOT','VIRTUAL_ENV','CONDA',
    'HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY','SYSTEMROOT','SYSTEMDRIVE','WINDIR','COMSPEC',
    'PATHEXT','PROGRAMDATA','PROGRAMFILES','COMMONPROGRAMFILES','PROCESSOR_','NUMBER_OF_PROCESSORS',
    'APPDATA','LOCALAPPDATA','USERPROFILE','HOMEDRIVE','HOMEPATH',
)
_SECRET_MARKERS=('API_KEY','APIKEY','TOKEN','SECRET','PASSWORD','PASSWD','CREDENTIAL','PRIVATE')
def clean_env(env:dict[str,str],*,passthrough:bool|None=None)->dict[str,str]:
    if passthrough is None: passthrough=env.get('CICI_ENV_PASSTHROUGH')=='1'
    if passthrough: return {k:v for k,v in env.items() if not k.upper().startswith('CICI_')}
    out={}
    for k,v in env.items():
        ku=k.upper()
        if ku.startswith('CICI_') or any(m in ku for m in _SECRET_MARKERS): continue
        if any(ku.startswith(p) for p in ENV_ALLOW_PREFIX): out[k]=v
    return out
class ArtifactSink:
    def __init__(self,artifacts_dir:Path,workspace:Path)->None:
        self.art,self.ws=Path(artifacts_dir),Path(workspace)
        self.seq=1
        if self.art.exists():
            nums=[int(m.group(1)) for p in self.art.iterdir() if (m:=re.match(r'^(\d+)-',p.name))]
            self.seq=max(nums,default=0)+1
    def dump(self,label:str,body:bytes)->str:
        self.art.mkdir(parents=True,exist_ok=True)
        n=self.seq
        p=self.art/f'{n:04d}-{label}.txt'
        while p.exists():
            n+=1; p=self.art/f'{n:04d}-{label}.txt'
        self.seq=n+1
        p.write_bytes(body)
        try: return str(p.relative_to(self.ws))
        except ValueError: return f'{p}（工作区外，用 bash: cat 读取）'
def is_binary(data:bytes)->bool:
    if not data: return False
    sample=data[:4096]
    if b'\x00' in sample: return True
    try: sample.decode('utf-8')
    except UnicodeDecodeError: return True
    return False
def hexdump(data:bytes,limit:int=HEXDUMP_BYTES)->str:
    lines=[]
    for off in range(0,len(data[:limit]),16):
        row=data[off:off+16]
        left=' '.join(f'{b:02x}' for b in row[:8]); right=' '.join(f'{b:02x}' for b in row[8:])
        asc=''.join(chr(b) if 32<=b<127 else '.' for b in row)
        lines.append(f'{off:08x}  {left:<23}  {right:<23}  |{asc}|')
    return '\n'.join(lines)
def format_size(n:int)->str: return f'{n}B' if n<1024 else (f'{n/1024:.1f}KB' if n<1024*1024 else f'{n/1024/1024:.1f}MB')
def _truncate_lines(text:str,*,head:bool,max_lines:int=MAX_LINES,max_bytes:int=MAX_BYTES)->tuple[str,bool,int,int]:
    lines=text.split('\n'); picked=[]; used=0; truncated=False
    for line in (lines if head else reversed(lines)):
        size=len(line.encode('utf-8'))+(1 if picked else 0)
        if len(picked)>=max_lines or used+size>max_bytes:
            truncated=True; break
        picked.append(line); used+=size
    if not head: picked.reverse()
    return '\n'.join(picked),truncated,len(picked),len(lines)
def truncate_head(text:str,**kw)->tuple[str,bool,int,int]: return _truncate_lines(text,head=True,**kw)
def truncate_tail(text:str,**kw)->tuple[str,bool,int,int]: return _truncate_lines(text,head=False,**kw)
def render(*,tool:str,call:str,data:bytes,exit_code:int|None=None,elapsed_ms:int|None=None,
           artifact:Path|str|None=None,note:str|None=None,art_sink:Callable[[str,bytes],str]|None=None,
           truncate_mode:str='both')->str:
    total=len(data); binary=is_binary(data)
    parts=[f'$ {tool}: {call}']
    status=[]
    if exit_code is not None: status.append(f'exit={exit_code}')
    if elapsed_ms is not None: status.append(f'{elapsed_ms} ms')
    status.append(f'共 {total:,} 字节'+('（二进制）' if binary else ''))
    if note: status.append(note)
    parts.extend([' | '.join(status),_SEPARATOR])
    text=None if binary else data.decode('utf-8','replace')
    truncated=binary and total>HEXDUMP_BYTES
    head=tail=''; shown_lines=0; total_lines=0
    if not binary:
        head,th,nh,total_lines=truncate_head(text or '')
        tail,tt,nt,_=truncate_tail(text or '',max_bytes=TAIL_BYTES)
        truncated=th or tt
        shown_lines=nh+(nt if truncated else 0)
    if truncated and artifact is None and art_sink is not None:
        try: artifact=art_sink(tool,data)
        except Exception: artifact=None
    if total==0: parts.append('无输出')
    elif binary:
        body=hexdump(data)
        if truncated:
            body+=f'\n...[二进制只显示前 {HEXDUMP_BYTES} 字节'+(f'，全量见 {artifact}' if artifact else '')+']...'
        parts.append(body)
    elif not truncated: parts.append(head)
    else:
        tip=f'...[已截断：显示 {shown_lines}/{total_lines} 行 · 头 {format_size(MAX_BYTES)} + 尾 {format_size(TAIL_BYTES)}'
        if artifact: tip+=f'，全量见 {artifact}'
        tip+=']...'
        parts.extend([head,tip+'\n'+tail] if truncate_mode=='both' else [tip,tail])
    parts.append(_SEPARATOR)
    return '\n'.join(parts)
def _shell_prefix(command:str)->list[str]: return ['cmd','/c',command] if os.name=='nt' else ['/bin/bash','-c',command]
def _spawn_kwargs()->dict: return {'creationflags':getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0)} if os.name=='nt' else {'start_new_session':True}
def _kill_tree(proc:subprocess.Popen)->None:
    try:
        if os.name=='nt': subprocess.run(['taskkill','/F','/T','/PID',str(proc.pid)],capture_output=True,timeout=5)
        else: os.killpg(os.getpgid(proc.pid),signal.SIGKILL)
        return
    except Exception: pass
    try: proc.kill()
    except Exception: pass
def run_command(command:str,*,workspace:Path,timeout:float=DEFAULT_TIMEOUT,
                art_sink:Callable[[str,bytes],str]|None=None)->str:
    timeout=max(1.0,min(float(timeout or DEFAULT_TIMEOUT),float(MAX_TIMEOUT)))
    started=time.monotonic()
    proc=subprocess.Popen(_shell_prefix(command),cwd=str(workspace),env=clean_env(dict(os.environ)),
        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,bufsize=0,**_spawn_kwargs())
    buf=bytearray(); overflow=threading.Event()
    def reader()->None:
        try:
            while True:
                chunk=proc.stdout.read(65536)
                if not chunk: return
                room=MAX_MEM_BYTES-len(buf)
                if room>0: buf.extend(chunk[:room])
                if len(chunk)>room:
                    overflow.set(); _kill_tree(proc); return
        except Exception: return
    thread=threading.Thread(target=reader,daemon=True); thread.start()
    timed_out=False
    try: proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out=True; _kill_tree(proc)
        try: proc.wait(timeout=5)
        except subprocess.TimeoutExpired: pass
    thread.join(timeout=2)
    try:
        if proc.stdout: proc.stdout.close()
    except Exception: pass
    note=None; exit_code=proc.returncode
    if overflow.is_set(): note=f'输出超过 {MAX_MEM_BYTES//(1024*1024)} MB，进程已被杀'; exit_code=None
    elif timed_out: note=f'超时 {timeout:g}s，进程已被杀'; exit_code=None
    return render(tool='bash',call=command if len(command)<=200 else command[:200]+'…',data=bytes(buf),
        exit_code=exit_code,elapsed_ms=int((time.monotonic()-started)*1000),note=note,art_sink=art_sink)
def build_bash(workspace:str|Path,artifacts_dir:str|Path|None=None,*,timeout:float=DEFAULT_TIMEOUT): return build(workspace,artifacts_dir,default_timeout=timeout)
def build(workspace:str|Path,artifacts_dir:str|Path|None=None,*,default_timeout:float=DEFAULT_TIMEOUT):
    ws=Path(workspace).resolve()
    sink=ArtifactSink(Path(artifacts_dir).resolve() if artifacts_dir else ws/'.cici-artifacts',ws)
    def dispatch(name:str,args:dict)->str:
        if name!='bash': return f'未知工具：{name}（只有 bash）'
        try:
            return run_command(str(args.get('command') or ''),workspace=ws,
                timeout=args.get('timeout') or default_timeout,art_sink=sink.dump)
        except Exception as e: return f'工具执行失败: {type(e).__name__}: {e}'
    return SPECS,dispatch
__all__=['BASH_SPEC','SPECS','TOOL_NAMES','DEFAULT_TIMEOUT','MAX_TIMEOUT','MAX_MEM_BYTES','MAX_BYTES',     'TAIL_BYTES','ArtifactSink','clean_env','is_binary','hexdump','render','run_command','build','build_bash']
