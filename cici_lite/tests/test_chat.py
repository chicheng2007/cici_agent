from cici_lite import Chat,MockLLM,Result,answer

def test_two_rounds_carry_history(tmp_path):
    llm=MockLLM([answer('第一答'),answer('第二答')]); chat=Chat(workspace=tmp_path,llm=llm,compress=False)
    chat.ask('第一问'); chat.ask('第二问')
    contents=[m.get('content') for m in llm.seen[1]]
    assert contents[1:]==['第一问','第一答','第二问']
    chat.close()

def test_three_rounds_accumulate(tmp_path):
    llm=MockLLM([answer('A1'),answer('A2'),answer('A3')]); chat=Chat(workspace=tmp_path,llm=llm,compress=False)
    for text in ('Q1','Q2','Q3'): chat.ask(text)
    assert [m.get('content') for m in llm.seen[-1]][1:]==['Q1','A1','Q2','A2','Q3']
    assert chat.rounds==3
    chat.close()

def test_resume_from_continues_history(tmp_path):
    path=tmp_path/'run.jsonl'
    first=Chat(workspace=tmp_path,llm=MockLLM([answer('旧答')]),transcript=path,compress=False)
    first.ask('旧问'); first.close()
    llm=MockLLM([answer('新答')]); chat=Chat(workspace=tmp_path,llm=llm,compress=False)
    chat.resume_from(path); result=chat.ask('新问')
    assert result.answer=='新答'
    assert [m.get('content') for m in llm.seen[0]][1:]==['旧问','旧答','新问']
    chat.close()

def test_reset_clears_and_opens_new_transcript(tmp_path):
    path=tmp_path/'run.jsonl'; chat=Chat(workspace=tmp_path,llm=MockLLM([answer('A'),answer('B')]),transcript=path,compress=False)
    chat.ask('Q'); old=chat.transcript; chat.reset()
    assert chat.history()==[] and chat.rounds==0 and chat.transcript!=old
    assert chat.ask('新').answer=='B'; chat.close()

def test_ask_returns_result(tmp_path):
    chat=Chat(workspace=tmp_path,llm=MockLLM([answer('完成')]),compress=False)
    result=chat.ask('任务')
    assert isinstance(result,Result) and result.ok and result.answer=='完成'
    chat.close()

def test_on_event_receives_kernel_events(tmp_path):
    events=[]; chat=Chat(workspace=tmp_path,llm=MockLLM([answer('完成')]),compress=False,on_event=events.append)
    chat.ask('任务')
    assert any(e.kind=='assistant' for e in events) and events[-1].kind=='done'
    chat.close()
