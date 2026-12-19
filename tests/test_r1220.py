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
