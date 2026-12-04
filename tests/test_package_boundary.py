"""The executor and API images ship only the ``nfr`` package: nothing under src/ may import
the research/ scripts (an import there crash-loops the executor in production, 2026-12-04)."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def test_src_never_imports_research():
    offenders = []
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = [node.module]
            for name in names:
                if name == "research" or name.startswith("research."):
                    offenders.append(f"{path.relative_to(SRC)}:{node.lineno} {name}")
    assert offenders == []
