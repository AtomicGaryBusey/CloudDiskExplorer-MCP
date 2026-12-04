"""Security review V1 (2026-12-04): a regex search must end within max_seconds plus textutil.MATCH_MARGIN, however long
its pattern backtracks, through every regex entry point that streams bytes (cdexp_search_bytes, cdexp_search_file,
cdexp_search_files); a second call stays responsive meanwhile; literal searches still match in this process."""
from __future__ import annotations

import asyncio
import sys
import time

import pytest
from test_batchB import _download, _search_file
from test_item42 import _files, _search_files
from test_stall import _route
from test_tools import _disk_in_memory, _search_bytes

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import textutil

NEAR = b"a" * 40 + b"!"  # a near miss for (a+)+$: far longer than a second to fail, as re backtracks
SLOW = "(a+)+$"
BOUND = 1 + textutil.MATCH_MARGIN + 1.5  # max_seconds, the margin, and the child's start and a busy machine


def _elapsed(start: float) -> float:
    return time.perf_counter() - start


async def test_search_bytes_with_a_slow_regex_stops_at_max_seconds(monkeypatch):
    _disk_in_memory(monkeypatch, NEAR + b"\n" * 100, 4096)
    # Windows x64's V1 gate run (2026-12-04): as a file's first test, a cold process's first size read alone took
    # longer than this call's 1 s. A literal search first warms that path; the timed call is the regex one.
    await _search_bytes(pattern="needle", max_seconds=30)
    began = time.perf_counter()
    out = await _search_bytes(pattern=SLOW, regex=True, encodings=["utf-8"], max_seconds=1)
    assert _elapsed(began) < BOUND and out["stopped"] == "max_seconds" and out["matches"] == []
    assert out["bytes_scanned"] == 0 and out["next_start"] == 0  # the one chunk is unread: the next call reads it


async def test_search_file_with_a_slow_regex_stops_at_max_seconds(monkeypatch):
    _download(monkeypatch, NEAR, 4096, [])
    began = time.perf_counter()
    out = await _search_file(pattern=SLOW, regex=True, max_seconds=1)
    assert _elapsed(began) < BOUND and out["stopped"] == "max_seconds"


async def test_search_files_with_a_slow_regex_stops_at_max_seconds(monkeypatch):
    _route(monkeypatch, waiting=None)
    _files(monkeypatch, [NEAR, NEAR, NEAR], {})
    began = time.perf_counter()
    out = await _search_files(pattern=SLOW, regex=True, encodings=["utf-8"], max_seconds=1)
    assert _elapsed(began) < BOUND and out["stopped"] == "max_seconds"


async def test_a_second_call_stays_responsive_meanwhile(monkeypatch):
    _disk_in_memory(monkeypatch, NEAR + b"\n" * 100, 4096)
    slow = asyncio.create_task(_search_bytes(pattern=SLOW, regex=True, encodings=["utf-8"], max_seconds=2))
    await asyncio.sleep(0.3)  # the slow search is matching now
    began = time.perf_counter()
    quick = await _search_bytes(pattern="needle", max_seconds=5)  # a literal: in this process, at once
    assert _elapsed(began) < 1.0 and quick["matches"] == []
    out = await slow
    assert out["stopped"] == "max_seconds"


async def test_literals_and_searches_with_no_deadline_match_in_this_process(monkeypatch):
    made = []
    real = textutil.MatchProcess

    def spy(*args, **kwargs):
        made.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(textutil, "MatchProcess", spy)
    _disk_in_memory(monkeypatch, b"xx needle yy" * 10, 7)
    out = await _search_bytes(pattern="needle", max_seconds=5)
    assert made == [] and len(out["matches"]) == 10
    assert srv._matcher(textutil.needles("a+", ["utf-8"], True, True), None) is None
    assert srv._matcher(textutil.needles("a", ["utf-8"], True, False), 1.0) is None
    assert srv._matcher(textutil.needles("a+", ["utf-8"], True, True), 1.0) is not None


async def test_a_regex_with_a_deadline_finds_what_it_finds_in_process(monkeypatch):
    disk = b"..needle1 xx needle22 .. needle333" * 30
    _disk_in_memory(monkeypatch, disk, 13)
    out = await _search_bytes(pattern=r"needle(\d+)", regex=True, encodings=["utf-8"], max_seconds=30)
    assert [m["offset"] for m in out["matches"]] == [m.start() for m in __import__("re").finditer(rb"needle\d+", disk)][:50]


def test_a_timed_out_feed_leaves_the_searcher_as_before_it():
    needles = textutil.needles(SLOW, ["utf-8"], True, True)
    matcher = textutil.MatchProcess([n.pattern for n in needles], time.monotonic() + 0.5)
    searcher = textutil.Searcher(needles, 0, 5, matcher=matcher)
    searcher.feed(b"bbb", False)
    before = {k: v for k, v in vars(searcher).items() if k != "matcher"}
    child = matcher.proc
    with pytest.raises(textutil.MatchTimeout):
        searcher.feed(NEAR, True)
    assert {k: v for k, v in vars(searcher).items() if k != "matcher"} == before
    assert matcher.proc is None and child.poll() is not None  # the child was killed, not left matching


def test_a_match_process_that_dies_says_so():
    needles = textutil.needles("a+", ["utf-8"], True, True)
    matcher = textutil.MatchProcess([n.pattern for n in needles], time.monotonic() + 30)
    list(matcher.finditer(0, b"aaa", 0))
    matcher.proc.kill()
    matcher.proc.wait()
    with pytest.raises(textutil.MatchFailed):
        list(matcher.finditer(0, b"aaa", 0))
    matcher.close()


def test_a_match_process_that_dies_while_matching_says_so():
    import threading
    needles = textutil.needles(SLOW, ["utf-8"], True, True)
    matcher = textutil.MatchProcess([n.pattern for n in needles], time.monotonic() + 30)
    list(matcher.finditer(0, b"aa", 0))  # started
    child = matcher.proc
    threading.Timer(0.3, child.kill).start()  # dies while the slow match runs, long before the deadline
    began = time.perf_counter()
    with pytest.raises(textutil.MatchFailed):
        list(matcher.finditer(0, NEAR, 0))
    assert _elapsed(began) < 5
    matcher.close()


def test_after_the_deadline_a_match_gets_only_the_margin():
    needles = textutil.needles(SLOW, ["utf-8"], True, True)
    matcher = textutil.MatchProcess([n.pattern for n in needles], time.monotonic() - 1)  # already past
    began = time.perf_counter()
    with pytest.raises(textutil.MatchTimeout):
        list(matcher.finditer(0, NEAR, 0))
    assert _elapsed(began) < textutil.MATCH_MARGIN + 1.5  # the margin, and the child's start


# -- part 2: cdexp_job_results' where.regex ------------------------------------------------------------------------------

SLOW_WHERE = ".*.*.*!"  # passes the where guard (no nested repeat), and backtracks polynomially on a long cell


async def test_a_slow_where_regex_stops_at_the_where_deadline(call, monkeypatch):
    from test_r1203 import FsVolume
    from test_round26 import _job as job26
    monkeypatch.setattr(srv, "JOB_WHERE_SECONDS", 1)
    rows = [{"name": "a" * 3000} for _ in range(5)]
    job26(monkeypatch, rows, "mail", ["mail"], FsVolume("ntfs"))
    began = time.perf_counter()
    out = await call("cdexp_job_results", job_id="1-1", where={"name": {"regex": SLOW_WHERE}})
    assert _elapsed(began) < BOUND and out["timed_out"] is True and out["rows"] == []


async def test_where_regex_verdicts_come_from_the_child(call, monkeypatch):
    from test_r1203 import FsVolume
    from test_round26 import _job as job26
    asked = []
    real = textutil.MatchProcess.search

    def spy(self, index, texts):
        asked.append(len(texts))
        return real(self, index, texts)

    monkeypatch.setattr(textutil.MatchProcess, "search", spy)
    rows = [{"name": n} for n in ("alpha", "beta", "alpha", None, "gamma1")]
    job26(monkeypatch, rows, "mail", ["mail"], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1", where={"name": {"regex": r"^a|\d$"}})
    assert [r["name"] for r in out["rows"]] == ["alpha", "alpha", "gamma1"]
    assert asked == [3]  # the page's distinct texts, once; a null cell is never sent
    out = await call("cdexp_job_results", job_id="1-1", where={"name": {"not_regex": "^a"}})
    assert [r["name"] for r in out["rows"]] == ["beta", "gamma1"]


def test_regex_found_reads_the_verdicts_else_searches_here():
    srv._verdicts.by = {("x", True): {"abc": True}}
    try:
        assert srv._regex_found("x", True, "abc") is True  # the child's verdict, though "x" is not in "abc"
        assert srv._regex_found("b", True, "abc") is True  # no verdict for this pattern: searched here
    finally:
        srv._verdicts.by = None
    assert srv._regex_found("x", True, "abc") is False


async def test_a_slow_where_not_regex_stops_at_the_where_deadline(call, monkeypatch):
    from test_r1203 import FsVolume
    from test_round26 import _job as job26
    monkeypatch.setattr(srv, "JOB_WHERE_SECONDS", 1)
    job26(monkeypatch, [{"name": "a" * 3000} for _ in range(5)], "mail", ["mail"], FsVolume("ntfs"))
    began = time.perf_counter()
    out = await call("cdexp_job_results", job_id="1-1", where={"name": {"not_regex": SLOW_WHERE}})
    assert _elapsed(began) < BOUND and out["timed_out"] is True


def test_a_page_leaves_no_verdicts_behind():
    where = {"name": srv.WhereTest(regex="^a")}
    found = srv._Matched(0, 10, time.monotonic() + 30, where)
    assert found.feed([{"name": "abc"}, {"name": "xyz"}], where) == 2 and found.count == 1
    assert srv._verdicts.by is None


# -- the review's conditions: bounded workers, messages, CPU and memory; cancellation ----------------------------------

def _slow_matcher(seconds: float) -> textutil.MatchProcess:
    return textutil.MatchProcess([n.pattern for n in textutil.needles(SLOW, ["utf-8"], True, True)],
                                 time.monotonic() + seconds)


def test_live_match_processes_are_capped():
    # A slot is held while a request's answers come: four slow matches under way fill them.
    import threading
    held = [_slow_matcher(30) for _ in range(textutil.MATCH_WORKERS_MAX)]
    ended = []

    def busy(m):
        try:
            list(m.finditer(0, NEAR, 0))
        except (textutil.MatchFailed, textutil.MatchTimeout):
            ended.append(m)

    threads = [threading.Thread(target=busy, args=(m,), daemon=True) for m in held]
    try:
        for th in threads:
            th.start()
        time.sleep(1.0)  # each child started and matching
        late = _slow_matcher(0.3)
        began = time.perf_counter()
        with pytest.raises(textutil.MatchTimeout):
            list(late.finditer(0, b"aa", 0))  # no slot by its deadline (plus the margin)
        assert _elapsed(began) < 0.3 + textutil.MATCH_MARGIN + 1
        held[0].close()  # its thread's request ends, and its slot is freed
        threads[0].join(5)
        free = _slow_matcher(30)
        assert [m.start() for m in free.finditer(0, b"aa", 0)] == [0]  # an idle child holds no slot after
        free.close()
    finally:
        for m in held:
            m.close()
        for th in threads:
            th.join(5)


def test_a_message_over_the_bound_is_refused(monkeypatch):
    monkeypatch.setattr(textutil, "MATCH_MESSAGE_MAX", 1000)
    m = _slow_matcher(30)
    with pytest.raises(textutil.MatchFailed, match="over 1000 bytes"):
        list(m.finditer(0, b"x" * 5000, 0))
    assert m.proc is None


def test_a_child_left_matching_ends_by_its_own_cpu_limit():
    # As if this server were gone: nobody waits for the answer, nobody kills the child.
    m = _slow_matcher(1)
    try:
        m._start()
        m._send(("start", 0, NEAR, 0))
        child = m.proc
        began = time.perf_counter()
        while child.poll() is None and _elapsed(began) < 15:
            time.sleep(0.1)
        assert child.poll() is not None and _elapsed(began) < 15  # its limit: the deadline plus twice the margin
    finally:
        m.close()  # a failing run leaves no child matching


async def test_a_cancelled_search_ends_its_match_process(monkeypatch):
    made = []
    real = textutil.MatchProcess

    def spy(*args, **kwargs):
        made.append(real(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(textutil, "MatchProcess", spy)
    _disk_in_memory(monkeypatch, NEAR + b"\n" * 100, 4096)
    task = asyncio.create_task(_search_bytes(pattern=SLOW, regex=True, encodings=["utf-8"], max_seconds=30))
    await asyncio.sleep(0.5)
    child = made[0].proc
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert made[0].proc is None and child.poll() is not None  # ended at once, not at the deadline 30 s away


@pytest.mark.skipif(not (sys.platform.startswith("linux") or sys.platform == "win32"),
                    reason="the memory cap is enforced on Linux (RLIMIT_AS) and Windows (Job Object) only")
def test_the_memory_cap_applies(monkeypatch):
    monkeypatch.setattr(textutil, "MATCH_MEMORY_MAX", 1 << 20)  # too little for the child's own Python
    m = textutil.MatchProcess([n.pattern for n in textutil.needles("a+", ["utf-8"], True, True)], time.monotonic() + 5)
    with pytest.raises((textutil.MatchFailed, textutil.MatchTimeout)):
        list(m.finditer(0, b"a" * 10_000_000, 0))
    m.close()
