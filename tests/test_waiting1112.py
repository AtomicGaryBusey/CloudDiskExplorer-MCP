"""Backlog (2026-11-12), items 18 and 22: cdexp a8fe9d0 (raw-lock-per-chunk) and a9865a5 (volume-source-waiting)
answer 503 {code: source_waiting, retry: true, source_waiting: TEXT} within about a second where a call would queue
behind another read of the disk that waits out an outage of its source; a cdexp without them queues the call. The
error is retryable everywhere: its text says so, a run of files or ranges stops on it (resumable) rather than failing
each item, a volume check answered by it is unknown (never cached), an offer decided on it is left out, and the calls
made before a stream (the 1-byte size read) are bounded by what is left of max_seconds."""
from __future__ import annotations

import asyncio
import time

import pytest
from test_round26 import BURN, Volume, _kinds
from test_round28 import _burn_rows, _generation
from test_stall import DISK, LONG, WAITING, _files, _found, _route, _stalling
from test_tools import _search_bytes

import clouddiskexplorer_mcp.server as srv
import virtualclock
from clouddiskexplorer_mcp.client import CdexpApiError


def _waiting(text: str | None = WAITING) -> CdexpApiError:
    """cdexp's 503, as its _layout and fs_locked raise it."""
    return CdexpApiError(503, "source_waiting", f"volume 0 of d is held by a read waiting out an outage of its "
                         f"source: {text}. Try again when it has ended", {"retry": True, "source_waiting": text})


@pytest.fixture(autouse=True)
async def quick(monkeypatch):
    virtualclock.install(monkeypatch, (srv, "_stall_clock"))
    monkeypatch.setattr(srv, "STALL_SECONDS", 0.15)
    monkeypatch.setattr(srv, "STALL_SLICE", 0.02)
    monkeypatch.setattr(srv, "STALL_POLL_SECONDS", 0.1)
    monkeypatch.setattr(srv, "STALL_POLL_TIMEOUT", 0.1)
    monkeypatch.setattr(srv, "PRE_STREAM_MIN_SECONDS", 0.05)
    for name in ("_search_pace", "_files_run", "_file_seconds", "_has_cache", "_runs", "_job_wanted", "_burn_noted",
                 "_cost_tokens", "_job_options"):
        monkeypatch.setattr(srv, name, {})


# -- the error's text ------------------------------------------------------------------------------------------------

def test_the_error_says_to_try_again_later_and_is_cut():
    text = srv._describe(_waiting("x" * 5000 + "\x1b[31m"))
    assert text.endswith("[source_waiting]; " + srv.SOURCE_WAITING_NOTE)
    assert len(text) == srv.SOURCE_WAITING_MESSAGE_MAX + len(" [source_waiting]; " + srv.SOURCE_WAITING_NOTE)
    short = srv._describe(_waiting("waiting 30 s\x1b[2J"))
    assert "\\x1b[2J" in short and "\x1b" not in short  # cdexp's text, its control characters escaped
    # Another code keeps its own note, not this one, and its whole text.
    assert srv.SOURCE_WAITING_NOTE not in srv._describe(CdexpApiError(503, "source_unreachable", "no answer"))
    assert len(srv._describe(CdexpApiError(400, "bad_request", "y" * 5000))) > 5000


async def test_a_volume_route_refused_as_waiting_fails_the_call_with_the_note(monkeypatch):
    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["raw-read"]}, {}
        raise _waiting()

    monkeypatch.setattr(srv.client, "get", get)
    with pytest.raises(srv.ToolError) as caught:
        await srv.cdexp_read_bytes(disk="d", volume="0", offset="0", length=16)
    assert "[source_waiting]; " + srv.SOURCE_WAITING_NOTE in str(caught.value) and WAITING in str(caught.value)


# -- runs of files and ranges ----------------------------------------------------------------------------------------

def _refusing_files(monkeypatch, contents: list[bytes], refused: int) -> list:
    read = _files(monkeypatch, contents, {})
    real = srv.client.chunks

    async def chunks(segments, ticket, params=None, headers=None):
        if ticket == f"t{refused}":
            read.append(refused)
            raise _waiting()
        async for chunk in real(segments, ticket, params, headers):
            yield chunk

    monkeypatch.setattr(srv.client, "chunks", chunks)
    return read


async def test_search_files_stops_at_the_file_cdexp_refused_and_reads_it_again(monkeypatch):
    contents = [b"x" * 40 + b"needle" + b"y" * 40] * 4
    _route(monkeypatch, waiting=None)  # no poll is needed: the refusal carries cdexp's text
    _refusing_files(monkeypatch, contents, 2)
    out = await srv.cdexp_search_files(disk="d", volume="0", pattern="needle", max_seconds=30)
    assert out["stopped"] == "source_waiting" and out["next_offset"] == 2 and out["files_scanned"] == 2
    assert srv.STOP_NOTES["source_waiting"] in out["notes"] and out["files_skipped"] == []
    assert out["source_waiting"] is True and out["source_waiting_text"] == WAITING and "error" not in out
    read = _files(monkeypatch, contents, {})
    rest = await srv.cdexp_search_files(disk="d", volume="0", pattern="needle", offset=out["next_offset"])
    assert read == [2, 3] and rest["files_scanned"] == 2 and "source_waiting" not in rest


async def test_search_files_other_errors_still_skip_one_file(monkeypatch):
    contents = [b"x" * 40 + b"needle" + b"y" * 40] * 3
    _route(monkeypatch, waiting=None)
    _files(monkeypatch, contents, {})
    real = srv.client.chunks

    async def chunks(segments, ticket, params=None, headers=None):
        if ticket == "t1":
            raise CdexpApiError(404, "not_found", "gone")
        async for chunk in real(segments, ticket, params, headers):
            yield chunk

    monkeypatch.setattr(srv.client, "chunks", chunks)
    out = await srv.cdexp_search_files(disk="d", volume="0", pattern="needle", max_seconds=30)
    assert out["stopped"] is None and out["files_scanned"] == 2 and len(out["files_skipped"]) == 1


async def test_hash_ranges_stop_at_the_item_cdexp_refused(monkeypatch):
    async def raw(_disk, _volume, offset, length):
        if offset == 100:
            raise _waiting("waiting 60 s, try 3 of 4")
        yield DISK[offset:offset + length]

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    _route(monkeypatch, waiting=None)
    items = [srv.RangeItem(offset="0", length=50), srv.RangeItem(offset="100", length=50),
             srv.RangeItem(offset="200", length=50)]
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=30)
    assert out["stopped"] == "source_waiting" and out["not_hashed"] == [1, 2] and len(out["items"]) == 1
    assert out["note"] == srv.RANGES_STOP["source_waiting"] and out["next_index"] == 1 and "error" not in out
    assert out["source_waiting"] is True and out["source_waiting_text"] == "waiting 60 s, try 3 of 4"
    # cdexp gave no text: a fixed one, never nothing.
    async def raw_unsaid(_disk, _volume, offset, length):
        if offset == 100:
            raise _waiting(None)
        yield DISK[offset:offset + length]

    monkeypatch.setattr(srv, "_raw_chunks", raw_unsaid)
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=30)
    assert out["stopped"] == "source_waiting" and out["source_waiting_text"] == srv.SOURCE_WAITING_UNSAID
    # A long text is cut, as a poll's is.
    async def raw_long(_disk, _volume, offset, length):
        if offset == 100:
            raise _waiting("w" * 5000)
        yield DISK[offset:offset + length]

    monkeypatch.setattr(srv, "_raw_chunks", raw_long)
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=30)
    assert out["source_waiting_text"] == "w" * srv.STALL_TEXT_MAX


async def test_a_batch_of_files_gives_the_refused_file_its_error_with_the_note(monkeypatch):
    posted: list = []

    async def post(*segments, body=None):
        posted.append(body["path"])
        if body["path"] == "/b":
            raise _waiting()
        return {"ticket": "t"}

    async def chunks(segments, ticket, params=None, headers=None):
        yield b"hello"

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    out = await srv.cdexp_read_files(disk="d", volume="0", paths=["/a", "/b", "/c"])
    errors = {i["path"]: i.get("error") for i in out["items"]}
    assert posted == ["/a", "/b", "/c"] and errors["/a"] is None and errors["/c"] is None
    assert srv.SOURCE_WAITING_NOTE in errors["/b"]


def _registry(monkeypatch, refused: str):
    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["registry"]}, {}
        key = params.get("key")
        if key is None:
            return {"subkeys": [{"name": n} for n in "ABC"], "values": []}, {}
        if key == refused:
            raise _waiting()
        return {"values": [{"name": "v", "type": "REG_SZ", "data": key}]}, {}

    async def features():
        return ["registry"]

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", features)


async def test_registry_subkey_values_stop_at_the_subkey_cdexp_refused(monkeypatch):
    _registry(monkeypatch, "B")
    out = await srv.cdexp_registry(disk="d", volume="0", hive="/SYSTEM", subkey_values=True)
    assert [s["name"] for s in out["subkeys"]] == ["A"] and out["next_subkey_offset"] == 1
    assert out["stopped"] == "source_waiting" and out["note"] == srv.REG_SUBKEY_NOTES["source_waiting"]
    assert out["source_waiting"] is True and out["source_waiting_text"] == WAITING
    # The first subkey refused: nothing to give, so the call's error, with its note.
    _registry(monkeypatch, "A")
    with pytest.raises(srv.ToolError, match="source_waiting"):
        await srv.cdexp_registry(disk="d", volume="0", hive="/SYSTEM", subkey_values=True)


# -- volume checks and offers ----------------------------------------------------------------------------------------

STICKY = "/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"


class WaitingVolume(Volume):
    """A Volume whose find route answers 503 source_waiting for the patterns in `waiting`."""

    def __init__(self, waiting=(), **kwargs):
        super().__init__(**kwargs)
        self.waiting = set(waiting)

    def answer(self, segments, params):
        if segments[-1] == "find" and params.get("pattern") in self.waiting:
            self.asked.append(("find", segments[3], params["pattern"]))
            raise _waiting()
        return super().answer(segments, params)


def _volume(monkeypatch, volume: Volume):
    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [], {}
        if segments[0] == "disks":
            return volume.answer(segments, params)
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)


async def test_a_volume_check_answered_as_waiting_is_unknown_and_not_cached(monkeypatch):
    volume = WaitingVolume(waiting={"Logs"}, entries=[srv.VISTA_LOGS])
    _volume(monkeypatch, volume)
    assert await srv._volume_check("pc", "2", "vista") is None and srv._has_cache == {}
    volume.waiting.clear()
    assert await srv._volume_check("pc", "2", "vista") is True and list(srv._has_cache.values()) == [True]


async def test_an_offer_decided_on_a_waiting_answer_is_left_out(monkeypatch):
    _burn_rows(monkeypatch)
    volume = WaitingVolume(waiting={"Logs"}, entries=[srv.VISTA_LOGS])
    _volume(monkeypatch, volume)
    out = await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")
    assert _kinds(out) == [] and out["offers_waiting_note"] == srv.OFFERS_WAITING_NOTE
    volume.waiting.clear()
    out = await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")
    assert _kinds(out) == ["evtx"] and "offers_waiting_note" not in out
    # The note rides with the calls merged into a page.
    merged: dict = {}
    srv._merge_calls(merged, {"offers_waiting_note": srv.OFFERS_WAITING_NOTE})
    assert merged == {"offers_waiting_note": srv.OFFERS_WAITING_NOTE}


async def test_an_offer_whose_shadow_hold_back_was_answered_as_waiting_is_left_out(monkeypatch):
    # The volume check answers; the copy's System.evtx (whether the live run's rows hold the copy's) is refused. That
    # unknown answer had kept the offer (offered on a guess); it is left out now.
    _burn_rows(monkeypatch)
    volume = WaitingVolume(waiting={"System.evtx"}, entries=[srv.VISTA_LOGS], volumes=("2", "2@vss1"))
    _volume(monkeypatch, volume)
    out = await srv._next_calls([{"path": BURN}], "pc", "2@vss1", "lnk")
    assert _kinds(out) == [] and "offers_waiting_note" in out
    assert ("find", "2@vss1", "System.evtx") in volume.asked
    volume.waiting.clear()
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2@vss1", "lnk")) == ["evtx"]


async def test_a_read_instead_decided_on_a_waiting_answer_is_left_out(monkeypatch):
    # A wider evtx run on the copy covers the offer: read_instead points at its rows. The copy's System.evtx check
    # (made before) answered as waiting: the pointer is left out with the offer.
    from test_round28 import _analysis, _jobs_listed
    _burn_rows(monkeypatch)
    volume = WaitingVolume(waiting={"System.evtx"}, entries=[srv.VISTA_LOGS], volumes=("2", "2@vss1"))
    _volume(monkeypatch, volume)
    srv._remember_run("1-5", "pc", "2@vss1", "evtx", {})
    _jobs_listed(monkeypatch, [_analysis(5, "evtx", volume="2@vss1")])
    out = await srv._next_calls([{"path": BURN}], "pc", "2@vss1", "lnk")
    assert "read_instead" not in out and _kinds(out) == [] and "offers_waiting_note" in out
    volume.waiting.clear()
    out = await srv._next_calls([{"path": BURN}], "pc", "2@vss1", "lnk")
    assert [r["arguments"]["job_id"] for r in out["read_instead"]] == ["1-5"] and "offers_waiting_note" not in out


@pytest.mark.parametrize("refused, kept", [(None, ["evtx", "sticky-notes"]), ("evtx", ["sticky-notes"]),
                                            ("sticky-notes", ["evtx"])])
async def test_one_offer_left_out_keeps_the_others(monkeypatch, refused, kept):
    # A waiting answer met while deciding one why drops only the calls that why added.
    _burn_rows(monkeypatch, features=("evtx", "sticky-notes"))
    _volume(monkeypatch, WaitingVolume(entries=[srv.VISTA_LOGS], files=[STICKY]))
    real = srv._fits

    async def fits(why, disk, volume):
        fitting = await real(why, disk, volume)
        if why == refused:
            _waiting()  # made after the check, as a later helper that caught it would have: recorded all the same
        return fitting

    monkeypatch.setattr(srv, "_fits", fits)
    out = await srv._next_calls([{"path": BURN}, {"path": STICKY}], "pc", "2", "lnk")
    assert _kinds(out) == kept and ("offers_waiting_note" in out) is (refused is not None)


async def test_the_waiting_record_is_only_kept_inside_a_watch():
    _waiting()  # made outside any watch: nothing holds it
    with srv._waiting_watch() as seen:
        _waiting()
        CdexpApiError(503, "source_unreachable", "no")
        with srv._waiting_watch() as inner:
            _waiting()
        assert len(inner) == 1
    assert len(seen) == 1 and srv.waiting_seen.get() is None


# -- search_bytes' reads again --------------------------------------------------------------------------------------

def _cut_then(monkeypatch, then: BaseException | None) -> list:
    """The first stream cut after 19 chunks of 16 (read_failed); each read again refused with `then`."""
    asked: list = []

    async def raw(_disk, _volume, offset, length):
        asked.append(offset)
        if len(asked) > 1 and then is not None:
            raise then
        data = DISK[offset:offset + length]
        for n, i in enumerate(range(0, len(data), 16)):
            if n == 19 and len(asked) == 1:
                raise CdexpApiError(0, "read_failed", "the download was cut off (ReadError)")
            yield data[i:i + 16]

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    return asked


async def test_a_read_again_refused_as_waiting_stops_at_once_and_says_so(monkeypatch):
    _route(monkeypatch, waiting=None)
    asked = _cut_then(monkeypatch, _waiting())
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["stopped"] == "read_error" and out["read_error"] == "source_waiting" and _found(out) == [285]
    assert out["read_retries"] == 1 and len(asked) == 2  # not read again a second later: the wait lasts minutes
    assert out["source_waiting"] is True and out["source_waiting_text"] == WAITING
    assert out["source_waiting_note"] == srv.STALL_WAITING_NOTE
    # Another refusal before any byte of a read again uses up its retry and is read again, as before.
    asked = _cut_then(monkeypatch, CdexpApiError(0, "read_failed", "the download was cut off (ReadError)"))
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["read_retries"] == srv.RAW_RETRIES and len(asked) == 1 + srv.RAW_RETRIES
    assert out["read_error"] == "read_failed" and "source_waiting" not in out


async def test_a_first_read_refused_as_waiting_is_the_calls_error_with_the_note(monkeypatch):
    _route(monkeypatch, waiting=None)

    async def raw(_disk, _volume, offset, length):
        raise _waiting()
        yield b""  # noqa: unreachable - an async generator

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    with pytest.raises(srv.ToolError) as caught:
        await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert srv.SOURCE_WAITING_NOTE in str(caught.value)


# -- calls before a stream, bounded by max_seconds ----------------------------------------------------------------

def _slow_size(monkeypatch, hang: float, waiting: str | None = WAITING) -> list:
    """GET bytes (the size read) answers after `hang` seconds; GET disks/d says source_waiting (declared)."""
    asked: list = []

    async def has(feature):
        return feature == "disk-source-waiting"

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["raw-read", "disk-source-waiting"]}, {}
        if segments[-1:] == ("bytes",):
            asked.append(time.monotonic())
            await asyncio.sleep(hang)
            return {"size": len(DISK), "base64": "AA=="}, {}
        if segments == ("disks", "d"):
            return {"name": "d", **({"source_waiting": waiting} if waiting else {})}, {}
        if segments == ("disks",):
            return [{"name": "d", "description": "/images/d.img"}], {}
        raise CdexpApiError(404, "no_route", "not faked")

    monkeypatch.setattr(srv, "_declared", has)
    monkeypatch.setattr(srv.client, "get", get)
    return asked


@pytest.mark.parametrize("waiting", [WAITING, None])
async def test_hash_range_gives_up_the_size_read_at_max_seconds(monkeypatch, waiting):
    _slow_size(monkeypatch, LONG, waiting)
    _stalling(monkeypatch, DISK, 16, {0: LONG})  # never the real client, whatever a mutant does
    began = time.monotonic()
    with pytest.raises(srv.ToolError, match="the 1-byte read that checks") as caught:
        await srv.cdexp_hash_range(disk="d", offset="0", length=100, max_seconds=0.3)
    assert time.monotonic() - began < 1.5
    assert ("source_waiting: true: " + WAITING in str(caught.value)) is (waiting is not None)
    # runs too
    with pytest.raises(srv.ToolError, match="the 1-byte read that checks"):
        await srv.cdexp_hash_range(disk="d", runs="0+10;20+10", max_seconds=0.3)


async def test_a_size_read_with_no_time_left_still_gets_its_least_time(monkeypatch):
    # A fake clock, or a call whose earlier steps used max_seconds up: the read is still given PRE_STREAM_MIN_SECONDS.
    monkeypatch.setattr(srv, "PRE_STREAM_MIN_SECONDS", 0.5)
    _slow_size(monkeypatch, 0.1)
    assert await srv._range_size("d", "", 0, time.monotonic() - 10) == len(DISK)
    _slow_size(monkeypatch, LONG)
    began = time.monotonic()
    with pytest.raises(srv.PreStreamTimeout, match="within 0.5 s"):
        await srv._range_size("d", "", 0, time.monotonic() - 10)
    assert 0.45 < time.monotonic() - began < 1.5


async def test_the_size_read_and_the_read_share_max_seconds(monkeypatch):
    _slow_size(monkeypatch, 0.6, None)
    _stalling(monkeypatch, DISK, 16, {1: LONG})
    for tool, kw in ((srv.cdexp_hash_range, {"offset": "0", "length": 100}),
                     (srv.cdexp_hash_range, {"runs": "0+100"})):
        began = time.monotonic()
        with pytest.raises(srv.ToolError, match="stopped after max_seconds"):
            await tool(disk="d", max_seconds=1.0, **kw)
        assert time.monotonic() - began < 1.4  # not 0.6 s and then a whole max_seconds more


async def test_hash_ranges_bounds_its_first_size_read(monkeypatch):
    _slow_size(monkeypatch, LONG)
    _stalling(monkeypatch, DISK, 16, {0: LONG})
    began = time.monotonic()
    with pytest.raises(srv.ToolError, match="the 1-byte read that checks"):
        await srv.cdexp_hash_ranges(disk="d", items=[srv.RangeItem(offset="0", length=10)], max_seconds=0.3)
    assert time.monotonic() - began < 1.5


async def test_read_bytes_runs_bound_the_size_read_and_share_the_time(monkeypatch):
    _slow_size(monkeypatch, LONG)
    began = time.monotonic()
    with pytest.raises(srv.ToolError, match="the 1-byte read that checks"):
        await srv.cdexp_read_bytes(disk="d", runs="0+10;20+10", max_seconds=0.3)
    assert time.monotonic() - began < 1.5
    # A size read of 0.6 s, then runs whose reads hang: the whole call within max_seconds.
    asked = _slow_size(monkeypatch, 0.6)
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1:] == ("bytes",) and asked:  # the size read was the first; the runs' reads hang
            await asyncio.sleep(LONG)
        return await real(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    began = time.monotonic()
    with pytest.raises(srv.ToolError):
        await srv.cdexp_read_bytes(disk="d", runs="0+10;20+10", max_seconds=1.0)
    assert time.monotonic() - began < 1.4


async def test_search_bytes_bounds_its_cost_checks_size_read(monkeypatch):
    # A range estimated over twice max_seconds is sized first: that read is given up at max_seconds, never queued.
    _slow_size(monkeypatch, LONG)
    _stalling(monkeypatch, DISK, 16, {0: LONG})
    began = time.monotonic()
    with pytest.raises(srv.ToolError, match="the 1-byte read that checks"):
        await _search_bytes(pattern="needle", length=10 ** 9, max_seconds=0.3)
    assert time.monotonic() - began < 1.5


async def test_search_bytes_bounds_the_size_read_for_its_estimate(monkeypatch):
    monkeypatch.setattr(srv, "RANGE_SIZE_ESTIMATE_SECONDS", 0.1)
    _slow_size(monkeypatch, LONG, None)
    _stalling(monkeypatch, DISK, 16, {4: 0.1})
    began = time.monotonic()
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], length=len(DISK), max_seconds=0.03)
    assert time.monotonic() - began < 1.0 and out["stopped"] == "max_seconds"
    assert out["range_bytes"] == len(DISK)  # sized by length, as for a size not known


async def test_export_range_bounds_its_size_read_and_shares_the_time(monkeypatch, tmp_path):
    monkeypatch.setenv("CDEXP_MCP_EXPORT_ROOT", str(tmp_path))
    _slow_size(monkeypatch, LONG)
    _stalling(monkeypatch, DISK, 16, {0: LONG})
    began = time.monotonic()
    with pytest.raises(srv.ToolError, match="the 1-byte read that checks"):
        await srv.cdexp_export_range(disk="d", offset="0", length=100, purpose="test", max_seconds=0.3)
    assert time.monotonic() - began < 1.5 and list(tmp_path.iterdir()) == []  # checked before a folder is made
    _slow_size(monkeypatch, 0.6, None)
    _stalling(monkeypatch, DISK, 16, {1: LONG})
    began = time.monotonic()
    with pytest.raises(srv.ToolError, match="stopped after max_seconds"):
        await srv.cdexp_export_range(disk="d", offset="0", length=100, purpose="test", max_seconds=1.0)
    assert time.monotonic() - began < 1.4


# The raw-ticket POST is made inside the stream (_raw_chunks is a generator): the read's own bounds already hold it.

def _slow_ticket(monkeypatch):
    _route(monkeypatch)

    async def post(*segments, body=None):
        await asyncio.sleep(LONG)

    monkeypatch.setattr(srv.client, "post", post)


async def test_a_slow_raw_ticket_is_bounded_by_the_range_tools_time(monkeypatch):
    _slow_ticket(monkeypatch)
    began = time.monotonic()
    with pytest.raises(srv.ToolError, match="stopped after max_seconds") as caught:
        await srv.cdexp_hash_range(disk="d", offset="0", length=100, max_seconds=0.4)
    assert time.monotonic() - began < 1.5 and "source_waiting: true: " + WAITING in str(caught.value)


async def test_a_slow_raw_ticket_is_bounded_by_the_searchs_time(monkeypatch):
    _slow_ticket(monkeypatch)
    began = time.monotonic()
    with pytest.raises(srv.ToolError, match="nothing from start on was searched"):
        await _search_bytes(pattern="needle", encodings=["utf-8"], length=len(DISK), max_seconds=0.1)
    assert time.monotonic() - began < 1.5
