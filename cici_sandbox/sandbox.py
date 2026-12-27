"""兼容直接运行 python cici_sandbox/sandbox.py。"""
if __package__:
    from .runner import run_once
    from .cli import main
else:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from cici_sandbox import run_once
    from cici_sandbox.cli import main

if __name__ == '__main__':
    raise SystemExit(main())
