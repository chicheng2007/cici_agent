import os,time
from cici_lite.bash import build_bash

def test_echo_and_cwd(tmp_path):
    _,dispatch=build_bash(tmp_path); out=dispatch('bash',{'command':'echo hello; pwd'})
    assert 'hello' in out and 'exit=0' in out and str(tmp_path) in out

def test_exit_code_rendered(tmp_path):
    _,dispatch=build_bash(tmp_path)
    assert 'exit=3' in dispatch('bash',{'command':'exit 3'})

def test_timeout_kills_process_group_quickly(tmp_path):
    _,dispatch=build_bash(tmp_path); started=time.monotonic()
    out=dispatch('bash',{'command':'sleep 5','timeout':1})
    assert '超时 1s' in out and time.monotonic()-started<4

def test_large_output_truncates_and_writes_artifact(tmp_path):
    _,dispatch=build_bash(tmp_path); out=dispatch('bash',{'command':'seq 1 100000','timeout':30})
    artifacts=list((tmp_path/'.cici-artifacts').glob('*-bash.txt'))
    assert '已截断' in out and len(artifacts)==1 and artifacts[0].stat().st_size>50000
    assert '0001-bash.txt' in out and '100000' in out

def test_environment_hides_api_key(tmp_path,monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY','never-visible'); monkeypatch.setenv('PATH',os.environ.get('PATH',''))
    _,dispatch=build_bash(tmp_path); out=dispatch('bash',{'command':'env'})
    assert 'never-visible' not in out and 'DEEPSEEK_API_KEY' not in out and 'PATH=' in out

def test_unknown_tool_returns_string(tmp_path):
    _,dispatch=build_bash(tmp_path)
    assert dispatch('read',{})=='未知工具：read（只有 bash）'
