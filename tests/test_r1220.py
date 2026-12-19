"""Round r1220's server items (section 4a of scores/r1220), and a guard: no agent-visible text names a round."""

from __future__ import annotations

import asyncio
import json
import re

import pytest

import clouddiskexplorer_mcp.server as srv

ROUND_NAME = re.compile(r"\bround[s]? (r1[0-9]{3}|[0-9]{1,2}\b)|\br1[0-9]{3}\b|MCP server's round", re.I)


# -- the guard (cdexp's fe9d3b4c found its own: fat-orphans' summary named a round) ------------------------------------

def test_no_agent_visible_text_names_an_evaluation_round():
    texts = [srv.mcp.instructions or "", *srv.ANALYSIS_HELP.values(),
             *(v for k, v in vars(srv).items() if k.isupper() and isinstance(v, str))]
    for tool in asyncio.run(srv.mcp.list_tools()):
        texts += [tool.description or "", json.dumps(getattr(tool, "input_schema", None) or {})]
    named = [t[:120] for t in texts if ROUND_NAME.search(t)]
    assert not named, named


# -- item 6: never cut evtx's decoded or exif's gps_edit_signs ---------------------------------------------------------

def test_decoded_and_gps_edit_signs_are_never_cut():
    row = {"decoded": "x" * 500, "gps_edit_signs": "y" * 500, "other": "z" * 500}
    cut, _ = srv._cut_cells([row], 100)
    assert cut[0]["decoded"] == "x" * 500 and cut[0]["gps_edit_signs"] == "y" * 500
    assert cut[0]["other"].endswith(srv.CELL_CUT_MARK)


def _literals(source: str) -> list[str]:
    """Every string literal of a module, f-string parts included, docstrings left out (cdexp's own guard's walk)."""
    import ast
    tree = ast.parse(source)
    docs = {id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)}
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs]


def test_no_string_literal_in_the_package_names_an_evaluation_round():
    # cdexp's leak was a note built at run time from an f-string: every literal is walked, not only constants.
    import pathlib
    package = pathlib.Path(srv.__file__).parent
    named = [(path.name, text[:120]) for path in sorted(package.glob("*.py"))
             for text in _literals(path.read_text(encoding="utf-8")) if ROUND_NAME.search(text)]
    assert not named, named


def test_the_walk_finds_a_round_name_in_an_f_string_but_not_in_a_docstring():
    source = 'def f(x):\n    """round r1218 docstring"""\n    return f"seen in round r1218: {x}"\n'
    assert any(ROUND_NAME.search(t) for t in _literals(source))
    assert not any(ROUND_NAME.search(t) for t in _literals('def g():\n    """round r1218"""\n    return 1\n'))


# -- item 1: packages' typed installs as a list -----------------------------------------------------------------------

async def test_a_packages_job_lists_its_typed_installs(call, monkeypatch):
    from test_round26 import _job as job26
    from test_r1203 import FsVolume
    mark = srv.TYPED_INSTALLS_MARK
    rows = [{"time": "2019-10-05T10:00:00Z", "action": "install", "package": "irc-bot", "version": "1.0",
             "commandline": "apt-get install irc-bot", "note": f"installed {mark}"},
            {"time": "2016-01-01T00:00:00Z", "action": "install", "package": "base", "version": "2",
             "commandline": None, "note": "from the installer"}]
    job26(monkeypatch, rows, "packages", ["packages"], FsVolume("ext4"), summary={"installs_by_hand": 1})
    out = await srv._row_counts("1-1", "packages", rows, 2)
    assert out["typed_installs"] == [{"time": "2019-10-05T10:00:00Z", "action": "install", "package": "irc-bot",
                                      "version": "1.0", "commandline": "apt-get install irc-bot"}]
    assert out["typed_installs_note"] == srv.TYPED_INSTALLS_NOTE and "typed_installs" in srv.ROW_COUNTS_TOP
