"""Overnight item c5 (2026-12-03, cdexp job-source-waiting-left): a running job's source_waiting_left in its note."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import server as srv


def _job(**more):
    return {"id": 3, "kind": "analysis", "status": "running", "disk": "d", "source_waiting": "the source failed", **more}


def test_the_note_gives_the_next_try():
    out = srv._job_out(_job(source_waiting_left=42), 1)
    assert out["source_waiting_note"] == srv.JOB_WAITING_NOTE + srv.JOB_WAITING_LEFT.format(n=42)


@pytest.mark.parametrize("left", [None, 0, -5, True, "42", 4.5, 10 ** 9])
def test_anything_else_gives_the_plain_note(left):
    job = _job() if left is None else _job(source_waiting_left=left)
    assert srv._job_out(job, 1)["source_waiting_note"] == srv.JOB_WAITING_NOTE


def test_evtx_note_names_driver_packets():
    assert "evtx-driver-packets" in srv.EVTX_IDS_NOTE and "Tcpip 4201" in srv.EVTX_IDS_NOTE
    assert len(srv.ANALYSIS_HELP["evtx"]) < 1300
