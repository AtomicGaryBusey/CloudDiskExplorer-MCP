"""A job that ended in an error or was cancelled after reads of its source failed says so (cdexp 48d04402, feature
read-failures-always): its "there is none" can be for want of those reads."""

import pytest
from test_1223_counts import _ended, _listed, _ran

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_flag_checked", "_flag_failed"):
        monkeypatch.setattr(srv, name, {})


@pytest.mark.parametrize("status", ["error", "cancelled"])
async def test_the_status_leads_with_them(call, monkeypatch, status):
    _listed(monkeypatch, [_ended(1, status, read_failures=3, failed_reads=[{"offset": 0, "length": 9}]), _ended(2, status),
                          {**_ended(3, status, read_failures=2), "kind": "index"}])
    out = await call("cdexp_job_status", job_id="1-1")
    assert list(out)[1:3] == ["read_failures", "read_failures_note"] and out["read_failures"] == 3
    assert out["read_failures_note"] == srv.READ_FAILURES_ENDED_NOTE and "still says done" not in out["read_failures_note"]
    for other in ("1-2", "1-3"):
        assert "read_failures_note" not in await call("cdexp_job_status", job_id=other)


async def test_flagged_counts_them_on_the_jobs_not_finished(call, monkeypatch):
    _listed(monkeypatch, [_ended(1, "error", read_failures=3), _ended(2, "cancelled", "evtx", read_failures=True)])
    _ran(1)
    _ran(2, "evtx")
    out = await call("cdexp_flagged")
    assert [j.get("read_failures") for j in out["not_finished"]] == [3, None]
    assert out["not_finished_note"] == srv.NOT_FINISHED_NOTE + srv.NOT_FINISHED_READS


def test_a_cancelled_jobs_rows_are_not_said_to_be_done():
    said = srv._read_failures
    assert said(None, {"cancelled": True, "read_failures": 1})["read_failures_note"] == srv.READ_FAILURES_ENDED_NOTE
    assert said({"status": "done", "read_failures": 1, "failed_reads": []}, {"cancelled": False})[
        "read_failures_note"] == srv.READ_FAILURES_JOB_NOTE
    assert said({"status": "cancelled"}, None) == {}
