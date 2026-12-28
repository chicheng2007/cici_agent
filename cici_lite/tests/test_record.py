from cici_lite import Chat,MockLLM,Recorder,answer,load_messages,load_state,read_events

def test_recorder_write_read_checkpoint(tmp_path):
    path=tmp_path/'r.jsonl'
    with Recorder(path,model='m') as rec:
        rec.append('message',0,{'role':'system','content':'old'})
        rec.append('message',0,{'role':'user','content':'u'})
        assert rec.checkpoint([{'role':'system','content':'snapshot'}],1)==1
        rec.append('message',1,{'role':'assistant','content':'after'})
    assert [m['content'] for m in load_messages(path)]==['snapshot','after']
    assert [r['seq'] for r in read_events(path)]==[1,2,3,4]
    assert load_state(path)['epoch']==1

def test_continue_loads_same_state(tmp_path):
    path=tmp_path/'r.jsonl'
    with Recorder(path,model='mock-v1') as rec:
        rec.append('message',0,{'role':'system','content':'s'})
        rec.append('message',0,{'role':'user','content':'旧问'})
        rec.append('message',1,{'role':'assistant','content':'旧答'})
    chat=Chat(workspace=tmp_path,llm=MockLLM([answer('新答')]),compress=False)
    chat.resume_from(path)
    assert chat.messages==load_state(path)['messages'] and chat.rounds==1
    assert chat.ask('新问').answer=='新答'
    chat.close()
