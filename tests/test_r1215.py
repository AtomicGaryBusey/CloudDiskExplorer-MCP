"""Round r1215's server items (scores/r1215, section 4a), one block each."""
from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv
from test_r1109 import JUMPS, _clock_job

# -- item 1: a clock-changes job's large changes listed whole once, then counted ------------------------------------------


async def test_the_status_lists_them_once_then_counts_them(call, monkeypatch):
    first = await _clock_job(call, monkeypatch, JUMPS)
    assert first["large_jumps"] and first["large_jumps_note"] == srv.LARGE_JUMPS_NOTE
    again = await call("cdexp_job_status", job_id="1-1")
    assert "large_jumps" not in again and "large_jumps_note" not in again
    assert again["large_jumps_given"] == len(first["large_jumps"])
    assert again["large_jumps_given_note"] == srv.LARGE_JUMPS_GIVEN_NOTE
    assert again["clock_jumps"] == first["clock_jumps"]  # the counts stay


async def test_a_plain_first_page_always_lists_them_and_a_where_page_counts_them(call, monkeypatch):
    first = await _clock_job(call, monkeypatch, JUMPS)
    plain = await call("cdexp_job_results", job_id="1-1")
    assert plain["large_jumps"] == first["large_jumps"]
    where = await call("cdexp_job_results", job_id="1-1", where={"large": True})
    assert "large_jumps" not in where and where["large_jumps_given"] == len(first["large_jumps"])
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert "large_jumps" not in later  # a later page gives no counts


async def test_another_job_is_its_own(call, monkeypatch):
    first = await _clock_job(call, monkeypatch, JUMPS)
    srv._jumps_given["1-2"] = set()
    assert srv._jumps_once("1-2", {"large_jumps": first["large_jumps"]})["large_jumps"] == first["large_jumps"]


def test_the_started_results_own_copy_is_counted_after_the_hoisted_list():
    jumps = [{"logged": "2021-04-25T10:00:01Z", "from": "a", "to": "b", "seconds": 60.0, "direction": "forward",
              "process": "x.exe"}]
    out = srv._jumps_once("1-9", {"large_jumps": jumps, "large_jumps_note": srv.LARGE_JUMPS_NOTE,
                                  "job": {"id": "1-9", "large_jumps": jumps, "large_jumps_note": srv.LARGE_JUMPS_NOTE}})
    assert out["large_jumps"] == jumps and out["large_jumps_note"] == srv.LARGE_JUMPS_NOTE
    assert "large_jumps" not in out["job"] and "large_jumps_note" not in out["job"]
    assert out["job"]["large_jumps_given"] == 1


async def test_run_analysis_counts_its_jobs_copy(call, monkeypatch):
    from test_round22 import _runs
    _runs(monkeypatch, 1 << 30, ["clock-changes"])
    jumps = [{"logged": "2021-04-25T10:00:01Z", "from": "a", "to": "b", "seconds": 60.0, "direction": "forward"}]

    async def waited(job, *_a):
        return {**job, "status": "done"}, 0.0

    async def finished(job, shown=True):
        return {**job, "large_jumps": jumps, "large_jumps_note": srv.LARGE_JUMPS_NOTE, **srv._jump_programs(jumps)}

    async def nothing(*_a, **_k):
        return {}

    monkeypatch.setattr(srv, "_waited", waited)
    monkeypatch.setattr(srv, "_finished", finished)
    monkeypatch.setattr(srv, "_unread_jobs", nothing)
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="clock-changes")
    assert out["large_jumps"] == jumps
    assert "large_jumps" not in out["job"] and out["job"]["large_jumps_given"] == 1
    keys = list(out)
    assert keys.index("jump_programs") < keys.index("large_jumps") < keys.index("job")  # hoisted, leading


async def test_a_flag_after_the_status_counts_them(call, monkeypatch):
    first = await _clock_job(call, monkeypatch, JUMPS)
    flag = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "clock_large_jumps"][0]
    assert "large_jumps" not in flag and flag["large_jumps_given"] == len(first["large_jumps"])


def test_a_copy_with_no_program_names_is_the_same_changes():
    jumps = [{"logged": "t", "from": "a", "to": "b", "seconds": 1.0, "direction": "forward", "process": "x.exe"}]
    srv._jumps_once("1-7", {"large_jumps": jumps})
    out = srv._jumps_once("1-7", {"large_jumps": srv._flag_jumps(jumps)})
    assert "large_jumps" not in out and out["large_jumps_given"] == 1
    other = srv._jumps_once("1-7", {"large_jumps": [{**jumps[0], "seconds": 2.0}]})
    assert "large_jumps" in other  # other changes are listed


async def test_jump_programs_lead_the_status(call, monkeypatch):
    status = await _clock_job(call, monkeypatch, JUMPS)
    assert status["jump_programs"] == {"svchost.exe": 1, "another program": 1, "none named": 1}
    assert status["jump_programs_note"] == srv.JUMP_PROGRAMS_NOTE
    keys = list(status)
    assert keys.index("jump_programs") < keys.index("large_jumps")


@pytest.mark.parametrize("jump, kind", [({"process": "svchost.exe"}, "svchost.exe"), ({"process": "a.exe"}, "another program"),
                                        ({"processes": ["svchost.exe", "a.exe"]}, "another program"),
                                        ({"processes": ["svchost.exe"]}, "svchost.exe"), ({}, "none named")])
def test_jump_programs_counts_each_change_once(jump, kind):
    assert srv._jump_programs([jump])["jump_programs"][kind] == 1
    assert srv._jump_programs([]) == {}
