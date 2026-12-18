"""cdexp adoptions (2026-11-13): backlog items 52 (cdexp 51afd86, feature parse-thread-safe: analyses that ran beside
another job on a cdexp without the fix are cautioned and flagged, and a second one is refused with a token), 49 (cdexp
62ae75c and f9dcc5d: diff-root-unread, decimal totals, evtx ranges notes, a cut X-Cdexp-Note, unnamed unread folders,
the Linux hook form) and 50 (cdexp 3476402, source-waiting-all-routes: an entry read during a wait on an older cdexp;
cdexp 049a00c: a Mac-written exFAT access time)."""
from __future__ import annotations

from urllib.parse import quote

import pytest
from conftest import ToolFailed, cost_token
from test_batchA import BACKUP, OPTIONS, _bytes_gate
from test_r1110b import GIB
from test_ranges1112 import CDROM, CLOCK, COPY, GROWN, SECURITY, SYSTEM, T0, Place, _range
from test_unread_slack import unread

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

REAL_PARSE_UNSAFE = srv._parse_unsafe  # conftest stubs it


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_cost_tokens", "_job_options", "_ranges"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_ranges_jobs", set())


def _features(monkeypatch, features):
    async def feats():
        if isinstance(features, Exception):
            raise features
        return None if features is None else list(features)

    monkeypatch.setattr(srv, "_features", feats)


def _generation(monkeypatch, number=1):
    async def generation():
        return number

    monkeypatch.setattr(srv.client, "generation", generation)


def _job(number, started, finished, kind="analysis", status=None, analysis="evtx"):
    return {"id": number, "kind": kind, "analysis": analysis, "started": started, "finished": finished,
            "status": status or ("running" if finished is None else "done")}


class Jobs:
    """cdexp's job list (GET /api/jobs), counted; other routes refused."""

    def __init__(self, monkeypatch, jobs, features=("evtx",), other=None):
        self.jobs, self.asked = jobs, 0
        _features(monkeypatch, features)
        _generation(monkeypatch)
        monkeypatch.setattr(srv, "_parse_unsafe", REAL_PARSE_UNSAFE)

        async def get(*segments, params=None):
            if segments == ("jobs",):
                self.asked += 1
                return (self.jobs() if callable(self.jobs) else self.jobs), {}
            if other is not None:
                return await other(*segments, params=params)
            raise CdexpApiError(404, "not_found", "no")

        monkeypatch.setattr(srv.client, "get", get)


# -- item 52: analyses that ran beside another job ------------------------------------------------------------------

@pytest.mark.parametrize("features, unsafe", [(["evtx"], True), (["evtx", "parse-thread-safe"], False),
                                              (None, False), (CdexpApiError(500, "x", "y"), False)])
async def test_unsafe_only_where_features_are_read_and_lack_it(monkeypatch, features, unsafe):
    _features(monkeypatch, features)
    assert await REAL_PARSE_UNSAFE() is unsafe


LIST = [_job(1, 100.0, 200.0),  # the job
        _job(2, 150.0, 300.0, kind="index", analysis=None),  # an index build begun while it ran
        _job(3, 200.0, 250.0),  # began as it finished: no overlap
        _job(4, 50.0, 100.0, kind="export", analysis=None),  # ended as it began: no overlap
        _job(5, 190.0, None),  # still running, begun before it finished
        _job(6, 10.0, 400.0, analysis="journal")]  # ran across all of it


async def test_a_finished_analysis_names_the_jobs_that_ran_beside_it(monkeypatch):
    jobs = Jobs(monkeypatch, LIST)
    out = await srv._concurrent("1-1")
    assert out == {"concurrent_jobs": ["1-2", "1-5", "1-6"], "concurrent_note": srv.CONCURRENT_NOTE}
    jobs.jobs = [LIST[0]]  # cleared, or gone: the overlap is final once it finished, and kept
    assert await srv._concurrent("1-1") == out and jobs.asked == 1
    assert await srv._concurrent("1-3") == {"concurrent_jobs": ["1-2", "1-5", "1-6"],
                                            "concurrent_note": srv.CONCURRENT_NOTE}  # spans seen before are kept


async def test_alone_or_on_a_fixed_cdexp_nothing_is_said(monkeypatch):
    jobs = Jobs(monkeypatch, [_job(1, 100.0, 200.0), _job(2, 300.0, 400.0)])
    assert await srv._concurrent("1-1") == {}
    jobs = Jobs(monkeypatch, LIST, features=("evtx", "parse-thread-safe"))
    srv._job_overlaps.clear()
    assert await srv._concurrent("1-1") == {} and jobs.asked == 0  # the features decide before the job list
    jobs = Jobs(monkeypatch, LIST, features=None)
    assert await srv._concurrent("1-1") == {} and jobs.asked == 0


@pytest.mark.parametrize("job_id, jobs", [
    ("1-5", LIST),  # still running: not finished, nothing kept
    ("1-2", LIST),  # an index build: no analysis result to caution
    ("2-1", LIST),  # an earlier cdexp gui's
    ("1-1", [{**LIST[0], "started": True}, *LIST[1:]]),  # a boolean is no time
    ("1-1", [{**LIST[0], "finished": "200"}, *LIST[1:]]),
])
async def test_a_job_not_finished_or_not_known_gets_nothing(monkeypatch, job_id, jobs):
    Jobs(monkeypatch, jobs)
    assert await srv._concurrent(job_id) == {}
    assert job_id not in srv._job_overlaps


async def test_a_job_cleared_before_its_partner_was_read_still_overlaps(monkeypatch):
    srv._note_spans([_job(9, 120.0, 130.0, analysis="lnk")], 1)  # cdexp_clear_jobs reads its list before clearing
    Jobs(monkeypatch, [_job(1, 100.0, 200.0)])
    assert (await srv._concurrent("1-1"))["concurrent_jobs"] == ["1-9"]
    srv._note_spans([_job(9, 120.0, 130.0, analysis="lnk")], 2)  # another generation's job 9 is not this one's
    srv._job_overlaps.clear()
    srv._job_spans.pop("1-9")
    assert await srv._concurrent("1-1") == {}


async def test_a_job_checked_while_running_alone_is_checked_again_once_finished(monkeypatch):
    jobs = Jobs(monkeypatch, [_job(1, 100.0, None)])
    assert await srv._concurrent("1-1") == {} and "1-1" not in srv._job_overlaps
    jobs.jobs = [_job(1, 100.0, 200.0), _job(2, 150.0, 160.0, analysis="lnk")]
    assert (await srv._concurrent("1-1"))["concurrent_jobs"] == ["1-2"]


async def test_the_spans_kept_are_bounded_and_a_job_seen_again_is_the_newest(monkeypatch):
    monkeypatch.setattr(srv, "SPANS_KEPT", 2)
    srv._note_spans([_job(1, 1.0, None)], 1)
    srv._note_spans([_job(2, 2.0, 3.0)], 1)
    srv._note_spans([_job(1, 1.0, 4.0)], 1)  # seen again, finished now
    srv._note_spans([_job(3, 5.0, 6.0)], 1)
    assert srv._job_spans == {"1-1": ("analysis", 1.0, 4.0), "1-3": ("analysis", 5.0, 6.0)}
    srv._note_spans([{"id": 4, "kind": "analysis", "started": -1.0}, {"id": 5, "started": None}, "x"], 1)
    assert "1-4" not in srv._job_spans and "1-5" not in srv._job_spans


async def test_clearing_keeps_the_spans_and_forgets_the_overlaps(call, monkeypatch):
    before = [_job(1, 100.0, 200.0), _job(2, 150.0, 160.0, analysis="lnk")]
    Jobs(monkeypatch, before)
    srv._job_overlaps["1-1"] = ["1-2"]

    async def request(method, *segments, **kwargs):
        assert (method, segments) == ("DELETE", ("jobs",))
        return [], {}

    monkeypatch.setattr(srv.client, "request", request)
    await call("cdexp_clear_jobs", even_unread=True)
    assert "1-1" not in srv._job_overlaps and set(srv._job_spans) == {"1-1", "1-2"}


async def test_job_status_says_it_first(call, monkeypatch):
    unread = {**LIST[2], "result": {"rows": 2}}  # another finished job, unread: unread_jobs comes after the caution
    # Round r1217, item 13: unread_jobs waits while a job runs, so job 5 has finished here.
    _finished_job(monkeypatch, [LIST[0], LIST[1], unread, LIST[3], _job(5, 190.0, 500.0), LIST[5]])
    srv._runs["1-3"] = ("pc", "1", "evtx", {})
    out = await call("cdexp_job_status", job_id="1-1")
    assert list(out)[1:4] == ["concurrent_jobs", "concurrent_note", "unread_jobs"], out


async def test_a_started_job_done_at_once_says_it_first(call, monkeypatch):
    _finished_job(monkeypatch, [LIST[0], _job(2, 150.0, 160.0, analysis="lnk")])

    async def post(*segments, body=None):
        return {"job": {**LIST[0], "status": "done", "disk": "pc", "volume": "1", "result": {"rows": 1}}}

    async def none(*args, **kwargs):
        return None

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_cost_note", none)
    monkeypatch.setattr(srv, "_too_costly", none)
    out = await call("cdexp_run_analysis", disk="pc", volume="1", kind="evtx")
    assert list(out)[1:3] == ["concurrent_jobs", "concurrent_note"], out


async def test_more_than_ten_are_counted(monkeypatch):
    Jobs(monkeypatch, [_job(1, 100.0, 200.0)] + [_job(n, 110.0 + n, 150.0) for n in range(2, 15)])
    out = await srv._concurrent("1-1")
    assert out["concurrent_jobs"] == [f"1-{n}" for n in range(2, 12)] and out["concurrent_jobs_left_out"] == 3
    assert srv._flags_of({**out, "analysis": "evtx"}, None)[0] == {"flag": "concurrent_jobs", "count": 13}
    assert srv.FLAG_NOTES["concurrent_jobs"] == srv.CONCURRENT_NOTE


async def test_an_error_reading_the_job_list_says_nothing_and_keeps_nothing(monkeypatch):
    _features(monkeypatch, ["evtx"])
    _generation(monkeypatch)
    monkeypatch.setattr(srv, "_parse_unsafe", REAL_PARSE_UNSAFE)

    async def get(*segments, params=None):
        raise CdexpApiError(503, "unreachable", "x")

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._concurrent("1-1") == {} and "1-1" not in srv._job_overlaps


def _finished_job(monkeypatch, jobs):
    """A done evtx job 1 whose result page has one row, with cdexp's job list."""
    async def other(*segments, params=None):
        if segments[0] == "jobs" and segments[-1] == "result":
            return {"analysis": "evtx", "total": 1, "columns": [{"key": "record"}], "rows": [{"record": 1}],
                    "summary": {}}, {}
        raise CdexpApiError(404, "not_found", "no")

    Jobs(monkeypatch, [{**j, "disk": "pc", "volume": "1", "result": {"rows": 1}} if j["id"] == 1 else j for j in jobs],
         other=other)

    async def none(*args, **kwargs):
        return {}

    for name in ("_job_next_calls", "_clock_note", "_xp_read_with", "_offer_on", "_burn_note_at", "_row_counts",
                 "_burn_files"):
        monkeypatch.setattr(srv, name, none)
    return {**LIST[0], "id": "1-1", "disk": "pc", "volume": "1", "result": {"rows": 1}}


async def test_the_caution_comes_first_on_a_finished_job_and_is_flagged(monkeypatch):
    job = _finished_job(monkeypatch, LIST)
    out = await srv._finished(job, shown=False)
    assert list(out)[:2] == ["concurrent_jobs", "concurrent_note"]
    assert {"flag": "concurrent_jobs", "count": 3} in srv._flag_checked["1-1"]
    job = _finished_job(monkeypatch, [LIST[0]])
    srv._job_overlaps.clear()
    srv._job_spans.clear()
    out = await srv._finished(job, shown=False)
    assert "concurrent_jobs" not in out and all(f["flag"] != "concurrent_jobs" for f in srv._flag_checked["1-1"])


async def test_job_results_says_it_first_on_every_page(call, monkeypatch):
    async def other(*segments, params=None):
        if segments[0] == "jobs" and segments[-1] == "result":
            return {"analysis": "evtx", "total": 3, "columns": [{"key": "record"}],
                    "rows": [{"record": n} for n in range(3)][params["offset"]:][:params["limit"]],
                    "summary": {"read_failures": 2}}, {}
        raise CdexpApiError(404, "not_found", "no")

    Jobs(monkeypatch, LIST, other=other)
    for offset in (0, 2):
        out = await call("cdexp_job_results", job_id="1-1", offset=offset, limit=1)
        assert list(out)[1:3] == ["concurrent_jobs", "concurrent_note"], out  # after _untrusted
    srv._job_overlaps.clear()
    Jobs(monkeypatch, LIST, features=("evtx", "parse-thread-safe"), other=other)
    assert "concurrent_jobs" not in await call("cdexp_job_results", job_id="1-1")


def _starts(monkeypatch, jobs, features=("evtx",)):
    started: list = []

    async def post(*segments, body=None):
        started.append(body)
        return {"job": {"id": 77, "kind": "analysis", "status": "running", "analysis": "evtx"}}

    async def none(*args, **kwargs):
        return None

    listing = Jobs(monkeypatch, jobs, features=features)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_cost_note", none)
    monkeypatch.setattr(srv, "_too_costly", none)
    return started, listing


async def test_a_second_analysis_is_refused_with_a_token_while_a_job_runs(call, monkeypatch):
    started, listing = _starts(monkeypatch, [_job(4, 10.0, None), _job(5, 11.0, None, kind="index", analysis=None),
                                       _job(6, 1.0, 2.0)])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="evtx", options={"ids": [4624]})
    text = str(refused.value)
    assert "job 1-4 (evtx), job 1-5 (index) are running in this cdexp gui" in text and "parse-thread-safe" in text
    assert "To start it while they run anyway, pass confirm_cost" in text and not started
    with pytest.raises(ToolFailed):  # the token is bound to the arguments
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="evtx", options={"ids": [4625]},
                   confirm_cost=cost_token(text))
    asked = listing.asked
    await call("cdexp_run_analysis", disk="pc", volume="1", kind="evtx", options={"ids": [4624]},
               confirm_cost=cost_token(text))
    assert started == [{"ids": [4624]}] and listing.asked == asked  # confirmed: no list read, no wait for a ranges job


@pytest.mark.parametrize("jobs, features", [
    ([_job(6, 1.0, 2.0), _job(7, 1.0, 3.0, status="error")], ("evtx",)),  # nothing runs
    ([_job(4, 10.0, None)], ("evtx", "parse-thread-safe")),  # a fixed cdexp
    ([_job(4, 10.0, None)], None),  # features not read
])
async def test_it_starts_where_nothing_runs_or_cdexp_is_fixed(call, monkeypatch, jobs, features):
    started, listing = _starts(monkeypatch, jobs, features)
    await call("cdexp_run_analysis", disk="pc", volume="1", kind="timeline")  # a kind every cdexp has
    assert started == [{}]
    if features and "parse-thread-safe" in features or features is None:
        assert listing.asked == 0  # a fixed cdexp's flow is unchanged


async def test_a_job_list_not_read_starts_it(monkeypatch):
    Jobs(monkeypatch, CdexpApiError(503, "unreachable", "x"))

    async def get(*segments, params=None):
        raise CdexpApiError(503, "unreachable", "x")

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._concurrent_refusal() is None


async def test_one_job_running_is_named_alone(monkeypatch):
    Jobs(monkeypatch, [_job(4, 10.0, None, analysis="Bad Kind!")])
    assert "job 1-4 (job) is running" in await srv._concurrent_refusal()


async def test_this_servers_own_ranges_job_is_waited_for(monkeypatch):
    calls = []

    def jobs():
        calls.append(1)
        return [_job(8, 1.0, None if len(calls) < 3 else 5.0)]

    Jobs(monkeypatch, jobs)
    srv._ranges_jobs.add("1-8")
    monkeypatch.setattr(srv, "RANGES_POLL_SECONDS", 0.01)
    assert await srv._concurrent_refusal() is None and len(calls) == 3
    calls.clear()
    monkeypatch.setattr(srv, "RANGES_WAIT_SECONDS", 0.0)  # still running past the wait: named
    assert "job 1-8 (evtx) is running" in await srv._concurrent_refusal()
    calls.clear()
    Jobs(monkeypatch, lambda: [_job(8, 1.0, None), _job(9, 1.0, None, analysis="lnk")])
    monkeypatch.setattr(srv, "RANGES_WAIT_SECONDS", 8.0)
    began = srv.time.monotonic()
    assert "job 1-8 (evtx), job 1-9 (lnk) are running" in await srv._concurrent_refusal()  # no wait for another's
    Jobs(monkeypatch, lambda: [_job(9, 1.0, 2.0, analysis="lnk")])
    assert await srv._concurrent_refusal() is None  # nothing runs: no wait either
    assert srv.time.monotonic() - began < 2.0


async def test_with_a_cost_refusal_one_token_confirms_both(call, monkeypatch):
    started, _ = _starts(monkeypatch, [_job(4, 10.0, None)])

    async def costly(*args):
        return "not started: slow. To read it anyway"

    monkeypatch.setattr(srv, "_too_costly", costly)
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="evtx")
    text = str(refused.value)
    assert "job 1-4 (evtx) is running" in text and "start this alone; both jobs would get concurrent_jobs if run " \
           "together. not started: slow. To read it anyway, pass confirm_cost" in text
    await call("cdexp_run_analysis", disk="pc", volume="1", kind="evtx", confirm_cost=cost_token(text))
    assert started == [{}]


async def test_ranges_are_not_started_beside_a_job_and_an_overlapped_answer_is_not_known(monkeypatch):
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN})
    monkeypatch.setattr(srv, "_parse_unsafe", REAL_PARSE_UNSAFE)
    get = srv.client.get
    other = {"running": True}

    async def listed(*segments, params=None):
        if segments == ("jobs",):
            mine = [{**j, "started": 100.0, "finished": None if j["status"] == "running" else 110.0}
                    for j in (await get(*segments, params=params))[0]]
            return mine + ([_job(2, 50.0, None if other["running"] else 105.0, analysis="lnk")]), {}
        return await get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", listed)
    assert await place.held(CLOCK) is False and place.posts == []  # a job runs: no ranges job started
    other["running"] = False  # it ended while the ranges jobs would run: they overlap it
    assert await place.held(CLOCK) is False and len(place.posts) == 2
    assert not any(key[2] in ("1", "1@vss1") for key in srv._ranges)  # not kept: started again later
    monkeypatch.setattr(srv, "_features", _safe_features)
    assert await place.held(CLOCK) is True  # on a fixed cdexp the same answer holds the offer back


async def _safe_features():
    return ["evtx-ranges", "parse-thread-safe"]


# -- item 49: diff-root's unread folders and decimal totals ----------------------------------------------------------

UNREAD = ["diff-root-route", "diff-root-bytes", "diff-root-unread"]


@pytest.mark.parametrize("more, whole", [
    ({"unread_dirs": 0, "unread_dirs_unnamed": 0}, False),
    ({"unread_dirs": 1, "unread_dirs_unnamed": 0}, True),
    ({"unread_dirs": 0, "unread_dirs_unnamed": 3}, True),
    ({"unread_dirs": "0", "unread_dirs_unnamed": "0"}, False),  # decimal text is a count
    ({"unread_dirs": 0}, True),  # missing: not known
    ({"unread_dirs": 0, "unread_dirs_unnamed": True}, True),
    ({"unread_dirs": 0, "unread_dirs_unnamed": -1}, True),
])
async def test_a_short_folder_total_counts_the_whole_volume(monkeypatch, more, whole):
    _bytes_gate(monkeypatch, {"a": {"root": BACKUP, "bytes": 5 * GIB, **more}, "b": {"root": "/"}}, features=UNREAD)
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    if whole:
        assert f"come to {10 * GIB} and" in refused
        assert (" Side A is compared from a folder whose total cdexp gives short (its index build could not read "
                "some folders, which may be under it): its whole volume is counted, an upper bound.") in refused
        assert await srv._root_bytes("a", "1", None, BACKUP) is None
    else:
        assert f"come to {5 * GIB} and" in refused and "short" not in refused
        assert await srv._root_bytes("a", "1", None, BACKUP) == 5 * GIB


async def test_without_the_feature_unread_counts_are_not_read(monkeypatch):
    _bytes_gate(monkeypatch, {"a": {"root": BACKUP, "bytes": 5 * GIB, "unread_dirs": 4}, "b": {"root": "/"}})
    assert f"come to {5 * GIB} and" in await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})


async def test_a_total_past_2_to_the_53_as_decimal_text_is_taken(monkeypatch):
    big = 2 ** 60 + 1
    _bytes_gate(monkeypatch, {"a": {"root": BACKUP, "bytes": str(big), "unread_dirs": 0, "unread_dirs_unnamed": 0},
                              "b": {"root": "/"}}, features=UNREAD)
    assert f"come to {big} and" in await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})


@pytest.mark.parametrize("value, taken", [
    ("9007199254740993", 9007199254740993), ("0", 0), (7, 7), ("07", None), ("-1", None), ("1.5", None),
    (" 7", None), ("١٢", None), ("²", None), (True, None), (-3, None), (None, None), ("", None),
])
def test_taken_off_reads_decimal_text_strictly(value, taken):
    assert srv._taken_off(value) == taken


@pytest.mark.parametrize("value, number", [("123", 123), ("²", None), ("١", None), ("1a", None)])
def test_a_record_number_is_ascii_decimal(value, number):
    assert srv._record_number(value) == number


# -- item 49: evtx ranges notes ---------------------------------------------------------------------------------------

DOUBTS = [
    "the file is cut short: its last chunk has only 100 of 65536 bytes; records at the chunk's end are missing, so the "
    "newest record may be one of them",
    "the file header counts 9 chunk(s) and the file's size holds 4: the file is cut short, and the records of the "
    "missing chunks are not in these numbers",
    "2 chunk(s) have no record header where their header says their last record is (the highest number such a header "
    "names is 99, not confirmed by any record): their first records are counted, so the newest record may be a later "
    "one than given",
    "1 chunk(s) whose header fails its checksum: not counted",
    "the file header fails its checksum",
    "no EVTX file header (ElfFile) at the start",
]


@pytest.mark.parametrize("note", DOUBTS + [7])
@pytest.mark.parametrize("side", ["copy", "live"])
async def test_a_ranges_row_whose_note_doubts_its_numbers_keeps_the_offer(monkeypatch, note, side):
    copy = [_range(SYSTEM, 100, T0, 900, note=note if side == "copy" else None), COPY[1]]
    live = [{**GROWN[0], "note": note if side == "live" else None}, GROWN[1]]
    assert await Place(monkeypatch, {"1@vss1": copy, "1": live}).held(CDROM) is False


@pytest.mark.parametrize("note", [
    "next_record (5) is the file header's and is stale: the log holds records up to 900, which the header does not "
    "account for (written after it was last flushed)",
    "the oldest record by number was written after the newest: the records are not in time order (the clock was set "
    "back, or records were written late), so these two times do not bound the log's times",
    "1 chunk header(s) name a first or last record number other than the record's own header does: the record "
    "headers' numbers are given",
])
async def test_notes_that_say_nothing_of_the_numbers_still_hold(monkeypatch, note):
    copy = [_range(SYSTEM, 100, T0, 900, note=note), COPY[1]]
    assert await Place(monkeypatch, {"1@vss1": copy, "1": GROWN}).held(CDROM) is True


async def test_the_ranges_job_sends_ranges_as_a_json_boolean(monkeypatch):
    place = Place(monkeypatch, {"1@vss1": COPY, "1": GROWN})
    await place.held(CLOCK)
    assert all(body["ranges"] is True for _, body in place.posts) and place.posts


# -- item 49: a cut X-Cdexp-Note, unnamed unread folders -------------------------------------------------------------

async def test_a_cut_note_without_the_flag_is_not_known(monkeypatch):
    assert srv.NOTE_CUT_MARK == "... (the note is cut here)"  # cdexp's gui/server.py _note_header, as it writes it
    _features(monkeypatch, ["evtx"])
    cut = quote((unread() + "; x" * 3000)[:4000] + srv.NOTE_CUT_MARK)
    assert await srv._not_read(None, cut) is None
    assert await srv._not_read("1", cut) is True
    assert await srv._not_read(None, quote(unread())) is True  # whole: read as before
    assert await srv._not_read(None, quote("a deleted directory" + srv.NOTE_CUT_MARK)) is None
    _features(monkeypatch, ["unread-flag"])
    assert await srv._not_read(None, cut) is False  # the flag decides: 0 or absent is no


def _ls(monkeypatch, headers, features=("evtx",)):
    async def get(*segments, params=None):
        assert segments[-1] in ("ls", "find"), segments
        return [], headers

    async def none(*args, **kwargs):
        return {}

    _features(monkeypatch, features)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_next_calls", none)


async def test_ls_says_a_cut_note_leaves_unread_not_known(call, monkeypatch):
    _ls(monkeypatch, {"X-Cdexp-Note": quote("this directory" + "x" * 4000 + srv.NOTE_CUT_MARK)})
    out = await call("cdexp_ls", disk="pc", volume="1", path="/a/b")
    assert out["not_read"] is None and out["not_read_note"] == srv.NOTE_CUT_UNREAD
    _ls(monkeypatch, {"X-Cdexp-Unread": "1"}, features=("unread-flag", "unread-unnamed"))  # unread-unnamed's empty folder
    out = await call("cdexp_ls", disk="pc", volume="1", path="/a/b")
    assert out["not_read"] is True and out["entries"] == []
    _ls(monkeypatch, {"X-Cdexp-Unread": "0", "X-Cdexp-Note": quote("x" + srv.NOTE_CUT_MARK)}, features=("unread-flag",))
    assert "not_read" not in await call("cdexp_ls", disk="pc", volume="1", path="/a/b")


async def test_find_and_search_files_say_so_too(monkeypatch):
    note = quote(unread("/a") + srv.NOTE_CUT_MARK)

    async def select(disk, volume, pattern, deleted, under, kind, exclude, with_=None, utc_offset="", extra=None,
                     notes=None):
        notes.update(note=note)
        return [], False, True

    _features(monkeypatch, ["evtx"])
    monkeypatch.setattr(srv, "_select", select)
    out = await srv.cdexp_find("pc", "1", "*.x", under="/a")
    assert out["not_read"] is None and out["not_read_note"] == srv.NOTE_CUT_UNREAD and "under_note" not in out
    out = await srv.cdexp_search_files("pc", "1", "word", under="/a")
    assert out["not_read"] is None and out["not_read_note"] == srv.NOTE_CUT_UNREAD


async def test_a_cut_note_never_undoes_an_index_warnings_not_read(call, monkeypatch):
    _ls(monkeypatch, {"X-Cdexp-Note": quote("x" + srv.NOTE_CUT_MARK)})
    srv._incomplete[("pc", "1")] = {"index_job": "1-1", "unreadable_dirs": 1, "paths": ["/a/b"]}
    out = await call("cdexp_ls", disk="pc", volume="1", path="/a/b")
    assert out["not_read"] is True and out["not_read_note"] == srv.NOT_READ_NOTE


def test_a_404_under_an_unnamed_unread_folder_is_not_called_absent():
    text = srv._describe(CdexpApiError(404, "not_found", "no such path", {"unread": True}))
    assert "lies, or may lie, in a folder its index build could not read" in text


# -- item 50: an entry read during a wait, on a cdexp without source-waiting-all-routes -------------------------------

def _stat(monkeypatch, features, waiting=None):
    asked = []

    async def get(*segments, params=None):
        asked.append(segments)
        if segments[-1] == "entry":
            return {"path": "/f", "kind": "file", "ntfs": None}, {}
        if segments == ("disks", "pc"):
            return {"name": "pc", **({"source_waiting": waiting} if waiting else {})}, {}
        raise AssertionError(segments)

    _features(monkeypatch, features)
    monkeypatch.setattr(srv.client, "get", get)
    return asked


@pytest.mark.parametrize("seen_ago, waiting, gaps", [
    (None, None, False), (5.0, None, True), (29.0, None, True), (31.0, None, False), (None, "a read waits", True),
])
async def test_stat_says_null_details_may_be_gaps_after_a_wait(monkeypatch, seen_ago, waiting, gaps):
    asked = _stat(monkeypatch, ["disk-source-waiting"], waiting)
    if seen_ago is not None:
        srv._waiting_last["pc"] = srv.time.monotonic() - seen_ago
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert (list(out)[1:3] == ["details_may_be_gaps", "details_gaps_note"]) is gaps
    if gaps:
        assert out["details_gaps_note"] == srv.STAT_GAPS_NOTE
    assert (("disks", "pc") in asked) is (seen_ago is None or seen_ago > 30)


async def test_with_the_feature_stat_is_unchanged(monkeypatch):
    asked = _stat(monkeypatch, ["disk-source-waiting", "source-waiting-all-routes"], "a read waits")
    srv._saw_waiting("pc")
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert "details_may_be_gaps" not in out and asked == [("disks", "pc", "volumes", "1", "entry")]


async def test_a_wait_is_remembered_where_cdexp_says_it(monkeypatch):
    _stat(monkeypatch, ["disk-source-waiting"], "a read waits")
    assert await srv._source_waits("pc") and "pc" in srv._waiting_last
    srv._waiting_last.clear()
    assert await srv._source_waiting_now("pc") and "pc" in srv._waiting_last
    srv._waiting_last.clear()
    watch = srv._Watch("other")
    watch.refused(CdexpApiError(503, "source_waiting", "w", {"source_waiting": "x"}))
    assert "other" in srv._waiting_last
    srv._job_out({"id": 3, "kind": "analysis", "status": "running", "disk": "d2", "source_waiting": "x"}, 1)
    assert "d2" in srv._waiting_last
    srv._job_out({"id": 4, "kind": "analysis", "status": "done", "disk": "d3", "source_waiting": "x"}, 1)
    assert "d3" not in srv._waiting_last  # a finished job's last wait says nothing of now
    srv._waiting_last.clear()
    srv._saw_waiting("pc")
    for n in range(srv.WAITING_KEPT - 1):
        srv._saw_waiting(f"d{n}")
    srv._saw_waiting("pc")  # seen again: the newest, so not the one dropped next
    srv._saw_waiting("new")
    assert len(srv._waiting_last) == srv.WAITING_KEPT and "pc" in srv._waiting_last and "d0" not in srv._waiting_last


async def test_disk_info_remembers_a_wait(call, monkeypatch):
    async def get(*segments, params=None):
        return {"name": "pc", "volumes": [], "source_waiting": "a read waits"}, {}

    monkeypatch.setattr(srv.client, "get", get)
    await call("cdexp_disk_info", disk="pc")
    assert "pc" in srv._waiting_last


def test_the_503_is_read_by_its_code_never_its_text():
    plain = srv._describe(CdexpApiError(503, "source_unreachable", "source_waiting: another read waits out an outage"))
    assert "answered at once rather than queue" not in plain  # the words alone are not cdexp's code
    assert "Try again in about 5 s" in srv._describe(CdexpApiError(503, "source_waiting", "x", {"retry_after": 5}))


# -- help ----------------------------------------------------------------------------------------------------------------

def test_help_names_the_mac_exfat_access_time_and_the_hook_form():
    assert "access time macOS wrote alone" in srv.ANALYSIS_HELP["check-times"]
    assert "(settings whose names are not shown)" in srv.cdexp_network.__doc__
    assert "each command's program and plain absolute paths" in srv.cdexp_network.__doc__


# -- cdexp 167368b (nonzero-live), adopted with this work: cdexp's KINDS gained nonzero-map's live --------------------

@pytest.mark.parametrize("live", ["true", 1, None])
def test_nonzero_map_live_is_a_boolean(live):
    with pytest.raises(srv.ToolError, match="nonzero-map live: true or false"):
        srv._check_options("nonzero-map", {"live": live}, set())


async def test_nonzero_map_live_needs_its_feature(call, monkeypatch):
    started, _ = _starts(monkeypatch, [], features=("nonzero-map",))
    with pytest.raises(ToolFailed, match="no nonzero-live support"):
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="nonzero-map", options={"live": True})
    await call("cdexp_run_analysis", disk="pc", volume="1", kind="nonzero-map", options={"live": False})
    started2, _ = _starts(monkeypatch, [], features=("nonzero-map", "nonzero-live"))
    await call("cdexp_run_analysis", disk="pc", volume="1", kind="nonzero-map", options={"live": True})
    assert started == [{"live": False}] and started2 == [{"live": True}]
    assert "live_bytes" in srv.ANALYSIS_HELP["nonzero-map"]
