"""No module of the server gives a top-level name twice: two branches once each brought a CUT_SHORT_NOTE of their own, and
the later one silently took the place of the other in every result that used it."""
import ast
from collections import Counter
from pathlib import Path

import pytest

import clouddiskexplorer_mcp

SOURCES = sorted(Path(clouddiskexplorer_mcp.__file__).parent.glob("*.py"))
# BASE_KINDS is built up in two steps, the second from the first.
BUILT_IN_STEPS = {"BASE_KINDS"}


def _names(tree):
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node.name
        elif isinstance(node, ast.Assign):
            yield from (t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            yield node.target.id


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_no_top_level_name_is_given_twice(path):
    counts = Counter(_names(ast.parse(path.read_text(encoding="utf-8"))))
    assert {n for n, times in counts.items() if times > 1} <= BUILT_IN_STEPS
