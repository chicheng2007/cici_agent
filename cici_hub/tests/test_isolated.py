from __future__ import annotations

import ast
import sys
from pathlib import Path

HUB_DIR = Path(__file__).resolve().parent.parent
FORBIDDEN = {"cici", "agentui", "cici_sandbox", "cici_lite"}
STDLIB = set(getattr(sys, "stdlib_module_names", ())) | set(sys.builtin_module_names)


def _source_files():
    for path in HUB_DIR.rglob("*.py"):
        if "tests" in path.parts or "__pycache__" in path.parts:
            continue
        yield path


def test_hub_source_imports_only_stdlib_and_self():
    bad = []
    for path in _source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN or (top not in STDLIB and top != "cici_hub"):
                        bad.append((path.name, top))
            elif isinstance(node, ast.ImportFrom):
                if node.level and node.level > 0:
                    continue
                top = (node.module or "").split(".")[0]
                if top in FORBIDDEN or (top and top not in STDLIB and top != "cici_hub"):
                    bad.append((path.name, top))
    assert bad == []


def test_no_textual_forbidden_import_lines():
    for path in _source_files():
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith(("import ", "from ")):
                for name in FORBIDDEN:
                    assert not stripped.startswith(f"import {name}") and not stripped.startswith(
                        f"from {name} "), (path.name, i, stripped)
