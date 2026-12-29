"""cdexp_list_jobs says of a job of 0 rows what this server learned as it checked it: that its source was not read, or a flag of its."""

from __future__ import annotations

import json

import pytest
from test_1223_norows import EVIDENCE, _fresh, _zero  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv

LOST = "the log was not read whole: of it, up to 512 of the bytes read for it lie on sectors the acquisition could not read"


async def _listed(call):
    out = await call("cdexp_list_jobs")
    assert EVIDENCE not in json.dumps(out)
    job = out["jobs"][0]
    assert out.get("zero_rows_note") == (srv.ZERO_ROWS_NOTE if "zero_rows" in job else None)
    return job


@pytest.mark.parametrize("value, said", [("not read", ["not read"]), ("a fifth", ["unknown"]), ("left out", ["left out"]),
                                         ("not found", None), ("empty", None), (None, None)])
async def test_the_reason_is_in_the_list_once_the_job_was_checked(call, monkeypatch, value, said):
    _zero(monkeypatch, value)
    assert "zero_rows" not in await _listed(call)  # not known yet: nothing is said of it
    await call("cdexp_job_status", job_id="1-1")
    assert (await _listed(call)).get("zero_rows") == said


@pytest.mark.parametrize("value, said", [(None, ["journal_lost"]), ("not read", ["not read", "journal_lost"])])
async def test_its_flags_are_named_once_each(call, monkeypatch, value, said):
    _zero(monkeypatch, value, kind="xfs-log", notes=[LOST])
    await call("cdexp_job_status", job_id="1-1")
    assert (await _listed(call))["zero_rows"] == said


@pytest.mark.parametrize("change", [{"result": {"rows": 1}}, {"result": {"rows": False}}, {"result": None}, {"status": "cancelled"}, {"status": "failed"}])
def test_nothing_is_said_of_another_job(monkeypatch, change):
    monkeypatch.setitem(srv._no_rows_seen, "1-1", "not read")
    monkeypatch.setitem(srv._flag_checked, "1-1", [{"flag": "a"}, {"flag": "a"}])
    job = {"id": "1-1", "status": "done", "result": {"rows": 0}}
    assert srv._zero_rows_said(job) == {**job, "zero_rows": ["not read", "a"]} and "zero_rows" not in job
    assert srv._zero_rows_said({**job, **change}) == {**job, **change}
    assert srv._zero_rows_said("odd") == "odd"
