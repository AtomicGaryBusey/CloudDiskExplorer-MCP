"""Security review V1 (2026-12-04): a regex search must end within max_seconds plus textutil.MATCH_MARGIN, however long
its pattern backtracks, through every regex entry point that streams bytes (cdexp_search_bytes, cdexp_search_file,
cdexp_search_files); a second call stays responsive meanwhile; literal searches still match in this process."""
from __future__ import annotations

import asyncio
import os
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
    given = []  # seconds from its making to the deadline each match child is given
    real = textutil.MatchProcess

    def timed(patterns, deadline):
        given.append(deadline - time.monotonic())
        return real(patterns, deadline)

    monkeypatch.setattr(textutil, "MatchProcess", timed)
    began = time.perf_counter()
    out = await call("cdexp_job_results", job_id="1-1", where={"name": {"regex": SLOW_WHERE}})
    assert out["timed_out"] is True and out["rows"] == []
    assert given and all(seconds <= 1 for seconds in given)  # the where deadline, and no later one
    # The whole call also reads the job and starts a process: 17 s of it on a loaded Windows machine. What ends a
    # child late is bounded above by the tests of one; this only catches a match that is not ended at all.
    assert _elapsed(began) < 60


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


def test_regex_found_reads_the_verdicts_and_never_searches_here_in_a_timed_scan():
    srv._verdicts.by = {("x", True): {"abc": True}}
    try:
        assert srv._regex_found("x", True, "abc") is True  # the child's verdict, though "x" is not in "abc"
        # Security review V1: in a timed scan, a text with no verdict is an invariant error, never matched here.
        with pytest.raises(srv.ToolError, match="no verdict"):
            srv._regex_found("b", True, "abc")
        with pytest.raises(srv.ToolError, match="no verdict"):
            srv._regex_found("x", True, "other")
    finally:
        srv._verdicts.by = None
    with pytest.raises(srv.ToolError, match="no verdict"):  # nor outside a scan (security review of 5c16ec8)
        srv._regex_found("x", True, "abc")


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


def test_the_memory_cap_applies(monkeypatch):
    # Linux RLIMIT_AS, Windows a Job Object, macOS this server's watch of the child's footprint.
    monkeypatch.setattr(textutil, "MATCH_MEMORY_MAX", 1 << 20)  # too little for the child's own Python
    m = textutil.MatchProcess([n.pattern for n in textutil.needles("a+", ["utf-8"], True, True)], time.monotonic() + 5)
    with pytest.raises((textutil.MatchFailed, textutil.MatchTimeout)):
        list(m.finditer(0, b"a" * 10_000_000, 0))
    m.close()


# -- the review of da98480 (Codex, 2026-12-04): one hard deadline, the whole worker's life bounded, caps fail closed ---

def test_a_deadline_long_past_times_out_at_once():
    # The margin is fixed at the deadline: a first call five seconds late gets no fresh half second.
    m = _slow_matcher(-5)
    assert m._wait() == 0
    began = time.perf_counter()
    with pytest.raises(textutil.MatchTimeout):
        list(m.finditer(0, b"aa", 0))
    assert _elapsed(began) < 0.2 and m.proc is None  # no child was even started


def test_every_wait_shares_the_one_hard_deadline():
    m = _slow_matcher(0.3)
    hard = m.hard
    assert hard == m.deadline + textutil.MATCH_MARGIN
    time.sleep(0.5)
    assert 0 < m._wait() <= hard - time.monotonic() + 0.01
    time.sleep(0.4)
    assert m._wait() == 0 and m.hard == hard


def test_a_child_that_cannot_set_its_limits_never_runs_a_pattern(monkeypatch):
    # POSIX: setrlimit refused (a value it cannot take) ends the child before the patterns are sent.
    if sys.platform == "win32":
        pytest.skip("the child sets no rlimit on Windows; the Job Object's failure is tested below")
    m = _slow_matcher(30)
    monkeypatch.setattr(m, "_limits", lambda: ("not a number", textutil.MATCH_MEMORY_MAX))
    sent = []
    real = m._send
    monkeypatch.setattr(m, "_send", lambda value: (sent.append(value), real(value))[1])
    with pytest.raises(textutil.MatchFailed, match="limits could not be set"):
        list(m.finditer(0, NEAR, 0))
    assert sent == [("not a number", textutil.MATCH_MEMORY_MAX)] and m.proc is None  # the limits only: no pattern, no buffer


def test_a_job_object_that_cannot_be_made_refuses_the_request(monkeypatch):
    def refused(proc, cpu, memory):
        raise textutil.MatchFailed("the match process's limits could not be set: refused for the test")

    monkeypatch.setattr(textutil, "_windows_job", refused)
    m = _slow_matcher(30)
    sent = []
    monkeypatch.setattr(m, "_send", lambda value: sent.append(value))
    with pytest.raises(textutil.MatchFailed, match="limits could not be set"):
        list(m.finditer(0, NEAR, 0))
    assert sent == [] and m.proc is None


@pytest.mark.skipif(sys.platform != "darwin", reason="the footprint watch is macOS's")
def test_a_footprint_that_cannot_be_read_refuses_the_request(monkeypatch):
    def unreadable(pid):
        raise OSError(1, "refused for the test")

    monkeypatch.setattr(textutil, "_footprint", unreadable)
    m = _slow_matcher(30)
    with pytest.raises(textutil.MatchFailed, match="limits could not be set"):
        list(m.finditer(0, NEAR, 0))
    assert m.proc is None


@pytest.mark.skipif(sys.platform != "darwin", reason="the footprint watch is macOS's")
def test_the_footprint_is_read_where_the_watch_reads_it():
    # Two fresh processes, one holding 64 MiB touched (in this process, memory freed earlier is reused unseen).
    import subprocess
    code = "import sys,time; h=bytearray(int(sys.argv[1])); h[::4096]=b'x'*len(h[::4096]); print(1,flush=True); time.sleep(30)"
    procs = [subprocess.Popen([sys.executable, "-I", "-c", code, str(n)], stdout=subprocess.PIPE) for n in (0, 64 << 20)]
    try:
        for p in procs:
            p.stdout.readline()
        idle, holding = (textutil._footprint(p.pid) for p in procs)
        assert holding - idle > 48 << 20
    finally:
        for p in procs:
            p.kill()
            p.wait()


@pytest.mark.skipif(sys.platform != "darwin", reason="the footprint watch is macOS's")
def test_memory_taken_and_freed_before_a_look_is_seen():
    import subprocess
    code = ("import mmap,sys,time; h=mmap.mmap(-1,int(sys.argv[1])); h.write(b'x'*len(h)); h.close(); print(1,flush=True); "
            "time.sleep(30)")
    procs = [subprocess.Popen([sys.executable, "-I", "-c", code, str(n)], stdout=subprocess.PIPE) for n in (4096, 64 << 20)]
    try:
        for p in procs:
            p.stdout.readline()
        little, much = (textutil._footprint(p.pid) for p in procs)
        assert 48 << 20 < much - little < 256 << 20
    finally:
        for p in procs:
            p.kill()
            p.wait()


@pytest.mark.skipif(sys.platform != "darwin", reason="the footprint watch is macOS's")
def test_a_burst_that_no_poll_saw_ends_the_child(monkeypatch):
    monkeypatch.setattr(textutil, "MATCH_MEMORY_MAX", 32 << 20)
    monkeypatch.setattr(textutil, "MATCH_MESSAGE_MAX", 128 << 20)
    monkeypatch.setattr(textutil, "_MEMORY_POLL", 60)
    real = textutil.MatchProcess._answer
    m = textutil.MatchProcess([n.pattern for n in textutil.needles("b", ["utf-8"], True, True)], time.monotonic() + 20)
    try:
        list(m.finditer(0, b"", 0))

        def late(self):
            time.sleep(1.0)  # the child is done, and has let the buffer go, long before the look at its answer
            return real(self)
        monkeypatch.setattr(textutil.MatchProcess, "_answer", late)
        with pytest.raises(textutil.MatchFailed, match="memory limit"):
            list(m.finditer(0, b"a" * (40 << 20), 0))
    finally:
        m.close()


def test_a_child_growing_past_the_cap_is_ended(monkeypatch):
    # A real allocation past the cap, not one too small to start: a 40 MiB buffer against a 32 MiB cap.
    monkeypatch.setattr(textutil, "MATCH_MEMORY_MAX", 32 << 20)
    monkeypatch.setattr(textutil, "MATCH_MESSAGE_MAX", 128 << 20)
    m = textutil.MatchProcess([n.pattern for n in textutil.needles("b", ["utf-8"], True, True)], time.monotonic() + 20)
    try:
        list(m.finditer(0, b"", 0))  # started under the cap
        began = time.perf_counter()
        with pytest.raises((textutil.MatchFailed, textutil.MatchTimeout)):
            list(m.finditer(0, b"a" * (40 << 20), 0))
        assert _elapsed(began) < 10
    finally:
        m.close()


async def test_a_call_cancelled_while_its_child_starts_leaves_no_child(monkeypatch):
    import subprocess
    import threading
    made = []
    real = subprocess.Popen

    def slow_popen(*args, **kwargs):
        time.sleep(1.0)  # a slow start: the call is cancelled meanwhile
        made.append(real(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(textutil.subprocess, "Popen", slow_popen)
    _disk_in_memory(monkeypatch, NEAR + b"\n" * 100, 4096)
    task = asyncio.create_task(_search_bytes(pattern=SLOW, regex=True, encodings=["utf-8"], max_seconds=30))
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    deadline = time.monotonic() + 5
    while (not made or made[0].poll() is None) and time.monotonic() < deadline:
        await asyncio.sleep(0.1)
    assert made and made[0].poll() is not None  # ended once it started, not at the deadline 30 s away
    assert threading.active_count() < 50


# End to end, the bounds stated apart: WARM (the process's paths already used) and COLD (this test's first regex
# search) each allow max_seconds plus the margin plus a stated allowance for the child's start and the call's own
# steps. The worker's own bound (MatchProcess alone) is the tests above: the hard deadline.
WARM_ALLOWANCE = 0.75
COLD_ALLOWANCE = 2.0


async def test_search_bytes_warm_ends_within_the_stated_allowance(monkeypatch):
    _disk_in_memory(monkeypatch, NEAR + b"\n" * 100, 4096)
    await _search_bytes(pattern="(x)", regex=True, encodings=["utf-8"], max_seconds=30)  # warm: a regex, at once
    for _ in range(3):  # repeated timeouts: each within the bound, each leaving the chunk unread
        began = time.perf_counter()
        out = await _search_bytes(pattern=SLOW, regex=True, encodings=["utf-8"], max_seconds=1)
        assert _elapsed(began) < 1 + textutil.MATCH_MARGIN + WARM_ALLOWANCE
        assert out["stopped"] == "max_seconds" and out["bytes_scanned"] == 0 and out["next_start"] == 0


async def test_search_bytes_cold_ends_within_the_stated_allowance(monkeypatch):
    _disk_in_memory(monkeypatch, NEAR + b"\n" * 100, 4096)
    began = time.perf_counter()
    out = await _search_bytes(pattern=SLOW, regex=True, encodings=["utf-8"], max_seconds=1)
    assert _elapsed(began) < 1 + textutil.MATCH_MARGIN + COLD_ALLOWANCE and out["stopped"] == "max_seconds"


async def test_a_timed_out_search_resumes_exactly(monkeypatch):
    # The slow text sits in a later chunk: the first call reports every match before it, stops there, and its
    # next_start and resume hand the next call exactly that place (it stops there again: no match lost or doubled).
    import re as _re
    head = (b"x" * 297 + b"ab\n") * 30  # 9,000 bytes, a match every 300: two whole 4 KiB chunks and part of a third
    data = head + NEAR + b"\n" + b"ab\n" * 10
    _disk_in_memory(monkeypatch, data, 4096)
    pattern = "ab|(a+)+$"
    first = await _search_bytes(pattern=pattern, regex=True, encodings=["utf-8"], max_seconds=2)
    assert first["stopped"] == "max_seconds" and 0 < first["next_start"] <= len(head)
    upto = first["next_start"]
    assert [m["offset"] for m in first["matches"]] == [m.start() for m in _re.finditer(pattern.encode(), data[:upto])]
    again = await _search_bytes(pattern=pattern, regex=True, encodings=["utf-8"], max_seconds=2,
                                start=upto, resume=first.get("resume"))
    assert again["stopped"] == "max_seconds" and again["matches"] == [] and again["next_start"] == upto


def test_a_child_growing_while_it_matches_is_ended_by_the_watch(monkeypatch):
    # No answer comes while it backtracks: the platform's cap (macOS: the watch) ends it, long before its deadline.
    monkeypatch.setattr(textutil, "MATCH_MEMORY_MAX", 32 << 20)
    monkeypatch.setattr(textutil, "MATCH_MESSAGE_MAX", 128 << 20)
    m = _slow_matcher(30)
    try:
        list(m.finditer(0, b"aa", 0))
        began = time.perf_counter()
        with pytest.raises(textutil.MatchFailed):
            list(m.finditer(0, b"a" * (40 << 20) + b"!", 0))
        assert _elapsed(began) < 10
    finally:
        m.close()


def _suspend(proc):
    """Stop a child of ours where it stands, as SIGSTOP does (Windows: NtSuspendProcess; a kill still ends it)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtSuspendProcess.argtypes = [wintypes.HANDLE]
        assert ntdll.NtSuspendProcess(int(proc._handle)) == 0
    else:
        import signal
        os.kill(proc.pid, signal.SIGSTOP)


def test_a_write_the_child_does_not_read_ends_at_the_hard_deadline(monkeypatch):
    # Windows: a venv's python.exe only starts the real interpreter and waits for it, so the child to stop is that one.
    if sys.platform == "win32":
        monkeypatch.setattr(sys, "executable", getattr(sys, "_base_executable", sys.executable))
    m = _slow_matcher(1)
    try:
        list(m.finditer(0, b"aa", 0))
        _suspend(m.proc)  # reads nothing more: a large write blocks on the full pipe
        began = time.perf_counter()
        with pytest.raises(textutil.MatchTimeout):
            list(m.finditer(0, b"a" * (8 << 20), 0))
        assert _elapsed(began) < 1 + textutil.MATCH_MARGIN + 0.5 and m.proc is None
    finally:
        m.close()


def test_a_matcher_closed_before_its_first_use_starts_no_child(monkeypatch):
    # A call cancelled before its matcher ever started: no child is made at its first request.
    import subprocess
    made = []
    monkeypatch.setattr(textutil.subprocess, "Popen", lambda *a, **k: made.append(1) or subprocess.Popen(*a, **k))
    m = _slow_matcher(30)
    m.close()
    with pytest.raises(textutil.MatchTimeout):
        list(m.finditer(0, b"aa", 0))
    assert made == [] and m.proc is None


def test_a_matcher_dropped_after_a_search_ends_its_child():
    # A search that ends normally only drops its matcher: nothing may hold it (a macOS watch holding it leaked one
    # child per search, over 1,700 in one suite run), so __del__ ends the child.
    import gc
    m = textutil.MatchProcess([n.pattern for n in textutil.needles("a+", ["utf-8"], True, True)],
                              time.monotonic() + 30)
    assert [s.start() for s in m.finditer(0, b"xaa", 0)] == [1]
    child = m.proc
    del m
    gc.collect()
    began = time.perf_counter()
    while child.poll() is None and _elapsed(began) < 5:
        time.sleep(0.05)
    assert child.poll() is not None


@pytest.mark.skipif(sys.platform != "darwin", reason="the footprint watch is macOS's")
def test_a_child_over_the_cap_at_its_start_is_refused(monkeypatch):
    # The Codex review of 515fb96: the first footprint read is compared with the cap, not only checked readable.
    monkeypatch.setattr(textutil, "_footprint", lambda pid: textutil.MATCH_MEMORY_MAX + 1)
    m = _slow_matcher(30)
    sent = []
    monkeypatch.setattr(m, "_send", lambda value: sent.append(value))
    with pytest.raises(textutil.MatchFailed, match="limits could not be set"):
        list(m.finditer(0, b"aa", 0))
    assert sent == [] and m.proc is None
