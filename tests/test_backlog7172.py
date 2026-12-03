"""Backlog items 71 and 72 (2026-11-13).

71: fat-orphans' and udf-history's progress starts again at their second phase (cdexp 259157f gives fat-orphans' bytes
there are to read): the running-job estimate follows each phase at its own pace from this server's first read of it,
by bytes in the second phase, and says the scan's estimate covers the scan only; a fraction that fell is never
extrapolated across.
72: cdexp_hash_ranges' items get the unread-bytes check of cdexp_hash_range, with one read of the jobs per call; a range
of the whole disk is checked with each volume's start."""
from __future__ import annotations

import pytest
from test_adopt1113c import UNREAD_JOBS, _declares
from test_r1112 import _cdexp_jobs

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_unread_extents", "_phases"):
        monkeypatch.setattr(srv, name, {})


class Clock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(srv.time, "time", clock)
    return clock


def _job(message, analysis="fat-orphans", progress=0.5, started=0.0, **more):
    return {"id": "1-4", "kind": "analysis", "analysis": analysis, "status": "running", "progress": progress,
            "message": message, "started": started, **more}


def _scan(n, m=100000, k=3):
    return f"checked {n} of {m} free clusters, {k} directories found"


def _read(n, m, b, t=None):
    return f"read {n} of {m} entries of the directories found, {b}{'' if t is None else f' of {t}'} bytes"


def _udf_scan(n, m=50000, p=0, k=7):
    return f"read {n} of {m} blocks of partition {p}: {k} file entries"


def _udf_read(n, m, b, t=None):
    return f"read {n} of {m} file entries found, {b}{'' if t is None else f' of {t}'} bytes"


# -- 71: cdexp's fixed shapes, read strictly -------------------------------------------------------------------------

@pytest.mark.parametrize("kind, message, parsed", [
    ("fat-orphans", _scan(10, 100), ("scan", ("scan",), 10, 100)),
    ("fat-orphans", _read(3, 9, 500), ("read", ("read",), 500, None)),
    ("fat-orphans", _read(3, 9, 500, 900), ("read", ("read",), 500, 900)),
    ("fat-orphans", _read(0, 9, 0, 900), ("read", ("read",), 0, 900)),
    ("fat-orphans", _read(9, 9, 900, 900), ("read", ("read",), 900, 900)),
    ("udf-history", _udf_scan(10, 100, 2), ("scan", ("scan", "2"), 10, 100)),
    ("udf-history", _udf_read(1, 4, 50, 60), ("read", ("read",), 50, 60)),
    ("udf-history", _udf_read(1, 4, 50), ("read", ("read",), 50, None)),
    # strictly cdexp's shape: whole, of its own kind, ASCII digits, counts within their totals
    ("fat-orphans", _scan(10, 100) + "; more", None), ("fat-orphans", " " + _scan(10, 100), None),
    ("fat-orphans", _udf_scan(10, 100), None), ("udf-history", _scan(10, 100), None),
    ("udf-history", _read(1, 4, 50, 60), None), ("fat-orphans", _udf_read(1, 4, 50, 60), None),
    ("fat-orphans", "checked ١ of 100 free clusters, 3 directories found", None),
    ("fat-orphans", _scan(101, 100), None), ("fat-orphans", _scan(0, 0), None),
    ("fat-orphans", _read(10, 9, 5, 9), None), ("fat-orphans", _read(1, 9, 901, 900), None),
    ("fat-orphans", _read(0, 0, 0, 0), None), ("fat-orphans", _read(0, 0, 0), ("read", ("read",), 0, None)),
    ("fat-orphans", "reading the FAT for free clusters", None), ("fat-orphans", None, None),
    ("fat-orphans", ["checked"], None), ("fat-orphans", _scan(1, 10 ** 19), None),
])
def test_only_cdexps_fixed_shapes_are_read(kind, message, parsed):
    assert srv._phase_of(kind, message) == parsed


# -- 71: the scan ----------------------------------------------------------------------------------------------------

def test_the_scan_is_estimated_from_its_own_pace_since_first_seen_and_covers_the_scan_only(clock):
    # The round r1113 job: two minutes after its start, 23.5% of the scan; the job's start also held what came before
    # the scan, so the estimate is from this server's first read of the scan, never from cdexp's started.
    first = srv._time_left(_job(_scan(20000), started=880.0))
    assert first == {"estimate_covers": "scan", "estimate_phase_note": srv.ESTIMATE_SCAN_NOTE,
                     "estimate_later_note": srv.ESTIMATE_LATER_NOTE}
    clock.now = 1020.0
    out = srv._time_left(_job(_scan(40000), started=880.0))
    assert out == {"estimated_seconds_left": 60, "estimate_note": srv.ESTIMATE_PACE_NOTE, "estimate_covers": "scan",
                   "estimate_phase_note": srv.ESTIMATE_SCAN_NOTE}
    assert "second phase follows" in srv.ESTIMATE_SCAN_NOTE and "not known until it starts" in srv.ESTIMATE_SCAN_NOTE
    assert "covers the scan only" in srv.ESTIMATE_SCAN_NOTE


@pytest.mark.parametrize("later, given", [
    ((1010.0, 25000), True), ((1009.9, 25000), False),  # at least 10 s of the phase seen
    ((1020.0, 25000), True), ((1020.0, 24999), False),  # and 5% of it done since
    ((1020.0, 20000), False),  # nothing done since
    ((1020.0, 100000), False),  # all of it: the second phase is next, not known
])
def test_the_scan_needs_ten_seconds_and_a_few_percent_of_its_own(clock, later, given):
    srv._time_left(_job(_scan(20000)))
    clock.now, done = later
    assert ("estimated_seconds_left" in srv._time_left(_job(_scan(done)))) is given


def test_every_read_of_the_job_is_a_point_through_job_out(clock, monkeypatch):
    raw = {"id": 4, "kind": "analysis", "analysis": "fat-orphans", "status": "running", "progress": 0.2,
           "message": _scan(20000), "started": 0.0}
    srv._job_out(raw, 1)  # a poll (_waited's, cdexp_list_jobs') on cdexp's own message
    clock.now = 1020.0
    seen = srv._job_out({**raw, "message": _scan(40000)}, 1)
    assert srv._time_left(seen)["estimated_seconds_left"] == 60


async def test_job_reads_the_job_through_job_out(clock, monkeypatch):
    messages = iter([_scan(20000), _scan(40000)])

    async def get(*segments, params=None):
        return [{"id": 4, "kind": "analysis", "analysis": "fat-orphans", "status": "running", "progress": 0.2,
                 "message": next(messages), "started": 0.0}], {}

    async def job_in(job_id):
        return "4"

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_job_in", job_in)
    await srv._job("1-4")
    clock.now = 1020.0
    assert srv._phases["1-4"]["last"] == 20000
    await srv._job("1-4")
    assert srv._phases["1-4"]["last"] == 40000


# -- 71: the second phase --------------------------------------------------------------------------------------------

def test_the_second_phase_is_estimated_by_bytes_from_its_own_start(clock):
    srv._time_left(_job(_scan(90000)))
    clock.now = 1100.0
    srv._time_left(_job(_scan(100000)))
    clock.now = 1102.0  # the phase starts: its line "read 0 of M"
    assert srv._time_left(_job(_read(0, 50, 0, 1000000))) == {"estimate_later_note": srv.ESTIMATE_LATER_NOTE}
    clock.now = 1122.0  # nearly every entry, but a tenth of the bytes: one large file among small ones
    out = srv._time_left(_job(_read(49, 50, 100000, 1000000)))
    assert out == {"estimated_seconds_left": 180, "estimate_note": srv.ESTIMATE_BYTES_NOTE}


def test_a_second_phase_first_seen_part_way_is_estimated_from_there(clock):
    srv._time_left(_job(_read(10, 50, 300000, 1000000), started=0.0))
    clock.now = 1020.0
    assert srv._time_left(_job(_read(12, 50, 500000, 1000000)))["estimated_seconds_left"] == 50


@pytest.mark.parametrize("kind, message", [
    ("fat-orphans", _read(10, 50, 300000)), ("udf-history", _udf_read(10, 50, 300000))])
def test_a_second_phase_without_the_bytes_there_are_gets_no_estimate(clock, kind, message):
    srv._time_left(_job(message, analysis=kind))
    clock.now = 1100.0
    out = srv._time_left(_job(message.replace("10 of", "40 of"), analysis=kind))
    assert out == {"estimate_phase_note": srv.ESTIMATE_NO_BYTES_NOTE}


def test_an_unknown_message_of_a_two_phase_kind_gives_nothing(clock):
    srv._time_left(_job("reading the FAT for free clusters", progress=None))
    assert srv._time_left(_job(_scan(10) + " (more)", progress=0.5, started=0.0)) == {}
    assert srv._phases == {}


# -- 71: a fraction that fell ----------------------------------------------------------------------------------------

def test_a_udf_partitions_scan_is_a_new_stretch(clock):
    srv._time_left(_job(_udf_scan(10000, p=0), analysis="udf-history"))
    clock.now = 1020.0
    assert srv._time_left(_job(_udf_scan(20000, p=0), analysis="udf-history"))["estimated_seconds_left"] == 60
    clock.now = 1030.0  # partition 1's scan, its count past partition 0's: still a new stretch
    out = srv._time_left(_job(_udf_scan(30000, p=1), analysis="udf-history"))
    assert "estimated_seconds_left" not in out and srv._phases["1-4"]["t0"] == 1030.0


def test_a_count_that_fell_in_the_same_shape_is_a_new_stretch(clock):
    srv._time_left(_job(_scan(50000)))
    clock.now = 1020.0
    srv._time_left(_job(_scan(10000)))
    assert srv._phases["1-4"]["t0"] == 1020.0 and srv._phases["1-4"]["u0"] == 10000
    clock.now = 1040.0
    assert srv._time_left(_job(_scan(30000)))["estimated_seconds_left"] == 70


def test_another_kinds_fraction_that_fell_is_estimated_since_the_fall(clock):
    job = {"id": "1-4", "kind": "analysis", "analysis": "diff", "status": "running", "started": 0.0}
    assert srv._time_left({**job, "progress": 0.5})["estimate_note"] == srv.ESTIMATE_NOTE  # from started, as before
    clock.now = 1010.0
    assert srv._time_left({**job, "progress": 0.1}) == {}  # fell: not across it, and not yet from it
    clock.now = 1030.0
    assert srv._time_left({**job, "progress": 0.3}) == {"estimated_seconds_left": 70,
                                                        "estimate_note": srv.ESTIMATE_RESTART_NOTE}
    clock.now = 1040.0
    assert srv._time_left({**job, "progress": 0.4})["estimate_note"] == srv.ESTIMATE_RESTART_NOTE  # stays so


def test_a_wait_for_the_source_starts_a_new_stretch_and_keeps_a_fall(clock):
    srv._time_left(_job(_scan(10000)))
    clock.now = 1020.0
    srv._observe_phase(_job(_scan(20000), source_waiting="waiting"), clock.now)
    assert srv._time_left(_job(_scan(30000), source_waiting="waiting")) == {}
    clock.now = 1100.0
    srv._time_left(_job(_scan(30000)))
    assert srv._phases["1-4"]["t0"] == 1100.0 and srv._phases["1-4"]["fell"] is False
    diff = {"id": "1-5", "kind": "analysis", "analysis": "diff", "status": "running", "started": 0.0}
    srv._observe_phase({**diff, "progress": 0.5}, 1100.0)
    srv._observe_phase({**diff, "progress": 0.1}, 1101.0)
    srv._observe_phase({**diff, "progress": 0.2, "source_waiting": "x"}, 1102.0)
    srv._observe_phase({**diff, "progress": 0.2}, 1103.0)
    assert srv._phases["1-5"]["fell"] is True and srv._phases["1-5"]["t0"] == 1103.0


def test_what_is_followed_is_forgotten_when_the_job_is_not_running(clock):
    srv._time_left(_job(_scan(10000)))
    srv._job_out({"id": 4, "kind": "analysis", "analysis": "fat-orphans", "status": "done"}, 1)
    assert srv._phases == {}
    srv._time_left(_job(_scan(10000)))
    srv._forget_jobs({"1-4"})
    assert srv._phases == {}
    for n in range(srv.PHASES_KEPT + 5):
        srv._observe_phase({**_job(_scan(10)), "id": f"1-{n}"}, 1.0)
    assert len(srv._phases) == srv.PHASES_KEPT and "1-0" not in srv._phases
    srv._observe_phase({**_job(_scan(10)), "id": "1-6"}, 1.0)
    srv._observe_phase({**_job(_scan(5)), "id": "1-6"}, 1.0)  # a stretch started anew is the newest
    assert list(srv._phases)[-1] == "1-6"


@pytest.mark.parametrize("job", [
    {"id": "1-4", "kind": "analysis", "analysis": "diff", "status": "running", "progress": True},
    {"id": "1-4", "kind": "analysis", "analysis": "diff", "status": "running", "progress": 1.5},
    {"id": "1-4", "kind": "analysis", "analysis": "diff", "status": "running", "progress": -0.1},
    {"id": "1-4", "kind": "analysis", "analysis": "diff", "status": "running", "progress": float("nan")},
    {"id": "1-4", "kind": "index", "status": "running", "progress": 0.5},
    "not a job",
])
def test_nothing_is_followed_for_what_is_no_running_analysis_progress(job):
    srv._observe_phase(job, 1.0)
    assert srv._phases == {}


def test_a_kind_that_is_no_text_is_followed_by_cdexps_progress():
    srv._observe_phase({"id": "1-4", "kind": "analysis", "analysis": ["fat-orphans"], "status": "running",
                        "progress": 0.5}, 1.0)
    assert srv._phases["1-4"]["key"] == ("progress",)


def test_the_notes_name_no_cdexp_text_beyond_fixed_words():
    for note in (srv.ESTIMATE_PACE_NOTE, srv.ESTIMATE_SCAN_NOTE, srv.ESTIMATE_BYTES_NOTE, srv.ESTIMATE_NO_BYTES_NOTE,
                 srv.ESTIMATE_LATER_NOTE, srv.ESTIMATE_RESTART_NOTE):
        assert "{" not in note and "estimate" in note


# -- 72: a disk-wide range, and hash_ranges' items -------------------------------------------------------------------

def _starts(monkeypatch, starts: dict, fail: tuple = ()):
    asked = []

    async def start(disk, volume):
        asked.append(volume)
        if volume in fail:
            raise srv.CdexpApiError(500, "x", "x")
        return starts.get(volume)

    monkeypatch.setattr(srv, "_volume_start", start)
    return asked


MIB = 1 << 20


@pytest.mark.parametrize("spans, rows, jobs", [
    ([(MIB + 4096, 10)], 1, ["1-2"]),  # the row's first run, where volume 1 starts at 1 MiB
    ([(MIB + 6143, 1)], 1, ["1-2"]),
    ([(MIB + 6144, 10)], 0, []),
    ([(MIB - 1, 1)], 0, []),
    ([(4096, 10)], 0, []),  # its volume offset, which is not its place on the disk
    ([(3 * MIB + 4096, 10)], 1, ["1-3"]),  # the same runs on volume 2, at 3 MiB
    ([(MIB + 4096, 10), (3 * MIB + 30000, 1)], 2, ["1-2", "1-3"]),
])
async def test_a_disk_range_is_checked_with_each_volumes_start(monkeypatch, spans, rows, jobs):
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    _cdexp_jobs(monkeypatch, {"1-2": UNREAD_JOBS["1-2"], "1-3": {**UNREAD_JOBS["1-2"], "volume": "2"}})
    _starts(monkeypatch, {"1": MIB, "2": 3 * MIB})
    out = await srv._unread_overlap("pc", "", spans)
    assert out == ({"unread_rows_overlapped": rows, "unread_rows_jobs": jobs, "unread_rows_note": srv.RANGE_UNREAD_NOTE}
                   if rows else {})


async def test_a_job_whose_volume_start_is_not_known_is_not_checked(monkeypatch):
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    _cdexp_jobs(monkeypatch, {"1-2": UNREAD_JOBS["1-2"], "1-3": {**UNREAD_JOBS["1-2"], "volume": "2"},
                              "1-5": {**UNREAD_JOBS["1-2"], "volume": "1@vss1"},
                              "1-6": {**UNREAD_JOBS["1-2"], "volume": "3"},
                              "1-7": {"kind": "udf-history", "rows": [{"data_runs": "0+9", "unread_bytes": 0}],
                                      "volume": "4"}})
    asked = _starts(monkeypatch, {"1": MIB, "3": 5 * MIB, "1@vss1": 0}, fail=("3",))
    out = await srv._unread_overlap("pc", "", [(MIB + 4096, 10)])
    assert out == {"unread_rows_overlapped": 1, "unread_rows_jobs": ["1-2"], "unread_rows_note": srv.RANGE_UNREAD_NOTE,
                   "unread_rows_unchecked": ["1-3", "1-5", "1-6"],
                   "unread_rows_unchecked_note": srv.RANGE_UNREAD_UNCHECKED}
    assert asked == ["1", "2", "3"]  # a view (@) is never placed; a job with no unread rows needs no start
    assert "whole disk" in srv.RANGE_UNREAD_UNCHECKED and "volume offsets moved" in srv.RANGE_UNREAD_NOTE


async def test_a_volume_range_needs_no_start(monkeypatch):
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    _cdexp_jobs(monkeypatch, UNREAD_JOBS)
    asked = _starts(monkeypatch, {"1": MIB})
    assert (await srv._unread_overlap("pc", "1", [(4096, 10)]))["unread_rows_overlapped"] == 1
    assert asked == []


def _ranges(monkeypatch, errors=()):
    async def require(feature, since=""):
        return None

    async def size(disk, volume, offset, deadline):
        return 10 ** 9

    async def hash_one(disk, volume, start, length, runs_given, *args, **kwargs):
        at = start if runs_given is None else runs_given[0][0]
        if at in errors:
            return {"error": "past the end"}
        return {"offset": start, "length": length, "size": 10 ** 9, "bytes": length, "md5": "0" * 32,
                "sha1": "0" * 40, "sha256": "0" * 64}

    monkeypatch.setattr(srv, "_require", require)
    monkeypatch.setattr(srv, "_range_size", size)
    monkeypatch.setattr(srv, "_hash_one", hash_one)


async def test_hash_ranges_items_are_checked_with_one_read_of_the_jobs(monkeypatch):
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    asked = _cdexp_jobs(monkeypatch, UNREAD_JOBS)
    _ranges(monkeypatch, errors=(20050,))
    items = [srv.RangeItem(offset="4096", length=10), srv.RangeItem(offset="8192", length=10),
             srv.RangeItem(runs="100+10;30000+5"), srv.RangeItem(offset="20050", length=10)]
    out = await srv.cdexp_hash_ranges(disk="pc", volume="1", items=items)
    assert asked == ["2"]  # one read of the job for every item
    got = [{k: item.get(k) for k in ("unread_rows_overlapped", "unread_rows_jobs")} for item in out["items"]]
    assert got == [{"unread_rows_overlapped": 1, "unread_rows_jobs": ["1-2"]},
                   {"unread_rows_overlapped": None, "unread_rows_jobs": None},
                   {"unread_rows_overlapped": 1, "unread_rows_jobs": ["1-2"]},
                   {"unread_rows_overlapped": None, "unread_rows_jobs": None}]  # an item not hashed: no check
    assert out["unread_rows_note"] == srv.RANGE_UNREAD_NOTE and "unread_rows_unchecked" not in out


async def test_hash_ranges_says_nothing_of_unread_rows_where_none_are_hit(monkeypatch):
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    _cdexp_jobs(monkeypatch, UNREAD_JOBS)
    _ranges(monkeypatch)
    out = await srv.cdexp_hash_ranges(disk="pc", volume="1", items=[srv.RangeItem(offset="8192", length=10)])
    assert not [k for k in out if k.startswith("unread")] and "unread_rows_overlapped" not in out["items"][0]
    _declares(monkeypatch)  # without the feature, no check at all
    out = await srv.cdexp_hash_ranges(disk="pc", volume="1", items=[srv.RangeItem(offset="4096", length=10)])
    assert "unread_rows_overlapped" not in out["items"][0]


async def test_hash_ranges_names_the_jobs_it_could_not_check(monkeypatch):
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    _cdexp_jobs(monkeypatch, UNREAD_JOBS, total_extra=srv.RECOVERED_ROWS_MAX)
    _ranges(monkeypatch)
    out = await srv.cdexp_hash_ranges(disk="pc", volume="1", items=[srv.RangeItem(offset="4096", length=10)])
    assert out["unread_rows_unchecked"] == ["1-2"]
    assert out["unread_rows_unchecked_note"] == srv.RANGE_UNREAD_UNCHECKED and "unread_rows_note" not in out


async def test_a_disk_wide_hash_ranges_item_is_placed_by_its_volumes_start(monkeypatch):
    _declares(monkeypatch, srv.UDF_UNREAD_FEATURE)
    _cdexp_jobs(monkeypatch, UNREAD_JOBS)
    _starts(monkeypatch, {"1": MIB})
    _ranges(monkeypatch)
    items = [srv.RangeItem(offset=str(MIB + 4096), length=10), srv.RangeItem(offset="4096", length=10)]
    out = await srv.cdexp_hash_ranges(disk="pc", items=items)
    assert out["items"][0]["unread_rows_jobs"] == ["1-2"] and "unread_rows_jobs" not in out["items"][1]


async def test_hash_ranges_reads_the_jobs_once_after_its_first_hash(monkeypatch):
    calls = []

    async def index(disk, volume):
        calls.append((disk, volume))
        return [], []

    monkeypatch.setattr(srv, "_unread_index", index)
    _declares(monkeypatch)  # an older cdexp, without unread-route (backlog item 73)
    _ranges(monkeypatch, errors=(0, 10))
    items = [srv.RangeItem(offset="0", length=10), srv.RangeItem(offset="10", length=10)]
    await srv.cdexp_hash_ranges(disk="pc", volume="1", items=items)
    assert calls == []  # nothing hashed: the jobs are not read, and take none of max_seconds
    items += [srv.RangeItem(offset="20", length=10), srv.RangeItem(offset="30", length=10)]
    await srv.cdexp_hash_ranges(disk="pc", volume="1", items=items)
    assert calls == [("pc", "1")]


def test_only_a_running_analysis_reads_the_clock(monkeypatch):
    import types
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: 0.0))  # a test's clock with no time()
    srv._job_out({"id": 4, "kind": "analysis", "analysis": "fat-orphans", "status": "done"}, 1)
    srv._job_out({"id": 5, "kind": "export", "status": "running"}, 1)
    with pytest.raises(AttributeError):
        srv._job_out({"id": 6, "kind": "analysis", "analysis": "diff", "status": "running", "progress": 0.5}, 1)


def test_the_hash_ranges_description_is_read_whole():
    assert len(srv.cdexp_hash_ranges.__doc__ or "") < 1848


def test_a_stretch_that_goes_on_is_the_newest_and_kept_past_the_bound(clock):
    """A job still read is the newest kept, not only where its stretch starts anew: past PHASES_KEPT the oldest
    dropped is one no longer read, never the job whose estimate is under way."""
    srv._observe_phase({**_job(_scan(10)), "id": "1-0"}, 1.0)
    for n in range(1, srv.PHASES_KEPT):
        srv._observe_phase({**_job(_scan(10)), "id": f"1-{n}"}, 1.0)
    srv._observe_phase({**_job(_scan(20)), "id": "1-0"}, 2.0)  # the same stretch, gone on
    assert list(srv._phases)[-1] == "1-0" and srv._phases["1-0"]["u0"] == 10
    srv._observe_phase({**_job(_scan(10)), "id": "1-new"}, 3.0)
    assert "1-0" in srv._phases and "1-1" not in srv._phases and len(srv._phases) == srv.PHASES_KEPT


def test_a_message_the_scrub_changed_is_still_estimated_from_the_raw_one(clock, monkeypatch):
    # Backlog item 72's "not done": under HIDE_SOURCES a source stem is hidden anywhere in cdexp's text, so a word of
    # the progress line (here "free") could be replaced, and no PHASE_SHAPES form matched the job as shown.
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("free", "(hidden)"))
    raw = {"id": 4, "kind": "analysis", "analysis": "fat-orphans", "status": "running", "progress": 0.2,
           "message": _scan(20000), "started": 0.0}
    srv._job_out(raw, 1)
    clock.now = 1020.0
    seen = srv._job_out({**raw, "message": _scan(40000)}, 1)
    assert "free" not in seen["message"]  # shown scrubbed
    out = srv._time_left(seen)
    assert out["estimated_seconds_left"] == 60 and "free" not in str(out) and "(hidden)" not in str(out)
    srv._job_out({**raw, "status": "done"}, 1)  # not running: the raw message is not kept
    assert "1-4" not in srv._raw_messages


def test_the_raw_messages_kept_are_bounded_and_forgotten_with_the_job(monkeypatch):
    monkeypatch.setattr(srv, "PHASES_KEPT", 3)
    for n in range(5):
        srv._job_out({"id": n, "kind": "analysis", "analysis": "diff", "status": "running", "message": "m"}, 1)
    assert list(srv._raw_messages) == ["1-2", "1-3", "1-4"]
    srv._job_out({"id": 9, "kind": "index", "status": "running", "message": "m"}, 1)
    assert "1-9" not in srv._raw_messages
    srv._forget_jobs({"1-3"})
    assert list(srv._raw_messages) == ["1-2", "1-4"]
