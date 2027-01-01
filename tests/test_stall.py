"""Backlog (2026-11-12): raw-read stalls. cdexp 41cd476 (raw-outage-wait) waits out an outage of a disk's source in the
middle of a raw download, sending nothing for up to about 400 s; cdexp 722dce2 (disk-source-waiting) says so in GET
/api/disks/{disk}'s source_waiting. The time limits of the range tools must hold during such a wait, a stop then says
that the source was waiting, and no pace is kept from a read that waited STALL_SECONDS for one chunk. The waits here
are by a virtual clock (virtualclock.py), so that a pause of the computer cannot fail them."""

from __future__ import annotations

import asyncio
import time

import pytest

import clouddiskexplorer_mcp.server as srv
import virtualclock
from test_tools import _search_bytes, _selection

REAL_PROBE_PACE = srv._probe_pace  # conftest stubs it per test
WAITING = "a read of the source failed (HTTP 503); waiting 30 s, try 2 of 4"
DISK = bytes(range(32, 127)) * 3 + b"needle" + bytes(50) + b"needle" + b"x" * 100  # needles at 285 and 341
LONG = 30.0  # a stall no test waits out


@pytest.fixture(autouse=True)
async def quick(monkeypatch):
    virtualclock.install(monkeypatch, (srv, "_stall_clock"))
    monkeypatch.setattr(srv, "STALL_SECONDS", 0.15)
    monkeypatch.setattr(srv, "STALL_SLICE", 0.02)
    monkeypatch.setattr(srv, "STALL_POLL_SECONDS", 0.1)
    monkeypatch.setattr(srv, "STALL_POLL_TIMEOUT", 0.1)
    monkeypatch.setattr(srv, "_search_pace", {})
    monkeypatch.setattr(srv, "_files_run", {})
    monkeypatch.setattr(srv, "_file_seconds", {})


def _stalling(monkeypatch, disk: bytes, chunk: int, at: dict[int, float]) -> list:
    """cdexp's raw stream from `disk` in chunks of `chunk`, waiting at[n] seconds before chunk n of each stream (as
    cdexp does, sending nothing, while it waits out an outage). Lists (offset, length) asked for."""
    asked: list = []

    async def raw(_disk, _volume, offset, length):
        asked.append((offset, length))
        if offset >= len(disk) and length:
            raise srv.CdexpApiError(400, "past_end", f"the disk has {len(disk)} bytes; offset {offset} is past its end",
                                    {"size": len(disk)})
        data = disk[offset:offset + length]
        for n, i in enumerate(range(0, len(data), chunk)):
            if n in at:
                await asyncio.sleep(at[n])
            yield data[i:i + chunk]

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    return asked


def _route(monkeypatch, waiting: str | None = WAITING, declared: bool = True, size: int = len(DISK),
           fail: BaseException | None = None, hang: float = 0.0) -> list:
    """cdexp's GET /api/disks/{disk} (source_waiting while `waiting`), its features (disk-source-waiting when
    declared) and the 1-byte bytes route (the size). A poll can fail or hang. Lists the polls' times."""
    polls: list = []

    async def has(feature):
        return declared and feature == "disk-source-waiting"

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["raw-read"] + (["disk-source-waiting"] if declared else [])}, {}
        if segments[-1:] == ("bytes",):
            return {"size": size, "base64": "AA=="}, {}
        if segments[:1] == ("disks",) and len(segments) == 2:
            polls.append(time.monotonic())
            if hang:
                await asyncio.sleep(hang)
            if fail is not None:
                raise fail
            return {"name": segments[1], **({"source_waiting": waiting} if waiting else {})}, {}
        raise srv.CdexpApiError(404, "no_route", "not faked")

    monkeypatch.setattr(srv, "_declared", has)
    monkeypatch.setattr(srv.client, "get", get)
    return polls


def _found(out):
    return [m["offset"] for m in out["matches"]]


# -- cdexp_search_bytes ---------------------------------------------------------------------------------------------

async def test_search_bytes_stops_on_time_during_a_stall_and_says_the_source_waits(monkeypatch):
    _stalling(monkeypatch, DISK, 16, {19: LONG})  # 304 bytes arrive: past the first needle, then nothing
    polls = _route(monkeypatch)
    began = time.monotonic()
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4, length=len(DISK), max_seconds=0.5)
    assert time.monotonic() - began < 2  # not the stall's 30 s
    assert out["stopped"] == "max_seconds" and _found(out) == [285] and out["bytes_scanned"] == 304
    assert out["source_waiting"] is True and out["source_waiting_text"] == WAITING
    assert out["source_waiting_note"] == srv.STALL_WAITING_NOTE and polls
    assert "bytes_per_second" not in out and "estimated_seconds_left" not in out and "coverage" in out
    # What was fed stands, as at a stop between chunks: the next call goes on exactly.
    _stalling(monkeypatch, DISK, 16, {})
    rest = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4, start=out["next_start"],
                               resume=out["resume"])
    assert _found(rest) == [341] and rest["reached_end"] and "source_waiting" not in rest


async def test_search_bytes_stall_without_the_feature_stops_without_source_waiting(monkeypatch):
    _stalling(monkeypatch, DISK, 16, {19: LONG})
    polls = _route(monkeypatch, declared=False)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4, length=len(DISK), max_seconds=0.4)
    assert out["stopped"] == "max_seconds" and "source_waiting" not in out and not polls
    # Declared, but the source is not waiting (another kind of stall): nothing said either.
    _stalling(monkeypatch, DISK, 16, {19: LONG})
    polls = _route(monkeypatch, waiting=None)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4, length=len(DISK), max_seconds=0.4)
    assert out["stopped"] == "max_seconds" and "source_waiting" not in out and polls


async def test_search_bytes_polls_at_most_every_poll_interval_and_only_once_a_wait_is_a_stall(monkeypatch):
    _stalling(monkeypatch, DISK, 16, {19: LONG})
    polls = _route(monkeypatch)
    began = time.monotonic()
    await _search_bytes(pattern="needle", encodings=["utf-8"], context=4, length=len(DISK), max_seconds=0.8)
    assert polls and polls[0] - began >= srv.STALL_SECONDS
    gaps = [b - a for a, b in zip(polls, polls[1:])]
    assert len(polls) >= 3 and all(g >= srv.STALL_POLL_SECONDS - 0.01 for g in gaps)
    # A short wait (under STALL_SECONDS) polls nothing.
    _stalling(monkeypatch, DISK, 16, {5: 0.05})
    polls = _route(monkeypatch)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["reached_end"] and not polls


@pytest.mark.parametrize("how", ["fail", "hang"])
async def test_a_poll_never_fails_the_call(monkeypatch, how):
    _stalling(monkeypatch, DISK, 16, {19: LONG})
    _route(monkeypatch, **({"fail": RuntimeError("boom")} if how == "fail" else {"hang": LONG}))
    began = time.monotonic()
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4, length=len(DISK), max_seconds=0.4)
    assert time.monotonic() - began < 2 and out["stopped"] == "max_seconds" and "source_waiting" not in out


async def test_search_bytes_stall_before_start_moved_is_an_error_not_a_wait(monkeypatch):
    # Nothing from start on searched: no next_start to give. The call ends once the wait is a stall.
    _stalling(monkeypatch, DISK, 16, {0: LONG})
    _route(monkeypatch)
    began = time.monotonic()
    with pytest.raises(srv.ToolError, match="nothing from start on was searched") as caught:
        await _search_bytes(pattern="needle", encodings=["utf-8"], length=len(DISK), max_seconds=0.05)
    assert time.monotonic() - began < 2 and "source_waiting: true: " + WAITING in str(caught.value)
    # A slow first chunk, under STALL_SECONDS, is no stall: the call makes progress, past max_seconds.
    _stalling(monkeypatch, DISK, 16, {0: 0.08})
    _route(monkeypatch)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], length=len(DISK), max_seconds=0.01)
    assert out["stopped"] == "max_seconds" and out["bytes_scanned"] == 16


async def test_search_bytes_flowing_stream_stops_between_chunks_without_a_poll(monkeypatch):
    # Once past start, the deadline also ends a short wait: the stop is exact, and nothing polls.
    _stalling(monkeypatch, DISK, 16, {4: 0.1})
    polls = _route(monkeypatch)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], length=len(DISK), max_seconds=0.03)
    assert out["stopped"] == "max_seconds" and not polls and "source_waiting" not in out
    assert out["bytes_scanned"] == 64 and "bytes_per_second" in out


async def test_no_raw_search_pace_is_kept_across_a_stall(monkeypatch):
    monkeypatch.setattr(srv, "PACE_MIN_BYTES", 1)
    monkeypatch.setattr(srv, "PACE_MIN_SECONDS", 0.0)
    monkeypatch.setattr(srv, "PACE_NONZERO_MIN", 0.0)
    _route(monkeypatch)
    _stalling(monkeypatch, DISK, 16, {3: 0.05})
    out = await _search_bytes(pattern="needle", encodings=["utf-8"])
    assert out["reached_end"] and ("d", "") in srv._search_pace
    srv._search_pace.clear()
    # The same search, with one wait of STALL_SECONDS that ended by itself: whole, and no pace kept.
    _stalling(monkeypatch, DISK, 16, {3: 0.2})
    out = await _search_bytes(pattern="needle", encodings=["utf-8"])
    assert out["reached_end"] and _found(out) == [285, 341] and srv._search_pace == {}


def _cutting(monkeypatch, code: str, first: int, rest: int | None, wait: float = 0.0) -> list:
    """A raw stream cut (cdexp's code) after `first` chunks of 16, each read again after `rest` (None: served whole),
    the cut coming `wait` seconds after the last chunk sent. Lists the offsets asked for."""
    asked: list = []

    async def raw(_disk, _volume, offset, length):
        after = first if not asked else rest
        asked.append(offset)
        data = DISK[offset:offset + length]
        for n, i in enumerate(range(0, len(data), 16)):
            if n == after:
                await asyncio.sleep(wait)
                raise srv.CdexpApiError(0, code, "cdexp gui did not answer within 600 s" if code == "timeout"
                                        else "the download was cut off (ReadError)")
            yield data[i:i + 16]

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    return asked


async def test_search_bytes_read_timeout_after_bytes_stops_with_read_error(monkeypatch):
    _route(monkeypatch)
    _cutting(monkeypatch, "timeout", 19, 0)  # each read again times out before a byte (batch B, item 15)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["stopped"] == "read_error" and out["read_error"] == "timeout" and _found(out) == [285]
    assert out["read_retries"] == srv.RAW_RETRIES and out["next_start"] is not None
    # Read again after a timeout, the rest comes: the search is whole.
    asked = _cutting(monkeypatch, "timeout", 19, None)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["reached_end"] and _found(out) == [285, 341] and out["read_retries"] == 1 and asked[1] == 304
    # Before any byte, a timeout is cdexp's error, as before.
    _cutting(monkeypatch, "timeout", 0, None)
    with pytest.raises(srv.ToolError, match=r"did not answer within 600 s \[timeout\]"):
        await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)


async def test_search_bytes_says_the_source_waits_only_at_a_stop_for_time_or_a_read_error(monkeypatch):
    _route(monkeypatch)

    async def raw(_disk, _volume, offset, length):
        data = DISK[offset:offset + length]
        for i in range(0, len(data), 16):
            yield data[i:i + 16]
        await asyncio.sleep(0.3)  # cdexp waited out an outage after the last byte, then ended the stream

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["reached_end"] and "source_waiting" not in out
    _cutting(monkeypatch, "read_failed", 19, 0, wait=0.3)  # cdexp waited, then reset the stream, every time
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["stopped"] == "read_error" and out["source_waiting"] is True and _found(out) == [285]


async def test_a_read_again_refused_as_past_end_by_its_own_code_is_the_end(monkeypatch):
    # cdexp 9e0c596 (raw-past-end) refuses a read at the end with 400 past_end: the cut stream had served it all.
    async def raw(_disk, _volume, offset, length):
        if offset >= len(DISK):
            raise srv.CdexpApiError(400, "past_end", f"the disk has {len(DISK)} bytes; offset {offset} is past its end",
                                    {"size": len(DISK)})  # with the size, as cdexp sends it (backlog item 16)
        data = DISK[offset:offset + length]
        for i in range(0, len(data), 16):
            yield data[i:i + 16]
        raise srv.CdexpApiError(0, "read_failed", "the download was cut off (ReadError)")  # every byte, then a reset

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["reached_end"] and out["stopped"] is None and _found(out) == [285, 341] and out["read_retries"] == 1


# -- cdexp_hash_range, cdexp_hash_ranges, cdexp_export_range's read ------------------------------------------------

async def test_hash_range_times_out_during_a_stall_and_says_the_source_waits(monkeypatch):
    _stalling(monkeypatch, DISK, 16, {2: LONG})
    _route(monkeypatch)
    began = time.monotonic()
    # 2 s, not 0.4: the first chunks and a poll must come before it, and a chunk 0.45 s late left no wait to say
    with pytest.raises(srv.ToolError, match="stopped after max_seconds") as caught:
        await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK), max_seconds=2)
    assert time.monotonic() - began < 20  # not the stall itself (LONG)
    assert f"(source_waiting: true: {WAITING}; {srv.STALL_WAITING_NOTE})" in str(caught.value)
    _stalling(monkeypatch, DISK, 16, {2: LONG})
    _route(monkeypatch, waiting=None)
    with pytest.raises(srv.ToolError, match="stopped after max_seconds") as caught:
        await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK), max_seconds=2)
    assert "source_waiting" not in str(caught.value)


async def test_hash_ranges_stop_during_a_stall_says_the_source_waits(monkeypatch):
    asked: list = []

    async def raw(_disk, _volume, offset, length):
        asked.append(offset)
        if offset == 100:
            await asyncio.sleep(LONG)
        yield DISK[offset:offset + length]

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    _route(monkeypatch)
    items = [srv.RangeItem(offset="0", length=50), srv.RangeItem(offset="100", length=50),
             srv.RangeItem(offset="200", length=50)]
    began = time.monotonic()
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=0.5)
    assert time.monotonic() - began < 2
    assert out["stopped"] == "max_seconds" and out["not_hashed"] == [1, 2] and len(out["items"]) == 1
    assert out["source_waiting"] is True and out["source_waiting_text"] == WAITING
    # Not waiting: the same stop, nothing said of the source.
    _route(monkeypatch, waiting=None)
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=0.5)
    assert out["stopped"] == "max_seconds" and "source_waiting" not in out
    # No stop: a wait seen before an item failed is not said.
    async def raw_failing(_disk, _volume, offset, length):
        if offset == 200:  # the last item: no later bytes clear the wait
            await asyncio.sleep(0.3)
            raise srv.CdexpApiError(0, "read_failed", "the download was cut off (ReadError)")
        yield DISK[offset:offset + length]

    monkeypatch.setattr(srv, "_raw_chunks", raw_failing)
    _route(monkeypatch)
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=5)
    assert out.get("stopped") is None and "error" in out["items"][2] and "source_waiting" not in out
    # cdexp's own timeout after a wait (a FATAL error) stops the call, and says the source waited.
    async def raw_timeout(_disk, _volume, offset, length):
        if offset == 100:
            await asyncio.sleep(0.3)
            raise srv.CdexpApiError(0, "timeout", "cdexp gui did not answer within 600 s")
        yield DISK[offset:offset + length]

    monkeypatch.setattr(srv, "_raw_chunks", raw_timeout)
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=5)
    assert out["stopped"] == "error" and out["source_waiting"] is True and out["not_hashed"] == [1, 2]


async def test_a_wait_that_ended_is_not_said_at_a_later_stop(monkeypatch):
    # The source waited, then answered: a timeout later in the read is no outage's.
    _stalling(monkeypatch, DISK, 16, {1: 0.3, 4: LONG})
    polls = _route(monkeypatch)

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["raw-read"]}, {}
        if segments[-1:] == ("bytes",):
            return {"size": len(DISK)}, {}
        polls.append(time.monotonic())
        if len(polls) > 1:
            raise RuntimeError("the later polls fail: only the bytes that came can clear the wait")
        return {"name": "d", "source_waiting": WAITING}, {}

    monkeypatch.setattr(srv.client, "get", get)
    with pytest.raises(srv.ToolError, match="stopped after max_seconds") as caught:
        await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK), max_seconds=0.2 + 0.3 + 0.1)
    assert "source_waiting" not in str(caught.value) and len(polls) >= 2


# -- cdexp_search_files ---------------------------------------------------------------------------------------------

def _files(monkeypatch, contents: list[bytes], stall: dict[int, float]) -> list:
    """Each file's download in chunks of 16 bytes; file i waits stall[i] seconds before its second chunk."""
    _selection(monkeypatch, [{"path": f"/f{i}", "ref": i, "size": len(c)} for i, c in enumerate(contents)])
    read: list = []

    async def post(*segments, body=None):
        return {"ticket": f"t{body['ref']}"}

    async def chunks(segments, ticket, params=None, headers=None):
        i = int(ticket[1:])
        read.append(i)
        for n, at in enumerate(range(0, len(contents[i]), 16)):
            if n == 1 and i in stall:
                await asyncio.sleep(stall[i])
            yield contents[i][at:at + 16]

    async def no_note(_paths):
        return {}

    async def no_refusal(*_args):
        return None

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_text_logs_note", no_note)
    monkeypatch.setattr(srv, "_search_files_too_costly", no_refusal)  # the time gate is tested elsewhere
    return read


async def _search_files(**kw):
    return await srv.cdexp_search_files(**{"disk": "d", "volume": "0", "pattern": "needle", **kw})


async def test_search_files_stops_on_time_during_a_stall_and_reads_that_file_again(monkeypatch):
    contents = [b"x" * 40 + b"needle" + b"y" * 40] * 4
    _files(monkeypatch, contents, {2: LONG})
    _route(monkeypatch)
    began = time.monotonic()
    out = await _search_files(max_seconds=0.4)
    assert time.monotonic() - began < 2
    assert out["stopped"] == "max_seconds" and out["next_offset"] == 2 and out["files_scanned"] == 2
    assert [f["path"] for f in out["files"]] == ["/f0", "/f1"] and out["matches"] == 2
    assert out["source_waiting"] is True and out["source_waiting_text"] == WAITING
    assert out["source_waiting_note"] == srv.STALL_WAITING_NOTE
    # The file the stall cut is read again, whole, from next_offset.
    read = _files(monkeypatch, contents, {})
    rest = await _search_files(offset=out["next_offset"])
    assert read == [2, 3] and rest["files_scanned"] == 2 and "source_waiting" not in rest


async def test_search_files_stall_before_max_seconds_goes_on(monkeypatch):
    # Before max_seconds a stall is waited out: the file is read whole, and the run goes on.
    contents = [b"x" * 40 + b"needle" + b"y" * 40] * 3
    _files(monkeypatch, contents, {0: 0.3})
    _route(monkeypatch)
    out = await _search_files(max_seconds=30)
    assert out["stopped"] is None and out["files_scanned"] == 3 and "source_waiting" not in out


async def test_no_files_pace_is_kept_across_a_stall(monkeypatch):
    monkeypatch.setattr(srv, "FILES_PACE_MIN", 1)
    monkeypatch.setattr(srv, "PACE_MIN_SECONDS", 0.0)
    contents = [b"x" * 40 + b"needle" + b"y" * 40] * 3
    _route(monkeypatch)
    _files(monkeypatch, contents, {0: 0.01})
    await _search_files(max_seconds=30)
    assert ("d", "0") in srv._files_run
    srv._files_run.clear()
    _files(monkeypatch, contents, {0: 0.3})
    out = await _search_files(max_seconds=30)
    assert out["files_scanned"] == 3 and srv._files_run == {} and srv._file_seconds == {}
    # With a raw pace measured, the time a file is not kept across a stall either.
    srv._search_pace[("d", "0")] = 1e6
    _files(monkeypatch, contents, {0: 0.3})
    await _search_files(max_seconds=30)
    assert srv._file_seconds == {} and srv._files_run == {}


async def test_search_files_read_timeout_says_the_source_waits(monkeypatch):
    contents = [b"x" * 40 + b"needle" + b"y" * 40] * 2
    _files(monkeypatch, contents, {})
    _route(monkeypatch)

    async def timeout(*args, **kwargs):
        watch = kwargs["watch"]
        watch.waiting = WAITING  # as a poll during the 600 s would have found
        raise srv.CdexpApiError(0, "timeout", "cdexp gui did not answer within 600 s")

    monkeypatch.setattr(srv, "_search_stream", timeout)
    out = await _search_files(max_seconds=30)
    assert out["stopped"] == "error" and out["source_waiting"] is True and "did not answer" in out["error"]


async def test_search_files_says_the_source_waited_only_at_a_stop(monkeypatch):
    contents = [b"x" * 40 + b"needle" + b"y" * 40] * 2
    _files(monkeypatch, contents, {})
    _route(monkeypatch)
    real = srv.client.chunks

    async def chunks(segments, ticket, params=None, headers=None):
        if ticket == "t1":  # the last file: no later bytes clear the wait
            await asyncio.sleep(0.3)
            raise srv.CdexpApiError(0, "read_failed", "the download was cut off (ReadError)")
        async for chunk in real(segments, ticket, params, headers):
            yield chunk

    monkeypatch.setattr(srv.client, "chunks", chunks)
    out = await _search_files(max_seconds=30)
    assert out["stopped"] is None and len(out["files_skipped"]) == 1 and "source_waiting" not in out


# -- probes ---------------------------------------------------------------------------------------------------------

async def test_a_probe_cut_short_while_the_source_waits_keeps_no_pace(monkeypatch):
    monkeypatch.setattr(srv, "PROBE_SECONDS", 0.3)
    monkeypatch.setattr(srv, "PROBE_MIN_BYTES", 16)
    _stalling(monkeypatch, DISK, 16, {4: LONG})
    _route(monkeypatch)
    # backlog item 30: no pace, and no failed probe either (PROBE_WAITED)
    assert await REAL_PROBE_PACE("d", "", 0, len(DISK)) is srv.PROBE_WAITED
    _route(monkeypatch, waiting=None)
    probed = await REAL_PROBE_PACE("d", "", 0, len(DISK))
    assert probed is not None and probed[1] == 64
    # Not cut short: no poll is made.
    _stalling(monkeypatch, DISK, 16, {1: 0.01})  # a pace needs some time
    polls = _route(monkeypatch)
    assert (await REAL_PROBE_PACE("d", "", 0, len(DISK)))[1] == len(DISK) and not polls


async def test_a_poll_that_no_longer_says_waiting_clears_it(monkeypatch):
    # Mutation check: the source's wait ended (a later poll says nothing) while the chunk is still awaited.
    _stalling(monkeypatch, DISK, 16, {19: LONG})
    polls = _route(monkeypatch)
    real_get = srv.client.get

    async def get(*segments, params=None):
        out = await real_get(*segments, params=params)
        if len(segments) == 2 and len(polls) > 1:
            return {"name": "d"}, {}
        return out

    monkeypatch.setattr(srv.client, "get", get)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4, length=len(DISK), max_seconds=0.6)
    assert out["stopped"] == "max_seconds" and len(polls) >= 2 and "source_waiting" not in out


async def test_a_stall_shorter_than_one_look_at_the_clock_still_counts(monkeypatch):
    # Mutation check: a wait measured only when its chunk came (no slice ran out) is a stall too.
    monkeypatch.setattr(srv, "STALL_SLICE", 5.0)
    monkeypatch.setattr(srv, "PACE_MIN_BYTES", 1)
    monkeypatch.setattr(srv, "PACE_MIN_SECONDS", 0.0)
    monkeypatch.setattr(srv, "PACE_NONZERO_MIN", 0.0)
    _route(monkeypatch)
    _stalling(monkeypatch, DISK, 16, {3: 0.3})
    out = await _search_bytes(pattern="needle", encodings=["utf-8"])
    assert out["reached_end"] and srv._search_pace == {}
