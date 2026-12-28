import ast,re
from pathlib import Path

def test_no_external_cici_or_agentui_imports():
    root=Path(__file__).resolve().parents[1]
    pattern=re.compile(r'^\s*(?:from|import)\s+(?:cici|agentui)\b',re.M)
    for path in root.rglob('*.py'):
        source=path.read_text(encoding='utf-8')
        assert not pattern.search(source),path
        for node in ast.walk(ast.parse(source)):
            if isinstance(node,ast.Import):
                assert all(a.name.split('.')[0] not in ('cici','agentui','core') for a in node.names),path
            elif isinstance(node,ast.ImportFrom) and node.level==0 and node.module:
                assert node.module.split('.')[0] not in ('cici','agentui','core'),path
