from cici_lite import Chat,MockLLM,answer,call

def test_compressor_compacts_multi_round_history(tmp_path):
    llm=MockLLM([call('bash',{'command':'echo one'}),answer('第一轮'),answer('保留关键事实'),answer('第二轮')])
    chat=Chat(workspace=tmp_path,llm=llm,compress=True,trigger_units=2,keep_last_units=1)
    chat.ask('Q1'); uncompact_length=len(chat.messages)+2
    result=chat.ask('Q2')
    assert result.answer=='第二轮'
    assert len(chat.messages)<uncompact_length
    assert any('[前情摘要 1] 保留关键事实' in str(m.get('content')) for m in chat.messages)
    chat.close()

def test_below_trigger_leaves_history_untouched(tmp_path):
    llm=MockLLM([answer('A1'),answer('A2')]); chat=Chat(workspace=tmp_path,llm=llm,compress=True,trigger_units=12,keep_last_units=4)
    chat.ask('Q1'); chat.ask('Q2')
    assert [m.get('content') for m in llm.seen[-1]][1:]==['Q1','A1','Q2']
    assert not any('[前情摘要' in str(m.get('content')) for m in chat.messages)
    chat.close()
