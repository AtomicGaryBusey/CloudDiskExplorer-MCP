"""A finished mft-search's time is kept as the pace of its volume, for the refusal of the next one (the "Not done" of its entry)."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv

GIB = 1 << 30


def _job(started=0.0, finished=100.0, **more):
    return {"id": "1-1", "kind": "analysis", "analysis": "mft-search", "status": "done", "disk": "pc", "volume": "1",
            "started": started, "finished": finished, **more}


def _summary(read=2 * GIB, **more):
    return {"bytes_read": read, "bytes_not_stored": GIB, "searched_to": 3 * GIB, "stopped": None, **more}


def test_the_bytes_read_over_the_time_are_kept_for_the_volume():
    srv._keep_mft_pace(_job(), _summary())
    assert srv._mft_pace == {("pc", "1"): (2 * GIB / 100, 100.0)}
    srv._keep_mft_pace(_job(finished=50.0), _summary())  # finished earlier: kept
    assert srv._mft_pace[("pc", "1")][1] == 100.0
    srv._keep_mft_pace(_job(started=200.0, finished=210.0), _summary())
    assert srv._mft_pace[("pc", "1")] == (2 * GIB / 10, 210.0)


@pytest.mark.parametrize("job, summary", [
    (_job(status="cancelled"), _summary()), (_job(finished=1.9), _summary()), (_job(), _summary((16 << 20) - 1)),
    (_job(), _summary(stopped="the disk's source did not answer")), (_job(), {"bytes_read": GIB}),
    (_job(), _summary(True)), (_job(), _summary(None)), (_job(), _summary(reads_recovered=1)),
    (_job(read_failures=2), _summary()), (_job(started=None), _summary()), (_job(finished=None), _summary()),
    (_job(volume=""), _summary()), (_job(disk=None), _summary()), (_job(), None)])
def test_no_pace_is_kept_from_a_search_that_does_not_measure_one(job, summary):
    srv._keep_mft_pace(job, summary)
    assert srv._mft_pace == {}


def test_the_bounds_are_inclusive_and_the_memory_is_bounded(monkeypatch):
    srv._keep_mft_pace(_job(finished=srv.PACE_MIN_SECONDS), _summary(srv.PACE_MIN_BYTES))
    assert ("pc", "1") in srv._mft_pace
    monkeypatch.setattr(srv, "NONZERO_PACE_KEPT", 2)
    for disk in ("a", "b"):
        srv._keep_mft_pace(_job(disk=disk), _summary())
    assert list(srv._mft_pace) == [("a", "1"), ("b", "1")]


@pytest.mark.parametrize("known, kept", [(True, True), (False, False)])
async def test_a_job_that_ended_keeps_it(monkeypatch, known, kept):
    async def declared(feature):
        return known and feature == srv.OUTAGE_WAITED_FEATURE

    monkeypatch.setattr(srv, "_declared", declared)  # a short wait, which only a cdexp with the feature gives the length of
    await srv._keep_paces(_job(), {"analysis": "mft-search",
                                   "summary": _summary(reads_recovered=1, outage_waited_seconds=5)}, False)
    assert bool(srv._mft_pace) is kept and "mft-search" in srv.PACED_KINDS


async def test_the_next_ones_refusal_takes_it_first(monkeypatch):
    from test_nonzero1112 import REMOTE, _cdexp
    _cdexp(monkeypatch, REMOTE, 8 * GIB)
    srv._search_pace[("pc", "1")] = 20e6
    srv._nonzero_pace[("pc", "1")] = (10e6, 0.5, 1.0)
    said = "MB/s, the pace an earlier {} job here read this volume at"
    assert "10.00 " + said.format("nonzero-map") in await srv._nonzero_refusal("pc", "1", {}, "mft-search")
    srv._mft_pace[("pc", "1")] = (5e6, 1.0)
    out = await srv._nonzero_refusal("pc", "1", {}, "mft-search")
    assert "about 29 minutes at 5.00 " + said.format("mft-search") in out
    assert "10.00 " + said.format("nonzero-map") in await srv._nonzero_refusal("pc", "1", {})  # a map does less with each block
    srv._mft_pace[("pc", "2")] = srv._mft_pace.pop(("pc", "1"))
    assert "nonzero-map" in await srv._nonzero_refusal("pc", "1", {}, "mft-search")
