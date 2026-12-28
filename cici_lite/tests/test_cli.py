import os,subprocess,sys
from pathlib import Path
import pytest
from cici_lite import Chat,MockLLM,answer
from cici_lite import cli

ROOT=Path(__file__).resolve().parents[2]
def test_help_exits_zero():
    result=subprocess.run([sys.executable,'-m','cici_lite','--help'],cwd=ROOT,capture_output=True,text=True)
    assert result.returncode==0 and '--continue' in result.stdout and '--tui' in result.stdout

def test_repl_two_rounds_and_soft_stop(tmp_path,monkeypatch,capsys):
    monkeypatch.chdir(tmp_path)
    def factory(**kwargs):
        kwargs['llm']=MockLLM([answer('答一'),answer('答二')])
        return Chat(**kwargs)
    monkeypatch.setattr(cli,'Chat',factory)
    inputs=iter(['问一','问二','/exit'])
    monkeypatch.setattr('builtins.input',lambda *_: next(inputs))
    assert cli.main([])==0
    output=capsys.readouterr().out
    assert '答一' in output and '答二' in output and output.count('· answer ·')==2 and 'transcript:' in output
    class Stub:
        stopped=False
        def request_stop(self): self.stopped=True
    stub=Stub(); chat=type('C',(),{'kernel':stub})(); handler=cli.soft_stop_handler(chat,{'count':0})
    handler(2,None)
    assert stub.stopped
    with pytest.raises(KeyboardInterrupt): handler(2,None)
