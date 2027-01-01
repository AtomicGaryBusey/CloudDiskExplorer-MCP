"""Backlog (2026-11-12), small items 2: 37 (search_files' own find reads the unread flag; every path 404 under an unread
folder, cdexp df59af5), 28 (cdexp_read_bytes without runs and cdexp_file_types' raw items bounded by max_seconds), 29
(triage says when its own checks met a source_waiting answer), 30 (a probe that met one is no failed probe), 31
(cdexp f53dd88's retry_after in the waiting notes) and 32 (cdexp_clear_jobs is not held up by this server's own ranges
job)."""
from __future__ import annotations

import asyncio
import time
from urllib.parse import quote

import pytest
from conftest import ToolFailed
from test_nonzero1112 import _cdexp
from test_parity import _analysis, _jobs
from test_round26 import _features
from test_unread_slack import _ls, unread

import clouddiskexplorer_mcp.server as srv
import virtualclock
from clouddiskexplorer_mcp.client import CdexpApiError, waiting_seen

WAITING = "a read of the source failed (HTTP 503); waiting 30 s, try 2 of 4"
REAL_PROBE_PACE = srv._probe_pace
REAL_PROBE_FILES = srv._probe_files


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_options", "_job_wanted", "_offers", "_job_offers",
                 "_burn_noted", "_row_counts_cache", "_flag_checked", "_results_read", "_cost_tokens", "_search_pace",
                 "_probed_pace", "_probe_failed", "_files_probed", "_files_run", "_file_seconds", "_tool_flags",
                 "_rows_here_given", "_flag_failed", "_burn_files_cache", "_index_jobs", "_exports", "_carves",
                 "_index_followers", "_incomplete"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_ranges_jobs", set())
    monkeypatch.setattr(srv, "_recovered_started", [])
    monkeypatch.setattr(srv, "_saved_sources", None)
    monkeypatch.setattr(srv, "PRE_STREAM_MIN_SECONDS", 0.05)
    monkeypatch.setattr(srv, "STALL_POLL_TIMEOUT", 0.2)


def _waiting(after=None, text=WAITING) -> CdexpApiError:
    return CdexpApiError(503, "source_waiting", f"volume 1 of d is held: {text}. Try again when it has ended",
                         {"retry": True, "source_waiting": text, **({"retry_after": after} if after is not None else {})})


def _disk_route(monkeypatch, waiting=WAITING, after=None, declared=True):
    """GET /api/disks/{disk} as a poll reads it, and the feature disk-source-waiting."""
    async def has(feature):
        return declared and feature == "disk-source-waiting"

    monkeypatch.setattr(srv, "_declared", has)
    return {"name": "d", **({"source_waiting": waiting} if waiting else {}),
            **({"retry_after": after} if after is not None else {})}


# -- item 31: retry_after ----------------------------------------------------------------------------------------------

def test_the_error_says_when_to_try_again_where_cdexp_says():
    text = srv._describe(_waiting(42))
    assert text.endswith("; " + srv._source_waiting_note(42))
    assert "Try again in about 42 s; a later answer may give a new time" in text and "a few minutes" not in text
    assert srv._describe(_waiting()).endswith("; " + srv.SOURCE_WAITING_NOTE)
    assert "Try again in a few minutes" in srv.SOURCE_WAITING_NOTE


@pytest.mark.parametrize("value", [None, True, False, 0, -3, "42", 4.5, srv.RETRY_AFTER_MAX + 1, [42]])
def test_a_retry_after_that_is_not_one_is_not_given(value):
    assert srv._retry_after(value) is None
    assert srv._retry_words(value) == srv.RETRY_NONE
    assert srv._describe(_waiting(value)).endswith("; " + srv.SOURCE_WAITING_NOTE)


@pytest.mark.parametrize("value", [1, 240, srv.RETRY_AFTER_MAX])
def test_a_retry_after_is_read_from_one_to_its_most(value):
    assert srv._retry_after(value) == value
    assert srv._retry_words(value) == f"Try again in about {value} s; a later answer may give a new time"


def test_the_503s_note_is_its_own_not_the_jobs():
    # The job's note had been defined under the same name after the 503's, so the error told the agent to wait on a
    # job it had not started.
    assert srv.SOURCE_WAITING_NOTE != srv.JOB_WAITING_NOTE and "cdexp_job_status" not in srv.SOURCE_WAITING_NOTE
    assert "answered at once" in srv._describe(_waiting())
    job = srv._job_out({"id": 3, "kind": "analysis", "source_waiting": WAITING}, 1)
    assert job["source_waiting_note"] == srv.JOB_WAITING_NOTE


@pytest.mark.parametrize("after, said", [(7, True), (None, False), (True, False), (0, False)])
async def test_disk_info_says_when_the_waiting_read_tries_again(call, monkeypatch, after, said):
    info = {"name": "d", "layout_skipped": True, "source_waiting": WAITING,
            **({"retry_after": after} if after is not None else {})}

    async def get(*segments, params=None):
        return info, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_disk_info", disk="d")
    expected = srv.DISK_WAITING_NOTE + (". Try again in about 7 s; a later answer may give a new time" if said else "")
    assert out["source_waiting_note"] == expected


@pytest.mark.parametrize("after", [12, None])
async def test_a_poll_carries_retry_after_into_the_stall_note(monkeypatch, after):
    info = _disk_route(monkeypatch, after=after)

    async def get(*segments, params=None):
        return info, {}

    monkeypatch.setattr(srv.client, "get", get)
    watch = srv._Watch("d")
    await watch.poll()
    note = srv._stall_note(after)
    assert watch.fields() == {"source_waiting": True, "source_waiting_text": WAITING, "source_waiting_note": note}
    assert watch.words() == f" (source_waiting: true: {WAITING}; {note})"
    assert ("about 12 s" in note) is (after is not None) and ("a few minutes" in note) is (after is None)
    assert srv.STALL_WAITING_NOTE == srv._stall_note(None)


async def test_a_later_poll_without_retry_after_drops_it(monkeypatch):
    answers = [_disk_route(monkeypatch, after=30), _disk_route(monkeypatch)]

    async def get(*segments, params=None):
        return answers.pop(0), {}

    monkeypatch.setattr(srv.client, "get", get)
    watch = srv._Watch("d")
    await watch.poll()
    assert "about 30 s" in watch.fields()["source_waiting_note"]
    watch.polled = None
    await watch.poll()
    assert watch.fields()["source_waiting_note"] == srv.STALL_WAITING_NOTE


async def test_a_poll_answer_that_is_not_an_object_says_nothing(monkeypatch):
    _disk_route(monkeypatch)

    async def get(*segments, params=None):
        return ["not", "an", "object"], {}

    monkeypatch.setattr(srv.client, "get", get)
    watch = srv._Watch("d")
    watch.waiting, watch.after = "old", 5
    await watch.poll()
    assert watch.fields() == {}


@pytest.mark.parametrize("after", [9, None])
def test_a_refusal_carries_retry_after_into_the_stall_note(after):
    watch = srv._Watch("d")
    watch.after = 77  # a refusal replaces what an earlier answer said
    watch.refused(_waiting(after))
    assert watch.fields()["source_waiting_note"] == srv._stall_note(after)


def test_the_room_kept_for_the_note_is_its_longest():
    longest = srv._stall_note(srv.RETRY_AFTER_MAX)
    assert srv.STALL_WAITING_NOTE_MAX == longest and len(longest) > len(srv.STALL_WAITING_NOTE)
    assert srv.RANGES_ROOM == (srv.PAGE_BUDGET - 600 - len(longest) - srv.STALL_TEXT_MAX - 100
                               - len(srv.READ_WAITED_MAX) - 60)  # batch B, item 41: read_waited_seconds too


async def test_search_files_stopped_by_a_refusal_says_when(monkeypatch):
    from test_waiting1112 import _refusing_files
    from test_stall import _route

    contents = [b"x" * 40 + b"needle" + b"y" * 40] * 3
    _route(monkeypatch, waiting=None)
    _refusing_files(monkeypatch, contents, 1)
    real = srv.client.chunks

    async def chunks(segments, ticket, params=None, headers=None):
        if ticket == "t1":
            raise _waiting(25)
        async for chunk in real(segments, ticket, params, headers):
            yield chunk

    monkeypatch.setattr(srv.client, "chunks", chunks)
    out = await srv.cdexp_search_files(disk="d", volume="0", pattern="needle", max_seconds=30)
    assert out["stopped"] == "source_waiting" and out["source_waiting_note"] == srv._stall_note(25)


# -- item 30: a probe that met a waiting source --------------------------------------------------------------------------

async def test_a_raw_probe_refused_as_waiting_is_no_failure(monkeypatch):
    async def raw(*_args):
        raise _waiting()
        yield b""  # pragma: no cover

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    assert await REAL_PROBE_PACE("d", "1", 0, 1 << 20, 3) is srv.PROBE_WAITED

    async def broken(*_args):
        raise CdexpApiError(502, "read_failed", "no")
        yield b""  # pragma: no cover

    monkeypatch.setattr(srv, "_raw_chunks", broken)
    assert await REAL_PROBE_PACE("d", "1", 0, 1 << 20, 3) is None


@pytest.mark.parametrize("waiting, expected", [(True, "waited"), (False, None)])
async def test_a_raw_probe_cut_by_time_while_the_source_waits_is_no_failure(monkeypatch, waiting, expected):
    async def raw(*_args):
        await asyncio.sleep(30)
        yield b""  # pragma: no cover

    async def now(_disk):
        return waiting

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    monkeypatch.setattr(srv, "_source_waiting_now", now)
    monkeypatch.setattr(srv, "PROBE_SECONDS", 0.1)
    got = await REAL_PROBE_PACE("d", "1", 0, 1 << 20, 3)
    assert (got is srv.PROBE_WAITED) if expected == "waited" else got is None


def _raw_gate(monkeypatch, answers: list):
    probes: list = []

    async def probe(disk, volume, begin, span, seconds):
        probes.append(volume)
        return answers.pop(0)

    async def remote(_disk):
        return "remote"

    async def source_place(_disk):
        return ""

    async def size(_disk, _volume, _begin, _deadline=None):
        return 4 << 30

    monkeypatch.setattr(srv, "_range_size", size)
    monkeypatch.setattr(srv, "_probe_pace", probe)
    monkeypatch.setattr(srv, "_disk_place", remote)
    monkeypatch.setattr(srv, "_source_place", source_place)
    return probes


async def test_the_raw_gate_probes_again_after_a_wait(monkeypatch):
    probes = _raw_gate(monkeypatch, [srv.PROBE_WAITED, srv.PROBE_WAITED, None, None])
    for _ in range(2):
        assert await srv._search_too_costly("d", "1", 0, 2 << 30, 60, None) is not None
    assert probes == ["1", "1"] and srv._probe_failed == {} and srv._probed_pace == {}
    await srv._search_too_costly("d", "1", 0, 2 << 30, 60, None)
    await srv._search_too_costly("d", "1", 0, 2 << 30, 60, None)
    assert probes == ["1", "1", "1"] and ("raw", "d", "1") in srv._probe_failed  # a real failure still counts


def _files_route(monkeypatch, fail):
    async def post(*segments, body=None):
        if fail is not None:
            raise fail
        return {"ticket": "t"}

    async def chunks(_segments, _ticket, **_):
        await asyncio.sleep(30)
        yield b""  # pragma: no cover

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)


ROWS = [{"path": "/a", "ref": 0, "size": 1000}]


async def test_a_files_probe_refused_as_waiting_is_no_failure(monkeypatch):
    _files_route(monkeypatch, _waiting())
    assert await REAL_PROBE_FILES("d", "1", ROWS, 3) is srv.PROBE_WAITED
    _files_route(monkeypatch, CdexpApiError(404, "not_found", "gone"))
    assert await REAL_PROBE_FILES("d", "1", ROWS, 3) is None


@pytest.mark.parametrize("waiting", [True, False])
async def test_a_files_probe_cut_by_time_while_the_source_waits_is_no_failure(monkeypatch, waiting):
    _files_route(monkeypatch, None)

    async def now(_disk):
        return waiting

    monkeypatch.setattr(srv, "_source_waiting_now", now)
    monkeypatch.setattr(srv, "FILES_PROBE_SECONDS", 0.1)
    got = await REAL_PROBE_FILES("d", "1", ROWS, 3)
    assert (got is srv.PROBE_WAITED) if waiting else got is None


async def test_a_files_probe_with_a_file_read_whole_keeps_its_pace_while_the_source_waits(monkeypatch):
    sent = []

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def chunks(_segments, _ticket, **_):
        sent.append(1)
        if len(sent) > 1:
            await asyncio.sleep(30)
        await asyncio.sleep(0.01)
        yield b"x" * 1000

    async def now(_disk):
        return True

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_source_waiting_now", now)
    # Long enough that a busy machine still reads the first file within it: at 0.2 s it did not, once loaded
    monkeypatch.setattr(srv, "FILES_PROBE_SECONDS", 1.5)
    files, got, spent = await REAL_PROBE_FILES("d", "1", ROWS * 2, 3)
    assert (files, got) == (1, 1000) and spent < 1.5


async def test_the_files_gate_probes_again_after_a_wait(monkeypatch):
    from test_lists1b import _files, _selection

    _selection(monkeypatch, [1_100_000] * 500, "remote")
    probes, answers = [], [srv.PROBE_WAITED, srv.PROBE_WAITED, None, None]

    async def probe(disk, volume, rows, seconds):
        probes.append(volume)
        return answers.pop(0)

    monkeypatch.setattr(srv, "_probe_files", probe)
    for _ in range(2):
        with pytest.raises(srv.ToolError):
            await _files(max_files=500)
    assert probes == ["1", "1"] and srv._probe_failed == {} and srv._files_probed == {}
    for _ in range(2):
        with pytest.raises(srv.ToolError):
            await _files(max_files=500)
    assert probes == ["1", "1", "1"] and ("files", "d", "1") in srv._probe_failed


# -- item 32: the server's own ranges job ------------------------------------------------------------------------------

async def test_clear_jobs_is_not_held_up_by_the_servers_ranges_job(call, monkeypatch):
    calls = _jobs(monkeypatch, [_analysis(1), _analysis(2, "running")], [])  # 2 ends before the clear reaches it
    srv._ranges_jobs.add("3-2")
    out = await call("cdexp_clear_jobs")
    assert ("DELETE", ("jobs",)) in calls and out["cleared"] == ["3-1", "3-2"]
    assert "cleared_while_checking" not in out  # never named as cleared unread: nothing was to read
    assert "3-2" not in srv._ranges_jobs


async def test_clear_jobs_still_waits_for_another_running_job(call, monkeypatch):
    calls = _jobs(monkeypatch, [_analysis(2, "running"), _analysis(4, "running")], [])
    srv._ranges_jobs.update({"3-2", "2-4"})  # 4 of an earlier cdexp gui is not this one's
    with pytest.raises(ToolFailed, match=r"1 job\(s\) are still running"):
        await call("cdexp_clear_jobs")
    assert ("DELETE", ("jobs",)) not in calls
    out = await call("cdexp_clear_jobs", even_unread=True)
    assert out["cleared_while_checking"] == ["3-4"]


# -- item 29: triage's own checks ----------------------------------------------------------------------------------------

def _triage(monkeypatch, met):
    _cdexp(monkeypatch, "/images/disk.dd", volumes=[{"label": "1", "offset": 0, "size": 1 << 30, "fs_type": "hfs"}],
           features=())

    async def sticky(_disk, _volume):
        if met is not None:
            try:
                raise met()  # made here: an error is seen where it is made (client.waiting_seen)
            except CdexpApiError:
                pass  # swallowed, as the volume checks do
        return {}

    monkeypatch.setattr(srv, "_sticky_present", sticky)


async def test_triage_says_a_check_met_a_waiting_source(call, monkeypatch):
    _triage(monkeypatch, _waiting)
    out = await call("cdexp_triage", disk="pc", volume="1")
    assert out["checks_waiting"] is True and out["checks_waiting_note"] == srv.TRIAGE_WAITING_NOTE
    assert list(out)[:3] == ["_untrusted", "checks_waiting", "checks_waiting_note"]
    assert out["suggested_analyses"]  # the rest of the result is as before
    assert waiting_seen.get() is None  # the watch ends with the call


async def test_triage_says_nothing_of_other_errors(call, monkeypatch):
    _triage(monkeypatch, lambda: CdexpApiError(404, "not_found", "gone"))
    out = await call("cdexp_triage", disk="pc", volume="1")
    assert "checks_waiting" not in out and "checks_waiting_note" not in out


async def test_triage_without_its_tool_watch_reads_nothing(monkeypatch):
    _triage(monkeypatch, _waiting)
    out = await srv._triage("pc", "1")  # no watch set: nothing is collected, and nothing is said
    assert "checks_waiting" not in out


def test_the_triage_note_names_no_case():
    assert "source_waiting" in srv.TRIAGE_WAITING_NOTE and "not known" in srv.TRIAGE_WAITING_NOTE


# -- item 28: cdexp_read_bytes and file_types' raw items, bounded -------------------------------------------------------

def _hanging_bytes(monkeypatch, info: dict):
    asked: list = []

    async def get(*segments, params=None):
        asked.append(segments)
        if segments == ("info",):
            return {"features": ["raw-read", "fat-entries"]}, {}
        if segments[-1] == "bytes":
            await asyncio.sleep(30)
        if segments == ("disks", "d"):
            return info, {}
        raise AssertionError(segments)

    async def feats():
        return ["raw-read", "fat-entries"]

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", feats)
    return asked


@pytest.mark.parametrize("decode", [None, "fat"])
@pytest.mark.parametrize("after", [5, None])
async def test_read_bytes_without_runs_is_given_up_at_max_seconds(monkeypatch, decode, after):
    info = _disk_route(monkeypatch, after=after)
    asked = _hanging_bytes(monkeypatch, info)
    began = time.monotonic()
    with pytest.raises(srv.ToolError) as caught:
        await srv.cdexp_read_bytes(disk="d", volume="1", offset="0", length=512, max_seconds=0.3, decode=decode)
    assert time.monotonic() - began < 3
    text = str(caught.value)
    assert text.startswith(srv.BYTES_TIMEOUT.format(seconds=0.3)[:60]) and "0.3 s" in text
    assert f"(source_waiting: true: {WAITING}; {srv._stall_note(after)})" in text
    assert asked.count(("disks", "d")) == 1  # polled once


async def test_read_bytes_given_up_says_nothing_of_a_source_that_does_not_wait(monkeypatch):
    info = _disk_route(monkeypatch, waiting=None)
    _hanging_bytes(monkeypatch, info)
    with pytest.raises(srv.ToolError) as caught:
        await srv.cdexp_read_bytes(disk="d", volume="1", offset="0", length=512, max_seconds=0.2)
    assert "source_waiting" not in str(caught.value) and "within 0.2 s" in str(caught.value)


class _Clock:
    """srv's own time module, with monotonic set: the first reading (the call's deadline is set from it) is now, and
    every later one `later` seconds on. The event loop keeps the real clock."""

    def __init__(self, later: float):
        self.base, self.later, self.readings = time.monotonic(), later, 0

    def monotonic(self) -> float:
        self.readings += 1
        return self.base + (0 if self.readings == 1 else self.later)

    def __getattr__(self, name):
        return getattr(time, name)


async def test_read_bytes_waits_at_least_the_least_time(monkeypatch):
    # A deadline already passed still gives the read PRE_STREAM_MIN_SECONDS (cdexp answers a held volume at once).
    async def get(*segments, params=None):
        if segments[-1] == "bytes":
            await asyncio.sleep(0.02)
            return {"size": 10, "base64": "AAAA", "volume": "1"}, {}
        return {"name": "d", "volumes": []}, {}

    async def feats():
        return ["raw-read"]

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv, "time", _Clock(100))
    out = await srv.cdexp_read_bytes(disk="d", volume="1", offset="0", length=3, max_seconds=1, encoding="hex")
    assert out["read"] == 3


def _types_route(monkeypatch, hang_offsets: set[int]):
    started: list = []

    async def raw(_disk, _volume, offset, length):
        started.append(offset)
        if offset in hang_offsets:
            await asyncio.sleep(30)
        yield b"%PDF-1.4\n" + bytes(100)

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def chunks(_segments, _ticket, params=None, headers=None):
        yield b"\x89PNG\r\n\x1a\n" + bytes(100)

    async def feats():
        return []

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_features", feats)
    return started


async def test_file_types_raw_items_are_bounded_and_the_rest_left_for_later(monkeypatch):
    virtualclock.install(monkeypatch, (srv, "_stall_clock"))
    info = _disk_route(monkeypatch, after=3)

    async def get(*segments, params=None):
        return info, {}

    monkeypatch.setattr(srv.client, "get", get)
    started = _types_route(monkeypatch, {100})
    items = [srv.TypeItem(offset="0"), srv.TypeItem(offset="100"), srv.TypeItem(path="/a.png"),
             srv.TypeItem(offset="200")]
    began = time.monotonic()
    out = await srv.cdexp_file_types(disk="d", volume="1", items=items, max_seconds=0.3)
    assert time.monotonic() - began < 0.35  # by the virtual clock: max_seconds, and nothing more
    first, cut, path = out["items"]
    assert first["type"] == "pdf" and path["type"] == "png"  # a path item after the time is still read
    assert cut["error"].startswith(srv.RAW_TYPE_TIMEOUT.format(seconds=0.3)[:60])
    assert srv._stall_note(3) in cut["error"]
    assert started == [0, 100]  # the last raw item is not begun
    assert out["next_index"] == 3 and out["not_read"] == [{"offset": "200"}]
    assert out["stopped"] == "max_seconds" and out["note"] == srv.TYPES_TIME_NOTE.format(n=3)


async def test_file_types_within_the_time_reads_every_item(monkeypatch):
    _types_route(monkeypatch, set())
    out = await srv.cdexp_file_types(disk="d", volume="1", items=[srv.TypeItem(offset="0"),
                                                                 srv.TypeItem(offset="9")], max_seconds=5)
    assert [i["type"] for i in out["items"]] == ["pdf", "pdf"] and "stopped" not in out and out["next_index"] is None


async def test_file_types_a_raw_item_begun_just_in_time_gets_the_least_time(monkeypatch):
    started = _types_route(monkeypatch, set())
    real = srv._raw_chunks

    async def slow(*args):
        await asyncio.sleep(0.02)
        async for chunk in real(*args):
            yield chunk

    monkeypatch.setattr(srv, "_raw_chunks", slow)
    # The least time is the floor: raised from 1 s, which a loaded machine can pass before a read is taken up
    monkeypatch.setattr(srv, "PRE_STREAM_MIN_SECONDS", 20.0)
    monkeypatch.setattr(srv, "time", _Clock(0.999))  # every reading after the first: 1 ms before the deadline
    out = await srv.cdexp_file_types(disk="d", volume="1", items=[srv.TypeItem(offset="0")], max_seconds=1)
    assert out["items"][0]["type"] == "pdf" and started == [0]


async def test_file_types_a_page_cut_without_the_time_is_no_time_stop(monkeypatch):
    _types_route(monkeypatch, set())
    monkeypatch.setattr(srv, "_size", lambda value: 1 << 30)  # the page is full after the first item
    monkeypatch.setattr(srv, "_batch", lambda items, given, *a: {"items": items, "next_index": len(items),
                                                                 "note": "page"})
    out = await srv.cdexp_file_types(disk="d", volume="1", items=[srv.TypeItem(offset="0"), srv.TypeItem(offset="9")],
                                     max_seconds=30)
    assert len(out["items"]) == 1 and out["note"] == "page" and "stopped" not in out


async def test_file_types_a_page_cut_keeps_the_page_note(monkeypatch):
    monkeypatch.setattr(srv, "_batch", lambda items, given, *a: {"items": items[:1], "next_index": 1, "note": "page"})
    _types_route(monkeypatch, {100})
    _disk_route(monkeypatch, waiting=None)

    async def get(*segments, params=None):
        return {"name": "d"}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await srv.cdexp_file_types(disk="d", volume="1", items=[srv.TypeItem(offset="0"), srv.TypeItem(offset="100"),
                                                                 srv.TypeItem(offset="5")], max_seconds=0.2)
    assert out["note"] == "page" and "stopped" not in out


# -- item 37: search_files' own find, and every path 404 --------------------------------------------------------------

def _search_find(monkeypatch, headers: dict, features: list[str]):
    async def get(*segments, params=None):
        if segments[-1] == "entry":  # round r1224, item 9: is the folder there, or a link?
            return {"kind": "dir", "link": None}, {}
        assert segments[-1] == "find", segments
        return [], dict(headers)

    async def server_side(_disk, _volume):
        return True

    async def no_note(_paths):
        return {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_find_filters_server_side", server_side)
    monkeypatch.setattr(srv, "_text_logs_note", no_note)
    _features(monkeypatch, features)


async def test_search_files_sends_to_no_rebuild_that_brings_nothing_back(call, monkeypatch):
    note = "/usr/php could not be read when the index was built (x): ...; indexing again would not bring it back: it is damaged or overwritten on the disk"
    _search_find(monkeypatch, {srv.UNREAD_HEADER: "1", "X-Cdexp-Note": quote(note)}, [srv.UNREAD_FLAG])
    out = await call("cdexp_search_files", disk="web", volume="2", pattern="x", under="/usr/php/lib")
    assert out["not_read"] is True and out["not_read_note"] == srv._no_rebuild(srv.SEARCH_FILES_NOT_READ)


@pytest.mark.parametrize("headers, features, expected", [
    ({srv.UNREAD_HEADER: "1"}, [srv.UNREAD_FLAG], True),
    ({srv.UNREAD_HEADER: "0"}, [srv.UNREAD_FLAG], False),
    ({srv.UNREAD_HEADER: "0", "X-Cdexp-Note": quote(unread("/usr/php"), safe=" :;,()/$")}, [srv.UNREAD_FLAG], False),
    ({"X-Cdexp-Note": quote(unread("/usr/php"), safe=" :;,()/$")}, [], True),  # an older cdexp: the note's form
    ({}, [], False),
])
async def test_search_files_says_its_selection_lies_in_an_unread_folder(call, monkeypatch, headers, features,
                                                                         expected):
    _search_find(monkeypatch, headers, features)
    out = await call("cdexp_search_files", disk="web", volume="2", pattern="x", under="/usr/php/lib")
    assert out.get("not_read", False) is expected
    assert (out.get("not_read_note") == srv.SEARCH_FILES_NOT_READ) is expected
    if expected:
        assert list(out)[1:3] == ["not_read", "not_read_note"]
    assert ("under_note" in out) is not expected  # an unread folder is never said to be there, or not


def _not_found(monkeypatch, extra: dict):
    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["open-inner", "registry", srv.UNREAD_FLAG]}, {}
        if segments == ("disks",):
            return [{"name": "d", "description": "/images/d.dd"}], {}
        raise CdexpApiError(404, "not_found", "not found: /gone/x", extra)

    async def post(*segments, body=None):
        raise CdexpApiError(404, "not_found", "not found: /gone/x", extra)

    async def feats():
        return ["open-inner", "registry", srv.UNREAD_FLAG]

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_features", feats)


PATH_TOOLS = [
    ("cdexp_stat", {"path": "/gone/x"}),
    ("cdexp_read_file", {"path": "/gone/x"}),
    ("cdexp_open_inner", {"path": "/gone/x"}),
    ("cdexp_registry", {"hive": "/gone/x"}),
]


@pytest.mark.parametrize("tool, args", PATH_TOOLS)
@pytest.mark.parametrize("extra, said", [({"unread": True}, True), ({}, False), ({"unread": "true"}, False)])
async def test_every_path_404_under_an_unread_folder_says_so(call, monkeypatch, tool, args, extra, said):
    # cdexp df59af5: entry (stat), download-ticket (read_file), open-inner and the registry's hive; a 404 without
    # unread (a cdexp from 52aa865 to before df59af5, or a path that is not under one) is cdexp's own words alone,
    # with no claim either way.
    _not_found(monkeypatch, extra)
    with pytest.raises(ToolFailed) as failed:
        await call(tool, disk="d", volume="1", **args)
    text = str(failed.value)
    assert "not found: /gone/x [not_found]" in text
    assert (srv.NOT_FOUND_UNREAD_NOTE in text) is said
    assert "absent" not in text.replace(srv.NOT_FOUND_UNREAD_NOTE, "")


@pytest.mark.parametrize("extra, said", [({"unread": True}, True), ({}, False)])
async def test_read_files_gives_each_item_the_note(call, monkeypatch, extra, said):
    _not_found(monkeypatch, extra)
    out = await call("cdexp_read_files", disk="d", volume="1", paths=["/gone/x", "/gone/y"])
    assert [(srv.NOT_FOUND_UNREAD_NOTE in i["error"]) for i in out["items"]] == [said, said]


EXFAT_EMPTY = "a deleted directory whose first cluster is in use again"


@pytest.mark.parametrize("note", [
    EXFAT_EMPTY + "; " + unread("this directory"),
    EXFAT_EMPTY + "; a live directory starts there now: /b; " + unread("/a"),
    "its clusters could not be followed (bad chain), so nothing was read; " + unread("/a"),
])
async def test_an_unread_note_joined_after_an_empty_listing_note_is_read_from_the_flag(call, monkeypatch, note):
    # cdexp df59af5 joins the two notes with "; ", and declares unread-flag, so the header is the truth. A cdexp
    # without the flag never joins them (its ls gave the empty-listing note in the unread note's place), so the note
    # matcher, which is only for such a cdexp, never meets this form.
    _ls(monkeypatch, {srv.UNREAD_HEADER: "1", "X-Cdexp-Note": quote(note, safe=" :;,()/$")}, [srv.UNREAD_FLAG])
    out = await call("cdexp_ls", disk="lin", volume="1", path="/a")
    assert out["not_read"] is True and out["note"] == note
    _ls(monkeypatch, {srv.UNREAD_HEADER: "1", "X-Cdexp-Note": quote(note, safe=" :;,()/$")}, [])
    assert (await call("cdexp_ls", disk="lin", volume="1", path="/a"))["not_read"] is True  # features not read


def _sized_notes(monkeypatch) -> list:
    """The source_waiting_note of every dict a page's room is sized with (srv._size, as called)."""
    seen: list = []
    real = srv._size

    def size(value):
        if isinstance(value, dict) and "source_waiting_note" in value:
            seen.append(value["source_waiting_note"])
        return real(value)

    monkeypatch.setattr(srv, "_size", size)
    return seen


async def test_search_bytes_keeps_room_for_the_longest_waiting_note(monkeypatch):
    from test_stall import DISK, _route, _stalling
    from test_tools import _search_bytes

    _stalling(monkeypatch, DISK, 16, {})
    _route(monkeypatch, waiting=None)
    seen = _sized_notes(monkeypatch)
    await _search_bytes(pattern="needle", encodings=["utf-8"], length=len(DISK))
    assert seen and set(seen) == {srv.STALL_WAITING_NOTE_MAX}


async def test_search_files_keeps_room_for_the_longest_waiting_note(monkeypatch):
    from test_stall import _files, _route

    _route(monkeypatch, waiting=None)
    _files(monkeypatch, [b"x" * 40 + b"needle"] * 2, {})
    seen = _sized_notes(monkeypatch)
    await srv.cdexp_search_files(disk="d", volume="0", pattern="needle", max_seconds=30)
    assert srv.STALL_WAITING_NOTE_MAX in seen and srv.STALL_WAITING_NOTE not in seen


async def test_a_cleared_ranges_job_covers_no_offer(call, monkeypatch):
    # Review of the 2026-11-12 work, unverified until 2026-12-03: a cleared ranges job (evtx, not in _runs) was passed to
    # _forget_offers_covered as a run started elsewhere, options unknown, which covers any evtx offer with no options
    # (evtx-evt, evtx-dhcp): a clear dropped such an offer from offered_not_run though no evtx was run.
    _jobs(monkeypatch, [_analysis(1), _analysis(2)], [])
    srv._ranges_jobs.add("3-2")
    seen = []
    monkeypatch.setattr(srv, "_forget_offers_covered", lambda generation, known: seen.append([k[0] for k in known]))
    out = await call("cdexp_clear_jobs", even_unread=True)
    assert out["cleared"] == ["3-1", "3-2"] and seen == [["3-1"]]
