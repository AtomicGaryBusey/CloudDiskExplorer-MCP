"""Backlog (2026-11-12), batch B: items 13, 14, 15 and 41.

13: cdexp_hash_range, cdexp_hash_ranges and cdexp_export_range read on from a mid-stream cut with the hash state
carried over (_read_range through _raw_resumed), so a hash is still of the whole range, and an export's file gets the
bytes in order through the same descriptor; still cut, the item or call fails, never with a hash of part of it.
14: cdexp_search_file reads one file's download on from a cut through cdexp's download-range offset, with the same
Searcher, so no match is lost or doubled; still cut, batch A's read_error stop.
15: a read again that brought bytes starts the count of reads again in a row with none (RAW_RETRIES) again; RAW_CUTS_MAX
bounds them all, and none is begun past the call's time.
41: read_waited_seconds on hash_range(s), export_range and search_files; cdexp_read_file bounded by max_seconds; a
hashed diff's refusal says that a folder's total counts live files only when deleted is asked for."""
from __future__ import annotations

from pathlib import Path

import asyncio
import hashlib
import json
import random
import types

import pytest
from test_batchA import BACKUP, OPTIONS, _bytes_gate
from test_r1110b import GIB
from test_stall import DISK, LONG, WAITING, _files, _route, _search_files, _stalling

import clouddiskexplorer_mcp.server as srv
import virtualclock

CUT = "the download was cut off (ReadError)"


@pytest.fixture
async def quick(monkeypatch):
    virtualclock.install(monkeypatch, (srv, "_stall_clock"))
    monkeypatch.setattr(srv, "STALL_SECONDS", 0.15)
    monkeypatch.setattr(srv, "STALL_SLICE", 0.02)
    monkeypatch.setattr(srv, "STALL_POLL_SECONDS", 0.1)
    monkeypatch.setattr(srv, "STALL_POLL_TIMEOUT", 0.1)
    monkeypatch.setattr(srv, "PRE_STREAM_MIN_SECONDS", 0.05)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_search_pace", "_files_run", "_file_seconds"):
        monkeypatch.setattr(srv, name, {})


def _features(monkeypatch, features=("raw-read", "raw-past-end", "download-range")):
    async def feats():
        return list(features)

    monkeypatch.setattr(srv, "_features", feats)


def _sized(monkeypatch, size: int) -> None:
    async def range_size(_disk, _volume, _offset, deadline=None):
        return size

    monkeypatch.setattr(srv, "_range_size", range_size)


def _raw_script(monkeypatch, disk: bytes, chunk: int, script: list) -> list:
    """cdexp's raw stream of `disk`, stream k following script[k] (past it: whole): None whole, an int N reset
    (read_failed) after N chunks (0: before any byte), a tuple (status, code, message[, extra]) refusing it; a read at
    or past the end is 400 past_end with the size. Lists (offset, length)."""
    asked: list = []

    async def raw(_disk, _volume, offset, length):
        asked.append((offset, length))
        if offset >= len(disk) and length:
            raise srv.CdexpApiError(400, "past_end", f"offset {offset} is past its end", {"size": len(disk)})
        step = script[len(asked) - 1] if len(asked) <= len(script) else None
        if isinstance(step, tuple):
            raise srv.CdexpApiError(*step)
        data = disk[offset:offset + length]
        for n, i in enumerate(range(0, len(data), chunk)):
            if n == step:
                raise srv.CdexpApiError(0, "read_failed", CUT)
            yield data[i:i + chunk]
        if step is not None and step >= -(-len(data) // chunk):
            raise srv.CdexpApiError(0, "read_failed", CUT)  # every byte sent, then the reset

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    return asked


def _raw_random(monkeypatch, disk: bytes, chunk: int, rng: random.Random, p: float = 0.6) -> list:
    """A source that fails now and then: each stream, with probability p, is reset after 0 to 4 of its chunks (0: before
    any byte), or now and then refused before any byte (source_unreachable)."""
    asked: list = []

    async def raw(_disk, _volume, offset, length):
        asked.append((offset, length))
        if offset >= len(disk) and length:
            raise srv.CdexpApiError(400, "past_end", f"offset {offset} is past its end", {"size": len(disk)})
        cut_after = rng.randint(0, 4) if rng.random() < p else None
        if cut_after == 0 and rng.random() < 0.2:
            raise srv.CdexpApiError(503, "source_unreachable", "the source did not answer")
        data = disk[offset:offset + length]
        for n, i in enumerate(range(0, len(data), chunk)):
            if n == cut_after:
                raise srv.CdexpApiError(0, "read_failed", CUT)
            yield data[i:i + chunk]
        if cut_after is not None and rng.random() < 0.5:
            raise srv.CdexpApiError(0, "read_failed", CUT)  # every byte sent, then the reset

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    return asked


def _hashes(data: bytes) -> dict:
    return {"bytes": len(data), "md5": hashlib.md5(data).hexdigest(), "sha1": hashlib.sha1(data).hexdigest(),
            "sha256": hashlib.sha256(data).hexdigest()}


def _same(out: dict, data: bytes) -> bool:
    return {k: out[k] for k in ("bytes", "md5", "sha1", "sha256")} == _hashes(data)


# -- 13: hashes read on from a cut ---------------------------------------------------------------------------------

async def test_hash_range_reads_on_from_the_cut_and_hashes_the_whole_range(monkeypatch):
    _features(monkeypatch)
    disk = bytes(random.Random(1).randrange(256) for _ in range(3000))
    _sized(monkeypatch, len(disk))
    asked = _raw_script(monkeypatch, disk, 64, [5, 0, 3])
    out = await srv.cdexp_hash_range(disk="d", offset="100", length=2000)
    assert _same(out, disk[100:2100]) and out["read_retries"] == 3
    # Each read again starts at the first byte not received, for the rest of the length: no byte twice, none left out.
    assert asked == [(100, 2000), (420, 1680), (420, 1680), (612, 1488)]


async def test_hash_range_still_cut_fails_with_read_error_and_no_hash(monkeypatch):
    _features(monkeypatch)
    _sized(monkeypatch, len(DISK))
    asked = _raw_script(monkeypatch, DISK, 16, [5, 0, 0])
    with pytest.raises(srv.ToolError) as raised:
        await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK))
    text = str(raised.value)
    assert text.startswith(f"the download was cut off after 80 of the {len(DISK)} bytes and read again from where it "
                           "was cut 2 times") and "(read_error: read_failed)" in text
    assert "md5" not in text and len(asked) == 1 + srv.RAW_RETRIES
    # A code that is not cdexp's identifier is not echoed.
    _raw_script(monkeypatch, DISK, 16, [5, 0, (0, "Not a code", "x")])
    with pytest.raises(srv.ToolError, match=r"\(read_error: unknown\)"):
        await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK))


async def test_a_cut_before_any_byte_is_raised_as_before(monkeypatch):
    _features(monkeypatch)
    _sized(monkeypatch, len(DISK))
    asked = _raw_script(monkeypatch, DISK, 16, [0])
    with pytest.raises(srv.ToolError, match=r"cut off \(ReadError\) \[read_failed\]"):
        await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK))
    assert len(asked) == 1


async def test_hash_range_cut_at_the_disk_end_is_whole(monkeypatch):
    _features(monkeypatch)
    _sized(monkeypatch, len(DISK))
    asked = _raw_script(monkeypatch, DISK, 16, [10 ** 6])  # every byte, then the reset: past_end with the size
    out = await srv.cdexp_hash_range(disk="d", offset="400", length=1000)
    assert _same(out, DISK[400:]) and out["read_retries"] == 1 and asked[1][0] == len(DISK)
    assert "short" in out


async def test_hash_range_past_end_whose_size_is_not_the_offset_fails(monkeypatch):
    _features(monkeypatch)
    _sized(monkeypatch, len(DISK))
    asked = _raw_script(monkeypatch, DISK, 16, [3, (400, "past_end", "x", {"size": 10})])
    with pytest.raises(srv.ToolError, match=r"\(read_error: past_end\)"):
        await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK))
    assert len(asked) == 2  # never read again: it would be refused the same way


async def test_hash_range_is_not_read_again_past_max_seconds(monkeypatch):
    _features(monkeypatch)
    _sized(monkeypatch, len(DISK))
    now = {"t": 0.0}
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: now["t"]))
    asked = []

    async def raw(_disk, _volume, offset, length):
        asked.append(offset)
        yield DISK[offset:offset + 32]
        now["t"] = 2000.0  # the reset comes after max_seconds
        raise srv.CdexpApiError(0, "read_failed", CUT)

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    with pytest.raises(srv.ToolError, match="read again from where it was cut 0 times"):
        await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK), max_seconds=1000)
    assert asked == [0]


async def test_hash_ranges_reads_on_within_the_calls_time_not_the_items(monkeypatch):
    # Each item is read with RANGE_SECONDS_MAX; a read again is begun only within the call's own max_seconds.
    _features(monkeypatch)
    _sized(monkeypatch, len(DISK))
    now = {"t": 0.0}
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: now["t"]))
    asked = []

    async def raw(_disk, _volume, offset, length):
        asked.append(offset)
        yield DISK[offset:offset + 32]
        now["t"] = 150.0  # past the call's 100 s, well within an item's own
        raise srv.CdexpApiError(0, "read_failed", CUT)

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    out = await srv.cdexp_hash_ranges(disk="d", items=[srv.RangeItem(offset="0", length=200)], max_seconds=100)
    assert asked == [0] and "read again from where it was cut 0 times" in out["items"][0]["error"]


async def test_hash_range_of_runs_reads_each_run_on_and_shares_the_count(monkeypatch):
    _features(monkeypatch)
    disk = bytes(random.Random(2).randrange(256) for _ in range(4000))
    _sized(monkeypatch, len(disk))
    asked = _raw_script(monkeypatch, disk, 50, [2, None, None, 3])
    out = await srv.cdexp_hash_range(disk="d", runs="1000+500;0+300;3000+400")
    assert _same(out, disk[1000:1500] + disk[0:300] + disk[3000:3400]) and out["read_retries"] == 2
    assert asked == [(1000, 500), (1100, 400), (0, 300), (3000, 400), (3150, 250)]
    # RAW_CUTS_MAX counts the reads again of the whole call, across its runs.
    monkeypatch.setattr(srv, "RAW_CUTS_MAX", 2)
    _raw_script(monkeypatch, disk, 50, [2, None, 1, None, 1, 1])
    with pytest.raises(srv.ToolError, match="read again from where it was cut 2 times"):
        await srv.cdexp_hash_range(disk="d", runs="1000+500;0+300;3000+400")


async def test_a_run_whose_read_again_comes_short_still_fails(monkeypatch):
    # The run's whole length is still required: a read again that ends at the disk's end gives too few bytes.
    _features(monkeypatch)
    _sized(monkeypatch, 10 ** 6)  # the check before the read believes the runs fit
    _raw_script(monkeypatch, DISK, 16, [4])
    with pytest.raises(srv.ToolError, match="gave 447 of its 600 bytes"):
        await srv.cdexp_hash_range(disk="d", runs="0+600")


@pytest.mark.parametrize("code", ["source_unreachable", srv.SOURCE_WAITING])
async def test_hash_ranges_still_cut_by_cdexp_itself_stops_as_before(monkeypatch, code):
    _features(monkeypatch)
    _sized(monkeypatch, len(DISK))
    _route(monkeypatch, waiting=None)
    _features(monkeypatch)
    _raw_script(monkeypatch, DISK, 16, [3, (503, code, "x"), (503, code, "x")])
    items = [srv.RangeItem(offset="0", length=200), srv.RangeItem(offset="0", length=10)]
    out = await srv.cdexp_hash_ranges(disk="d", items=items)
    assert out["stopped"] == ("error" if code == "source_unreachable" else srv.SOURCE_WAITING)
    assert out["not_hashed"] == [0, 1] and out["items"] == []


async def test_hash_ranges_item_still_cut_fails_alone(monkeypatch):
    _features(monkeypatch)
    _sized(monkeypatch, len(DISK))
    _raw_script(monkeypatch, DISK, 16, [3, 0, 0, None])
    items = [srv.RangeItem(offset="0", length=200, label="a"), srv.RangeItem(offset="10", length=100)]
    out = await srv.cdexp_hash_ranges(disk="d", items=items)
    assert "md5" not in out["items"][0] and "(read_error: read_failed)" in out["items"][0]["error"]
    assert _same(out["items"][1], DISK[10:110]) and out.get("stopped") is None


@pytest.mark.parametrize("seed", range(300))
async def test_hash_range_through_random_cuts_is_hashlib_over_the_range(monkeypatch, seed):
    rng = random.Random(seed)
    _features(monkeypatch)
    disk = bytes(rng.randrange(256) for _ in range(rng.randint(1, 3000)))
    _sized(monkeypatch, len(disk))
    asked = _raw_random(monkeypatch, disk, rng.randint(1, 97), rng)
    if rng.random() < 0.3:
        spans = sorted({(rng.randrange(len(disk)), 0) for _ in range(rng.randint(1, 4))})
        spans = [(o, rng.randint(1, len(disk) - o)) for o, _ in spans]
        runs, want = ";".join(f"{o}+{n}" for o, n in spans), b"".join(disk[o:o + n] for o, n in spans)
        call = dict(runs=runs)
    else:
        offset = rng.randrange(len(disk))
        length = rng.randint(1, 4000)
        want, call = disk[offset:offset + length], dict(offset=str(offset), length=length)
    try:
        out = await srv.cdexp_hash_range(disk="d", **call)
    except (srv.ToolError, srv.CdexpApiError) as exc:
        # Only a refusal before any byte, or still cut: never a hash of part of the range.
        assert "md5" not in str(exc)
        return
    assert _same(out, want), seed
    assert out.get("read_retries", 0) == len(asked) - (len(call.get("runs", "x").split(";")))


# -- 13: export_range writes on through the same file ----------------------------------------------------------------

def _export_routes(monkeypatch, size: int) -> None:
    async def get(*segments, params=None):
        if segments == ("info",):
            return {"version": "test", "features": ["raw-read", "raw-past-end"]}, {}
        if segments == ("disks",):
            return [{"name": "d", "description": "/images/d.img"}], {}
        if segments == ("disks", "d"):
            return {"name": "d", "size": size, "volumes": []}, {}
        raise srv.CdexpApiError(404, "no_route", "not faked")

    monkeypatch.setattr(srv.client, "get", get)
    _sized(monkeypatch, size)
    _features(monkeypatch)


def _records(path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line]


async def test_export_range_writes_on_from_the_cut_and_records_the_reads_again(monkeypatch, tmp_path):
    monkeypatch.setenv("CDEXP_MCP_EXPORT_ROOT", str(tmp_path))
    disk = bytes(random.Random(3).randrange(256) for _ in range(5000))
    _export_routes(monkeypatch, len(disk))
    _raw_script(monkeypatch, disk, 100, [7, 0, 12])
    out = await srv.cdexp_export_range(disk="d", offset="500", length=4000, purpose="cut source test",
                                       folder="cut")
    assert out["status"] == "done" and out["check"] == {"verified": True} and out["read_retries"] == 3
    written = (tmp_path / "cut" / Path(out["file"]).name).read_bytes()  # a Windows path has backslashes
    assert written == disk[500:4500] and _same(out, written)
    records = _records(tmp_path / "cut" / srv.export.LOG_NAME)
    file, end = records[1], records[2]
    assert file["record"] == "file" and file["read_retries"] == 3 and file["bytes"] == 4000
    assert file["hashes"]["sha256"] == hashlib.sha256(disk[500:4500]).hexdigest()
    assert end["status"] == "done" and end["bytes_written"] == 4000


async def test_export_range_still_cut_keeps_the_partial_file_and_says_so(monkeypatch, tmp_path):
    monkeypatch.setenv("CDEXP_MCP_EXPORT_ROOT", str(tmp_path))
    disk = bytes(range(256)) * 20
    _export_routes(monkeypatch, len(disk))
    monkeypatch.setattr(srv, "RANGE_BLOCK", 100)  # hashed and written in blocks of 100, so some land before the cut
    _raw_script(monkeypatch, disk, 100, [7, 0, 0])
    with pytest.raises(srv.ToolError) as raised:
        await srv.cdexp_export_range(disk="d", offset="0", length=4000, purpose="cut source test", folder="cut2")
    assert "(read_error: read_failed)" in str(raised.value) and "700 bytes were written" in str(raised.value)
    end = _records(tmp_path / "cut2" / srv.export.LOG_NAME)[-1]
    assert end["record"] == "end" and end["status"] == "failed" and end["bytes_written"] == 700
    assert "(read_error: read_failed)" in end["error"]


# -- 14: search_file reads on through download-range -----------------------------------------------------------------

class _Asked(list):
    posts: list


def _download(monkeypatch, data: bytes, chunk: int, script: list,
              features=("download-range", "download-range-to-eof")) -> _Asked:
    """cdexp's download of one file; download k follows script[k] (past it: whole): None whole, an int N reset after N
    chunks, a str a code refusing the ticket's POST. A download with an offset sends the file from there (an offset
    past its end: nothing), as cdexp's download-range does. Lists the offsets downloaded (None: no offset)."""
    asked = _Asked()
    posts: list = []

    async def has(feature):
        return feature in features

    async def post(*segments, body=None):
        posts.append(body)
        step = script[len(posts) - 1] if len(posts) <= len(script) else None
        if isinstance(step, str):
            raise srv.CdexpApiError(503, step, "refused")
        return {"ticket": f"t{len(posts) - 1}"}

    async def chunks(segments, ticket, params=None, headers=None):
        k = int(ticket[1:])
        start = int(params["offset"]) if params and "offset" in params else None
        asked.append(start)
        step = script[k] if k < len(script) else None
        body = data[start or 0:]
        for n, i in enumerate(range(0, len(body), chunk)):
            if n == step:
                raise srv.CdexpApiError(0, "read_failed", CUT)
            yield body[i:i + chunk]
        if isinstance(step, int) and step >= -(-len(body) // chunk):
            raise srv.CdexpApiError(0, "read_failed", CUT)

    async def no_note(_paths):
        return {}

    monkeypatch.setattr(srv, "_declared", has)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_text_logs_note", no_note)
    asked.posts = posts
    return asked


async def _search_file(**kw):
    args = dict(disk="d", volume="0", path="/f", pattern="needle", regex=False, multiline=True, dotall=False,
                case_sensitive=False, encodings=["utf-8"], ref=None, stream="", variant="", max_matches=50, context=4,
                scan_max_bytes=srv.SEARCH_DEFAULT_SCAN, count_only=False, distinct=False, groups=False,
                max_seconds=300)
    return await srv.cdexp_search_file(**{**args, **kw})


async def test_search_file_reads_on_from_the_cut_with_the_same_searcher(monkeypatch):
    _download(monkeypatch, DISK, 16, [])
    want = await _search_file()
    # Cut at 288 bytes, inside the first needle (285): read on from there, it is found once, whole.
    asked = _download(monkeypatch, DISK, 16, [18, 0, 2])
    out = await _search_file()
    assert out["matches"] == want["matches"] and [m["offset"] for m in out["matches"]] == [285, 341]
    assert out["reached_end"] and out["stopped"] is None and out["read_retries"] == 3
    assert asked == [None, 288, 288, 320] and all(b == {"path": "/f"} for b in asked.posts)
    assert "read_error" not in out and "note" not in out


async def test_search_file_read_again_from_the_files_end_is_whole(monkeypatch):
    asked = _download(monkeypatch, DISK, 16, [10 ** 6])  # every byte, then the reset
    out = await _search_file()
    assert out["reached_end"] and [m["offset"] for m in out["matches"]] == [285, 341] and asked == [None, len(DISK)]


async def test_search_file_still_cut_stops_with_read_error(monkeypatch):
    asked = _download(monkeypatch, DISK, 16, [22, 0, "source_unreachable"])
    out = await _search_file()
    assert out["stopped"] == "read_error" and out["read_error"] == "source_unreachable"
    assert out["read_retries"] == srv.RAW_RETRIES and [m["offset"] for m in out["matches"]] == [285]
    assert out["note"] == srv.SEARCH_FILE_NOTES["read_error"] and asked == [None, 352]  # the POST refused the second


async def test_search_file_reads_again_only_with_download_range_and_no_variant(monkeypatch):
    asked = _download(monkeypatch, DISK, 16, [22], features=())
    out = await _search_file()
    assert out["stopped"] == "read_error" and asked == [None] and "read_retries" not in out
    asked = _download(monkeypatch, DISK, 16, [22])
    out = await _search_file(variant="raw")
    assert out["stopped"] == "read_error" and asked == [None]


async def test_search_file_source_waiting_on_a_read_again_stops_at_once(monkeypatch):
    asked = _download(monkeypatch, DISK, 16, [22, srv.SOURCE_WAITING])
    out = await _search_file()
    assert out["stopped"] == "read_error" and out["read_error"] == srv.SOURCE_WAITING and out["read_retries"] == 1
    assert asked == [None]


async def test_search_file_is_not_read_again_past_max_seconds(monkeypatch):
    now = {"t": 0.0}
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: now["t"]))
    asked = _download(monkeypatch, DISK, 16, [])

    async def late(segments, ticket, params=None, headers=None):
        asked.append(params)
        yield DISK[:64]
        now["t"] = 1000.0  # the cut comes after max_seconds
        raise srv.CdexpApiError(0, "read_failed", CUT)

    monkeypatch.setattr(srv.client, "chunks", late)
    out = await _search_file(max_seconds=500)
    assert out["stopped"] == "read_error" and "read_retries" not in out and asked == [None]


async def test_search_file_cut_every_chunk_gets_past_a_regexs_history(monkeypatch):
    # Item 15: a source cutting after every 64 bytes still lets a 4 KB-history regex read the whole file.
    data = b"".join(b"%05d " % i for i in range(2000)) + b"needle at the end"
    _download(monkeypatch, data, 64, [4] * 46)  # 256 bytes a download: 47 downloads, the last one whole
    out = await _search_file(pattern=r"(?<=1999 )needle", regex=True)
    assert [m["offset"] for m in out["matches"]] == [data.index(b"needle")] and out["reached_end"]
    assert out["read_retries"] == 46


async def test_search_file_count_only_read_on_counts_each_match_once(monkeypatch):
    data = b"aa" * 300
    _download(monkeypatch, data, 7, [3, 5, 1, 2])
    out = await _search_file(pattern="aa", count_only=True)
    assert out["count"] == 300 and out["reached_end"] and "counted_before" not in out


def _oracle(data: bytes, pattern: str, regex: bool) -> list[int]:
    _, found = srv._needles(pattern, ["utf-8"], False, regex, True, False)
    return sorted(m.start() for n in found for m in n.pattern.finditer(data))


@pytest.mark.parametrize("seed", range(200))
async def test_search_file_through_random_cuts_is_finditer_over_the_file(monkeypatch, seed):
    rng = random.Random(seed)
    alphabet = rng.choice([b"ab", b"ab\n", b"abc a"])
    data = bytes(rng.choice(alphabet) for _ in range(rng.randint(1, 300)))
    pattern, regex = rng.choice([("ab", False), ("aa", False), ("bab", False), (r"a+b", True), (r"^b.*a$", True),
                                 (r"(?<=a)b\b", True)])
    script = [rng.choice([None, 0, 1, 2, 3, 5, "source_unreachable"]) for _ in range(rng.randint(0, 12))]
    if script and isinstance(script[0], str):
        script[0] = 1
    _download(monkeypatch, data, rng.randint(1, 40), script)
    count_only = rng.random() < 0.3
    try:
        out = await _search_file(pattern=pattern, regex=regex, max_matches=500, count_only=count_only)
    except srv.ToolError:
        assert script and script[0] == 0  # a cut before any byte of the first download
        return
    want = _oracle(data, pattern, regex)
    if count_only:
        got = out["count"]
        if out["stopped"] == "read_error":
            assert got == sum(1 for o in want if o < out["counted_before"])
        else:
            assert got == len(want)
        return
    found = [m["offset"] for m in out["matches"]]
    if out["stopped"] == "read_error":
        assert found == want[:len(found)]  # what was decided, never a match lost or doubled before it
    else:
        assert out["reached_end"] and found == want, seed


# -- 15: retries that scale with progress ----------------------------------------------------------------------------

async def test_search_bytes_cut_every_few_chunks_reads_on_while_bytes_come(monkeypatch):
    from test_tools import _search_bytes
    data = bytes(range(32, 127)) * 40 + b"needle"
    asked = _raw_script(monkeypatch, data, 16, [3] * 40)
    _features(monkeypatch)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=0)
    assert out["reached_end"] and out["matches"][0]["offset"] == len(data) - 6
    assert out["read_retries"] == 40 and len(asked) == 41 > 1 + srv.RAW_RETRIES


async def test_reads_again_are_capped_in_all(monkeypatch):
    from test_tools import _search_bytes
    data = bytes(range(32, 127)) * 40 + b"needle"
    asked = _raw_script(monkeypatch, data, 16, [1] * 500)
    _features(monkeypatch)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=0)
    assert out["stopped"] == "read_error" and out["read_retries"] == srv.RAW_CUTS_MAX
    assert len(asked) == 1 + srv.RAW_CUTS_MAX and out["bytes_scanned"] == 16 * (1 + srv.RAW_CUTS_MAX)


async def test_a_read_again_with_no_byte_does_not_start_the_count_again(monkeypatch):
    from test_tools import _search_bytes
    data = bytes(range(32, 127)) * 4
    # bytes, none, bytes, none, none: the second pair of empty reads again in a row stops it.
    asked = _raw_script(monkeypatch, data, 16, [2, 0, 1, 0, 0, None])
    _features(monkeypatch)
    out = await _search_bytes(pattern="needle", encodings=["utf-8"], context=0)
    assert out["stopped"] == "read_error" and out["read_retries"] == 4 and len(asked) == 5


# -- 41: read_waited_seconds, read_file's bound, the diff's words ----------------------------------------------------

async def test_hash_range_that_waited_and_finished_says_so(monkeypatch, quick):
    _stalling(monkeypatch, DISK, 16, {3: 0.3})
    _route(monkeypatch)
    out = await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK), max_seconds=10)
    assert _same(out, DISK) and "read_waited_seconds" in out
    assert out["read_waited_note"] == srv.READ_WAITED_NOTE + srv.READ_WAITED_SOURCE
    _stalling(monkeypatch, DISK, 16, {})
    out = await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK), max_seconds=10)
    assert "read_waited_seconds" not in out


async def test_hash_ranges_that_waited_and_finished_says_so(monkeypatch, quick):
    _stalling(monkeypatch, DISK, 16, {1: 0.3})
    _route(monkeypatch, waiting=None)
    items = [srv.RangeItem(offset="0", length=100), srv.RangeItem(offset="100", length=100)]
    out = await srv.cdexp_hash_ranges(disk="d", items=items, max_seconds=10)
    assert out.get("stopped") is None and len(out["items"]) == 2 and out["read_waited_note"] == srv.READ_WAITED_NOTE


async def test_export_range_that_waited_and_finished_says_so(monkeypatch, quick, tmp_path):
    monkeypatch.setenv("CDEXP_MCP_EXPORT_ROOT", str(tmp_path))
    _stalling(monkeypatch, DISK, 16, {2: 0.3})
    _route(monkeypatch, waiting=None)
    _export_routes(monkeypatch, len(DISK))
    out = await srv.cdexp_export_range(disk="d", offset="0", length=len(DISK), purpose="waited test", folder="w")
    assert out["status"] == "done" and out["read_waited_note"] == srv.READ_WAITED_NOTE


async def test_search_files_that_waited_and_finished_says_so(monkeypatch, quick):
    contents = [b"x" * 40 + b"needle" + b"y" * 40] * 3
    _files(monkeypatch, contents, {1: 0.3})
    _route(monkeypatch, waiting=None)
    out = await _search_files(max_seconds=30)
    assert out["stopped"] is None and out["matches"] == 3 and out["read_waited_note"] == srv.READ_WAITED_NOTE
    _files(monkeypatch, contents, {})
    assert "read_waited_seconds" not in await _search_files(max_seconds=30)


def _read_file_routes(monkeypatch, hang_post: float = 0.0, hang_entry: float = 0.0, hang_download: float = 0.0):
    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["download-range"]}, {}
        if segments[-1:] == ("entry",):
            await asyncio.sleep(hang_entry)
            return {"size": 10}, {}
        if segments[:1] == ("disks",) and len(segments) == 2:
            return {"name": "d", "source_waiting": WAITING}, {}
        raise srv.CdexpApiError(404, "no_route", "not faked")

    async def post(*segments, body=None):
        await asyncio.sleep(hang_post)
        return {"ticket": "t"}

    async def chunks(segments, ticket, params=None, headers=None):
        await asyncio.sleep(hang_download)
        yield b"0123456789"

    async def no_note(_paths):
        return {}

    async def has(feature):
        return feature == "disk-source-waiting"

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_text_logs_note", no_note)
    monkeypatch.setattr(srv, "_declared", has)


@pytest.mark.parametrize("where", ["post", "entry", "download"])
async def test_read_file_is_bounded_by_max_seconds(monkeypatch, quick, where):
    _read_file_routes(monkeypatch, **{f"hang_{where}": LONG})
    loop = asyncio.get_running_loop()
    began = loop.time()
    with pytest.raises(srv.ToolError) as raised:
        await srv.cdexp_read_file(disk="d", volume="0", path="/f", max_seconds=1, tail=where == "entry")
    assert loop.time() - began < 3
    assert str(raised.value).startswith("the file was not read within 1 s (max_seconds), so nothing is returned")
    assert WAITING in str(raised.value)


async def test_read_file_within_its_time_reads_as_before(monkeypatch, quick):
    _read_file_routes(monkeypatch)
    out = await srv.cdexp_read_file(disk="d", volume="0", path="/f", max_seconds=5)
    assert out["bytes"] == 10 and "0123456789" in json.dumps(out)


async def test_a_hashed_diff_with_deleted_says_a_folders_total_is_of_live_files(monkeypatch):
    _bytes_gate(monkeypatch, {"a": {"root": BACKUP, "bytes": 7 * GIB}, "b": {"root": "/"}})
    with_deleted = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "deleted": True})
    assert srv.DIFF_DELETED_MORE in with_deleted
    without = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True})
    assert srv.DIFF_DELETED_MORE not in without and without == with_deleted.replace(srv.DIFF_DELETED_MORE, "")
    # No folder side: nothing to say (the whole volume bounds every file, deleted ones too).
    _bytes_gate(monkeypatch, {"a": {"root": "/"}, "b": {"root": "/"}})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "hash": True, "deleted": True})
    assert refused and srv.DIFF_DELETED_MORE not in refused



async def test_a_later_runs_first_stream_refused_before_any_byte_is_raised(monkeypatch):
    # The reads again of an earlier run do not make a later run's own first refusal a cut: it is cdexp's error.
    _features(monkeypatch)
    _sized(monkeypatch, len(DISK))
    asked = _raw_script(monkeypatch, DISK, 16, [2, None, (503, "not_found", "gone")])
    with pytest.raises(srv.ToolError, match=r"gone \[not_found\]"):
        await srv.cdexp_hash_range(disk="d", runs="0+100;200+100")
    assert len(asked) == 3


async def test_still_cut_while_the_source_waits_says_so(monkeypatch, quick):
    # The read waited out an outage (cdexp said so), then was cut, and the reads again brought nothing.
    _route(monkeypatch)
    streams: list = []

    async def raw(_disk, _volume, offset, length):
        streams.append(offset)
        if len(streams) == 1:
            yield DISK[:32]
            await asyncio.sleep(0.4)
        raise srv.CdexpApiError(0, "read_failed", CUT)

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    with pytest.raises(srv.ToolError) as raised:
        await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK), max_seconds=10)
    assert "(read_error: read_failed)" in str(raised.value) and streams == [0, 32, 32]
    assert f"(source_waiting: true: {WAITING}; {srv.STALL_WAITING_NOTE})" in str(raised.value)


def test_reads_again_in_all_are_capped_at_64():
    # The cap the notes and CLAUDE.md name: a source that keeps cutting ends the call after this many reads again.
    assert srv.RAW_CUTS_MAX == 64 and srv.RAW_RETRIES == 2
    assert "64 in all" in srv.SEARCH_BYTES_NOTES["read_error"]


async def test_search_files_keeps_room_for_read_waited(monkeypatch, quick):
    # Files that fill a page, then a stall on the next one past max_seconds: the page carries source_waiting and
    # read_waited_seconds, and stays within the budget (without the room kept for read_waited, 76 bytes over).
    contents = [b"needle" + b"y" * 481] * 120
    _files(monkeypatch, contents, {})
    _route(monkeypatch, waiting=None)
    full = await _search_files(max_seconds=30, context=512, max_matches=1)
    k = len(full["files"])
    assert full["stopped"] == "page_budget"
    _files(monkeypatch, contents[:k + 1], {k: LONG})
    _route(monkeypatch, waiting="w" * 400)
    # 2026-12-04: 0.6 s failed twice under load (the files before the stall used it up, so the run stopped between
    # files, never waiting); 3 s leaves them room, and the stall still ends the call at max_seconds.
    out = await _search_files(max_seconds=3.0, context=512, max_matches=1)
    assert out["stopped"] == "max_seconds" and "read_waited_seconds" in out and out["source_waiting"] is True
    assert srv._size(out) <= srv.PAGE_BUDGET


async def test_reads_again_end_at_max_seconds_from_the_calls_start(monkeypatch):
    # The size read before the stream takes part of max_seconds: no read again is begun past the call's own time,
    # counted from its start, not from when the read began.
    _features(monkeypatch)
    now = {"t": 0.0}
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: now["t"]))

    async def range_size(_disk, _volume, _offset, deadline=None):
        now["t"] = 600.0
        return len(DISK)

    monkeypatch.setattr(srv, "_range_size", range_size)
    asked = []

    async def raw(_disk, _volume, offset, length):
        asked.append(offset)
        yield DISK[offset:offset + 32]
        now["t"] = 1100.0  # within 1000 s of the read's start, past 1000 s of the call's
        raise srv.CdexpApiError(0, "read_failed", CUT)

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    with pytest.raises(srv.ToolError, match="read again from where it was cut 0 times"):
        await srv.cdexp_hash_range(disk="d", offset="0", length=len(DISK), max_seconds=1000)
    assert asked == [0]


async def test_search_file_reads_again_are_capped_in_all(monkeypatch):
    data = bytes(range(32, 127)) * 40
    asked = _download(monkeypatch, data, 16, [1] * 500)
    out = await _search_file()
    assert out["stopped"] == "read_error" and out["read_retries"] == srv.RAW_CUTS_MAX
    assert len(asked) == 1 + srv.RAW_CUTS_MAX and out["scanned_bytes"] == 16 * (1 + srv.RAW_CUTS_MAX)
