from cici_lite import Budget,Kernel,MockLLM,Recorder,Task,answer,call
from cici_lite.invariants import verify_pairing

TOOLS=[{'type':'function','function':{'name':'bash','parameters':{}}}]
def make(script,**kw):
    seen=[]
    def dispatch(name,args): seen.append((name,args)); return 'ok'
    kernel=Kernel(MockLLM(script),dispatch,tools=TOOLS,retry_base=0,**kw)
    return kernel,seen

def test_steps_budget_stops():
    kernel,_=make([call('bash',{'command':'a'}),call('bash',{'command':'b'})])
    result=kernel.run(Task(instruction='x',budget=Budget(steps=1)))
    assert result.reason=='steps' and result.steps==1 and verify_pairing(result.messages) is None

def test_text_fake_call_backfilled():
    msg={'role':'assistant','content':'{"name":"bash","arguments":{"command":"echo ok"}}'}
    kernel,seen=make([msg,answer('完成')]); result=kernel.run(Task(instruction='x'))
    assistant=next(m for m in result.messages if m.get('tool_calls'))
    tool=next(m for m in result.messages if m.get('role')=='tool')
    assert seen==[('bash',{'command':'echo ok'})]
    assert tool['tool_call_id']==assistant['tool_calls'][0]['id']

def test_history_is_append_only():
    kernel,_=make([call('bash',{'command':'a'}),call('bash',{'command':'b'}),answer('完成')])
    kernel.run(Task(instruction='x'))
    for old,new in zip(kernel.llm.seen,kernel.llm.seen[1:]): assert new[:len(old)]==old

def test_resume_continues_jsonl(tmp_path):
    path=tmp_path/'run.jsonl'
    with Recorder(path,model='mock-v1') as rec:
        first,_=make([call('bash',{'command':'a'})]); first.recorder=rec
        assert first.run(Task(instruction='原题',budget=Budget(steps=1))).reason=='steps'
    second,_=make([answer('续跑完成')]); result=second.resume(path)
    assert result.answer=='续跑完成' and second.llm.seen[0][1]['content']=='原题'
    second.close()
