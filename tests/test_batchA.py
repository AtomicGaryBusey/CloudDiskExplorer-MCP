"""Backlog (2026-11-12), batch A: items 38, 19, 20 and 39.

38: cdexp d99a49b's diff-root-bytes (GET .../diff-root also gives the live files under the root and their logical
sizes' sum, from the index with no row limit): a hashed diff's folder side is sized by it, less the files its
excludes leave out, instead of the capped find under the folder, which is kept for an older cdexp only.
19: cdexp_search_file is bounded by max_seconds (the ticket's POST, each wait for a chunk, and between chunks), and
a download cut off after bytes came gives what was decided before the cut (stopped read_error).
20: a search whose read waited STALL_SECONDS or more for one chunk says so (read_waited_seconds), even when it then
finished.
39: DISK_WAITING_ERROR says when to try again where cdexp's disk answer gives retry_after; the offer checks read a
404 with unread: true as unknown, never as absent."""
from __future__ import annotations

import asyncio
import time

import pytest
from test_r1110b import GIB, _diff_place
from test_round25 import _features
from test_round28 import _generation
from test_stall import DISK, LONG, WAITING, _route, _stalling
from test_tools import _search_bytes

import clouddiskexplorer_mcp.server as srv
import virtualclock

REAL_TM_ROOT = srv._tm_root  # conftest stubs it
BACKUP = "/2026-10-01-120000.backup"
OPTIONS = {"other_disk": "b", "other_volume": "1"}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_search_pace", "_files_run", "_file_seconds"):
        monkeypatch.setattr(srv, name, {})


@pytest.fixture
async def quick(monkeypatch):
    virtualclock.install(monkeypatch, (srv, "_stall_clock"))
    monkeypatch.setattr(srv, "STALL_SECONDS", 0.15)
    monkeypatch.setattr(srv, "STALL_SLICE", 0.02)
    monkeypatch.setattr(srv, "STALL_POLL_SECONDS", 0.1)
    monkeypatch.setattr(srv, "STALL_POLL_TIMEOUT", 0.1)
    monkeypatch.setattr(srv, "PRE_STREAM_MIN_SECONDS", 0.05)


# -- 38: diff-root-bytes ---------------------------------------------------------------------------------------------

def _file(path, size, **more):
    return {"path": path, "kind": "file", "size": size, **more}


def _bytes_gate(monkeypatch, answers: dict, listings: dict | None = None, features=("diff-root-route", "diff-root-bytes")):
    """Two 10 GiB remote sides; the route answering by (disk, volume) from answers (a dict, or an exception); finds by
    (disk, under) from listings. Records the finds asked and the route's calls."""
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    finds: list = []
    asked: list = []

    async def get(*segments, params=None):
        if len(segments) == 2:
            return {"volumes": [{"label": "1", "fs_type": "ntfs"}]}, {}
        assert segments[-1] == "diff-root", segments
        asked.append((segments[1], params))
        answer = answers[segments[1]]
        if isinstance(answer, Exception):
            raise answer
        return {"files": 1, "deleted_files": 0, **answer}, {}

    async def select(disk, volume, pattern, deleted, under, kind, exclude, *rest, **kw):
        finds.append((disk, pattern, under, kw.get("extra")))
        found = (listings or {}).get((disk, under), ([], False))
        if isinstance(found, Exception):
            raise found
        return found[0], found[1], True

    monkeypatch.setattr(srv, "_tm_root", REAL_TM_ROOT)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_select", select)
    _features(monkeypatch, list(features) + ["diff", "find-allocated", "diff-held-sizes"])
    return finds, asked


async def test_a_folder_side_is_sized_by_cdexps_total_not_a_find(monkeypatch):
    finds, asked = _bytes_gate(monkeypatch, {"a": {"root": BACKUP, "chosen": True, "files": 9, "bytes": 7 * GIB},
                                             "b": {"root": "/", "chosen": False, "files": 3, "bytes": 1}})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    # Backlog item 53: side B, compared from its whole volume, is sized by the route's total for root "/" too
    assert f"come to {7 * GIB} and 1 bytes" in refused
    assert (" Side A is compared from a folder: its files are counted by cdexp's total of their sizes under it (each "
            "hard link's name counted, an upper bound).") in refused
    assert " Side B is compared from its whole volume: its files are counted by cdexp's total" in refused
    assert "one find" not in refused
    assert finds == []  # no find under the folder: no excludes, and the total came from the route
    assert ("a", None) in asked and ("b", {"root": "/"}) in asked


async def test_the_total_is_less_the_excluded_files_matched_relative_to_the_folder(monkeypatch):
    listing = [_file(BACKUP + "/Users/u/VM.vmdk", 2 * GIB, allocated=9 * GIB),  # logical size taken off, not allocated
               _file("/VM.vmdk", 5 * GIB),  # outside the folder: not in cdexp's total
               # outside it too, though its path less the folder's length reads as the pattern
               _file("/" + "x" * (len(BACKUP) - 1) + "/Users/u/VM.vmdk", 1 * GIB),
               _file(BACKUP + "/Users/u/VM.vmdk", 4 * GIB, stream="x")]  # a stream is not a file of its own
    finds, _ = _bytes_gate(monkeypatch, {"a": {"root": BACKUP, "bytes": 7 * GIB}, "b": {"root": "/"}},
                           {("a", BACKUP + "/Users/u"): (listing, False)})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "exclude": ["/Users/u/VM.vmdk"]})
    assert f"come to {5 * GIB} and" in refused
    assert f", less the {2 * GIB} bytes of files its excludes leave out." in refused
    assert ("a", "VM.vmdk", BACKUP + "/Users/u", None) in finds  # allocated never asked for under a folder


async def test_a_pattern_with_a_wildcard_first_is_found_under_the_folder_itself(monkeypatch):
    listing = [_file(BACKUP + "/x.iso", 3 * GIB)]
    finds, _ = _bytes_gate(monkeypatch, {"a": {"root": BACKUP + "/", "bytes": 8 * GIB}, "b": {"root": "/"}},
                           {("a", BACKUP): (listing, False)})
    monkeypatch.setattr(srv, "_tm_root", lambda *a: _const(BACKUP + "/"))
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "exclude": ["/*.iso"]})
    assert f"come to {5 * GIB} and" in refused
    assert finds[0][2] == BACKUP


async def _const(value):
    return value


async def test_a_small_total_alone_starts_nothing(monkeypatch):
    _bytes_gate(monkeypatch, {"a": {"root": BACKUP, "bytes": 3}, "b": {"root": BACKUP, "bytes": 4}})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert "come to 3 and 4 bytes" in refused and srv.DIFF_FETCH_MORE in refused


@pytest.mark.parametrize("answer", [
    {"root": BACKUP},  # no bytes
    {"root": BACKUP, "bytes": True},
    {"root": BACKUP, "bytes": -1},
    {"root": BACKUP, "bytes": "7 GiB"},  # cdexp adoptions (2026-11-13): a decimal text is a number now
    srv.CdexpApiError(409, "not_indexed", "x"),
])
async def test_no_total_counts_the_whole_volume_and_never_falls_back_to_the_find(monkeypatch, answer):
    first = {"root": BACKUP, "bytes": 1}
    seq = [first, answer]

    async def get(*segments, params=None):
        found = seq.pop(0) if segments[1] == "a" else {"root": "/"}
        if isinstance(found, Exception):
            raise found
        return found, {}

    finds, _ = _bytes_gate(monkeypatch, {})
    monkeypatch.setattr(srv.client, "get", get)
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert f"come to {10 * GIB} and {10 * GIB} bytes" in refused
    assert (" Side A is compared from a folder whose total cdexp did not give: its whole volume is counted.") in refused
    assert finds == []


async def test_a_total_for_another_root_is_not_taken(monkeypatch):
    _bytes_gate(monkeypatch, {"a": {"root": "/other", "bytes": 1}})
    assert await srv._root_bytes("a", "1", None, BACKUP) is None
    _bytes_gate(monkeypatch, {"a": {"root": BACKUP, "bytes": 1}})
    assert await srv._root_bytes("a", "1", None, BACKUP) == 1


async def test_without_the_feature_the_find_under_the_folder_stays(monkeypatch):
    finds, _ = _bytes_gate(monkeypatch, {"a": {"root": BACKUP, "bytes": 1}, "b": {"root": "/"}},
                           {("a", BACKUP): ([_file(BACKUP + "/x", 6 * GIB)], False)},
                           features=("diff-root-route",))
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert f"come to {6 * GIB} and" in refused
    assert " Side A is compared from a folder: only that folder's files are counted." in refused
    assert finds[0][:3] == ("a", "*", BACKUP)
    assert await srv._root_bytes("a", "1", None, BACKUP) is None


async def test_excluded_bytes_on_the_whole_volume_is_unchanged(monkeypatch):
    finds, _ = _bytes_gate(monkeypatch, {}, {("a", "/"): ([_file("/VM.vmdk", 2, allocated=3)], False)})
    assert await srv._excluded_bytes("a", "1", ["/VM.vmdk"]) == 3
    assert finds[-1] == ("a", "VM.vmdk", "/", {"allocated": 1})


# -- 19: cdexp_search_file's max_seconds -----------------------------------------------------------------------------

def _download(monkeypatch, data: bytes, chunk: int = 16, at: dict | None = None, cut_at: int | None = None,
              cut: str = "read_failed", hang_post: float = 0.0):
    """cdexp's download of one file: chunks of `chunk`, waiting at[n] seconds before chunk n, cut off with code
    `cut` before chunk `cut_at`."""
    at = at or {}

    async def post(*segments, body=None):
        if hang_post:
            await asyncio.sleep(hang_post)
        return {"ticket": "t"}

    async def chunks(segments, ticket, params=None, headers=None):
        for n, i in enumerate(range(0, len(data), chunk)):
            if n in at:
                await asyncio.sleep(at[n])
            if n == cut_at:
                raise srv.CdexpApiError(0, cut, "the download was cut off (ReadError)")
            yield data[i:i + chunk]

    async def no_note(_paths):
        return {}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_text_logs_note", no_note)


async def _older_cdexp():
    return []  # no download-range: a cut is not read on (batch B, item 14, reads on where it is declared)


async def _search_file(**kw):
    args = dict(disk="d", volume="0", path="/f", pattern="needle", regex=False, multiline=True, dotall=False,
                case_sensitive=False, encodings=["utf-8"], ref=None, stream="", variant="", max_matches=50, context=4,
                scan_max_bytes=srv.SEARCH_DEFAULT_SCAN, count_only=False, distinct=False, groups=False,
                max_seconds=300)
    return await srv.cdexp_search_file(**{**args, **kw})


async def test_search_file_stops_on_time_during_a_stall_and_says_the_source_waits(monkeypatch, quick):
    _download(monkeypatch, DISK, at={19: LONG})  # 304 bytes arrive: past the first needle, then nothing
    _route(monkeypatch)
    began = time.monotonic()
    out = await _search_file(max_seconds=0.4)
    assert time.monotonic() - began < 3
    assert out["stopped"] == "max_seconds" and [m["offset"] for m in out["matches"]] == [285]
    assert out["scanned_bytes"] == 304 and out["reached_end"] is False
    assert out["note"] == srv.SEARCH_FILE_NOTES["max_seconds"]
    assert out["source_waiting"] is True and out["source_waiting_text"] == WAITING
    assert out["read_waited_seconds"] >= 0
    assert out["read_waited_note"] == srv.READ_WAITED_NOTE + srv.READ_WAITED_SOURCE


async def test_search_file_stops_between_chunks_once_the_time_is_up(monkeypatch, quick):
    _download(monkeypatch, DISK, at={n: 0.03 for n in range(30)})  # a slow flow, never a stall
    _route(monkeypatch, waiting=None)
    out = await _search_file(max_seconds=0.2)
    assert out["stopped"] == "max_seconds" and out["scanned_bytes"] < len(DISK)
    assert "read_waited_seconds" not in out and "source_waiting" not in out


async def test_search_file_past_its_time_on_a_slow_first_chunk_still_reads_it(monkeypatch, quick):
    _download(monkeypatch, DISK, at={0: 0.1})  # under STALL_SECONDS, past the deadline
    _route(monkeypatch, waiting=None)
    monkeypatch.setattr(srv, "STALL_SECONDS", 5.0)
    out = await _search_file(max_seconds=0.01)
    assert out["scanned_bytes"] >= 16 and out["stopped"] == "max_seconds"


async def test_a_wait_after_bytes_ends_at_the_deadline_short_of_a_stall(monkeypatch, quick):
    monkeypatch.setattr(srv, "STALL_SECONDS", 5.0)
    _download(monkeypatch, DISK, at={19: 1.0})  # under STALL_SECONDS, but past max_seconds once bytes came
    _route(monkeypatch, waiting=None)
    began = time.monotonic()
    out = await _search_file(max_seconds=0.3)
    assert time.monotonic() - began < 0.8 and out["scanned_bytes"] == 304 and out["stopped"] == "max_seconds"


async def test_a_stall_before_any_byte_is_the_calls_error(monkeypatch, quick):
    _download(monkeypatch, DISK, at={0: LONG})
    _route(monkeypatch)
    with pytest.raises(srv.ToolError) as raised:
        await _search_file(max_seconds=0.3)
    assert "nothing of the file was read within max_seconds" in str(raised.value)
    assert WAITING in str(raised.value)


async def test_a_ticket_that_does_not_come_is_bounded(monkeypatch, quick):
    _download(monkeypatch, DISK, hang_post=LONG)
    _route(monkeypatch)
    began = time.monotonic()
    with pytest.raises(srv.ToolError) as raised:
        await _search_file(max_seconds=0.2)
    assert time.monotonic() - began < 2
    assert str(raised.value).startswith("cdexp did not issue the file's download within 0.2 s") and WAITING in str(
        raised.value)


@pytest.mark.parametrize("code", ["read_failed", "timeout"])
async def test_a_cut_after_bytes_gives_what_was_decided(monkeypatch, code):
    monkeypatch.setattr(srv, "_features", _older_cdexp)
    # The cut comes after chunk 21 (352 bytes): the needle at 341 ends at 347, within the hold of the cut: left out.
    _download(monkeypatch, DISK, cut_at=22, cut=code)
    out = await _search_file()
    assert out["stopped"] == "read_error" and out["read_error"] == code and out["scanned_bytes"] == 352
    assert [m["offset"] for m in out["matches"]] == [285]
    assert out["note"] == srv.SEARCH_FILE_NOTES["read_error"]


async def test_a_cut_stays_a_read_error_when_the_last_feed_fills_max_matches(monkeypatch):
    monkeypatch.setattr(srv, "_features", _older_cdexp)
    # The match at 285 waits for its 48 bytes of after-context when the cut comes at 304; the final feed gives it, and
    # fills max_matches: the stop is still the cut's.
    _download(monkeypatch, DISK, cut_at=19)
    out = await _search_file(max_matches=1, context=48)
    assert out["stopped"] == "read_error" and [m["offset"] for m in out["matches"]] == [285]


async def test_a_cut_far_from_a_match_keeps_it(monkeypatch):
    monkeypatch.setattr(srv, "_features", _older_cdexp)
    _download(monkeypatch, DISK, cut_at=24)  # 384 bytes: both needles decided
    out = await _search_file()
    assert out["stopped"] == "read_error" and [m["offset"] for m in out["matches"]] == [285, 341]


@pytest.mark.parametrize("cut_at, code", [(0, "read_failed"), (3, "not_found")])
async def test_a_cut_before_any_byte_or_another_code_is_raised(monkeypatch, cut_at, code):
    _download(monkeypatch, DISK, cut_at=cut_at, cut=code)
    with pytest.raises(srv.ToolError):
        await _search_file()


async def test_count_only_at_a_time_stop_counts_before_counted_before(monkeypatch, quick):
    _download(monkeypatch, DISK, at={19: LONG})
    _route(monkeypatch, waiting=None)
    out = await _search_file(max_seconds=0.3, count_only=True)
    assert out["count"] == 1 and out["counted_before"] <= 304 and out["stopped"] == "max_seconds"
    assert out["note"] == srv.SEARCH_FILE_NOTES["max_seconds"] + ". The counts are of the matches starting before " \
                                                                 "counted_before"


async def test_search_file_that_finishes_says_nothing_new(monkeypatch):
    _download(monkeypatch, DISK)
    out = await _search_file()
    assert out["reached_end"] and out["stopped"] is None and [m["offset"] for m in out["matches"]] == [285, 341]
    assert not {"read_error", "read_waited_seconds", "source_waiting", "note"} & set(out)


async def test_search_files_still_raises_a_cut(monkeypatch):
    # cdexp_search_files gives no deadline: a cut is the file's error there, as before.
    _download(monkeypatch, DISK, cut_at=22)
    patterns = srv._needles("needle", ["utf-8"], False, False, True, False)[1]
    with pytest.raises(srv.CdexpApiError):
        await srv._search_stream("d", "0", {"path": "/f"}, patterns, 4, 50, 1 << 20, watch=srv._Watch("d"))


# -- 20: read_waited_seconds on a finished search_bytes ----------------------------------------------------------------

async def test_search_bytes_that_waited_out_a_stall_and_finished_says_so(monkeypatch, quick):
    _stalling(monkeypatch, DISK, 16, {5: 0.3})
    _route(monkeypatch)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["reached_end"] and [m["offset"] for m in out["matches"]] == [285, 341]
    assert out["read_waited_seconds"] == 0  # whole seconds of the longest wait
    assert out["read_waited_note"] == srv.READ_WAITED_NOTE + srv.READ_WAITED_SOURCE
    assert "source_waiting" not in out  # it is no longer waiting: bytes came


async def test_a_wait_the_source_did_not_explain_has_the_short_note(monkeypatch, quick):
    _stalling(monkeypatch, DISK, 16, {5: 0.3})
    _route(monkeypatch, waiting=None)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert out["read_waited_note"] == srv.READ_WAITED_NOTE


async def test_no_stall_no_word(monkeypatch, quick):
    _stalling(monkeypatch, DISK, 16, {5: 0.05})
    _route(monkeypatch)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=4)
    assert "read_waited_seconds" not in out and "read_waited_note" not in out


async def test_search_bytes_keeps_room_for_the_waited_note(monkeypatch):
    seen: list = []
    real = srv._size

    def size(value):
        if isinstance(value, dict) and "source_waiting_note" in value:
            seen.append(value.get("read_waited_note"))
        return real(value)

    _stalling(monkeypatch, DISK, 16, {})
    _route(monkeypatch, waiting=None)
    monkeypatch.setattr(srv, "_size", size)
    await _search_bytes(pattern="needle", encodings=["utf-8"], length=len(DISK))
    assert seen and set(seen) == {srv.READ_WAITED_MAX}


def test_watch_waited_reads_the_longest_wait():
    watch = srv._Watch("d")
    assert watch.waited() == {}
    watch.longest = srv.STALL_SECONDS + 2.7
    assert watch.waited() == {"read_waited_seconds": int(srv.STALL_SECONDS + 2.7),
                              "read_waited_note": srv.READ_WAITED_NOTE}
    watch.refused(srv.CdexpApiError(503, "source_waiting", "x", {"source_waiting": "w"}))
    watch.waiting = None
    assert watch.waited()["read_waited_note"].endswith(srv.READ_WAITED_SOURCE)


# -- 39: retry_after in DISK_WAITING_ERROR; unread 404s in the offer checks ---------------------------------------------

@pytest.mark.parametrize("info, words", [
    ({"retry_after": 7}, "Try again in about 7 s; a later answer may give a new time"),
    ({"retry_after": True}, "Try again in a few minutes"),
    ({"retry_after": 0}, "Try again in a few minutes"),
    ({}, "Try again in a few minutes"),
    (None, "Try again in a few minutes"),
])
def test_disk_waiting_error_says_when(info, words):
    assert srv._disk_waiting_error("pc", info) == (
        "cdexp is waiting out an outage of disk 'pc''s source, so its volumes are not listed just now. "
        f"{words} (cdexp_disk_info says when source_waiting is gone)")


def _skipped(monkeypatch, retry_after=None):
    info = {"name": "pc", "layout_skipped": True, "source_waiting": "w",
            **({"retry_after": retry_after} if retry_after is not None else {})}

    async def get(*segments, params=None):
        if segments == ("disks", "pc"):
            return info, {}
        if segments == ("disks",):
            return [{"name": "pc"}], {}
        if segments == ("info",):
            return {"features": []}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)


async def test_triage_while_the_layout_is_skipped_says_when(monkeypatch):
    _skipped(monkeypatch, 12)
    with pytest.raises(srv.ToolError) as raised:
        await srv._triage("pc", "1")
    assert "Try again in about 12 s" in str(raised.value)


async def test_export_header_while_the_layout_is_skipped_says_when(monkeypatch):
    _skipped(monkeypatch, 9)
    with pytest.raises(srv.ToolError) as raised:
        await srv._export_header("pc", "1")
    assert "Try again in about 9 s" in str(raised.value)


async def test_a_disk_wide_recovered_search_says_when(monkeypatch):
    _skipped(monkeypatch, 5)

    async def job(job_id):
        return {"analysis": "fat-orphans", "status": "done", "disk": "pc", "volume": "1"}

    async def start(disk, volume):
        return None

    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_volume_start", start)
    with pytest.raises(srv.ToolError) as raised:
        await srv._recovered_job("pc", "", "1-1")
    assert "Try again in about 5 s" in str(raised.value)
    assert await srv._layout_unknown("pc") is True


def _unread(message="no such entry"):
    return srv.CdexpApiError(404, "not_found", message, {"unread": True})


@pytest.mark.parametrize("error, expected", [(_unread(), None), (srv.CdexpApiError(404, "not_found", "x"), False)])
async def test_a_packages_check_reads_an_unread_404_as_unknown(monkeypatch, error, expected):
    _generation(monkeypatch)
    monkeypatch.setattr(srv, "_has_cache", {})

    async def fs_type(disk, volume):
        return "ext4"

    async def get(*segments, params=None):
        assert segments[-1] == "entry"
        raise error

    monkeypatch.setattr(srv, "_fs_type", fs_type)
    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._volume_check("pc", "1", "linux-packages") is expected
    assert (len(srv._has_cache) == 1) is (expected is not None)  # an unknown answer is never cached


@pytest.mark.parametrize("error, expected", [(_unread(), None), (srv.CdexpApiError(404, "not_found", "x"), [])])
async def test_a_capture_check_reads_an_unread_404_as_unknown(monkeypatch, error, expected):
    async def post(*segments, body=None):
        raise error

    monkeypatch.setattr(srv.client, "post", post)
    assert await srv._captures_among("pc", "1", ["/u/a.pcap"]) == expected


async def test_an_etc_missing_under_an_unread_folder_is_doubted(monkeypatch):
    async def fs_type(disk, volume):
        return "ext"

    async def get(*segments, params=None):
        raise _unread()

    monkeypatch.setattr(srv, "_fs_type", fs_type)
    monkeypatch.setattr(srv.client, "get", get)
    out = await srv._etc_doubt("web", "2")
    assert out == {"etc_note": srv.ETC_DOUBT_NOTE.format(why=srv.ETC_UNREAD_WHY)}


def test_unread_404_reads_only_cdexps_flag():
    assert srv._unread_404(_unread())
    assert not srv._unread_404(srv.CdexpApiError(404, "not_found", "x", {"unread": "true"}))
    assert not srv._unread_404(srv.CdexpApiError(404, "not_indexed", "x", {"unread": True}))
    assert not srv._unread_404(ValueError("x"))


async def test_find_under_a_folder_missing_under_an_unread_one_claims_no_absence(call, monkeypatch):
    async def get(*segments, params=None):
        if segments[-1] == "find":
            return [], {}
        if segments[-1] == "entry":
            raise _unread()
        if segments == ("info",):
            return {"features": ["find-filters"]}, {}
        if segments == ("disks", "web"):
            return {"volumes": [{"label": "2", "fs_type": "ext"}]}, {}
        if segments == ("jobs",):
            return [], {}
        raise AssertionError(segments)

    async def server_side(disk, volume):
        return True

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_find_filters_server_side", server_side)
    out = await call("cdexp_find", disk="web", volume="2", under="/usr/php")
    assert out["under_note"] == srv.UNDER_UNREAD_NOTE
