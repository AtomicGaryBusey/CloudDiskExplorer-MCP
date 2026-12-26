"""Backlog (2026-11-13), the last low items: 46, 48, 58, 59 and 60.

46: cdexp_read_file whose max_seconds runs out mid-read gives the bytes read so far, marked partial; cdexp_hash_files
takes max_seconds, for the whole call. 48: cdexp_read_files and the capture check are bounded for the whole call; a
search_files file still flowing at max_seconds stops there; a whole-volume hashed diff takes nothing off for its
excludes where files can share extents; a find cut off by cdexp's limit decides no volume check or file state; two
decisions start one ranges job for a volume, not two. 58: a whole-volume diff side's total is capped at the volume's
size; a size or time not known is never the same file's; nonzero-map's not_live lists make not_recovered.not_live
exact; X-Cdexp-Link-Cut replaces the guess by length. 59: help for cdexp's text changes. 60: an index built beside a
job puts index_warning on ls and find until a later build is seen alone."""
from __future__ import annotations

import asyncio
import hashlib
import types
from urllib.parse import quote

import pytest
from test_adopt1113b import LIVE_MAP, _download
from test_batchA import OPTIONS, _bytes_gate
from test_batchA import _file as _row
from test_concur56 import INDEX, SAFE, Cdexp
from test_concur56 import _job as _cjob
from test_item42 import EOF_FEATURES, FILE, LONGER, SIZE, _file, _files, _search_files
from test_r1110b import GIB
from test_r1112 import MAP_JOB, _cdexp_jobs
from test_stall import _route

import clouddiskexplorer_mcp.server as srv

REAL_SHARES = srv._shares_extents  # conftest stubs it


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_tool_flags", "_flag_checked", "_incomplete", "_prefetch_stopped",
                 "_index_newest", "_not_recovered_kept"):
        monkeypatch.setattr(srv, name, {})


def _slow_chunks(monkeypatch, first: bytes | None, hang: float = 30.0):
    """Downloads that give `first` (if any), then wait `hang` seconds before anything more."""
    asked: list = []

    async def chunks(segments, ticket, params=None, headers=None):
        asked.append(ticket)
        if first:
            yield first
        await asyncio.sleep(hang)
        yield b"late"

    monkeypatch.setattr(srv.client, "chunks", chunks)
    return asked


# -- 46: read_file's time-out mid-read --------------------------------------------------------------------------------

async def test_read_file_out_of_time_mid_read_gives_the_bytes_so_far(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    _route(monkeypatch, waiting=None)
    _slow_chunks(monkeypatch, b"abcdef")
    out = await srv.cdexp_read_file(disk="d", volume="0", path="/f", max_bytes=1000, encoding="latin-1",
                                    max_seconds=1)
    assert out["bytes"] == 6 and out["partial"] is True and out["stopped"] == "max_seconds"
    assert out["truncated"] is None and out["cut_at"] == 6 and "abcdef" in str(out)
    assert out["partial_note"].startswith(srv.READ_FILE_TIME_PARTIAL.format(seconds=1))


async def test_read_file_out_of_time_mid_read_at_an_offset_cuts_at_the_files_offset(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    _route(monkeypatch, waiting=None)

    async def has(feature):
        return feature in EOF_FEATURES

    async def feats():
        return list(EOF_FEATURES)

    monkeypatch.setattr(srv, "_declared", has)
    monkeypatch.setattr(srv, "_features", feats)
    _slow_chunks(monkeypatch, b"abc")
    out = await srv.cdexp_read_file(disk="d", volume="0", path="/f", offset=100, max_bytes=1000, encoding="latin-1",
                                    max_seconds=1)
    assert out["offset"] == 100 and out["cut_at"] == 103 and out["partial"] is True


async def test_read_file_out_of_time_before_any_byte_still_fails(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    _route(monkeypatch, waiting=None)
    _slow_chunks(monkeypatch, None)
    with pytest.raises(srv.ToolError, match="not read within 1 s"):
        await srv.cdexp_read_file(disk="d", volume="0", path="/f", max_bytes=1000, encoding="latin-1", max_seconds=1)


async def test_read_file_in_time_is_not_partial(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    out = await srv.cdexp_read_file(disk="d", volume="0", path="/f", max_bytes=1000, encoding="latin-1",
                                    max_seconds=5)
    assert out["bytes"] == len(LONGER) and "partial" not in out and "stopped" not in out


# -- 46 and 48: hash_files' max_seconds, for the whole call ------------------------------------------------------------

async def _hash(paths=("/f",), **kw):
    return await srv.cdexp_hash_files(**{"disk": "d", "volume": "0", "paths": list(paths), "max_bytes": 1 << 20,
                                         "crc32": False, **kw})


async def test_hash_files_a_file_not_hashed_in_time_is_left_with_those_after_it(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    real = srv.client.chunks
    calls = {"n": 0}

    async def chunks(segments, ticket, params=None, headers=None):
        calls["n"] += 1
        if calls["n"] == 2:
            yield b"x"
            await asyncio.sleep(30)
        async for chunk in real(segments, ticket, params, headers):
            yield chunk

    monkeypatch.setattr(srv.client, "chunks", chunks)
    out = await _hash(paths=["/a", "/b", "/c"], max_seconds=1)
    assert [i["path"] for i in out["items"]] == ["/a"] and out["items"][0]["sha256"] == hashlib.sha256(
        LONGER).hexdigest()
    assert out["not_hashed"] == ["/b", "/c"] and out["next_index"] == 1 and out["stopped"] == "max_seconds"
    assert out["note"].startswith("max_seconds (1 s) ran out: call again with paths[1:]")


async def test_hash_files_begins_no_file_past_its_time(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    now = {"t": 0.0}
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: now["t"], time=lambda: 0.0))
    real = srv.client.chunks

    async def chunks(segments, ticket, params=None, headers=None):
        async for chunk in real(segments, ticket, params, headers):
            yield chunk
        now["t"] = 61.0  # the first file ends past max_seconds

    monkeypatch.setattr(srv.client, "chunks", chunks)
    out = await _hash(paths=["/a", "/b"], max_seconds=60)
    assert [i["path"] for i in out["items"]] == ["/a"] and "sha256" in out["items"][0]
    assert out["not_hashed"] == ["/b"] and out["stopped"] == "max_seconds"
    now["t"] = 0.0
    out = await _hash(paths=["/a", "/b"], max_seconds=62)  # 61 is within it
    assert [i["path"] for i in out["items"]] == ["/a", "/b"] and "stopped" not in out


async def test_hash_files_in_time_says_no_stop(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    out = await _hash(paths=["/a", "/b"])
    assert len(out["items"]) == 2 and "stopped" not in out and out["not_hashed"] == []
    assert srv.HASH_SECONDS == 3600 and srv.HASH_SECONDS_MAX == 24 * 3600


# -- 48: read_files' max_seconds -----------------------------------------------------------------------------------------

async def _read_files(paths, **kw):
    return await srv.cdexp_read_files(**{"disk": "d", "volume": "0", "paths": list(paths), "max_bytes_each": 4096,
                                         "encoding": "latin-1", **kw})


def _second_slow(monkeypatch, first: bytes | None):
    real = srv.client.chunks
    calls = {"n": 0}

    async def chunks(segments, ticket, params=None, headers=None):
        calls["n"] += 1
        if calls["n"] == 2:
            if first:
                yield first
            await asyncio.sleep(30)
        async for chunk in real(segments, ticket, params, headers):
            yield chunk

    monkeypatch.setattr(srv.client, "chunks", chunks)


async def test_read_files_a_file_out_of_time_gives_its_bytes_and_the_rest_are_left(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    _second_slow(monkeypatch, b"head")
    out = await _read_files(["/a", "/b", "/c"], max_seconds=1)
    first, second = out["items"]
    assert first["bytes"] == len(LONGER) and "partial" not in first
    assert second["path"] == "/b" and second["bytes"] == 4 and second["partial"] is True
    assert second["stopped"] == "max_seconds" and second["cut_at"] == 4 and second["truncated"] is None
    assert second["partial_note"] == srv.PARTIAL_TIME_SHORT and "truncated_note" not in second
    assert out["not_read"] == ["/c"] and out["stopped"] == "max_seconds" and out["next_index"] == 2


async def test_read_files_a_file_with_nothing_in_time_is_left_for_another_call(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    _second_slow(monkeypatch, None)
    out = await _read_files(["/a", "/b", "/c"], max_seconds=1)
    assert [i["path"] for i in out["items"]] == ["/a"] and out["not_read"] == ["/b", "/c"]
    assert out["stopped"] == "max_seconds" and "max_seconds (1 s) ran out" in out["note"]


async def test_read_files_begins_no_file_past_its_time(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    now = {"t": 0.0}
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: now["t"], time=lambda: 0.0))
    real = srv.client.chunks

    async def chunks(segments, ticket, params=None, headers=None):
        async for chunk in real(segments, ticket, params, headers):
            yield chunk
        now["t"] = 301.0

    monkeypatch.setattr(srv.client, "chunks", chunks)
    out = await _read_files(["/a", "/b"])
    assert [i["path"] for i in out["items"]] == ["/a"] and out["not_read"] == ["/b"]
    assert out["stopped"] == "max_seconds" and "partial" not in out["items"][0]


async def test_read_files_reads_on_until_the_calls_time(monkeypatch):
    seen = []
    real = srv._download_resumed

    def spy(disk, volume, body, ticket, deadline, cut, resumable, **kw):
        seen.append(deadline - srv.time.monotonic())
        return real(disk, volume, body, ticket, deadline, cut, resumable, **kw)

    _file(monkeypatch, LONGER, SIZE, 16, [])
    monkeypatch.setattr(srv, "_download_resumed", spy)
    out = await _read_files(["/a"], max_seconds=700)
    assert 695 < seen[0] <= 700 and "stopped" not in out


# -- 48: the capture check, bounded for the whole check ------------------------------------------------------------------

PCAP = bytes.fromhex("d4c3b2a1020004000000000000000000ffff000001000000") + b"\0" * 40


async def test_a_capture_check_out_of_time_is_unknown(monkeypatch):
    _file(monkeypatch, PCAP, len(PCAP), 4, [])
    monkeypatch.setattr(srv, "CHECK_SECONDS", 0.3)
    _slow_chunks(monkeypatch, b"ab")
    began = asyncio.get_running_loop().time()
    assert await srv._captures_among("d", "0", ["/a", "/b"]) is None
    assert asyncio.get_running_loop().time() - began < 2


async def test_a_capture_check_begins_no_file_past_its_time(monkeypatch):
    _file(monkeypatch, b"not a capture at all, but text", 30, 8, [])
    now = {"t": 0.0}
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: now["t"], time=lambda: 0.0))
    real = srv.client.chunks

    async def chunks(segments, ticket, params=None, headers=None):
        async for chunk in real(segments, ticket, params, headers):
            now["t"] += 16.0  # the check reads 16 bytes, two chunks: 32 s a file
            yield chunk

    monkeypatch.setattr(srv.client, "chunks", chunks)
    assert await srv._captures_among("d", "0", ["/a", "/b"]) is None
    now["t"] = 0.0
    monkeypatch.setattr(srv, "CHECK_SECONDS", 65)
    assert await srv._captures_among("d", "0", ["/a", "/b"]) == []


# -- 48: search_files, a file still flowing at max_seconds -------------------------------------------------------------

def _flowing(monkeypatch, at_chunk: int, file_index: int):
    """search_files' clock jumps past max_seconds after chunk `at_chunk` of file `file_index`."""
    now = {"t": 0.0}
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: now["t"], time=lambda: 0.0))
    real = srv.client.chunks

    async def chunks(segments, ticket, params=None, headers=None):
        i = int(ticket.split(".")[0])
        n = 0
        async for chunk in real(segments, ticket, params, headers):
            yield chunk
            n += 1
            if i == file_index and n == at_chunk:
                now["t"] = 1000.0

    monkeypatch.setattr(srv.client, "chunks", chunks)


async def test_the_first_file_still_flowing_at_max_seconds_is_kept_cut_and_the_run_goes_on_after_it(monkeypatch):
    _route(monkeypatch, waiting=None)
    _files(monkeypatch, [FILE, FILE, FILE], {})
    _flowing(monkeypatch, 4, 0)  # 80 bytes (the clock moves as the 5th chunk comes): the needle at 86 not reached
    out = await _search_files(max_seconds=500)
    [first] = out["files"]
    assert first["path"] == "/f0" and first["stopped"] == "max_seconds" and not first["reached_end"]
    assert [m["offset"] for m in first["matches"]] == [40] and first["scanned_bytes"] == 80
    assert out["stopped"] == "max_seconds" and out["next_offset"] == 1 and out["files_scanned"] == 1
    assert any("stopped scan_max_bytes, max_seconds or total_max_bytes was searched only as far" in n
               for n in out["notes"])


async def test_a_later_file_still_flowing_at_max_seconds_is_read_again_whole(monkeypatch):
    _route(monkeypatch, waiting=None)
    _files(monkeypatch, [FILE, FILE, FILE], {})
    _flowing(monkeypatch, 2, 1)
    out = await _search_files(max_seconds=500)
    assert [f["path"] for f in out["files"]] == ["/f0"] and out["files_scanned"] == 1
    assert out["stopped"] == "max_seconds" and out["next_offset"] == 1 and out["matches"] == 2


async def test_the_last_file_still_flowing_at_max_seconds_ends_the_run(monkeypatch):
    _route(monkeypatch, waiting=None)
    _files(monkeypatch, [FILE], {})
    _flowing(monkeypatch, 4, 0)
    out = await _search_files(max_seconds=500)
    assert out["files"][0]["stopped"] == "max_seconds" and out["next_offset"] is None
    assert out["stopped"] is None  # the selection was done: the file's own stopped says it was cut


async def test_search_files_in_time_reads_every_file_whole(monkeypatch):
    _route(monkeypatch, waiting=None)
    _files(monkeypatch, [FILE, FILE], {})
    out = await _search_files()
    assert out["stopped"] is None and out["files_scanned"] == 2 and all(f["stopped"] is None for f in out["files"])


# -- 48: excludes where files can share extents --------------------------------------------------------------------------

@pytest.mark.parametrize("fs, off", [("apfs", 0), ("btrfs", 0), ("xfs", 0), ("refs", 0), ("ntfs", 3), (None, 3)])
async def test_whole_volume_excludes_take_nothing_off_where_files_can_share_extents(monkeypatch, fs, off):
    monkeypatch.setattr(srv, "_shares_extents", REAL_SHARES)

    async def fs_type(disk, volume):
        return fs

    monkeypatch.setattr(srv, "_fs_type", fs_type)
    _bytes_gate(monkeypatch, {}, {("a", "/"): ([_row("/VM.vmdk", 2, allocated=3)], False)})
    assert await srv._excluded_bytes("a", "1", ["/VM.vmdk"]) == off
    # a folder side, or cdexp's logical total for "/", is taken off per file whatever the file system: its total
    # counts each clone too
    _bytes_gate(monkeypatch, {}, {("a", "/"): ([_row("/VM.vmdk", 2, allocated=3)], False)})
    assert await srv._excluded_bytes("a", "1", ["/VM.vmdk"], logical=True) == 2


# -- 48: a find cut off by cdexp's limit decides nothing -------------------------------------------------------------------

def _finds(monkeypatch, answers: dict):
    async def get(*segments, params=None):
        if segments[-1] == "find":
            rows, headers = answers[params["pattern"]]
            return rows, headers
        if segments == ("info",):  # 2026-12-23: search-db asks which database cdexp reads
            return {"features": []}, {}
        raise srv.CdexpApiError(404, "no_route", "not faked")

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_has_cache", {})


@pytest.mark.parametrize("need, pattern, rows", [
    ("vista", "Logs", []), ("search-db", "Windows.edb", []), ("outlook", "*.pst", []),
    ("sticky-file", "StickyNotes.snt", []),
])
@pytest.mark.parametrize("headers, answer", [({"X-Cdexp-Truncated": "1"}, None), ({"X-Cdexp-Truncated": "0"}, False),
                                             ({}, False), ({"X-Cdexp-Truncated": 1}, False)])
async def test_a_volume_check_cut_off_by_cdexps_limit_is_unknown(monkeypatch, need, pattern, rows, headers, answer):
    _finds(monkeypatch, {pattern: (rows, headers), "*.ost": ([], {})})
    assert await srv._volume_check("pc", "1", need) is answer


async def test_a_cut_off_find_that_found_it_still_says_so(monkeypatch):
    found = [{"path": srv.VISTA_LOGS, "kind": "dir"}]
    _finds(monkeypatch, {"Logs": (found, {"X-Cdexp-Truncated": "1"})})
    assert await srv._volume_check("pc", "1", "vista") is True


async def test_xp_checks_cut_off_are_unknown(monkeypatch):
    _finds(monkeypatch, {"Logs": ([], {}), "*.evt": ([], {"X-Cdexp-Truncated": "1"}),
                         "index.dat": ([], {"X-Cdexp-Truncated": "1"})})
    assert await srv._volume_check("pc", "1", "xp-evt") is None
    assert await srv._volume_check("pc", "1", "xp-index-dat") is None


async def test_a_file_state_or_sticky_files_cut_off_is_unknown(monkeypatch):
    log = {"path": srv.VISTA_LOGS + "/System.evtx", "kind": "file", "size": 5, "mtime": "t"}
    sticky = {"path": "/Users/u/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt", "kind": "file", "size": 3,
              "mtime": "t"}
    for cut, known in (("1", False), ("0", True)):
        _finds(monkeypatch, {"System.evtx": ([log], {"X-Cdexp-Truncated": cut}),
                             "StickyNotes.snt": ([sticky], {"X-Cdexp-Truncated": cut})})
        assert (await srv._file_state("pc", "1", srv.VISTA_LOGS + "/System.evtx") is not None) is known
        assert (await srv._sticky_files("pc", "1") is not None) is known


def test_the_unread_flag_alone_is_still_the_floor():
    assert srv._find_partial({"X-Cdexp-Truncated": "1"}) and not srv._find_unread({"X-Cdexp-Truncated": "1"})
    assert srv._find_partial({srv.UNREAD_HEADER: "1"}) and not srv._find_partial(None)


# -- 58: a size or time not known is never the same file's -------------------------------------------------------------

@pytest.mark.parametrize("change, same", [
    ({}, True), ({"size": None}, False), ({"mtime": None}, False), ({"mtime": ""}, False), ({"size": True}, False),
    ({"size": "5"}, False),
])
async def test_file_states_with_a_size_or_time_not_known_differ(monkeypatch, change, same):
    log = {"path": srv.VISTA_LOGS + "/System.evtx", "kind": "file", "size": 5, "mtime": "t", "deleted": True,
           **change}
    _finds(monkeypatch, {"System.evtx": ([log], {})})
    one = await srv._file_state("pc", "1", srv.VISTA_LOGS + "/System.evtx")
    two = await srv._file_state("pc", "1@vss1", srv.VISTA_LOGS + "/System.evtx")
    assert (one == two) is same
    sticky = {**log, "path": "/Users/u/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"}
    _finds(monkeypatch, {"StickyNotes.snt": ([sticky], {})})
    assert (await srv._sticky_files("pc", "1") == await srv._sticky_files("pc", "1@vss1")) is same


async def test_a_deleted_state_still_reads_as_deleted_with_its_size_not_known(monkeypatch):
    log = {"path": srv.SEARCH_DB_DEFAULT, "kind": "file", "size": None, "mtime": None, "deleted": True}
    _finds(monkeypatch, {"Windows.edb": ([log], {})})
    [state] = await srv._file_state("pc", "1@vss1", srv.SEARCH_DB_DEFAULT)
    assert state[3] is True and state[0] == srv.SEARCH_DB_DEFAULT.casefold()


# -- 48: one ranges job for a volume, however many decisions ask at once ------------------------------------------------

async def test_two_decisions_at_once_start_one_ranges_job(monkeypatch):
    posts: list = []

    async def post(*segments, body=None):
        posts.append(segments)
        await asyncio.sleep(0.05)  # both decisions are inside before either has a job
        return {"job": {"id": 7}}

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [{"id": 7, "status": "done", "kind": "analysis"}], {}
        return {"summary": {"ranges": True}, "rows": [{"file": "/x"}]}, {}

    async def generation():
        return 1

    async def nothing(*_a, **_k):
        return {}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_concurrent", nothing)
    one, two = await asyncio.gather(srv._log_ranges("pc", "1"), srv._log_ranges("pc", "1"))
    assert len(posts) == 1 and one == two == {"/x": {"file": "/x"}}
    await srv._log_ranges("pc", "2")
    assert len(posts) == 2


async def test_the_start_locks_are_kept_few(monkeypatch):
    monkeypatch.setattr(srv, "RANGES_KEPT", 2)

    async def post(*segments, body=None):
        raise srv.CdexpApiError(400, "bad_request", "no")

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "generation", generation)
    for volume in "1234":
        assert await srv._log_ranges("pc", volume) is None
    assert len(srv._ranges_starting) == 2 and ("1", "pc", "4") in srv._ranges_starting


# -- 58: a whole-volume side's total over the volume's size (counted since 2026-12-26) ---------------------------------------------------------

B1 = {"root": "/", "bytes": 1, "unread_dirs": 0, "unread_dirs_unnamed": 0}
ROUTE = ["diff-root-route", "diff-root-bytes", "diff-root-unread"]


async def test_a_whole_volume_total_over_the_volume_is_counted_whole(monkeypatch):
    """A diff hashes each name's file at its full size: the volume's own size is no limit."""
    _bytes_gate(monkeypatch, {"a": {**B1, "bytes": 25 * GIB}, "b": B1}, features=ROUTE)
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert f"come to {25 * GIB} and 1 bytes" in refused
    assert ("Side A is compared from its whole volume: cdexp's total of its files' sizes is more than the volume "
            "holds. A diff hashes each name's file at its full size") in refused


def test_no_side_comes_to_less_than_nothing():
    assert [srv._side_less(9, 9, 7), srv._side_less(9, 3, 7), srv._side_less(9, None, 7)] == [2, 0, 9]


@pytest.mark.parametrize("case, refused", [
    ("as it is", True), ("a total that is small", False), ("both local", False), ("an older cdexp", None), ("no known build", None),
    ("held to its builds", True)])
async def test_a_small_volume_whose_files_come_to_more_is_judged_by_them(monkeypatch, case, refused):
    """A sparse file, or many files on the same clusters: 5 GiB of files in a volume of 1 GiB."""
    monkeypatch.setattr(srv, "COST_LARGE", 4 * GIB)
    features = [] if case == "an older cdexp" else ROUTE
    _bytes_gate(monkeypatch, {"a": {**B1, "bytes": 1 if case == "a total that is small" else 5 * GIB}, "b": B1}, features=features)

    async def size(*_a):
        return GIB

    async def place(_disk):
        return "local" if case == "both local" else None

    async def unbound(builds, _sides):
        if case == "held to its builds":
            builds.update(a="1", b="2")
        return builds is not None and not builds

    monkeypatch.setattr(srv, "_volume_size", size)
    monkeypatch.setattr(srv, "_disk_place", place)
    monkeypatch.setattr(srv, "_unbound", unbound)
    builds = {} if case in ("no known build", "held to its builds") else None
    said = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True}, builds)
    if refused is None:  # nothing limits it: the volumes' sizes, said to be none
        assert f"come to {GIB} and {GIB} bytes" in said and srv.DIFF_NO_LIMIT in said and "at most" not in said
    elif refused:
        assert f"come to {5 * GIB} and 1 bytes" in said and "together), about" in said and srv.DIFF_NO_LIMIT not in said
    else:
        assert said is None


SMALL = {**B1, "bytes": 5}


@pytest.mark.parametrize("side", ["a", "b"])
@pytest.mark.parametrize("answer, options, starts", [
    ({"files": 4095}, {}, True), ({"files": 4096}, {}, False), ({"files": None}, {}, False),
    ({"files": 4000, "deleted_files": 200, "deleted_bytes": 1}, {}, True), ({"files": 4000, "deleted_files": 200, "deleted_bytes": 1}, {"deleted": True}, False),
    ({"deleted_files": None, "deleted_bytes": 1}, {"deleted": True}, False)])
async def test_many_small_files_ask_for_a_page_each(monkeypatch, side, answer, options, starts):
    """Each costs a page of the reader at least, which the sum of their sizes does not show."""
    other = {**SMALL, "deleted_bytes": 7}
    _bytes_gate(monkeypatch, {"a": other, "b": other, side: {**SMALL, **answer}}, features=[*ROUTE, "diff-root-deleted"])
    said = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, **options})
    assert (said is None) is starts
    if not starts and None not in answer.values():
        files = 1 + answer["files"] + (200 if options else 0)
        assert srv.DIFF_MANY_FILES.format(files=files) in said and srv.DIFF_NO_LIMIT not in said


@pytest.mark.parametrize("kind, starts", [("ntfs", True), ("archive", False), (None, False), (RuntimeError("no answer"), False)])
async def test_an_archive_always_asks(monkeypatch, kind, starts):
    _bytes_gate(monkeypatch, {"a": SMALL, "b": SMALL}, features=ROUTE)

    async def fs(disk, _volume):
        if disk == "b" and isinstance(kind, Exception):
            raise kind
        return kind if disk == "b" else "ntfs"

    monkeypatch.setattr(srv, "_fs_type", fs)
    said = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert said is None if starts else srv.DIFF_ARCHIVE in said


@pytest.mark.parametrize("side", ["a", "b"])
@pytest.mark.parametrize("answer, options, limited", [
    (SMALL, {}, True), ({**SMALL, "root": "/"}, {"deleted": False}, True), ({"root": "/"}, {}, False), ({**SMALL, "bytes": None}, {}, False),
    ({**SMALL, "unread_dirs": 1}, {}, False), (RuntimeError("down"), {}, False), ({**SMALL, "deleted_bytes": 7}, {"deleted": True}, True),
    (SMALL, {"deleted": True}, False), ({**SMALL, "deleted_bytes": -1}, {"deleted": True}, False)])
async def test_only_totals_of_both_sides_files_start_a_hashed_diff(monkeypatch, side, answer, options, limited):
    other = {**SMALL, "deleted_bytes": 7}
    _bytes_gate(monkeypatch, {"a": other, "b": other, side: answer}, features=[*ROUTE, "diff-root-deleted"])

    async def size(*_a):
        return 1000

    monkeypatch.setattr(srv, "_volume_size", size)
    said = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, **options})
    assert said is None if limited else srv.DIFF_NO_LIMIT in said and "at most" not in said


async def test_totals_are_no_limit_with_images_inside(monkeypatch):
    _bytes_gate(monkeypatch, {"a": SMALL, "b": SMALL}, features=ROUTE)
    said = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "into_images": True})
    assert srv.DIFF_IMAGES_UNBOUND in said and "together), about" in said and srv.DIFF_NO_LIMIT not in said


async def test_without_held_sizes_nothing_starts_a_hashed_diff(monkeypatch):
    """A file can hold more than its size in the index: until cdexp stops there, neither a total nor an estimate is a limit."""
    _bytes_gate(monkeypatch, {"a": SMALL, "b": SMALL}, features=ROUTE)
    assert await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True}) is None
    declared = srv._declared

    async def older(feature):
        return feature != "diff-held-sizes" and await declared(feature)

    monkeypatch.setattr(srv, "_declared", older)
    said = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert srv.DIFF_SIZES_NOT_HELD in said and "come to 5 and 5 bytes" in said and "at most" not in said

    async def estimated(*_a):
        return "4", 9, {"a": "1", "b": "2"}

    monkeypatch.setattr(srv, "_diff_estimated", estimated)
    said = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert "reads 9 bytes" in said and srv.DIFF_SIZES_NOT_HELD in said and "at most" not in said and "up to" not in said


async def test_deleted_files_need_a_cdexp_that_counts_them(monkeypatch):
    _bytes_gate(monkeypatch, {"a": {**SMALL, "deleted_bytes": 7}, "b": {**SMALL, "deleted_bytes": 7}}, features=ROUTE)
    assert srv.DIFF_NO_LIMIT in await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "deleted": True})


@pytest.mark.parametrize("size, starts", [(9, True), (5 * GIB, False)])
async def test_an_estimate_of_the_held_builds_is_a_limit_where_no_total_is(monkeypatch, size, starts):
    _bytes_gate(monkeypatch, {"a": {"root": "/"}, "b": {"root": "/"}}, features=ROUTE)

    async def estimated(*_a):
        return "4", size, {"a": "1", "b": "2"}

    monkeypatch.setattr(srv, "_diff_estimated", estimated)
    builds = {}
    said = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True}, builds)
    assert (said is None) is starts and builds == {"a": "1", "b": "2"}


async def test_a_whole_volume_total_at_the_volume_is_kept(monkeypatch):
    _bytes_gate(monkeypatch, {"a": {**B1, "bytes": 10 * GIB}, "b": B1}, features=ROUTE)
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert f"come to {10 * GIB} and 1 bytes" in refused and "more than the volume holds" not in refused
    assert "each hard link's name counted, an upper bound" in refused


def test_the_capped_words_name_the_excludes_taken_off():
    words = srv._side_sized("B", "/", 5, True, off=7, capped=True)
    assert "sizes, less the 7 bytes of files its excludes leave out is more than the volume holds" in words


# -- 58: not_live exact from cdexp's lists -------------------------------------------------------------------------------

LISTED = [{**LIVE_MAP[0], "not_live": "0+100", "not_live_ranges": 1},
          {**LIVE_MAP[1], "not_live": "", "not_live_ranges": 0},
          {**LIVE_MAP[2], "not_live": "2000+200;2300+100", "not_live_ranges": 2},  # 300 not live, 100 live
          {**LIVE_MAP[3], "not_live": "3010+30", "not_live_ranges": 1}]


def _declares(monkeypatch, *features):
    async def has(feature):
        return feature in features

    monkeypatch.setattr(srv, "_declared", has)


async def test_not_live_is_exact_where_cdexp_lists_where(monkeypatch):
    _declares(monkeypatch, srv.NOT_LIVE_RANGES_FEATURE)
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": LISTED},
                              "1-2": {"kind": "udf-history", "rows": [{"data_runs": "0+40;1000+100;2000+150"}]}})
    found = (await srv._not_recovered(MAP_JOB, {}))["not_recovered"]
    # run 3: 2150..2400 not placed; not live within it: 2150..2200 (50) and 2300..2400 (100)
    assert found["not_live"] == {"at_least": 60 + 0 + 150 + 30, "at_most": 60 + 0 + 150 + 30, "exact": True,
                                 "runs_by_ranges": 4}
    # by offset (round r1223, item 3: the runs come largest first, and each takes its own value)
    assert {r["offset"]: r["live_bytes"] for r in found["runs"]} == {40: 0, 1100: 400, 2150: 100, 3000: 20}


async def test_without_the_feature_the_lists_are_not_read(monkeypatch):
    _declares(monkeypatch)
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": LISTED},
                              "1-2": {"kind": "udf-history", "rows": [{"data_runs": "0+40;1000+100;2000+150"}]}})
    found = (await srv._not_recovered(MAP_JOB, {}))["not_recovered"]
    assert found["not_live"] == {"at_least": 240, "at_most": 340, "exact": False}


@pytest.mark.parametrize("row", [
    {"not_live": "2000+200;2300+100", "not_live_ranges": 3},  # cut short: more counted than listed
    {"not_live": "2000+200;2300+100", "not_live_ranges": 1},
    {"not_live": "2000+200;2300+100", "not_live_ranges": "2"},
    {"not_live": "2000+200;2300+100", "not_live_ranges": True},
    {"not_live": "2000+200;2300+100", "not_live_ranges": None},
    {"not_live": None, "not_live_ranges": 2},
    {"not_live": "2000+200,2300+100", "not_live_ranges": 2},
    {"not_live": "2000+300;2300+0", "not_live_ranges": 2},
    {"not_live": "2000+200;02300+100", "not_live_ranges": 2},
    {"not_live": "2000+200;2300+100;", "not_live_ranges": 2},
    {"not_live": "2000+200; 2300+100", "not_live_ranges": 2},
    {"not_live": "2300+100;2000+200", "not_live_ranges": 2},  # out of order
    {"not_live": "2000+200;2150+100", "not_live_ranges": 2},  # overlapping
    {"not_live": "1999+200;2300+100", "not_live_ranges": 2},  # before the run
    {"not_live": "2000+200;2301+100", "not_live_ranges": 2},  # past it
    {"not_live": "2000+200;2300+50", "not_live_ranges": 2},  # not the run's length less its live bytes
    {"not_live": "2000+200;2300+1\u0660\u0660", "not_live_ranges": 2},  # other scripts' digits
])
async def test_a_list_cut_short_or_not_cdexps_keeps_the_bounds(monkeypatch, row):
    _declares(monkeypatch, srv.NOT_LIVE_RANGES_FEATURE)
    rows = [{**LIVE_MAP[2], **row}]
    assert srv._map_not_live(rows) == {(2000, 2400): None}
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": rows},
                              "1-2": {"kind": "udf-history", "rows": [{"data_runs": "2000+150"}]}})
    found = (await srv._not_recovered(MAP_JOB, {}))["not_recovered"]
    assert found["not_live"] == {"at_least": 150, "at_most": 250, "exact": False, "runs_by_ranges": 0}


def test_the_lists_by_run():
    rows = [{**LIVE_MAP[2], "not_live": "2000+200;2300+100", "not_live_ranges": 2}, ["x"],
            {"offset": 5000, "length": 0, "not_live": "", "not_live_ranges": 0, "live_bytes": 0},
            {"offset": None, "length": 5}]
    assert srv._map_not_live(rows) == {(2000, 2400): [(2000, 2200), (2300, 2400)]}
    twice = [{**LIVE_MAP[0], "not_live": "0+100", "not_live_ranges": 1}] * 2
    assert srv._map_not_live(twice) == {(0, 100): None}
    touching = [{"offset": 0, "length": 10, "live_bytes": 0, "not_live": "0+4;4+6", "not_live_ranges": 2}]
    assert srv._map_not_live(touching) == {(0, 10): [(0, 4), (4, 10)]}
    many = ";".join(f"{i * 2}+1" for i in range(257))
    over = [{"offset": 0, "length": 514, "live_bytes": 257, "not_live": many, "not_live_ranges": 257}]
    assert srv._map_not_live(over) == {(0, 514): None}
    most = ";".join(f"{i * 2}+1" for i in range(256))
    full = [{"offset": 0, "length": 512, "live_bytes": 256, "not_live": most, "not_live_ranges": 256}]
    assert len(srv._map_not_live(full)[(0, 512)]) == 256


def test_overlaps_by_hand():
    assert srv._overlap(0, 10, [(2, 4), (8, 20)]) == 4
    assert srv._overlap(5, 6, [(2, 4), (8, 20)]) == 0
    shown = [{"offset": 0, "length": 4}]
    assert srv._not_live([(0, 10)], [(0, 4)], {(0, 10): 7}, shown, {(0, 10): [(2, 5)]}) == {
        "not_live": {"at_least": 2, "at_most": 2, "exact": True, "runs_by_ranges": 1}}
    assert shown[0]["live_bytes"] == 2


def test_the_not_live_cell_is_never_cut_and_the_help_says_so():
    assert srv._keep_cell("not_live", "1+2;3+4")
    assert "not_live" in srv.ANALYSIS_HELP["nonzero-map"] and "nonzero-not-live-ranges" in srv.ANALYSIS_HELP[
        "nonzero-map"]
    assert "runs_by_ranges" in srv.NOT_LIVE_NOTE and "69ad3b8" in srv.NOT_LIVE_NOTE


# -- 58: X-Cdexp-Link-Cut ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, long, cut, may", [
    ("1", False, True, False), ("0", True, False, False), (None, True, False, True), ("yes", True, False, True),
    ("1 ", False, False, False), (None, False, False, False),
])
async def test_the_link_cut_header_replaces_the_guess(call, monkeypatch, said, long, cut, may):
    target = "é" * (srv.DOWNLOAD_LINK_MAX if long else 10)
    sent = {"x-cdexp-link": quote(target), **({"X-Cdexp-Link-Cut": said} if said is not None else {})}
    _download(monkeypatch, sent, features=("download-kind-header", srv.LINK_CUT_FEATURE))
    out = await call("cdexp_read_file", disk="ext", volume="1", path="/l")
    assert out.get("link_cut", False) is cut and out.get("link_may_be_cut", False) is may
    assert out.get("link_cut_note") == (srv.LINK_CUT_SAID if cut else srv.LINK_CUT_NOTE if may else None)
    item = (await call("cdexp_read_files", disk="ext", volume="1", paths=["/a"]))["items"][0]
    assert item.get("link_cut", False) is cut and item.get("link_may_be_cut", False) is may
    assert "link_cut_note" not in item


async def test_without_the_feature_the_header_is_not_read(call, monkeypatch):
    _download(monkeypatch, {"x-cdexp-link": quote("/x"), "x-cdexp-link-cut": "1"})
    out = await call("cdexp_read_file", disk="ext", volume="1", path="/l")
    assert "link_cut" not in out and "link_may_be_cut" not in out
    _download(monkeypatch, {"x-cdexp-link": quote("é" * srv.DOWNLOAD_LINK_MAX), "x-cdexp-link-cut": "0"})
    out = await call("cdexp_read_file", disk="ext", volume="1", path="/l")
    assert out["link_may_be_cut"] is True


# -- 59: help for cdexp's text changes -----------------------------------------------------------------------------------

async def test_the_help_names_cdexps_new_words():
    doc = srv.ANALYSIS_HELP["doc-meta"]
    assert "no text preview: its text was not read" in doc and "[text in a master, which slides do not show:]" in doc
    assert "folders" in srv.ANALYSIS_HELP["check-archive"] and "233c123" in srv.ANALYSIS_HELP["check-archive"]
    assert "started from another volume" in srv.ANALYSIS_HELP["prefetch"]
    assert "the store file is a deleted one" in srv.ANALYSIS_HELP["mail-diff"]
    assert "outside every folder" in srv.MAIL_DIFF_MEANING
    tools = {t.name: t.description for t in await srv.mcp.list_tools()}
    assert "type=0x83 (MBR: Linux)" in tools["cdexp_disk_info"]


# -- 60: an index built beside a job, warned of on ls and find ---------------------------------------------------------

def _seen(monkeypatch, jobs, features=("evtx",)):
    Cdexp(monkeypatch, jobs, features=features)


async def test_an_index_built_beside_a_job_warns_ls_and_find_until_built_alone(monkeypatch):
    _seen(monkeypatch, [_cjob(1, 900.0, 1000.0), INDEX])
    await srv._index_beside(srv._job_out(INDEX, 1))
    warned = srv._index_warning("pc", "1")
    assert warned == {"index_warning": srv.INDEX_BESIDE_WARNING, "index_job": "1-2"}
    assert srv._index_warning("pc", "2") == {}
    # an older build seen after it changes nothing
    older = _cjob(3, 100.0, 200.0, kind="index", analysis=None)
    _seen(monkeypatch, [older])
    await srv._index_beside(srv._job_out(older, 1))
    assert srv._index_warning("pc", "1") == warned
    # a later build, checked and alone, clears it
    alone = _cjob(4, 2000.0, 2100.0, kind="index", analysis=None)
    _seen(monkeypatch, [alone])
    await srv._index_beside(srv._job_out(alone, 1))
    assert srv._index_warning("pc", "1") == {}


async def test_a_later_build_not_checked_keeps_the_warning(monkeypatch):
    _seen(monkeypatch, [_cjob(1, 900.0, 1000.0), INDEX])
    await srv._index_beside(srv._job_out(INDEX, 1))
    later = _cjob(4, 2000.0, None, kind="index", analysis=None)  # its span is not known: nothing checked
    _seen(monkeypatch, [])
    await srv._index_beside({**srv._job_out(later, 1), "status": "done", "finished": 2100.0})
    assert srv._index_warning("pc", "1")["index_job"] == "1-2"


async def test_a_later_build_on_a_fixed_cdexp_clears_it(monkeypatch):
    _seen(monkeypatch, [_cjob(1, 900.0, 1000.0), INDEX])
    await srv._index_beside(srv._job_out(INDEX, 1))
    later = _cjob(4, 2000.0, 2100.0, kind="index", analysis=None)
    _seen(monkeypatch, [later], features=SAFE)
    await srv._index_beside(srv._job_out(later, 1))
    assert srv._index_warning("pc", "1") == {}


async def test_a_later_build_beside_a_job_replaces_it(monkeypatch):
    _seen(monkeypatch, [_cjob(1, 900.0, 1000.0), INDEX])
    await srv._index_beside(srv._job_out(INDEX, 1))
    later = _cjob(4, 2000.0, 2100.0, kind="index", analysis=None)
    _seen(monkeypatch, [_cjob(5, 2050.0, 2060.0), later])
    await srv._index_beside(srv._job_out(later, 1))
    assert srv._index_warning("pc", "1")["index_job"] == "1-4"


async def test_beside_another_warning_it_is_its_own_field(monkeypatch):
    _seen(monkeypatch, [_cjob(1, 900.0, 1000.0), INDEX])
    await srv._index_beside(srv._job_out(INDEX, 1))
    srv._incomplete[("pc", "1")] = {"index_job": "1-2", "unreadable_dirs": 3, "paths": ["/x"]}
    out = srv._index_warning("pc", "1", "/x")
    assert out["index_warning"] == srv.INDEX_WARNING and out["not_read"] is True
    assert out["index_beside_warning"] == srv.INDEX_BESIDE_WARNING and out["index_beside_job"] == "1-2"


async def test_a_build_with_no_disk_or_time_is_not_kept(monkeypatch):
    srv._index_beside_keep({"disk": "pc", "volume": "1", "finished": None}, "1-2", True, True)
    srv._index_beside_keep({"disk": None, "volume": "1", "finished": 5.0}, "1-2", True, True)
    srv._index_beside_keep({"disk": "pc", "volume": "1", "finished": True}, "1-2", True, True)
    assert srv._index_beside_seen == {}
    srv._index_beside_keep({"disk": "pc", "volume": "1", "finished": 5.0}, "1-2", True, False)
    srv._index_beside_keep({"disk": "pc", "volume": "1", "finished": 5.0}, "1-3", False, False)
    assert srv._index_beside_seen[("pc", "1")]["index_job"] == "1-2"
    srv._index_beside_keep({"disk": "pc", "volume": "1", "finished": 5.0}, "1-3", False, True)  # as new: clears
    assert srv._index_beside_seen == {}


async def test_ls_and_find_carry_it(call, monkeypatch):
    srv._index_beside_seen[("d", "0")] = {"index_job": "1-2", "finished": 1.0}

    async def get(*segments, params=None):
        if segments[-1] == "ls":
            return [], {}
        if segments[-1] == "find":
            return [], {"X-Cdexp-Truncated": "0"}
        if segments == ("info",):
            return {"features": ["find-filters"]}, {}
        return {"volumes": [{"label": "0", "fs_type": "ntfs"}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_ls", disk="d", volume="0", path="/")
    assert out["index_warning"] == srv.INDEX_BESIDE_WARNING and out["index_job"] == "1-2"
    out = await call("cdexp_find", disk="d", volume="0", pattern="x")
    assert out["index_warning"] == srv.INDEX_BESIDE_WARNING


# -- the mutation check's survivors -----------------------------------------------------------------------------------

def _half_clock(monkeypatch):
    """This server's clock runs at half the event loop's: once a file's own time-out fires, the call's time is not yet
    up by that clock, so only the time-out's own stop keeps the next file from being begun."""
    import time as real_time
    base = real_time.monotonic()
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: base + (real_time.monotonic() - base) / 2,
                                                          time=real_time.time))


def _first_slow(monkeypatch, first: bytes | None = None):
    real = srv.client.chunks
    calls = {"n": 0}

    async def chunks(segments, ticket, params=None, headers=None):
        calls["n"] += 1
        if calls["n"] == 1:
            if first:
                yield first
            await asyncio.sleep(30)
        async for chunk in real(segments, ticket, params, headers):
            yield chunk

    monkeypatch.setattr(srv.client, "chunks", chunks)
    return calls


async def test_hash_files_stops_at_the_file_that_ran_out_of_time(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    calls = _first_slow(monkeypatch)
    _half_clock(monkeypatch)
    out = await _hash(paths=["/a", "/b"], max_seconds=1)
    assert calls["n"] == 1 and out["items"] == [] and out["not_hashed"] == ["/a", "/b"]


async def test_read_files_stops_at_the_file_that_ran_out_of_time(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    calls = _first_slow(monkeypatch, b"head")
    _half_clock(monkeypatch)
    out = await _read_files(["/a", "/b"], max_seconds=1)
    assert calls["n"] == 1 and [i["path"] for i in out["items"]] == ["/a"] and out["not_read"] == ["/b"]


async def test_a_capture_check_stops_at_the_file_that_ran_out_of_time(monkeypatch):
    asked = _file(monkeypatch, PCAP, len(PCAP), 4, [])
    monkeypatch.setattr(srv, "CHECK_SECONDS", 1)
    _first_slow(monkeypatch, b"ab")
    _half_clock(monkeypatch)
    assert await srv._captures_among("d", "0", ["/a", "/b"]) is None and len(asked.posts) == 1


async def test_a_sticky_file_find_cut_off_is_no_floor(monkeypatch):
    sticky = {"path": "/Users/u/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt", "kind": "file"}
    for headers, floor in (({"X-Cdexp-Truncated": "1"}, 0), ({srv.UNREAD_HEADER: "1"}, 1)):
        _finds(monkeypatch, {"StickyNotes.snt": ([sticky], headers)})
        assert await srv._volume_check("pc", "1", "sticky-file") is True
        assert srv._has_facts[(1, "pc", "1", "sticky-file", "floor")] == floor


async def test_a_start_lock_held_is_never_dropped(monkeypatch):
    monkeypatch.setattr(srv, "RANGES_KEPT", 1)

    async def post(*segments, body=None):
        raise srv.CdexpApiError(400, "bad_request", "no")

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "generation", generation)
    held = asyncio.Lock()
    await held.acquire()
    srv._ranges_starting[("1", "pc", "9")] = held
    assert await srv._log_ranges("pc", "1") is None
    assert srv._ranges_starting[("1", "pc", "9")] is held and ("1", "pc", "1") in srv._ranges_starting
    held.release()


@pytest.mark.parametrize("row", [
    {"not_live": "2000+300", "not_live_ranges": True},  # a boolean is no count, even where it would equal one
    {"not_live": "2000+300x", "not_live_ranges": 1},  # a part must be whole
    {"not_live": "2000+3٠٠", "not_live_ranges": 1},  # ASCII digits only
])
def test_a_list_that_would_otherwise_fit_is_still_refused(row):
    assert srv._map_not_live([{**LIVE_MAP[2], **row}]) == {(2000, 2400): None}
    assert srv._map_not_live([{**LIVE_MAP[2], "not_live": "2000+300", "not_live_ranges": 1}]) == {
        (2000, 2400): [(2000, 2300)]}


def test_no_list_is_no_list_even_for_a_run_wholly_live():
    assert srv._map_not_live([{**LIVE_MAP[1], "not_live": None, "not_live_ranges": 0}]) == {(1000, 1500): None}


async def test_an_index_built_beside_a_parsing_read_only_warns_too(monkeypatch):
    Cdexp(monkeypatch, [INDEX])
    call = srv._ParseCall("t", "pc", "1")
    call.generation, call.spans = "1", [[1000.0, 1001.0]]
    srv._route_parses.append(call)
    await srv._index_beside(srv._job_out(INDEX, 1))
    assert srv._index_warning("pc", "1")["index_job"] == "1-2"


def test_the_volumes_kept_are_few(monkeypatch):
    monkeypatch.setattr(srv, "INDEX_JOBS_KEPT", 2)
    for n in range(4):
        srv._index_beside_keep({"disk": "pc", "volume": str(n), "finished": 5.0}, f"1-{n}", True, True)
    assert list(srv._index_beside_seen) == [("pc", "2"), ("pc", "3")]


def test_the_live_words_follow_cdexp_8302027():
    # Backlog item 77: what the note says of folders goes by fat-folders-live; without it, as before
    note = srv.NOT_LIVE_NOTE.format(folders=srv.NOT_LIVE_FOLDERS[False])
    help_ = srv.ANALYSIS_HELP["nonzero-map"]
    assert "slack after its end is live, not in not_live" in note and "8302027" in note
    # Backlog item 69 (cdexp d6f6a47): XFS folders count live now.
    assert "on FAT and exFAT" in note and "XFS before d6f6a47" in note and "upper bound" in note
    assert "slack after its end is live" in help_ and "NTFS, UDF, ext and XFS" in help_
    assert "slack" not in srv.NEXT_WHY["nonzero-live"]
