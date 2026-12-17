#!/usr/bin/env python3
"""工具层独立演示：只用 cici.tools，不碰内核。

    python3 scripts/demo_tools.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "ctf"))

from cici.tools import build, TOOL_NAMES


def main() -> None:
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        ws = root / "challenge"
        ws.mkdir()
        (ws / "notes.txt").write_text("第一行\n第二行\n第三行\n", encoding="utf-8")
        (ws / "flag.enc").write_bytes(b"\x00\x01\xffELF-not-really")

        specs, dispatch = build(ws, root / "artifacts")
        print(f"工具: {TOOL_NAMES}\n")

        for call in (
            ("list_dir", {"path": "."}),
            ("exec", {"command": "cat notes.txt"}),
            ("read_file", {"path": "notes.txt", "start_line": 2, "limit": 2}),
            ("write_file", {"path": "out/payload.txt", "content": "AAAA", "mode": "w"}),
            ("exec", {"command": "cat out/payload.txt"}),
            ("exec", {"command": "python3 -c \"import sys;sys.stdout.buffer.write(b'\\x00\\x01\\xffELF')\""}),
            ("exec", {"command": "head -c 30000 /dev/zero | tr '\\0' 'a'"}),
            ("read_file", {"path": "../../etc/passwd"}),
            ("exec", {"command": "exit 7"}),
        ):
            name, args = call
            print(dispatch(name, args))
            print()

        arts = sorted((root / "artifacts").glob("*")) if (root / "artifacts").exists() else []
        print(f"artifacts: {[a.name for a in arts]}")


if __name__ == "__main__":
    main()
