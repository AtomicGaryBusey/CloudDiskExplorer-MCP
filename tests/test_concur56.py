"""Backlog item 56 (cdexp's answer to item 52's question): on a cdexp without parse-thread-safe, route reads that parse
(entry, ls on ext, the registry routes, metadata, downloads, open-inner, the unlocks) while a job runs in the same cdexp
gui are cautioned and flagged, the jobs they overlapped say concurrent_reads, route parses wait only for this server's
own ranges jobs, a job is started only once other calls' parsing requests end, and an index build is refused while a
job runs (with a token) and cautioned when it ran beside one. On a cdexp with the feature nothing changes."""
from __future__ import annotations

import asyncio

import pytest
from conftest import cost_token

import clouddiskexplorer_mcp.server as srv
import virtualclock
from clouddiskexplorer_mcp.client import CdexpApiError

REAL_PARSE_UNSAFE = srv._parse_unsafe  # conftest stubs it
SAFE = ("evtx", "registry", "timezone", "accounts", "volume-metadata", "parse-thread-safe")
UNSAFE = ("evtx", "registry", "timezone", "accounts", "volume-metadata")


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_cost_tokens", "_job_options", "_ranges", "_tool_flags", "_flag_checked"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_ranges_jobs", set())
    monkeypatch.setattr(srv, "PARSE_POLL_SECONDS", 0.01)
    monkeypatch.setattr(srv, "RANGES_POLL_SECONDS", 0.01)
    # An index job answered as running gets a follower, a task that outlives the test by INDEX_FOLLOW_POLL; left in the
    # server's table, it makes a later cdexp_clear_jobs refuse (test_adopt1113.py's, run right after this file)
    followers: dict = {}
    monkeypatch.setattr(srv, "_index_followers", followers)
    yield
    for task in followers.values():
        task.cancel()


def _job(number, started, finished, kind="analysis", status=None, analysis="evtx", **more):
    return {"id": number, "kind": kind, "analysis": analysis, "started": started, "finished": finished,
            "status": status or ("running" if finished is None else "done"), "disk": "pc", "volume": "1", **more}


class Cdexp:
    """cdexp's routes behind the real client.get, post and chunks (their request and _stream mocked), so that the
    server's watch sees every request. jobs: cdexp's job list (a list, or a callable); clock: srv._now's value, moved
    by each route request by `step`."""

    def __init__(self, monkeypatch, jobs=(), features=UNSAFE, fs="ntfs", step=1.0, routes=None):
        self.jobs, self.features, self.fs, self.step = jobs, features, fs, step
        self.clock, self.asked, self.routes = 1000.0, [], dict(routes or {})
        monkeypatch.setattr(srv, "_parse_unsafe", REAL_PARSE_UNSAFE)
        monkeypatch.setattr(srv, "_now", lambda: self.clock)

        async def generation():
            return 1

        monkeypatch.setattr(srv.client, "generation", generation)
        monkeypatch.setattr(srv.client, "request", self.request)
        monkeypatch.setattr(srv.client, "_stream", self.stream)

    def job_list(self):
        return list(self.jobs() if callable(self.jobs) else self.jobs)

    async def request(self, method, *segments, params=None, body=None):
        self.asked.append((method, segments))
        if segments == ("info",):
            return {"features": None if self.features is None else list(self.features)}, {}
        if segments == ("jobs",):
            return self.job_list(), {}
        if segments == ("disks", "pc"):
            return {"volumes": [{"label": "1", "fs_type": self.fs}, {"label": "at:512", "fs_type": None}]}, {}
        route = segments[-1]
        self.clock += self.step
        answer = self.routes.get(route)
        if isinstance(answer, Exception):
            raise answer
        if callable(answer):
            return await answer(method, segments, params, body), {}
        if answer is not None:
            return answer, {}
        if route == "entry":
            return {"path": (params or {}).get("path"), "kind": "file"}, {}
        if route == "download-ticket":
            return {"ticket": "t"}, {}
        return {}, {}

    async def stream(self, segments, ticket, params=None, headers=None):
        self.asked.append(("GET", segments))
        self.clock += self.step
        yield b"data"

    def count(self, *segments):
        return sum(1 for _, s in self.asked if s == segments)


# -- which routes parse --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("route", sorted(srv.PARSE_ROUTES))
def test_every_volume_route_that_parses_is_known(route):
    assert srv._parse_route(("disks", "pc", "volumes", "1", route)) == ("pc", "1", route)


@pytest.mark.parametrize("segments", [
    ("disks", "pc", "volumes", "1", "find"), ("disks", "pc", "volumes", "1", "diff-root"),
    ("disks", "pc", "bytes"), ("disks", "pc", "raw"), ("disks", "pc", "raw-ticket"),
    ("disks", "pc", "volumes", "1", "index"), ("disks", "pc", "volumes", "1", "analysis", "evtx"),
    ("disks", "pc", "volumes", "1", "export"), ("disks", "pc"), ("disks",), ("jobs",), ("info",),
    ("jobs", "3", "result"), ("disks", "pc", "analysis", "check-disk"),
    ("disks", "pc", "unlock-image", "x"), ("volumes", "pc", "volumes", "1", "entry"), ("disks", "pc", "volumes", "1"),
])
def test_routes_that_read_the_index_or_bytes_or_jobs_parse_nothing(segments):
    assert srv._parse_route(segments) is None


def test_the_disk_unlock_parses():
    assert srv._parse_route(("disks", "pc", "unlock-image")) == ("pc", None, "unlock-image")


# -- a route read beside a job ---------------------------------------------------------------------------------------

RUNNING = [_job(7, 900.0, None, analysis="journal")]


async def test_a_stat_while_a_job_runs_is_cautioned_first_and_flagged(monkeypatch):
    fake = Cdexp(monkeypatch, RUNNING)
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert list(out)[:3] == ["_untrusted", "parsed_beside_jobs", "parsed_beside_note"]
    assert out["parsed_beside_jobs"] == ["1-7"] and out["parsed_beside_note"] == srv.PARSED_BESIDE_NOTE
    assert out["entry"]["path"] == "/f"
    flag = srv._tool_flags[("parsed_beside", "cdexp_stat", "pc", "1")]
    assert flag == {"tool": "cdexp_stat", "disk": "pc", "volume": "1", "job_ids": ["1-7"],
                    "flag": "parsed_beside_jobs", "count": 1}
    assert srv._job_spans["1-7"] == ("analysis", 900.0, None)  # kept for the jobs read later
    assert srv._parse_call.get() is None  # the call's state ends with it
    fake.jobs = [_job(8, 900.0, None)]
    await srv.cdexp_stat("pc", "1", "/g")
    assert srv._tool_flags[("parsed_beside", "cdexp_stat", "pc", "1")]["count"] == 2
    assert srv._tool_flags[("parsed_beside", "cdexp_stat", "pc", "1")]["job_ids"] == ["1-7", "1-8"]
    assert srv._tool_flags_now(1) and not srv._tool_flags_now(2)  # a later cdexp gui's jobs are not these
    assert srv.FLAG_NOTES["parsed_beside_jobs"] == srv.PARSED_BESIDE_FLAG_NOTE


async def test_the_flag_reaches_cdexp_flagged(monkeypatch):
    Cdexp(monkeypatch, RUNNING)
    await srv.cdexp_stat("pc", "1", "/f")
    out = await srv.cdexp_flagged()
    item = next(i for i in out["flagged"] if i["flag"] == "parsed_beside_jobs")
    assert item["tool"] == "cdexp_stat" and out["notes"]["parsed_beside_jobs"] == srv.PARSED_BESIDE_FLAG_NOTE


@pytest.mark.parametrize("features", [SAFE, None])
async def test_on_a_fixed_cdexp_or_features_not_read_nothing_changes_and_no_job_list_is_read(monkeypatch, features):
    fake = Cdexp(monkeypatch, RUNNING, features=features)
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert "parsed_beside_jobs" not in out and fake.count("jobs") == 0
    assert not srv._route_parses and not srv._tool_flags


async def test_features_that_fail_change_nothing(monkeypatch):
    fake = Cdexp(monkeypatch, RUNNING, routes={"info": CdexpApiError(500, "x", "y")})

    async def request(method, *segments, params=None, body=None):
        if segments == ("info",):
            raise CdexpApiError(500, "x", "y")
        return await fake.request(method, *segments, params=params, body=body)

    monkeypatch.setattr(srv.client, "request", request)
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert "parsed_beside_jobs" not in out and fake.count("jobs") == 0


@pytest.mark.parametrize("jobs", [
    [_job(7, 900.0, 1000.0)],  # ended as the read began
    [_job(7, 1001.0, None)],  # began as the read ended
    [_job(7, 900.0, 950.0), _job(8, 2000.0, None)],
    [],
    [{"id": 7, "started": True, "finished": None, "status": "running"}],  # a boolean is no time
])
async def test_a_read_no_job_overlapped_says_nothing(monkeypatch, jobs):
    Cdexp(monkeypatch, jobs)
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert "parsed_beside_jobs" not in out and not srv._tool_flags


async def test_a_job_that_ended_during_the_read_overlapped_it(monkeypatch):
    Cdexp(monkeypatch, [_job(7, 900.0, 1000.5), _job(8, 1000.5, 1200.0)])
    assert (await srv.cdexp_stat("pc", "1", "/f"))["parsed_beside_jobs"] == ["1-7", "1-8"]


async def test_many_jobs_are_named_up_to_ten(monkeypatch):
    Cdexp(monkeypatch, [_job(n, 900.0, None) for n in range(1, 13)])
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert len(out["parsed_beside_jobs"]) == 10 and out["parsed_beside_jobs_left_out"] == 2


async def test_a_call_that_parses_nothing_reads_no_job_list(monkeypatch):
    fake = Cdexp(monkeypatch, RUNNING, routes={"find": []})
    out = await srv.cdexp_find("pc", "1", "*.x")
    assert "parsed_beside_jobs" not in out and fake.count("jobs") == 0 and fake.count("info") >= 0
    assert not srv._route_parses


async def test_a_later_cdexp_gui_says_nothing(monkeypatch):
    fake = Cdexp(monkeypatch, RUNNING)
    numbers = iter([1, 2, 2])

    async def generation():
        return next(numbers, 2)

    monkeypatch.setattr(srv.client, "generation", generation)
    assert "parsed_beside_jobs" not in await srv.cdexp_stat("pc", "1", "/f")
    assert fake.count("jobs") == 0


@pytest.mark.parametrize("fs, volume, parses", [("ntfs", "1", False), ("ext4", "1", True), ("ext2", "1", True),
                                                ("ntfs", "at:512", True), ("ntfs", "9", True)])
async def test_ls_parses_on_ext_or_where_the_file_system_is_not_listed(monkeypatch, fs, volume, parses):
    Cdexp(monkeypatch, RUNNING, fs=fs, routes={"ls": {"entries": []}})
    srv._layouts_read[(srv._generation_now(), "pc")] = None  # backlog item 61 (b): the disk's layout already read
    call = srv._ParseCall("cdexp_ls", "pc", volume)
    token = srv._parse_call.set(call)
    try:
        await srv.client.get("disks", "pc", "volumes", volume, "ls", params={"path": "/"})
    finally:
        srv._parse_call.reset(token)
    assert bool(call.spans) is parses


async def test_ls_of_a_disk_that_cannot_be_listed_parses(monkeypatch):
    fake = Cdexp(monkeypatch, RUNNING, routes={"nope": CdexpApiError(404, "no_disk", "no such disk")})
    assert await srv._ls_parses("nope", "1") is True
    fake.fs = "ntfs"
    assert await srv._ls_parses("pc", "1") is False


@pytest.mark.parametrize("tool, args", [
    ("cdexp_registry", ("pc", "1", "/Windows/System32/config/SYSTEM")),
    ("cdexp_timezone", ("pc", "1")),
    ("cdexp_accounts", ("pc", "1")),
    ("cdexp_volume_info", ("pc", "1")),
])
async def test_the_registry_and_metadata_routes_are_cautioned(monkeypatch, tool, args):
    Cdexp(monkeypatch, RUNNING, routes={"timezone": {"found": []}, "accounts": {"found": []},
                                        "registry": {"key": "", "subkeys": [], "values": []},
                                        "metadata": {"fs_type": "ntfs"}})
    out = await getattr(srv, tool)(*args)
    assert out["parsed_beside_jobs"] == ["1-7"], tool


async def test_a_download_is_watched_while_it_streams(monkeypatch):
    fake = Cdexp(monkeypatch, RUNNING)
    call = srv._ParseCall("cdexp_read_file", "pc", "1")
    token = srv._parse_call.set(call)
    try:
        stream = srv.client.chunks(("disks", "pc", "volumes", "1", "download"), "t")
        first = await stream.__anext__()
        assert first == b"data" and call.active == 1 and call.spans[-1][1] is None  # in flight while it streams
        await stream.aclose()
    finally:
        srv._parse_call.reset(token)
    assert call.active == 0 and call.spans[-1][1] == fake.clock
    raw = srv._ParseCall("cdexp_read_bytes", "pc", "1")
    token = srv._parse_call.set(raw)
    try:
        async for _ in srv.client.chunks(("disks", "pc", "raw"), "t"):
            pass
    finally:
        srv._parse_call.reset(token)
    assert not raw.spans  # raw bytes parse nothing


@pytest.mark.parametrize("route", ["open-inner", "download-ticket", "unlock"])
async def test_a_post_that_parses_is_watched(monkeypatch, route):
    Cdexp(monkeypatch, RUNNING)
    call = srv._ParseCall("t", "pc", "1")
    token = srv._parse_call.set(call)
    try:
        await srv.client.post("disks", "pc", "volumes", "1", route, body={})
    finally:
        srv._parse_call.reset(token)
    assert call.spans == [[1000.0, 1001.0]]


async def test_read_file_is_cautioned(monkeypatch):
    Cdexp(monkeypatch, RUNNING)
    out = await srv.cdexp_read_file("pc", "1", "/f")
    assert out["parsed_beside_jobs"] == ["1-7"]


async def test_job_tools_are_never_cautioned(monkeypatch):
    Cdexp(monkeypatch, RUNNING)
    assert "cdexp_job_status" in srv.PARSE_QUIET_TOOLS and "cdexp_run_analysis" in srv.PARSE_QUIET_TOOLS

    @srv.cdexp_errors
    async def cdexp_job_status():
        await srv.client.get("disks", "pc", "volumes", "1", "entry", params={"path": "/x"})
        return {"status": "done"}

    assert await cdexp_job_status() == {"status": "done"}
    assert len(srv._route_parses) == 1  # still timed: a job it overlapped counts it


async def test_an_inner_tool_call_is_part_of_the_outer_one(monkeypatch):
    Cdexp(monkeypatch, RUNNING)

    @srv.cdexp_errors
    async def outer():
        return {"inner": await srv.cdexp_stat("pc", "1", "/f")}

    out = await outer()
    assert "parsed_beside_jobs" in out and "parsed_beside_jobs" not in out["inner"]
    assert len(srv._route_parses) == 1


async def test_a_failed_parse_still_ends_its_span(monkeypatch):
    Cdexp(monkeypatch, RUNNING, routes={"entry": CdexpApiError(404, "not_found", "no such entry")})
    with pytest.raises(Exception):
        await srv.cdexp_stat("pc", "1", "/f")
    call = srv._route_parses[0]
    assert call.active == 0 and call.spans[0][1] is not None


async def test_a_list_result_is_left_as_it_is(monkeypatch):
    Cdexp(monkeypatch, RUNNING)

    @srv.cdexp_errors
    async def tool():
        await srv.client.get("disks", "pc", "volumes", "1", "entry", params={"path": "/x"})
        return ["a"]

    assert await tool() == ["a"]


async def test_a_caution_that_fails_leaves_the_result(monkeypatch):
    fake = Cdexp(monkeypatch, RUNNING)
    real = fake.request

    async def request(method, *segments, params=None, body=None):
        if segments == ("jobs",):
            raise CdexpApiError(0, "unreachable", "x")
        return await real(method, *segments, params=params, body=body)

    monkeypatch.setattr(srv.client, "request", request)
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert "parsed_beside_jobs" not in out and out["entry"]["path"] == "/f"


# -- spans ----------------------------------------------------------------------------------------------------------

def test_overlap_is_strict_at_both_ends():
    assert srv._span_overlaps([[10.0, 20.0]], 15.0, 30.0)
    assert not srv._span_overlaps([[10.0, 20.0]], 20.0, 30.0)
    assert not srv._span_overlaps([[10.0, 20.0]], 0.0, 10.0)
    assert srv._span_overlaps([[10.0, 20.0]], 0.0, None) and not srv._span_overlaps([[10.0, 20.0]], 20.0, None)
    assert srv._span_overlaps([[10.0, None]], 50.0, 60.0) and not srv._span_overlaps([[10.0, None]], 0.0, 10.0)
    assert not srv._span_overlaps([], 0.0, None) and srv._span_overlaps([[1.0, 2.0], [10.0, 20.0]], 15.0, 16.0)


async def test_requests_close_together_are_one_span_and_far_apart_two(monkeypatch):
    fake = Cdexp(monkeypatch, step=0.0)
    call = srv._ParseCall("t", "pc", "1")
    token = srv._parse_call.set(call)
    try:
        for clock in (100.0, 100.4, 100.9, 200.0):
            fake.clock = clock
            await srv.client.get("disks", "pc", "volumes", "1", "entry", params={"path": "/"})
    finally:
        srv._parse_call.reset(token)
    assert call.spans == [[100.0, 100.9], [200.0, 200.0]] and srv._route_parses == [call]


async def test_spans_per_call_are_bounded(monkeypatch):
    monkeypatch.setattr(srv, "PARSE_SPANS_MAX", 2)
    fake = Cdexp(monkeypatch, step=0.0)
    call = srv._ParseCall("t", "pc", "1")
    token = srv._parse_call.set(call)
    try:
        for clock in (100.0, 200.0, 300.0, 400.0):
            fake.clock = clock
            await srv.client.get("disks", "pc", "volumes", "1", "entry", params={"path": "/"})
    finally:
        srv._parse_call.reset(token)
    assert call.spans == [[100.0, 100.0], [200.0, 400.0]]


async def test_requests_in_flight_together_end_with_the_last(monkeypatch):
    fake = Cdexp(monkeypatch, step=0.0)
    gate = asyncio.Event()

    async def slow(method, segments, params, body):
        await gate.wait()
        return {}

    fake.routes["entry"] = slow
    call = srv._ParseCall("t", "pc", "1")
    token = srv._parse_call.set(call)
    try:
        tasks = [asyncio.ensure_future(srv.client.get("disks", "pc", "volumes", "1", "entry")) for _ in range(2)]
        await asyncio.sleep(0.01)
        assert call.active == 2 and call.spans == [[1000.0, None]] and srv._parses_active()
        assert not srv._parses_active(call)
        fake.clock = 1500.0
        gate.set()
        await asyncio.gather(*tasks)
    finally:
        srv._parse_call.reset(token)
    assert call.active == 0 and call.spans == [[1000.0, 1500.0]] and not srv._parses_active()


async def test_the_calls_kept_are_bounded(monkeypatch):
    monkeypatch.setattr(srv, "PARSES_KEPT", 2)
    Cdexp(monkeypatch)
    for n in range(3):
        await srv.cdexp_stat("pc", "1", f"/{n}")
    assert len(srv._route_parses) == 2


# -- the hold for this server's own ranges job -----------------------------------------------------------------------

async def test_a_parse_waits_for_this_servers_ranges_job_only(monkeypatch):
    states = iter(["running", "running", "done"])
    fake = Cdexp(monkeypatch, lambda: [_job(5, 990.0, None if s == "running" else 995.0, status=s)
                                       for s in [next(states, "done")]])
    srv._ranges_running.add("1-5")
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert "parsed_beside_jobs" not in out and not srv._ranges_running
    assert fake.count("jobs") >= 3


async def test_the_wait_is_bounded(monkeypatch):
    monkeypatch.setattr(srv, "RANGES_WAIT_SECONDS", 0.05)
    Cdexp(monkeypatch, [_job(5, 990.0, None)])
    srv._ranges_running.add("1-5")
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert out["parsed_beside_jobs"] == ["1-5"] and srv._ranges_running == {"1-5"}


async def test_another_job_running_is_not_waited_for(monkeypatch):
    fake = Cdexp(monkeypatch, RUNNING)
    srv._ranges_running.add("1-5")  # cdexp lists it no more: done, or cleared
    await srv.cdexp_stat("pc", "1", "/f")
    assert not srv._ranges_running and fake.count("jobs") == 2  # once to see it gone, once for the caution


async def test_a_job_list_that_fails_during_the_hold_reads_now(monkeypatch):
    fake = Cdexp(monkeypatch, RUNNING)
    real = fake.request
    calls = []

    async def request(method, *segments, params=None, body=None):
        if segments == ("jobs",) and not calls:
            calls.append(1)
            raise CdexpApiError(0, "unreachable", "x")
        return await real(method, *segments, params=params, body=body)

    monkeypatch.setattr(srv.client, "request", request)
    srv._ranges_running.add("1-5")
    out = await srv.cdexp_stat("pc", "1", "/f")
    assert out["parsed_beside_jobs"] == ["1-7"] and srv._ranges_running == {"1-5"}


async def test_the_hold_counts_once_per_call(monkeypatch):
    virtualclock.install(monkeypatch)
    monkeypatch.setattr(srv, "RANGES_WAIT_SECONDS", 0.05)
    Cdexp(monkeypatch, [_job(5, 990.0, None)])
    srv._ranges_running.add("1-5")
    call = srv._ParseCall("t", "pc", "1")
    token = srv._parse_call.set(call)
    began = asyncio.get_running_loop().time()
    try:
        for _ in range(4):
            await srv.client.get("disks", "pc", "volumes", "1", "entry")
    finally:
        srv._parse_call.reset(token)
    assert asyncio.get_running_loop().time() - began < 0.15


# -- the jobs a read overlapped ---------------------------------------------------------------------------------------

async def test_a_job_counts_the_parsing_calls_that_ran_while_it_ran(monkeypatch):
    fake = Cdexp(monkeypatch, [_job(1, 900.0, 1100.0)])
    await srv.cdexp_stat("pc", "1", "/f")  # 1000 to 1001
    fake.clock = 1200.0
    await srv.cdexp_stat("pc", "1", "/g")  # after it finished
    out = await srv._concurrent("1-1")
    assert out == {"concurrent_reads": 1, "concurrent_reads_note": srv.CONCURRENT_READS_NOTE}
    assert srv._job_read_overlaps["1-1"] == 1
    fake.clock = 1000.5
    await srv.cdexp_stat("pc", "1", "/h")  # kept once it finished: not counted again
    assert (await srv._concurrent("1-1"))["concurrent_reads"] == 1
    flags = srv._flags_of({**_job(1, 900.0, 1100.0), **out}, {})
    assert {"flag": "concurrent_reads", "count": 1} in flags
    assert srv.FLAG_NOTES["concurrent_reads"] == srv.CONCURRENT_READS_NOTE
    assert "concurrent_reads" in srv.CONCURRENT_TOP and "concurrent_reads_note" in srv.CONCURRENT_TOP


async def test_another_gui_or_a_read_outside_the_job_is_not_counted(monkeypatch):
    call = srv._ParseCall("t", "pc", "1")
    call.generation, call.spans = "2", [[1000.0, 1001.0]]
    other = srv._ParseCall("t", "pc", "1")
    other.generation, other.spans = "1", [[50.0, 60.0], [2000.0, None]]
    srv._route_parses.extend([call, other])
    assert srv._reads_during("1", 900.0, 1100.0) == 0
    assert srv._reads_during("2", 900.0, 1100.0) == 1 and srv._reads_during("1", 1500.0, 2500.0) == 1


async def test_cleared_jobs_forget_their_reads(monkeypatch):
    srv._job_read_overlaps["1-1"] = 3
    srv._forget_jobs({"1-1"})
    assert "1-1" not in srv._job_read_overlaps


async def test_the_ranges_job_beside_a_parsing_read_is_not_kept(monkeypatch):
    srv._job_spans.clear()
    Cdexp(monkeypatch, [_job(4, 900.0, 1100.0)])
    call = srv._ParseCall("t", "pc", "1")
    call.generation, call.spans = "1", [[1000.0, 1001.0]]
    srv._route_parses.append(call)
    srv._ranges[("1", "pc", "1")] = ("job", "4", 0.0)
    srv._ranges_running.add("1-4")
    assert await srv._log_ranges("pc", "1") is None
    assert ("1", "pc", "1") not in srv._ranges and not srv._ranges_running


async def test_no_ranges_job_starts_while_another_calls_parse_is_in_flight(monkeypatch):
    fake = Cdexp(monkeypatch, [])
    busy = srv._ParseCall("t", "pc", "1")
    busy.active = 1
    srv._route_parses.append(busy)
    assert await srv._log_ranges("pc", "1") is None
    assert not any(s[-1:] == ("evtx",) for _, s in fake.asked)
    busy.active = 0

    async def started(method, segments, params, body):
        return {"job": {"id": 9}}

    fake.routes["evtx"] = started
    monkeypatch.setattr(srv, "RANGES_WAIT_SECONDS", 0.0)
    await srv._log_ranges("pc", "1")
    assert "1-9" in srv._ranges_running


# -- a job's start waits for other calls' parses ---------------------------------------------------------------------

async def test_a_job_start_waits_for_another_calls_parse(monkeypatch):
    busy = srv._ParseCall("t", "pc", "1")
    busy.active = 1
    srv._route_parses.append(busy)

    async def end():
        await asyncio.sleep(0.05)
        busy.active = 0

    task = asyncio.ensure_future(end())
    await srv._await_parses()
    assert busy.active == 0
    await task


async def test_the_wait_for_parses_is_bounded_and_skips_the_callers_own(monkeypatch):
    monkeypatch.setattr(srv, "PARSE_WAIT_SECONDS", 0.05)
    busy = srv._ParseCall("t", "pc", "1")
    busy.active = 1
    srv._route_parses.append(busy)
    began = asyncio.get_running_loop().time()
    await srv._await_parses()
    assert 0.04 < asyncio.get_running_loop().time() - began < 0.5
    token = srv._parse_call.set(busy)
    try:
        began = asyncio.get_running_loop().time()
        await srv._await_parses()
        assert asyncio.get_running_loop().time() - began < 0.04
    finally:
        srv._parse_call.reset(token)


@pytest.mark.parametrize("features, waits", [(UNSAFE, True), (SAFE, False)])
async def test_run_analysis_waits_for_parses_only_on_an_unfixed_cdexp(monkeypatch, features, waits):
    fake = Cdexp(monkeypatch, [], features=features, routes={"evtx": {"job": None}})
    waited = []

    async def await_parses():
        waited.append(1)

    monkeypatch.setattr(srv, "_await_parses", await_parses)
    await srv.cdexp_run_analysis("pc", "evtx", "1", {})
    assert bool(waited) is waits and fake.count("jobs") == (1 if waits else 0)


# -- index builds ---------------------------------------------------------------------------------------------------

def _indexed(found=True, job=None):
    async def find(method, segments, params, body):
        if found:
            return []
        raise CdexpApiError(409, "not_indexed", "not indexed", {"job": job})
    return find


async def _started(method, segments, params, body):
    return {"job": {"id": 9, "kind": "index", "status": "running", "started": 1000.0, "finished": None}}


async def test_an_index_build_is_refused_while_a_job_runs_and_starts_with_its_token(monkeypatch):
    fake = Cdexp(monkeypatch, RUNNING, routes={"find": _indexed(False), "index": _started})
    with pytest.raises(Exception) as refused:
        await srv.cdexp_index_volume("pc", "1")
    text = str(refused.value)
    assert "job 1-7 (journal) is running" in text and srv.INDEX_BESIDE_REFUSED in text
    assert srv.CONCURRENT_ANYWAY in text and fake.count("disks", "pc", "volumes", "1", "index") == 0
    token = cost_token(text)
    assert srv._cost_tokens[token] == ("index", "pc", "1", False)
    with pytest.raises(Exception):
        await srv.cdexp_index_volume("pc", "1", rebuild=True, confirm_cost=token)  # another binding
    out = await srv.cdexp_index_volume("pc", "1", confirm_cost=token)
    assert out["job"]["id"] == "1-9" and fake.count("disks", "pc", "volumes", "1", "index") == 1


async def test_a_wrong_token_says_so(monkeypatch):
    Cdexp(monkeypatch, RUNNING, routes={"find": _indexed(False)})
    with pytest.raises(Exception) as refused:
        await srv.cdexp_index_volume("pc", "1", confirm_cost=True)
    assert str(refused.value).startswith(srv._not_this_token(True)[:40]) or "true does not confirm" in str(refused.value)


@pytest.mark.parametrize("rebuild, find, refused", [
    (False, _indexed(True), False),  # cdexp keeps the complete index: no build
    (True, _indexed(True), True),  # a rebuild builds
    (False, _indexed(False, job=3), False),  # a build of it runs: cdexp answers with it
    (False, _indexed(False), True),
    (False, CdexpApiError(500, "x", "y"), True),
    (False, CdexpApiError(409, "not_indexed", "no"), True),
])
async def test_an_index_is_refused_only_where_a_build_would_start(monkeypatch, rebuild, find, refused):
    fake = Cdexp(monkeypatch, RUNNING, routes={"find": find, "index": {"job": None, "indexed": True}})
    if refused:
        with pytest.raises(Exception):
            await srv.cdexp_index_volume("pc", "1", rebuild=rebuild)
    else:
        await srv.cdexp_index_volume("pc", "1", rebuild=rebuild)
        assert fake.count("disks", "pc", "volumes", "1", "index") == 1


@pytest.mark.parametrize("rebuild", [True, False])
@pytest.mark.parametrize("features, jobs", [(SAFE, RUNNING), (None, RUNNING), (UNSAFE, [])])
async def test_an_index_starts_on_a_fixed_cdexp_or_with_nothing_running(monkeypatch, features, jobs, rebuild):
    fake = Cdexp(monkeypatch, jobs, features=features, routes={"find": _indexed(False), "index": _started})
    await srv.cdexp_index_volume("pc", "1", rebuild=rebuild)
    assert fake.count("disks", "pc", "volumes", "1", "index") == 1
    if features != UNSAFE:
        assert fake.count("jobs") == 0 and fake.count("disks", "pc", "volumes", "1", "find") == 0


async def test_the_index_build_waits_for_parses_on_an_unfixed_cdexp(monkeypatch):
    Cdexp(monkeypatch, [], routes={"index": {"job": None, "indexed": True}})
    waited = []

    async def await_parses():
        waited.append(1)

    monkeypatch.setattr(srv, "_await_parses", await_parses)
    await srv.cdexp_index_volume("pc", "1")
    assert waited


INDEX = _job(2, 950.0, 1100.0, kind="index", analysis=None)


@pytest.mark.parametrize("gaps", [0, 3])
async def test_an_index_built_beside_a_job_is_cautioned_strongest_with_gaps(monkeypatch, gaps):
    index = {**INDEX, **({"incomplete": True, "unreadable_dirs": gaps} if gaps else {})}
    Cdexp(monkeypatch, [_job(1, 900.0, 1000.0), index])

    async def job(job_id):
        return srv._job_out(index, 1)

    async def unread_jobs(but=None):
        return {"unread_jobs": 1}

    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_unread_jobs", unread_jobs)
    out = await srv.cdexp_job_status("1-2")
    assert list(out)[1:5] == ["index_beside_jobs", "index_beside_reads", "index_beside_note", "unread_jobs"]
    assert out["index_beside_jobs"] == ["1-1"] and out["index_beside_reads"] == 0
    assert out["index_beside_note"] == (srv.INDEX_BESIDE_GAPS_NOTE if gaps else srv.INDEX_BESIDE_NOTE)
    flag = srv._tool_flags[("index_beside", "1-2")]
    assert flag == {"tool": "cdexp_index_volume", "disk": "pc", "volume": "1", "job_ids": ["1-2"],
                    "flag": "index_beside_jobs", "count": 1, **({"unreadable_dirs": gaps} if gaps else {})}
    assert srv.FLAG_NOTES["index_beside_jobs"] == srv.INDEX_BESIDE_FLAG_NOTE


async def test_an_index_built_beside_a_parsing_read_is_cautioned(monkeypatch):
    Cdexp(monkeypatch, [INDEX])
    call = srv._ParseCall("t", "pc", "1")
    call.generation, call.spans = "1", [[1000.0, 1001.0]]
    srv._route_parses.append(call)
    out = await srv._index_beside(srv._job_out(INDEX, 1))
    assert out == {"index_beside_jobs": [], "index_beside_reads": 1, "index_beside_note": srv.INDEX_BESIDE_NOTE}
    assert srv._tool_flags[("index_beside", "1-2")]["count"] == 1


@pytest.mark.parametrize("job", [
    _job(2, 950.0, None, kind="index", analysis=None),  # running
    _job(2, 950.0, 1100.0, kind="index", analysis=None, status="error"),
    _job(2, 950.0, 1100.0),  # an analysis: _concurrent's
    "x",
])
async def test_only_a_done_index_build_is_cautioned_so(monkeypatch, job):
    Cdexp(monkeypatch, [_job(1, 900.0, 1000.0), job] if isinstance(job, dict) else [])
    assert await srv._index_beside(srv._job_out(job, 1) if isinstance(job, dict) else job) == {}


async def test_an_index_alone_or_on_a_fixed_cdexp_is_not_cautioned(monkeypatch):
    Cdexp(monkeypatch, [_job(1, 100.0, 200.0), INDEX])
    assert await srv._index_beside(srv._job_out(INDEX, 1)) == {}
    srv._job_overlaps.clear()
    Cdexp(monkeypatch, [_job(1, 900.0, 1000.0), INDEX], features=SAFE)
    assert await srv._index_beside(srv._job_out(INDEX, 1)) == {}


async def test_many_jobs_beside_an_index_are_cut_to_ten(monkeypatch):
    Cdexp(monkeypatch, [*[_job(n, 900.0, 1000.0) for n in range(3, 15)], INDEX])
    out = await srv._index_beside(srv._job_out(INDEX, 1))
    assert len(out["index_beside_jobs"]) == 10 and out["index_beside_jobs_left_out"] == 2
    assert srv._tool_flags[("index_beside", "1-2")]["count"] == 12


async def test_index_volume_gives_the_caution_first(monkeypatch):
    done = {**INDEX, "id": 9, "status": "done", "message": "Indexed in 1s (5 names)"}

    async def started(method, segments, params, body):
        return {"job": done}

    Cdexp(monkeypatch, [_job(1, 900.0, 1000.0), done], routes={"find": _indexed(True), "index": started})
    out = await srv.cdexp_index_volume("pc", "1", confirm_cost=False)
    assert list(out)[:2] == ["_untrusted", "index_beside_jobs"] and out["index_beside_jobs"] == ["1-1"]
