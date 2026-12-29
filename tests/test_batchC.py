"""Backlog (2026-11-12), batch C: items 9, 27, 33 and 40.

9: a running analysis's status gives estimated_seconds_left from cdexp's progress and the time since it started.
27: lnk keeps a time a file of its own from a finished lnk job, for lnk all's estimate, and the lnk-all next_call's why
says what that call costs.
33: a finished nonzero-map job's read pace, kept per (disk, volume), for nonzero-map's own refusal and the raw-search
estimates.
40: cdexp 4fbf780: find's X-Cdexp-Unread on a find with no under (find-unread-anywhere) makes a find-based offer check's
absence unknown; cdexp_find's notes say an unread folder could hold matches; diff-root's deleted_bytes (diff-root-deleted)
sizes a hashed diff's folder side where the diff includes deleted entries."""
from __future__ import annotations

from urllib.parse import quote

import pytest
from test_batchA import BACKUP, OPTIONS, _bytes_gate
from test_r1110b import GIB
from test_r1110c import LNK_ROWS
from test_round26 import _done, _job
from test_round28 import _generation

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_search_pace", "_files_run", "_file_seconds", "_lnk_pace",
                 "_nonzero_pace", "_probed_pace", "_has_cache", "_has_facts", "_cost_tokens", "_probe_failed"):
        monkeypatch.setattr(srv, name, {})


def _now(monkeypatch, now: float = 1000.0):
    monkeypatch.setattr(srv.time, "time", lambda: now)


# -- 9: a running analysis's time left ---------------------------------------------------------------------------------

def _running(progress, started=960.0, **more):
    # A one-phase kind: fat-orphans and udf-history are estimated by phase (backlog item 71, tests/test_backlog7172.py)
    return {"id": "1-4", "kind": "analysis", "analysis": "diff", "status": "running", "progress": progress,
            "started": started, **more}


def test_the_estimate_is_the_time_run_times_what_is_left_over_what_is_done(monkeypatch):
    _now(monkeypatch)
    assert srv._time_left(_running(0.25)) == {"estimated_seconds_left": 120, "estimate_note": srv.ESTIMATE_NOTE}
    assert srv._time_left(_running(0.8, started=900.0)) == {"estimated_seconds_left": 25,
                                                            "estimate_note": srv.ESTIMATE_NOTE}
    assert "is an estimate" in srv.ESTIMATE_NOTE and "as if the rest went at the pace so far" in srv.ESTIMATE_NOTE


@pytest.mark.parametrize("job, given", [
    (_running(0.05), True), (_running(0.049), False),  # only above a few percent
    (_running(0.5, started=990.0), True), (_running(0.5, started=990.1), False),  # and once 10 s have passed
    (_running(1.0), False), (_running(1), False), (_running(0), False), (_running(-0.2), False),
    (_running(True), False), (_running(None), False), (_running("0.5"), False), (_running(float("nan")), False),
    (_running(0.5, started=None), False), (_running(0.5, started="960"), True), (_running(0.5, started=True), False),
    (_running(0.5, kind="index"), False), (_running(0.5, kind="export"), False),  # never on an index build
    (_running(0.5, status="done"), False), (_running(0.5, source_waiting="waiting"), False),
    (_running(0.5, source_waiting=""), True),
])
def test_it_is_given_only_for_a_running_analysis_past_a_few_percent_and_seconds(monkeypatch, job, given):
    _now(monkeypatch)
    assert bool(srv._time_left(job)) is given


async def test_job_status_of_a_running_analysis_gives_it(monkeypatch):
    _now(monkeypatch)

    async def job(job_id):
        return _running(0.25, message="read 25 of 100 clusters")

    monkeypatch.setattr(srv, "_job", job)
    out = await srv.cdexp_job_status(job_id="1-4")
    assert out["estimated_seconds_left"] == 120 and out["estimate_note"] == srv.ESTIMATE_NOTE
    assert out["elapsed_seconds"] == 40.0 and out["progress"] == 0.25


async def test_the_estimate_reads_only_cdexps_progress_field(monkeypatch):
    _now(monkeypatch)

    async def job(job_id):
        return _running(None, message="read 25 of 100 clusters")  # the message's words are never read

    monkeypatch.setattr(srv, "_job", job)
    out = await srv.cdexp_job_status(job_id="1-4")
    assert "estimated_seconds_left" not in out and "estimate_note" not in out


# -- 27: lnk's own time a file ---------------------------------------------------------------------------------------

def _lnk_job(files=10, started=100.0, finished=120.0, **more):
    return {"id": "1-1", "kind": "analysis", "analysis": "lnk", "status": "done", "disk": "pc", "volume": "1",
            "started": started, "finished": finished, **more}


def test_a_finished_lnk_jobs_time_a_file_is_kept_for_its_volume():
    srv._job_options["1-1"] = {}
    srv._keep_lnk_pace(_lnk_job(), 3, {"files": 10})
    assert srv._lnk_pace == {("pc", "1"): (2.0, 120.0)}
    srv._keep_lnk_pace(_lnk_job(started=0.0, finished=110.0), 3, {"files": 10})  # finished earlier: kept as it was
    assert srv._lnk_pace[("pc", "1")] == (2.0, 120.0)
    srv._keep_lnk_pace(_lnk_job(started=125.0, finished=130.0), 99, {"files": 50})  # a newer job replaces it
    assert srv._lnk_pace[("pc", "1")] == (0.1, 130.0)


@pytest.mark.parametrize("job, total, summary, options", [
    (_lnk_job(), 3, {"files": 4}, {}),  # fewer than FILES_PACE_MIN files
    (_lnk_job(), 3, {"files": 10}, None),  # a job started elsewhere
    (_lnk_job(finished=100.0), 3, {"files": 10}, {}),
    (_lnk_job(finished=None), 3, {"files": 10}, {}),
    (_lnk_job(started=None), 3, {"files": 10}, {}),
    (_lnk_job(read_failures=1), 3, {"files": 10}, {}),
    (_lnk_job(), 3, {"files": 10, "reads_recovered": 2}, {}),  # an outage's waits are in its time
    (_lnk_job(volume=None), 10, {"files": 10}, {}),
    (_lnk_job(disk=None), 10, {"files": 10}, {}),
    (_lnk_job(), True, {"files": True}, {}),
    (_lnk_job(), 4, {"files": True}, {}),  # not a count: the rows instead, too few
])
def test_no_time_a_file_is_kept_from_a_job_that_does_not_measure_it(job, total, summary, options):
    if options is not None:
        srv._job_options["1-1"] = options
    srv._keep_lnk_pace(job, total, summary)
    assert srv._lnk_pace == {}


@pytest.mark.parametrize("files", ["10", True, None, 2.5])
def test_without_a_files_count_the_rows_count(files):
    srv._job_options["1-1"] = {}
    srv._keep_lnk_pace(_lnk_job(), 5, {"files": files})
    assert srv._lnk_pace == {("pc", "1"): (4.0, 120.0)}


async def test_a_finished_lnk_job_keeps_its_pace_and_a_cancelled_one_does_not(monkeypatch):
    _job(monkeypatch, LNK_ROWS, "lnk", ["lnk"], place=("pc", "1"), summary={"files": 10})
    _generation(monkeypatch)
    srv._job_options["1-1"] = {}
    await srv._finished({**_done("lnk", volume="1"), "started": 100.0, "finished": 120.0})
    assert srv._lnk_pace == {("pc", "1"): (2.0, 120.0)}
    srv._lnk_pace.clear()

    async def declared(feature):
        return True

    monkeypatch.setattr(srv, "_declared", declared)
    cancelled = {**_done("lnk", volume="1"), "status": "cancelled", "started": 100.0, "finished": 120.0,
                 "partial_rows": 1}
    assert srv._partial(cancelled)
    await srv._finished(cancelled)
    assert srv._lnk_pace == {}


def _lnk_place(monkeypatch, count, place="remote"):
    async def files(disk, volume):
        return count

    async def where(disk):
        return place

    async def listing(disk, volume):  # backlog item 70: the count and the kinds share one listing; Recent's .lnk
        # files (the default's own) add no folder kind, so the words are the count's alone
        return None if count is None else [f"/Users/a/AppData/Roaming/Microsoft/Windows/Recent/{n}.lnk"
                                           for n in range(count)]

    monkeypatch.setattr(srv, "_lnk_files", files)
    monkeypatch.setattr(srv, "_lnk_listing", listing)
    monkeypatch.setattr(srv, "_disk_place", where)


async def test_lnk_alls_refusal_takes_lnks_own_time_first(monkeypatch):
    _lnk_place(monkeypatch, 300)
    srv._file_seconds[("pc", "1")] = 0.05  # 15 s by search_files' time: it would start
    srv._lnk_pace[("pc", "1")] = (2.0, 1.0)  # 600 s by lnk's own
    out = await srv._too_costly("pc", "1", "lnk", {"all": True})
    assert "at 2.0 s a file (measured on this volume by an earlier lnk job here)" in out and "10 minutes" in out
    srv._lnk_pace[("pc", "1")] = (0.05, 1.0)
    srv._file_seconds[("pc", "1")] = 2.0
    assert await srv._too_costly("pc", "1", "lnk", {"all": True}) is None
    srv._lnk_pace.clear()
    srv._lnk_pace[("pc", "2")] = (0.05, 1.0)  # another volume's is not this one's
    assert "by an earlier search_files here" in await srv._too_costly("pc", "1", "lnk", {"all": True})


@pytest.mark.parametrize("count, n, place, kept, words", [
    (300, 13, "remote", None, "; cost: 300 .lnk file(s) on the volume, live and deleted, at 1.2 s a file (typical "
                              "over a network, an E01 or a cloud disk; it varies with the source's pace): an "
                              "estimated 6 minutes"),
    (400, 13, "remote", None, "; cost: 400 .lnk file(s) on the volume, live and deleted, at 1.2 s a file (typical "
                              "over a network, an E01 or a cloud disk; it varies with the source's pace): an "
                              "estimated 8 minutes" + srv.LNK_ALL_COST_LONG),
    (400, 13, None, None, "an estimated 8 minutes" + srv.LNK_ALL_COST_LONG),  # not known to be local
    (40, 13, "remote", None, "at 1.2 s a file (typical over a network, an E01 or a cloud disk; it varies with the "
                             "source's pace): an estimated under a minute"),
    (400, 13, "local", None, "; cost: 400 small .lnk file(s) on the volume, read from a local source: quick"),
    (4000, 13, "local", (0.5, 1.0), "at 0.5 s a file (measured on this volume by an earlier lnk job here): an "
                                    "estimated 33 minutes"),  # local, measured: an estimate, never refused
    (None, 13, "remote", None, "; cost: at least 13 .lnk file(s) on the volume, live and deleted, at 1.2 s a file"),
    (0, 400, "remote", None, "; cost: at least 400 .lnk file(s)"),
    (None, None, "remote", None, ""),
    (None, 0, "remote", None, ""),
    (None, True, "remote", None, ""),
])
async def test_the_lnk_all_why_gives_its_cost(monkeypatch, count, n, place, kept, words):
    _lnk_place(monkeypatch, count, place)
    if kept:
        srv._lnk_pace[("pc", "1")] = kept
    out = await srv._cost_words("lnk-all", "pc", "1", n)
    assert (words in out if words else out == "")
    if count == 4000 or (count is None and n == 400) or (count == 0):
        assert srv.LNK_ALL_COST_LONG not in out  # local, or a least count: the refusal does not count so
    if count == 300:
        assert out == words


@pytest.mark.parametrize("count, words", [(400, "; cost: 400 .lnk file(s)"), (None, "; cost: at least 13 .lnk file(s)")])
async def test_the_offered_lnk_all_call_carries_its_cost(call, monkeypatch, count, words):
    _job(monkeypatch, LNK_ROWS, "lnk", ["lnk", "lnk-coverage"], summary={"elsewhere": 13})
    _generation(monkeypatch)
    _lnk_place(monkeypatch, count)
    out = await call("cdexp_job_results", job_id="1-1")
    why = next(c["why"] for c in out["next_calls"] if c["arguments"].get("kind") == "lnk")
    assert why.startswith(srv.NEXT_WHY["lnk-all"].format(n=13) + words)
    assert why.endswith(srv.LNK_ALL_COST_LONG) is (count == 400)


async def test_a_failing_cost_never_fails_the_offer(monkeypatch):
    async def broken(disk, volume):
        raise RuntimeError("x")

    monkeypatch.setattr(srv, "_lnk_listing", broken)  # backlog item 70: the cost reads the listing alone
    assert await srv._cost_words("lnk-all", "pc", "1", 13) == ""


# -- 33: a pace from a finished nonzero-map job ----------------------------------------------------------------------

def _map_job(started=0.0, finished=100.0, **more):
    return {"id": "1-1", "kind": "analysis", "analysis": "nonzero-map", "status": "done", "disk": "pc",
            "volume": "1", "started": started, "finished": finished, **more}


def _map_summary(scanned_from=0, scanned_to=2 * GIB, blocks=(2 * GIB) // 4096 // 2, **more):
    return {"scanned_from": scanned_from, "scanned_to": scanned_to, "nonzero_blocks": blocks, "granularity": 4096,
            "read_ended_early": False, "truncated": False, **more}


def test_a_finished_maps_span_over_its_time_is_kept_for_its_volume():
    srv._keep_nonzero_pace(_map_job(), _map_summary())
    assert srv._nonzero_pace == {("pc", "1"): (2 * GIB / 100, 0.5, 100.0)}
    srv._keep_nonzero_pace(_map_job(started=0.0, finished=50.0), _map_summary())  # finished earlier: kept
    assert srv._nonzero_pace[("pc", "1")][2] == 100.0
    srv._keep_nonzero_pace(_map_job(started=200.0, finished=210.0), _map_summary(scanned_from=GIB, blocks=None))
    assert srv._nonzero_pace[("pc", "1")] == (GIB / 10, None, 210.0)
    srv._keep_nonzero_pace(_map_job(started=300.0, finished=310.0), _map_summary(blocks=10 ** 9))
    assert srv._nonzero_pace[("pc", "1")][1] == 1.0  # a share is at most all of it


@pytest.mark.parametrize("job, summary", [
    (_map_job(status="cancelled"), _map_summary()),
    (_map_job(status="running"), _map_summary()),
    (_map_job(finished=1.9), _map_summary()),  # under PACE_MIN_SECONDS
    (_map_job(), _map_summary(scanned_to=(16 << 20) - 1)),  # under PACE_MIN_BYTES
    (_map_job(), _map_summary(read_ended_early=True)),
    (_map_job(), {k: v for k, v in _map_summary().items() if k != "read_ended_early"}),
    (_map_job(), _map_summary(reads_recovered=1)),
    (_map_job(read_failures=2), _map_summary()),
    (_map_job(), _map_summary(scanned_to=True)),
    (_map_job(), _map_summary(scanned_from=True)),
    (_map_job(), _map_summary(scanned_from=False)),
    (_map_job(), _map_summary(scanned_from=None)),
    (_map_job(started=None), _map_summary()),
    (_map_job(finished=None), _map_summary()),
    (_map_job(volume=""), _map_summary()),
    (_map_job(disk=None), _map_summary()),
    (_map_job(), None),
])
def test_no_pace_is_kept_from_a_map_that_does_not_measure_one(job, summary):
    srv._keep_nonzero_pace(job, summary)
    assert srv._nonzero_pace == {}


def test_the_bounds_are_inclusive():
    srv._keep_nonzero_pace(_map_job(finished=srv.PACE_MIN_SECONDS), _map_summary(scanned_to=srv.PACE_MIN_BYTES))
    assert ("pc", "1") in srv._nonzero_pace


async def test_a_finished_map_keeps_its_pace_and_a_cancelled_one_does_not(monkeypatch):
    rows = [{"offset": 0, "length": 4096, "end": 4096, "disk_offset": 1 << 20}]
    _job(monkeypatch, rows, "nonzero-map", ["nonzero-map"], place=("pc", "1"), summary=_map_summary())
    _generation(monkeypatch)
    await srv._finished({**_done("nonzero-map", volume="1"), "started": 0.0, "finished": 100.0})
    assert ("pc", "1") in srv._nonzero_pace
    srv._nonzero_pace.clear()

    async def declared(feature):
        return True

    monkeypatch.setattr(srv, "_declared", declared)
    await srv._finished({**_done("nonzero-map", volume="1"), "status": "cancelled", "partial_rows": 1,
                         "started": 0.0, "finished": 100.0})
    assert srv._nonzero_pace == {}


def test_a_raw_search_takes_it_only_from_data_held_to_the_scan_rate():
    srv._nonzero_pace[("pc", "1")] = (100e6, 0.5, 1.0)
    assert srv._nonzero_read_pace("pc", "1") == srv.SEARCH_SCAN_RATE
    srv._nonzero_pace[("pc", "1")] = (10e6, srv.PACE_NONZERO_MIN, 1.0)
    assert srv._nonzero_read_pace("pc", "1") == 10e6
    srv._nonzero_pace[("pc", "1")] = (10e6, 0.09, 1.0)
    assert srv._nonzero_read_pace("pc", "1") is None
    srv._nonzero_pace[("pc", "1")] = (10e6, None, 1.0)
    assert srv._nonzero_read_pace("pc", "1") is None
    assert srv._nonzero_read_pace("pc", "2") is None and srv._nonzero_read_pace("pc", "") is None


async def test_nonzero_maps_refusal_takes_its_own_pace_first(monkeypatch):
    from test_nonzero1112 import REMOTE, _cdexp
    _cdexp(monkeypatch, REMOTE, 8 * GIB)
    srv._search_pace[("pc", "1")] = 20e6
    srv._nonzero_pace[("pc", "1")] = (5e6, 0.01, 1.0)  # whatever share was zero: the same kind of read
    out = await srv._too_costly("pc", "1", "nonzero-map", {})
    assert "about 29 minutes at 5.00 MB/s, the pace an earlier nonzero-map job here read this volume at" in out
    srv._nonzero_pace[("pc", "2")] = srv._nonzero_pace.pop(("pc", "1"))
    assert "20.00 MB/s, the pace measured on this volume by an earlier raw search" in await srv._too_costly(
        "pc", "1", "nonzero-map", {})


def _search_place(monkeypatch, size=4 << 30, place="remote"):
    probes = []

    async def probe(disk, volume, begin, span, seconds):
        probes.append(volume)
        return (1e6, 16 << 20)

    async def where(_disk):
        return place

    async def nowhere(_disk):
        return ""

    async def sized(_disk, _volume, _begin, _deadline=None):
        return size

    monkeypatch.setattr(srv, "_range_size", sized)
    monkeypatch.setattr(srv, "_probe_pace", probe)
    monkeypatch.setattr(srv, "_disk_place", where)
    monkeypatch.setattr(srv, "_source_place", nowhere)
    return probes


async def test_a_raw_search_estimate_uses_the_maps_pace_before_any_probe(monkeypatch):
    probes = _search_place(monkeypatch)
    srv._nonzero_pace[("pc", "1")] = (5e6, 0.5, 1.0)
    out = await srv._search_too_costly("pc", "1", 0, 2 << 30, 60)
    assert "At about 5.00 MB/s, the pace an earlier nonzero-map job here read this volume at (the pace can" in out
    assert "held to" not in out and "a local image is quicker" not in out
    assert probes == []
    srv._nonzero_pace[("pc", "1")] = (100e6, 0.5, 1.0)  # 2 GiB at 40 MB/s is 54 s, within 2 x 60 s: it starts
    assert await srv._search_too_costly("pc", "1", 0, 2 << 30, 60) is None
    assert probes == []
    out = await srv._search_too_costly("pc", "1", 0, 2 << 30, 20)
    assert "At about 40.00 MB/s, the pace an earlier nonzero-map job here read this volume at (held to 40 MB/s" in out
    srv._nonzero_pace[("pc", "1")] = (5e6, 0.05, 1.0)  # mostly zero: says nothing of a range's pace
    out = await srv._search_too_costly("pc", "1", 0, 2 << 30, 60)
    assert "nonzero-map" not in out and probes == ["1"]


async def test_a_measured_search_pace_comes_before_the_maps(monkeypatch):
    _search_place(monkeypatch)
    srv._nonzero_pace[("pc", "1")] = (100e6, 0.5, 1.0)
    srv._search_pace[("pc", "1")] = 5e6
    out = await srv._search_too_costly("pc", "1", 0, 2 << 30, 60)
    assert "the pace measured on this disk by an earlier search here" in out and "nonzero-map" not in out


async def test_a_maps_pace_on_a_local_source_is_used_too(monkeypatch):
    _search_place(monkeypatch, place="local")
    srv._nonzero_pace[("pc", "1")] = (1e6, 0.5, 1.0)
    out = await srv._search_too_costly("pc", "1", 0, 2 << 30, 60)
    assert out and "At about 1.00 MB/s, the pace an earlier nonzero-map job" in out
    assert "estimated for a local source" not in out


async def test_a_search_over_4_gib_is_refused_at_the_maps_pace(monkeypatch):
    _search_place(monkeypatch, size=8 << 30)
    srv._nonzero_pace[("pc", "1")] = (100e6, 0.5, 1.0)
    out = await srv._search_too_costly("pc", "1", 0, 8 << 30, 3600)
    assert "over 4 GiB" in out and "At about 40.00 MB/s, the pace an earlier nonzero-map job" in out


async def test_free_searchs_estimate_uses_the_maps_pace(monkeypatch):
    async def free(disk, volume):
        return (4 * GIB, False)

    monkeypatch.setattr(srv, "_ext_free_bytes", free)
    srv._probed_pace[("pc", "1")] = (1e6, 16 << 20)
    srv._nonzero_pace[("pc", "1")] = (8e6, 0.5, 1.0)
    why = await srv._free_search_why("pc", "1")
    assert "at about 8.00 MB/s (the pace an earlier nonzero-map job here read this volume at)" in why
    srv._search_pace[("pc", "1")] = 2e6
    assert "(the pace measured on this disk by an earlier search here)" in await srv._free_search_why("pc", "1")
    srv._search_pace.clear()
    srv._nonzero_pace[("pc", "1")] = (8e6, 0.01, 1.0)
    assert "(the pace a probe of this disk read at)" in await srv._free_search_why("pc", "1")


# -- 40: unread folders anywhere a find could match ------------------------------------------------------------------

def _finds(monkeypatch, answers: dict):
    """find by pattern: (rows, X-Cdexp-Unread)."""
    asked = []

    async def get(*segments, params=None):
        if segments == ("info",):  # 2026-12-23: search-db asks which database cdexp reads
            return {"features": []}, {}
        assert segments[-1] == "find", segments
        asked.append(params["pattern"])
        rows, unread = answers.get(params["pattern"], ([], "0"))
        return rows, {} if unread is None else {srv.UNREAD_HEADER: unread}

    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    return asked


def _entry(path, kind="file", **more):
    return {"path": path, "kind": kind, **more}


@pytest.mark.parametrize("need, pattern, found", [
    ("vista", "Logs", _entry(srv.VISTA_LOGS, "dir")),
    ("search-db", "Windows.edb", _entry(srv.SEARCH_DB_DEFAULT, size=10)),
])
@pytest.mark.parametrize("unread, rows, expected", [
    ("1", [], None), ("0", [], False), (None, [], False), ("true", [], False), ("1", "found", True),
    ("1", [_entry("/elsewhere/x", "file")], None),  # nothing where it is read: not known
])
async def test_a_default_paths_absence_with_unread_is_unknown(monkeypatch, need, pattern, found, unread, rows,
                                                              expected):
    _finds(monkeypatch, {pattern: ([found] if rows == "found" else rows, unread)})
    assert await srv._volume_check("pc", "1", need) is expected
    assert (len(srv._has_cache) == 1) is (expected is not None)  # an unknown answer is never cached


@pytest.mark.parametrize("need, pattern, path", [
    ("xp-evt", "*.evt", "/WINDOWS/system32/config/SysEvent.Evt"),
    ("xp-index-dat", "index.dat", "/Documents and Settings/u/Local Settings/History/History.IE5/index.dat"),
])
@pytest.mark.parametrize("unread, has, expected", [("1", False, None), ("0", False, False), ("1", True, True)])
async def test_an_xp_files_absence_with_unread_is_unknown(monkeypatch, need, pattern, path, unread, has, expected):
    _finds(monkeypatch, {"Logs": ([], "0"), pattern: ([_entry(path)] if has else [], unread)})
    assert await srv._volume_check("pc", "1", need) is expected
    assert (("pc", "1", need) in [k[1:] for k in srv._has_cache]) is (expected is not None)


async def test_an_unread_vista_check_makes_the_xp_checks_unknown(monkeypatch):
    _finds(monkeypatch, {"Logs": ([], "1")})
    assert await srv._volume_check("pc", "1", "xp-evt") is None
    assert srv._has_cache == {}


@pytest.mark.parametrize("need, patterns, path", [
    ("outlook", ("*.pst", "*.ost"), "/Users/u/AppData/Local/Microsoft/Outlook/u.ost"),
    ("sticky-file", ("StickyNotes.snt",), "/Users/u/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"),
])
@pytest.mark.parametrize("which", [0, -1])
async def test_a_stores_absence_with_unread_on_any_pattern_is_unknown(monkeypatch, need, patterns, path, which):
    _finds(monkeypatch, {patterns[which]: ([], "1")})
    assert await srv._volume_check("pc", "1", need) is None
    assert srv._has_cache == {}
    _finds(monkeypatch, {patterns[which]: ([_entry(path)], "1")})
    assert await srv._volume_check("pc", "1", need) is True
    srv._has_cache.clear()
    _finds(monkeypatch, {})
    assert await srv._volume_check("pc", "1", need) is False


async def test_captures_not_found_with_unread_are_unknown(monkeypatch):
    _finds(monkeypatch, {"*.cap": ([_entry("/x/run.cap")], "1")})
    read = []

    async def among(disk, volume, paths):
        read.append(paths)
        return []  # the file found is no capture: one in an unread folder may be

    monkeypatch.setattr(srv, "_captures_among", among)
    assert await srv._volume_check("pc", "1", "pcap-file") is None
    assert read == [["/x/run.cap"]] and srv._has_cache == {}

    async def found(disk, volume, paths):
        return paths[:1]

    monkeypatch.setattr(srv, "_captures_among", found)
    assert await srv._volume_check("pc", "1", "pcap-file") is True


async def test_an_unknown_check_offers_nothing(monkeypatch):
    _finds(monkeypatch, {"Logs": ([], "1")})
    assert await srv._fits("evtx", "pc", "1") is False


@pytest.mark.parametrize("unread", ["1", "0", None])
async def test_a_file_state_with_unread_is_unknown(monkeypatch, unread):
    log = _entry(srv.VISTA_LOGS + "/System.evtx", size=5, mtime=7)
    sticky = _entry("/Users/u/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt", size=3, mtime=1)
    _finds(monkeypatch, {"System.evtx": ([log], unread), "StickyNotes.snt": ([sticky], unread)})
    state = await srv._file_state("pc", "1@vss1", srv.VISTA_LOGS + "/System.evtx")
    files = await srv._sticky_files("pc", "1@vss1")
    if unread == "1":
        assert state is None and files is None  # what it lists may not be all
    else:
        assert state == ((srv.VISTA_LOGS.casefold() + "/system.evtx", 5, 7, False),)  # a multiset (backlog item 62)
        assert files == ((sticky["path"].casefold(), 3, 1, False),)


UNREAD_SAID = "1 folder(s) under the volume could not be read when the index was built"



async def _find(monkeypatch, rows, unread, under="/", said=UNREAD_SAID, **more):
    async def select(disk, volume, pattern, deleted, under, kind, exclude, with_=None, utc_offset="", extra=None,
                     notes=None, whole=False):
        notes["unread"] = unread
        if unread == "1":
            notes["note"] = said
        return rows, False, True

    async def nothing(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_next_calls", nothing)
    monkeypatch.setattr(srv, "_burn_note_at", nothing)
    _generation(monkeypatch)
    return await srv.cdexp_find(disk="pc", volume="1", pattern="*.pst", under=under, **more)


@pytest.mark.parametrize("rows, unread, note", [
    ([], "1", srv.FIND_NOT_READ_NONE),
    ([_entry("/a.pst", size=1)], "1", srv.FIND_NOT_READ_NOTE),
    ([], "0", None), ([], None, None),
])
async def test_find_says_an_unread_folder_could_hold_matches(monkeypatch, rows, unread, note):
    out = await _find(monkeypatch, rows, unread)
    assert out.get("not_read_note") == note and (out.get("not_read") is True) is (note is not None)
    assert "under_note" not in out
    if note:
        assert "no match here is not an absence" in srv.FIND_NOT_READ_NONE
        assert "may not be all of them" in srv.FIND_NOT_READ_NOTE


DAMAGED_END = "; indexing again would not bring them back: they are damaged or overwritten on the disk"


@pytest.mark.parametrize("end, damaged", [
    (DAMAGED_END, True), ("; indexing again would not bring it back: it is damaged or overwritten on the disk", True),
    ("; index the volume again to try them again", False), (f" (/a{DAMAGED_END}): index the volume again to try them again", False)])
async def test_find_does_not_send_to_a_rebuild_that_brings_nothing_back(monkeypatch, end, damaged):
    """The two notes said the opposite of one another (2026-12-29). A folder's name can hold cdexp's words: the end alone counts."""
    for rows, usual, other in [([], srv.FIND_NOT_READ_NONE, srv.FIND_DAMAGED_NONE),
                               ([_entry("/a.pst", size=1)], srv.FIND_NOT_READ_NOTE, srv.FIND_DAMAGED_NOTE)]:
        out = await _find(monkeypatch, rows, "1", said=quote("1 folder(s) under the volume could not be read" + end))
        assert out["not_read_note"] == (other if damaged else usual) and out["not_read"] is True
        assert (await _find(monkeypatch, rows, "1", said=None))["not_read_note"] == usual  # the flag alone
        assert "ebuild" not in other and "changes nothing" in other and "missing from the index, so " in other


async def test_find_by_count_only_says_it_too(monkeypatch):
    out = await _find(monkeypatch, [], "1", count_only=True)
    assert out["not_read_note"] == srv.FIND_NOT_READ_NONE


# -- 40: diff-root's deleted bytes -----------------------------------------------------------------------------------

DELETED = {"a": {"root": BACKUP, "bytes": 3 * GIB, "deleted_bytes": 2 * GIB},
           "b": {"root": BACKUP, "bytes": 1 * GIB, "deleted_bytes": 0}}
FEATURES = ("diff-root-route", "diff-root-bytes", "diff-root-deleted")


async def test_a_hashed_diff_with_deleted_counts_a_folders_deleted_bytes(monkeypatch):
    _bytes_gate(monkeypatch, DELETED, features=FEATURES)
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "deleted": True})
    assert f"come to {5 * GIB} and {1 * GIB} bytes" in refused
    assert srv.DIFF_DELETED_MORE not in refused
    assert (f" Side A is compared from a folder: its files are counted by cdexp's total of their sizes under it (each "
            f"hard link's name counted, an upper bound), and its deleted file entries' {2 * GIB} bytes, as the "
            "entries give their sizes (a diff with deleted hashes those it can read).") in refused
    assert "deleted file entries' 0 bytes" in refused
    # Without deleted, the live files only: 3 and 1 GiB.
    assert f"come to {3 * GIB} and {1 * GIB} bytes" in await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})


async def test_without_the_feature_the_live_total_and_its_caveat_stay(monkeypatch):
    _bytes_gate(monkeypatch, DELETED)
    assert srv.DIFF_NO_LIMIT in await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "deleted": True})
    _bytes_gate(monkeypatch, {**DELETED, "a": {"root": BACKUP, "bytes": 5 * GIB, "deleted_bytes": 2 * GIB}})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "deleted": True})
    assert f"come to {5 * GIB} and" in refused and srv.DIFF_DELETED_MORE in refused
    assert "deleted file entries'" not in refused


@pytest.mark.parametrize("gone", [None, True, -1, "7x"])  # 2026-11-13: decimal text is a number
async def test_a_deleted_total_not_given_keeps_the_caveat(monkeypatch, gone):
    a = {"root": BACKUP, "bytes": 5 * GIB, **({} if gone is None else {"deleted_bytes": gone})}
    _bytes_gate(monkeypatch, {**DELETED, "a": a}, features=FEATURES)
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "deleted": True})
    assert f"come to {5 * GIB} and {1 * GIB} bytes" in refused
    assert srv.DIFF_DELETED_MORE in refused  # side A's total is still of live files only
    assert "Side A is compared from a folder: its files are counted by cdexp's total of their sizes under it (each " \
           "hard link's name counted, an upper bound)." in refused


async def test_deleted_bytes_add_to_the_total_less_its_excludes(monkeypatch):
    listing = [{"path": BACKUP + "/VM.vmdk", "kind": "file", "size": 1 * GIB}]
    answers = {**DELETED, "a": {"root": BACKUP, "bytes": 4 * GIB, "deleted_bytes": 2 * GIB}}
    _bytes_gate(monkeypatch, answers, {("a", BACKUP): (listing, False)}, features=FEATURES)
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "deleted": True,
                                                       "exclude": ["/VM.vmdk"]})
    assert f"come to {5 * GIB} and" in refused
    assert f"less the {GIB} bytes of files its excludes leave out, and its deleted file entries' {2 * GIB}" in refused


@pytest.mark.parametrize("count, long", [(375, False), (376, True), (350, False)])
async def test_the_cost_says_refused_first_exactly_where_the_refusal_would(monkeypatch, count, long):
    _lnk_place(monkeypatch, count)
    out = await srv._cost_words("lnk-all", "pc", "1", 13)
    assert out.endswith(srv.LNK_ALL_COST_LONG) is long
    assert (await srv._too_costly("pc", "1", "lnk", {"all": True}) is not None) is long


@pytest.mark.parametrize("blocks, granularity", [(True, 4096), (1000, True), (-1, 4096), ("1000", 4096)])
def test_a_share_not_given_in_integers_is_not_known(blocks, granularity):
    srv._keep_nonzero_pace(_map_job(), {**_map_summary(blocks=blocks), "granularity": granularity})
    assert srv._nonzero_pace[("pc", "1")][1] is None
    assert srv._nonzero_read_pace("pc", "1") is None  # an unknown share is no pace for a raw search


async def test_a_maps_pace_comes_before_a_kept_probe(monkeypatch):
    probes = _search_place(monkeypatch)
    srv._probed_pace[("pc", "1")] = (1e6, 16 << 20)
    srv._nonzero_pace[("pc", "1")] = (5e6, 0.5, 1.0)
    out = await srv._search_too_costly("pc", "1", 0, 2 << 30, 60)
    assert "At about 5.00 MB/s, the pace an earlier nonzero-map job" in out and "probe" not in out
    assert probes == []
