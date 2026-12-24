"""A scheduled task's hidden can be null where cdexp could not tell (c8b13982): a filter on it says what it left out."""

from __future__ import annotations

import pytest
from test_round26 import _job

import clouddiskexplorer_mcp.server as srv

TASKS = [{"path": "/a", "hidden": True, "enabled": None}, {"path": "/b", "hidden": None, "enabled": True},
         {"path": "/c", "hidden": False, "enabled": True}]


@pytest.mark.parametrize("where, paths, dropped", [
    ({"hidden": {"eq": True}}, ["/a"], {"hidden": 1}), ({"hidden": {"eq": False}}, ["/c"], {"hidden": 1}),
    ({"hidden": {"eq": True}, "path": {"eq": "/a"}}, ["/a"], {"hidden": 0}),  # the row left out fails another test too
    ({"enabled": {"eq": True}}, ["/b", "/c"], None),  # null there says nothing of the kind
    ({"hidden": {"eq": "x"}}, [], None), ({"hidden": "true"}, ["/a"], None), ({"hidden": {"exists": False}}, ["/b"], None),
    ({"hidden": {"eq": True, "exists": True}}, ["/a"], None)])
async def test_a_test_of_hidden_counts_the_tasks_not_known(call, monkeypatch, where, paths, dropped):
    _job(monkeypatch, TASKS, "tasks", [])
    page = await call("cdexp_job_results", job_id="1-1", where=where)
    assert [r["path"] for r in page["rows"]] == paths and page.get("dropped_null") == dropped
    assert (page.get("dropped_null_note") == srv.DROPPED_NULL_NOTE) == bool(dropped and any(dropped.values()))


def test_the_help_says_what_null_is():
    assert "never read it as false" in srv.ANALYSIS_HELP["tasks"] and "hidden tested for true or false" in srv.DROPPED_NULL_NOTE
