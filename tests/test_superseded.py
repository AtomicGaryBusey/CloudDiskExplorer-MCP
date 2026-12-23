"""Superseded unread jobs (owner decision, 2026-11-13, option 2): a finished job whose rows nothing read leaves unread
(cdexp_flagged's unread, unread_jobs, unread_jobs_listed) once a later done job of this server, of the same kind on
the same disk and volume, with the same or wider options, has had its rows read; cdexp_flagged lists it under
superseded instead, and cdexp_clear_jobs counts it as read."""
from __future__ import annotations

import pytest
from test_round28 import _generation, _jobs_listed

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_results_read", "_flag_checked", "_flag_failed", "_offers", "_job_offers"):
        monkeypatch.setattr(srv, name, {})


def _job(n, kind="evtx", status="done", rows=4, disk="pc", volume="2", **extra):
    return {"id": str(n) if type(n) is int else n, "kind": "analysis", "analysis": kind, "status": status, "disk": disk, "volume": volume,
            "result": {"rows": rows}, **extra}


def _ran(n, options, kind="evtx", disk="pc", volume="2"):
    srv._remember_run(f"1-{n}", disk, volume, kind, options)


def _split(jobs):
    return srv._unread_split(jobs, 1)


def _ids(items):
    return [i["job_id"] for i in items]


@pytest.mark.parametrize("j_options, k_options, superseded", [
    ({}, {}, True),  # the same options
    ({"providers": ["cdrom"]}, {"providers": ["cdrom"]}, True),
    ({"providers": ["cdrom"]}, {"providers": ["cdrom"], "sort": "time"}, True),  # wider: an option that selects nothing away
    ({"providers": ["cdrom"]}, {}, True),  # wider: a where reads J's rows from K's (_wider_run)
    ({"providers": ["cdrom"], "ids": []}, {"providers": ["cdrom"]}, True),  # J's option left at nothing
    ({}, {"providers": ["cdrom"]}, False),  # narrower
    ({"providers": ["cdrom"]}, {"providers": ["disk"]}, False),
    ({"sort": "time"}, {}, False),  # J asked for more than K did
    ({}, {"since": "2020-01-01T00:00:00Z"}, False),
])
def test_coverage_decides(j_options, k_options, superseded, kind="evtx"):
    _ran(1, j_options, kind=kind)
    _ran(2, k_options, kind=kind)
    srv._results_read["1-2"] = True
    unread, over = _split([_job(1, kind=kind), _job(2, kind=kind)])
    if superseded:
        assert unread == [] and over == [{"job_id": "1-1", "kind": kind, "rows": 4, "superseded_by": "1-2"}]
    else:
        assert _ids(unread) == ["1-1"] and over == []


@pytest.mark.parametrize("j_options, k_options, superseded", [
    # Round r1214, item 5: a diff's older_first and labels swap or name its sides: the same rows.
    ({}, {"older_first": True}, True), ({}, {"label_a": "before", "label_b": "after"}, True),
    ({}, {"older_first": "likely"}, True),
    ({"older_first": True}, {}, False),  # J asked for the swap K did not make: left unread, as sort is
])
def test_a_diffs_sides_and_labels(j_options, k_options, superseded):
    test_coverage_decides(j_options, k_options, superseded, kind="diff")


@pytest.mark.parametrize("k", [dict(volume="3"), dict(kind="lnk"), dict(disk="other")])
def test_another_place_or_kind_never_supersedes(k):
    _ran(1, {})
    _ran(2, {}, **k)
    srv._results_read["1-2"] = True
    unread, over = _split([_job(1), _job(2, **k)])
    assert _ids(unread) == ["1-1"] and over == []


def test_k_must_be_read():
    _ran(1, {})
    _ran(2, {})
    unread, over = _split([_job(1), _job(2)])
    assert _ids(unread) == ["1-1", "1-2"] and over == []


def test_k_must_be_later():
    _ran(1, {})
    _ran(2, {})
    srv._results_read["1-1"] = True
    unread, over = _split([_job(1), _job(2)])
    assert _ids(unread) == ["1-2"] and over == []


@pytest.mark.parametrize("status, extra", [("cancelled", {"partial_rows": 4}), ("cancelled", {}), ("error", {}),
                                           ("running", {})])
def test_k_must_be_done(status, extra):
    _ran(1, {})
    _ran(2, {})
    srv._results_read["1-2"] = True
    unread, over = _split([_job(1), _job(2, status=status, **extra)])
    assert _ids(unread) == ["1-1"] and over == []


def test_a_partial_j_stays_unread():
    _ran(1, {})
    _ran(2, {})
    srv._results_read["1-2"] = True
    unread, over = _split([_job(1, status="cancelled", partial_rows=4), _job(2)])
    assert unread == [{"job_id": "1-1", "kind": "evtx", "disk": "pc", "volume": "2", "rows": 4, "partial": True}]
    assert over == []


def test_k_started_elsewhere_never_supersedes():
    _ran(1, {})
    srv._results_read["1-2"] = True  # read, but not this server's run: its options are unknown
    unread, over = _split([_job(1), _job(2)])
    assert _ids(unread) == ["1-1"] and over == []


def test_j_started_elsewhere_is_neither():
    _ran(2, {})
    srv._results_read["1-2"] = True
    assert _split([_job(1), _job(2)]) == ([], [])


def test_a_chain_ends_at_the_read_job():
    _ran(1, {"providers": ["cdrom"], "ids": [133]})
    _ran(2, {"providers": ["cdrom"]})
    _ran(3, {})
    srv._results_read["1-3"] = True
    unread, over = _split([_job(1), _job(2), _job(3)])
    assert unread == []
    assert [(i["job_id"], i["superseded_by"]) for i in over] == [("1-1", "1-3"), ("1-2", "1-3")]


def test_a_chain_through_a_later_link_only():
    # 1-2 covers 1-1 but is not read; 1-3 covers 1-1 (the same options) and is read, but is narrower than 1-2.
    _ran(1, {"ids": [133]})
    _ran(2, {})
    _ran(3, {"ids": [133]})
    srv._results_read["1-3"] = True
    unread, over = _split([_job(1), _job(2), _job(3)])
    assert [(i["job_id"], i["superseded_by"]) for i in over] == [("1-1", "1-3")]
    assert _ids(unread) == ["1-2"]


def test_a_chain_never_passes_a_job_not_done():
    _ran(1, {"providers": ["cdrom"]})
    _ran(2, {"providers": ["cdrom"]})
    _ran(3, {"providers": ["cdrom"]})
    srv._results_read["1-3"] = True
    jobs = [_job(1), _job(2), _job(3, status="error")]
    unread, over = _split(jobs)
    assert _ids(unread) == ["1-1", "1-2"] and over == []


async def test_flagged_unread_jobs_and_clear(call, monkeypatch):
    _generation(monkeypatch)
    _ran(1, {"providers": ["cdrom"]})
    _ran(2, {})
    _ran(3, {}, kind="lnk")
    srv._results_read["1-2"] = True
    _jobs_listed(monkeypatch, [_job(1), _job(2), _job(3, kind="lnk")])
    out = await call("cdexp_flagged")
    assert _ids(out["unread"]) == ["1-3"]
    assert out["superseded"] == [{"job_id": "1-1", "kind": "evtx", "rows": 4, "superseded_by": "1-2"}]
    assert out["superseded_note"] == srv.SUPERSEDED_NOTE
    listed = await call("cdexp_list_jobs")
    assert listed["unread_jobs"] == 1 and listed["unread_jobs_listed"] == [{"job_id": "1-3", "kind": "lnk"}]
    srv._results_read["1-3"] = True
    out = await call("cdexp_flagged")
    assert "unread" not in out and _ids(out["superseded"]) == ["1-1"]
    assert "unread_jobs" not in await call("cdexp_list_jobs")
    # cdexp_clear_jobs counts the superseded job as read.
    calls = []

    async def request(method, *segments, params=None, body=None):
        calls.append((method, segments))
        return [], {}

    monkeypatch.setattr(srv.client, "request", request)
    assert (await call("cdexp_clear_jobs"))["cleared"] == ["1-1", "1-2", "1-3"]
    assert calls == [("DELETE", ("jobs",))]


async def test_clear_still_refuses_a_job_not_superseded(call, monkeypatch):
    from conftest import ToolFailed
    _generation(monkeypatch)
    _ran(1, {})
    _ran(2, {"providers": ["cdrom"]})
    srv._results_read["1-2"] = True
    _jobs_listed(monkeypatch, [_job(1), _job(2)])
    with pytest.raises(ToolFailed, match=r"1 finished job\(s\) with rows that nothing has read"):
        await call("cdexp_clear_jobs")


def test_flagged_fitting_cuts_superseded_before_unread():
    item = {"job_id": "1-" + "9" * 40, "kind": "evtx", "rows": 4, "superseded_by": "1-" + "8" * 40}
    unread = [{"job_id": "1-1", "kind": "evtx", "disk": "pc", "volume": "2", "rows": 4}] * 5
    out = {"flagged": [], "notes": {}, "unread": unread, "superseded": [item] * 3000,
           "superseded_note": srv.SUPERSEDED_NOTE}
    fitted = srv._flagged_fitted(out)
    assert fitted["unread"] == unread and "unread_left_out" not in fitted
    assert fitted["superseded_left_out"] + len(fitted["superseded"]) == 3000 and fitted["superseded"]
    assert srv._sent_bytes(fitted) <= srv.PAGE_BUDGET
    assert "superseded_left_out" in srv.FLAGGED_LEFT_OUT_NOTE
    # Too many unread too: superseded is cut to nothing first (its count kept), then unread.
    many = {**out, "unread": unread * 1000}
    fitted = srv._flagged_fitted(many)
    assert fitted["superseded"] == [] and fitted["superseded_left_out"] == 3000
    assert fitted["unread_left_out"] + len(fitted["unread"]) == 5000


async def test_offset_paging_still_holds_beside_superseded(call, monkeypatch):
    _generation(monkeypatch)
    n = 6
    for i in range(1, n + 1):
        _ran(i, {})
        srv._flag_checked[f"1-{i}"] = [{"flag": "cdrom_records"}]
    srv._flag_checked[f"1-{n}"] = [{"flag": f} for f in ("cdrom_records", "read_failures", "known_bad", "concurrent_jobs")]
    srv._results_read[f"1-{n}"] = True
    _jobs_listed(monkeypatch, [_job(i) for i in range(1, n + 1)])
    whole = await call("cdexp_flagged")
    assert _ids(whole["superseded"]) == [f"1-{i}" for i in range(1, n)]
    assert {i["superseded_by"] for i in whole["superseded"]} == {f"1-{n}"}
    page = await call("cdexp_flagged", offset=2)
    assert page["flagged"] == whole["flagged"][2:] and page["flagged_total"] == 4
    assert page["superseded"] == whole["superseded"]


async def test_a_superseded_jobs_flags_are_left_out_and_counted(call, monkeypatch):
    # The owner's backlog pick (2026-12-11): the superseding run's flags hold them.
    _generation(monkeypatch)
    _ran(1, {"providers": ["cdrom"]})
    _ran(2, {})
    srv._flag_checked["1-1"] = [{"flag": "cdrom_records"}, {"flag": "read_failures"}]
    srv._flag_checked["1-2"] = [{"flag": "cdrom_records"}]
    srv._results_read["1-2"] = True
    _jobs_listed(monkeypatch, [_job(1), _job(2)])
    out = await call("cdexp_flagged")
    assert [f["job_id"] for f in out["flagged"]] == ["1-2"]
    (gone,) = out["superseded"]
    assert gone["job_id"] == "1-1" and gone["flags_left_out"] == 2
    assert "flags_left_out" in out["superseded_note"]
    srv._flag_checked["1-1"] = []  # a superseded job with no flags says nothing of them
    assert "flags_left_out" not in (await call("cdexp_flagged"))["superseded"][0]


@pytest.mark.parametrize("j_id, k_id", [(1, "x"), ("x", 2), (1, True), (False, 2)])
def test_a_job_id_not_a_number_is_no_link(j_id, k_id):
    srv._remember_run(f"1-{j_id}", "pc", "2", "evtx", {})
    srv._remember_run(f"1-{k_id}", "pc", "2", "evtx", {})
    srv._results_read[f"1-{k_id}"] = True
    unread, over = _split([_job(j_id), _job(k_id)])
    assert _ids(unread) == [f"1-{j_id}"] and over == []


async def test_list_jobs_says_how_many_were_superseded(call, monkeypatch):
    # backlog: a falling unread_jobs count is explained mid-session
    _generation(monkeypatch)
    _ran(1, {"providers": ["cdrom"]})
    _ran(2, {})
    _ran(3, {}, kind="lnk")
    srv._results_read["1-2"] = True
    _jobs_listed(monkeypatch, [_job(1), _job(2), _job(3, kind="lnk")])
    listed = await call("cdexp_list_jobs")
    assert listed["unread_jobs"] == 1 and listed["superseded_jobs"] == 1
    assert listed["superseded_jobs_note"] == srv.SUPERSEDED_JOBS_NOTE
    srv._results_read["1-3"] = True
    listed = await call("cdexp_list_jobs")
    assert "unread_jobs" not in listed and listed["superseded_jobs"] == 1
    assert "superseded_jobs" not in await srv._unread_jobs([_job(1), _job(2), _job(3, kind="lnk")], but="1-1")


# -- the owner's backlog pick (2026-12-11): a mail job a read mail-diff compared stays unread, naming the diff -----------

async def test_a_mail_job_compared_by_a_read_mail_diff_stays_unread_and_names_it(call, monkeypatch):
    _generation(monkeypatch)
    _ran(1, {"path": "/Users/a/AppData"}, kind="mail")
    _ran(2, {}, kind="mail", disk="old")  # the other side's own mail job
    _ran(3, {"other_disk": "old", "other_volume": "2"}, kind="mail-diff")
    _ran(4, {}, kind="mail", volume="9")  # another volume: no diff compared it
    _jobs_listed(monkeypatch, [_job(1, kind="mail"), _job(2, kind="mail", disk="old"), _job(3, kind="mail-diff"),
                               _job(4, kind="mail", volume="9")])
    out = await call("cdexp_flagged")
    assert "compared_by_note" not in out  # the diff's rows not read yet
    srv._results_read["1-3"] = True
    out = await call("cdexp_flagged")
    by = {i["job_id"]: i.get("compared_by") for i in out["unread"]}
    assert by == {"1-1": ["1-3"], "1-2": ["1-3"], "1-4": None}  # still unread, each named; never superseded
    assert "only the messages that differ" in out["compared_by_note"] and "superseded" not in out


async def test_only_a_mail_job_and_only_a_finished_diff_count(call, monkeypatch):
    _generation(monkeypatch)
    _ran(1, {}, kind="evtx")  # another kind at the diff's place
    _ran(2, {}, kind="mail")
    _ran(3, {"other_disk": "old", "other_volume": "2"}, kind="mail-diff")
    srv._results_read["1-3"] = True  # read, but still running: its rows are not all there
    _jobs_listed(monkeypatch, [_job(1), _job(2, kind="mail"), _job(3, kind="mail-diff", status="running")])
    out = await call("cdexp_flagged")
    assert all("compared_by" not in i for i in out["unread"])


async def test_another_kind_beside_a_read_diff_is_not_compared(call, monkeypatch):
    _generation(monkeypatch)
    _ran(1, {}, kind="evtx")
    _ran(3, {"other_disk": "old", "other_volume": "2"}, kind="mail-diff")
    srv._results_read["1-3"] = True
    _jobs_listed(monkeypatch, [_job(1), _job(3, kind="mail-diff")])
    (item,) = (await call("cdexp_flagged"))["unread"]
    assert item["job_id"] == "1-1" and "compared_by" not in item


# -- round r1214, item 5: a clock-changes result whose large_jumps names every row counts as read ---------------------

def _jump(*numbers):
    return {"logged": "t", "seconds": -3600, "records": [{"source": "System log, Kernel-General 1", "record": n}
                                                         for n in numbers]}


@pytest.mark.parametrize("jumps, rows, left_out, read", [
    ([_jump(1, 2), _jump(3)], 3, None, True),  # every row's record named
    ([_jump(1, 2)], 3, None, False),  # a small change's row not among them
    ([_jump(1, 2), _jump(3)], 3, 1, False),  # a change left out of the list
    ([_jump(1, 2, 3, 4)], 6, None, False),  # a change's records past its cap of 4
    ([], 0, None, False),
])
def test_large_jumps_naming_every_row_count_as_read(jumps, rows, left_out, read):
    job = {"id": "1-5", "kind": "analysis", "analysis": "clock-changes", "status": "done", "result": {"rows": rows},
           "large_jumps": jumps, **({"large_jumps_left_out": left_out} if left_out else {})}
    srv._shown(job)
    assert bool(srv._results_read.get("1-5")) is read
    other = {**job, "analysis": "evtx"}  # another kind's large_jumps (none has) reads nothing
    other["id"] = "1-6"
    srv._shown(other)
    assert not srv._results_read.get("1-6")


# -- round r1217, item 11: an unread diff names a later read diff of the same sides --------------------------------

async def test_an_unread_diff_names_a_later_read_diff_of_the_same_sides(call, monkeypatch):
    _generation(monkeypatch)
    sides = {"other_disk": "old", "other_volume": "2"}
    _ran(1, dict(sides), kind="diff")
    _ran(2, {**sides, "deleted": "include"}, kind="diff")  # the same sides, other options: read
    _ran(3, {"other_disk": "new", "other_volume": "2"}, kind="diff")  # other sides: read
    _ran(4, dict(sides), kind="diff")  # the same sides, later, not read
    for n in (2, 3):
        srv._results_read[f"1-{n}"] = True
    _jobs_listed(monkeypatch, [_job(n, kind="diff") for n in (1, 2, 3, 4)])
    out = await call("cdexp_flagged")
    later = {i["job_id"]: i.get("later_run") for i in out["unread"]}
    assert later == {"1-1": ["1-2"], "1-4": None}
    assert out["later_run_note"] == srv.LATER_RUN_NOTE
