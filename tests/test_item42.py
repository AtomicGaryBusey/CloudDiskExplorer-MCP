"""Backlog (2026-11-12), items 42 and 43: downloads to EOF and resumes.

42: before cdexp 8ad316b (download-range-to-eof) a whole download read a file's handle to its end, past its recorded
size where the handle gives more, while a range was clamped to the recorded size. With the feature a range ends where
the whole read ends, so a read again that ends without an error is the file's end; without it, such an end may be the
recorded size with more of the file after it, so it is never taken for the end (read_error and read_end_unknown,
or truncated null). cdexp_search_files reads a cut file on within its max_seconds; cdexp_read_file and
cdexp_read_files read on from a cut.
43: run_analysis's result for a job still running carries the estimate; the sticky-file count with the unread flag is
"at least"; cdexp_clear_jobs keeps the paces."""
from __future__ import annotations

import random
import types

import pytest
from test_stall import _route

import clouddiskexplorer_mcp.server as srv

CUT = "the download was cut off (ReadError)"
EOF_FEATURES = ("download-range", "download-range-to-eof")
OLD_FEATURES = ("download-range",)


class _Fake(list):
    posts: list


def _file(monkeypatch, data: bytes, size: int, chunk: int, script: list, features=EOF_FEATURES,
          entry: dict | None = None) -> _Fake:
    """One file whose handle gives `data` (its whole download) while its recorded size is `size`. Download k follows
    script[k] (past it: whole): None whole, an int N reset after N chunks, a str a code refusing the ticket's POST. A
    range (offset, length) is cdexp's: to the handle's end with download-range-to-eof, else clamped to `size`. Lists
    the (offset, length) of each download (None, None: the whole one)."""
    asked = _Fake()
    posts: list = []

    async def has(feature):
        return feature in features

    async def feats():
        return list(features)

    async def post(*segments, body=None):
        posts.append(body)
        step = script[len(posts) - 1] if len(posts) <= len(script) else None
        if isinstance(step, str):
            raise srv.CdexpApiError(503, step, "refused")
        return {"ticket": f"t{len(posts) - 1}"}

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": list(features)}, {}
        if segments[-1:] == ("entry",):
            return entry if entry is not None else {"size": size}, {}
        raise srv.CdexpApiError(404, "no_route", "not faked")

    async def chunks(segments, ticket, params=None, headers=None):
        k = int(ticket[1:])
        start = int(params["offset"]) if params and "offset" in params else None
        length = int(params["length"]) if params and "length" in params else None
        asked.append((start, length))
        step = script[k] if k < len(script) else None
        if start is None:
            body = data
        else:
            end = len(data) if "download-range-to-eof" in features else min(size, len(data))
            if length is not None:
                end = min(end, start + length)
            body = data[start:end]
        for n, i in enumerate(range(0, len(body), chunk)):
            if n == step:
                raise srv.CdexpApiError(0, "read_failed", CUT)
            yield body[i:i + chunk]
        if isinstance(step, int) and step >= -(-len(body) // chunk):
            raise srv.CdexpApiError(0, "read_failed", CUT)

    async def no_note(_paths):
        return {}

    monkeypatch.setattr(srv, "_declared", has)
    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_text_logs_note", no_note)
    asked.posts = posts
    return asked


# The handle gives 400 bytes, its recorded size is 200: a needle on each side of the recorded size.
LONGER = b"x" * 100 + b"needle" + b"y" * 194 + b"needle" + b"z" * 94
SIZE = 200


async def _search_file(**kw):
    args = dict(disk="d", volume="0", path="/f", pattern="needle", regex=False, multiline=True, dotall=False,
                case_sensitive=False, encodings=["utf-8"], ref=None, stream="", variant="", max_matches=50, context=4,
                scan_max_bytes=srv.SEARCH_DEFAULT_SCAN, count_only=False, distinct=False, groups=False,
                max_seconds=300)
    return await srv.cdexp_search_file(**{**args, **kw})


def _found(out):
    return [m["offset"] for m in out["matches"]]


# -- search_file ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("cut_after", [3, 15])  # 48 bytes, below the recorded size; 240, past it
async def test_search_file_with_the_feature_reads_on_past_the_recorded_size(monkeypatch, cut_after):
    asked = _file(monkeypatch, LONGER, SIZE, 16, [cut_after])
    out = await _search_file()
    assert _found(out) == [100, 300] and out["reached_end"] and out["stopped"] is None
    assert out["scanned_bytes"] == len(LONGER) and out["read_retries"] == 1
    assert asked == [(None, None), (cut_after * 16, None)] and "read_end_unknown" not in out


async def test_search_file_with_the_feature_an_empty_range_at_the_real_end_is_the_end(monkeypatch):
    asked = _file(monkeypatch, LONGER, SIZE, 16, [10 ** 6])  # every byte, then the reset
    out = await _search_file()
    assert out["reached_end"] and _found(out) == [100, 300] and asked == [(None, None), (len(LONGER), None)]


async def test_search_file_without_the_feature_never_stops_at_the_recorded_size(monkeypatch):
    # Cut below the recorded size: read on to it, then read_error, since the file may go on past it.
    asked = _file(monkeypatch, LONGER, SIZE, 16, [3], features=OLD_FEATURES)
    out = await _search_file()
    assert out["stopped"] == "read_error" and not out["reached_end"] and out["read_end_unknown"] is True
    assert out["scanned_bytes"] == SIZE and _found(out) == [100] and out["read_error"] == "read_failed"
    assert out["read_end_note"] == srv.RANGE_END_UNKNOWN_NOTE and asked == [(None, None), (48, None)]
    assert out["note"] == srv.SEARCH_FILE_NOTES["read_error"]


async def test_search_file_without_the_feature_a_cut_past_the_recorded_size_is_not_the_end(monkeypatch):
    # Before 8ad316b the range from 240 gives nothing (clamped to 200): that is no end, the file goes on to 400.
    asked = _file(monkeypatch, LONGER, SIZE, 16, [15], features=OLD_FEATURES)
    out = await _search_file()
    assert out["stopped"] == "read_error" and not out["reached_end"] and out["read_end_unknown"] is True
    assert out["scanned_bytes"] == 240 and _found(out) == [100] and asked == [(None, None), (240, None)]


async def test_search_file_without_the_feature_count_only_counts_only_what_was_read(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [3], features=OLD_FEATURES)
    out = await _search_file(count_only=True)
    assert out["count"] == 1 and out["stopped"] == "read_error" and out["read_end_unknown"] is True


async def test_search_file_uncut_reads_the_whole_handle_on_either_cdexp(monkeypatch):
    for features in (EOF_FEATURES, OLD_FEATURES):
        asked = _file(monkeypatch, LONGER, SIZE, 16, [], features=features)
        out = await _search_file()
        assert out["reached_end"] and _found(out) == [100, 300] and asked == [(None, None)]
        assert "read_end_unknown" not in out


def _oracle(data: bytes, pattern: str, regex: bool) -> list[int]:
    _, found = srv._needles(pattern, ["utf-8"], False, regex, True, False)
    return sorted(m.start() for n in found for m in n.pattern.finditer(data))


@pytest.mark.parametrize("seed", range(200))
async def test_search_file_of_a_longer_handle_through_random_cuts(monkeypatch, seed):
    rng = random.Random(seed)
    data = bytes(rng.choice(b"ab\n") for _ in range(rng.randint(2, 300)))
    size = rng.randint(1, len(data))  # the handle gives as much as its recorded size, or more
    pattern, regex = rng.choice([("ab", False), ("bab", False), (r"a+b", True), (r"^b.*a$", True)])
    script = [rng.choice([None, 0, 1, 2, 3, 5]) for _ in range(rng.randint(0, 10))]
    if script and script[0] == 0:
        script[0] = 1
    features = rng.choice([EOF_FEATURES, OLD_FEATURES])
    _file(monkeypatch, data, size, rng.randint(1, 40), script, features=features)
    out = await _search_file(pattern=pattern, regex=regex, max_matches=500)
    want, found = _oracle(data, pattern, regex), _found(out)
    if out["stopped"] == "read_error":
        assert found == want[:len(found)] and not out["reached_end"], seed
        if features == OLD_FEATURES and "read_end_unknown" in out:
            assert out["scanned_bytes"] <= len(data)
    else:
        assert out["reached_end"] and found == want and out["scanned_bytes"] == len(data), seed
        if features == OLD_FEATURES:
            assert "read_retries" not in out  # without the feature no read again ends as the file's end


# -- read_file ---------------------------------------------------------------------------------------------------

async def _read_file(**kw):
    return await srv.cdexp_read_file(**{"disk": "d", "volume": "0", "path": "/f", "max_bytes": 1000,
                                        "encoding": "latin-1", **kw})


async def test_read_file_reads_on_from_a_cut_with_the_feature(monkeypatch):
    asked = _file(monkeypatch, LONGER, SIZE, 16, [3])
    out = await _read_file()
    assert out["bytes"] == len(LONGER) and out["truncated"] is False and out["read_retries"] == 1
    assert out["data"] == LONGER.decode() and asked == [(None, None), (48, None)]


async def test_read_file_cut_without_the_feature_says_the_end_is_not_known(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [3], features=OLD_FEATURES)
    out = await _read_file()
    assert out["bytes"] == SIZE and out["truncated"] is None and out["truncated_note"] == srv.RANGE_END_UNKNOWN_NOTE
    assert out["data"] == LONGER[:SIZE].decode()


async def test_read_file_still_cut_gives_the_bytes_before_the_cut(monkeypatch):
    # Backlog item 45: was an error; now the bytes before the cut, marked partial.
    _file(monkeypatch, LONGER, SIZE, 16, [3, 0, 0])
    out = await _read_file()
    assert out["bytes"] == 48 and out["partial"] is True and out["read_error"] == "read_failed"
    assert out["truncated"] is None and out["cut_at"] == 48 and out["data"] == LONGER[:48].decode()


@pytest.mark.parametrize("features,variant", [((), ""), (EOF_FEATURES, "raw")])
async def test_read_file_cut_is_not_read_on_without_download_range_or_with_a_variant(monkeypatch, features, variant):
    asked = _file(monkeypatch, LONGER, SIZE, 16, [3], features=features)
    out = await _read_file(variant=variant)
    assert out["partial"] is True and out["bytes"] == 48 and "read_retries" not in out
    assert asked == [(None, None)]


async def test_read_file_ranged_without_the_feature_does_not_claim_the_end(monkeypatch):
    asked = _file(monkeypatch, LONGER, SIZE, 16, [], features=OLD_FEATURES)
    out = await _read_file(offset=10)
    assert out["bytes"] == SIZE - 10 and out["truncated"] is None and asked == [(10, 1001)]
    asked = _file(monkeypatch, LONGER, SIZE, 16, [], features=EOF_FEATURES)
    out = await _read_file(offset=10)
    assert out["bytes"] == len(LONGER) - 10 and out["truncated"] is False and "truncated_note" not in out
    out = await _read_file(offset=10, max_bytes=20)  # the range still gives a byte more: truncated, on either
    assert out["truncated"] is True and "truncated_note" not in out


async def test_read_file_tail_of_a_longer_handle(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    out = await _read_file(tail=True, max_bytes=10)
    assert out["offset"] == SIZE - 10 and out["truncated"] is True and out["tail_note"] == srv.TAIL_PAST_SIZE_NOTE
    _file(monkeypatch, LONGER, SIZE, 16, [], features=OLD_FEATURES)
    out = await _read_file(tail=True, max_bytes=10)
    assert out["truncated"] is None and "tail_note" not in out
    _file(monkeypatch, LONGER[:SIZE], SIZE, 16, [])  # a handle of its recorded size: the tail is the end
    out = await _read_file(tail=True, max_bytes=10)
    assert out["truncated"] is False and "tail_note" not in out and "truncated_note" not in out


async def test_read_file_ranged_cut_reads_on_from_the_ranges_offset(monkeypatch):
    asked = _file(monkeypatch, LONGER, SIZE, 16, [2])
    out = await _read_file(offset=50, max_bytes=300)
    assert out["data"] == LONGER[50:350].decode() and out["truncated"] is True
    assert asked == [(50, 301), (82, None)]


async def test_read_file_max_seconds_says_it_bounds_every_cdexp():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_read_file")
    text = tool.input_schema["properties"]["max_seconds"]["description"]
    assert "default 300, on every cdexp version" in text and "read on from the cut" in text
    assert "(null: not known)" in tool.description


# -- read_files ---------------------------------------------------------------------------------------------------

async def test_read_files_reads_on_from_a_cut(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [3])
    out = await srv.cdexp_read_files(disk="d", volume="0", paths=["/f"], max_bytes_each=4096, encoding="latin-1")
    [item] = out["items"]
    assert item["bytes"] == len(LONGER) and item["truncated"] is False and item["read_retries"] == 1


async def test_read_files_cut_without_the_feature_says_the_end_is_not_known(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [3], features=OLD_FEATURES)
    out = await srv.cdexp_read_files(disk="d", volume="0", paths=["/f"], max_bytes_each=4096, encoding="latin-1")
    [item] = out["items"]
    assert item["bytes"] == SIZE and item["truncated"] is None
    assert item["truncated_note"] == srv.RANGE_END_UNKNOWN_SHORT


async def test_read_files_still_cut_gives_that_items_bytes_before_the_cut(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [3, 0, 0])
    out = await srv.cdexp_read_files(disk="d", volume="0", paths=["/f"], max_bytes_each=4096)
    [item] = out["items"]
    assert "error" not in item and item["partial"] is True and item["bytes"] == 48 and item["cut_at"] == 48


# -- search_files -------------------------------------------------------------------------------------------------

def _files(monkeypatch, files: list[bytes], scripts: dict[int, list], features=EOF_FEATURES,
           size: int | None = None) -> list:
    """search_files over files[i] (path /fi, ref i); file i's download k follows scripts[i][k] as in _file."""
    rows = [{"path": f"/f{i}", "ref": i, "size": len(c) if size is None else size} for i, c in enumerate(files)]
    asked: list = []
    tickets: list = []

    async def select(*args, **kwargs):
        return [dict(r) for r in rows], False, True

    async def has(feature):
        return feature in features

    async def feats():
        return list(features)

    async def post(*segments, body=None):
        i = body["ref"]
        k = sum(1 for t in tickets if t[0] == i)
        step = scripts.get(i, [])[k] if k < len(scripts.get(i, [])) else None
        tickets.append((i, k))
        if isinstance(step, str):
            raise srv.CdexpApiError(503, step, "refused")
        return {"ticket": f"{i}.{k}"}

    async def chunks(segments, ticket, params=None, headers=None):
        i, k = map(int, ticket.split("."))
        start = int(params["offset"]) if params and "offset" in params else None
        asked.append((i, start))
        step = scripts.get(i, [])[k] if k < len(scripts.get(i, [])) else None
        data = files[i]
        recorded = rows[i]["size"]
        body = data if start is None else data[start:len(data) if "download-range-to-eof" in features
                                               else min(recorded, len(data))]
        for n, at in enumerate(range(0, len(body), 16)):
            if n == step:
                raise srv.CdexpApiError(0, "read_failed", CUT)
            yield body[at:at + 16]

    async def no_note(_paths):
        return {}

    async def no_refusal(*_args):
        return None

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_declared", has)
    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_text_logs_note", no_note)
    monkeypatch.setattr(srv, "_search_files_too_costly", no_refusal)
    return asked


async def _search_files(**kw):
    return await srv.cdexp_search_files(**{"disk": "d", "volume": "0", "pattern": "needle", "max_seconds": 30, **kw})


FILE = b"x" * 40 + b"needle" + b"y" * 40 + b"needle" + b"z" * 40


async def test_search_files_reads_a_cut_file_on(monkeypatch):
    _route(monkeypatch, waiting=None)
    asked = _files(monkeypatch, [FILE, FILE], {0: [4]})
    out = await _search_files()
    assert out["files_skipped"] == [] and out["files_scanned"] == 2 and out["matches"] == 4
    assert [f["matches"][1]["offset"] for f in out["files"]] == [86, 86]
    assert out["files"][0]["read_retries"] == 1 and out["files"][0]["stopped"] is None
    assert (0, 64) in asked


async def test_search_files_still_cut_lists_the_file_with_what_was_decided(monkeypatch):
    _route(monkeypatch, waiting=None)
    _files(monkeypatch, [FILE, FILE], {0: [4, 0, 0]})
    out = await _search_files()
    first = out["files"][0]
    assert first["stopped"] == "read_error" and first["read_error"] == "read_failed" and not first["reached_end"]
    assert [m["offset"] for m in first["matches"]] == [40] and first["read_retries"] == srv.RAW_RETRIES
    assert srv.SEARCH_FILES_READ_ERROR in out["notes"] and out["files_skipped"] == [] and out["files_scanned"] == 2


async def test_search_files_without_download_range_skips_a_cut_file_as_before(monkeypatch):
    _route(monkeypatch, waiting=None)
    asked = _files(monkeypatch, [FILE, FILE], {0: [4]}, features=())
    out = await _search_files()
    assert [s["ref"] for s in out["files_skipped"]] == [0] and out["files_skipped"][0]["reason"] == "error"
    assert asked == [(0, None), (1, None)]


async def test_search_files_without_the_feature_never_ends_a_file_at_its_recorded_size(monkeypatch):
    _route(monkeypatch, waiting=None)
    _files(monkeypatch, [FILE], {0: [2]}, features=OLD_FEATURES, size=60)  # recorded 60, the handle gives 132
    out = await _search_files()
    [first] = out["files"]
    assert first["stopped"] == "read_error" and first["read_end_unknown"] is True and first["scanned_bytes"] == 60
    assert srv.RANGE_END_UNKNOWN_NOTE in out["notes"]


@pytest.mark.parametrize("code", ["source_unreachable", srv.SOURCE_WAITING])
async def test_search_files_cdexp_itself_failing_on_a_read_again_stops_the_run(monkeypatch, code):
    _route(monkeypatch, waiting=None)
    _files(monkeypatch, [FILE, FILE], {0: [4, code]})
    out = await _search_files()
    assert out["next_offset"] == 0 and out["files_scanned"] == 0
    assert out["stopped"] == ("error" if code != srv.SOURCE_WAITING else srv.SOURCE_WAITING)


async def test_search_files_reads_again_end_at_the_runs_max_seconds(monkeypatch):
    _route(monkeypatch, waiting=None)
    now = {"t": 0.0}
    monkeypatch.setattr(srv, "time", types.SimpleNamespace(monotonic=lambda: now["t"], time=lambda: 0.0))
    asked = _files(monkeypatch, [FILE], {0: [4]})
    real = srv.client.chunks

    async def late(segments, ticket, params=None, headers=None):
        try:
            async for chunk in real(segments, ticket, params, headers):
                yield chunk
        except srv.CdexpApiError:
            # The cut comes after max_seconds. Backlog item 48: a file still flowing past it stops there itself, so the
            # clock moves only with the cut.
            now["t"] = 1000.0
            raise

    monkeypatch.setattr(srv.client, "chunks", late)
    out = await _search_files(max_seconds=500)
    [first] = out["files"]
    assert first["stopped"] == "read_error" and "read_retries" not in first and asked == [(0, None)]


async def test_search_files_timeout_is_still_fatal_and_not_read_again(monkeypatch):
    _route(monkeypatch, waiting=None)
    asked = _files(monkeypatch, [FILE, FILE], {})
    real = srv.client.chunks

    async def timing_out(segments, ticket, params=None, headers=None):
        async for chunk in real(segments, ticket, params, headers):
            yield chunk
            raise srv.CdexpApiError(0, "timeout", "slow")

    monkeypatch.setattr(srv.client, "chunks", timing_out)
    out = await _search_files()
    assert out["stopped"] == "error" and asked == [(0, None)]


# -- item 43 ------------------------------------------------------------------------------------------------------

async def test_run_analysis_still_running_carries_the_estimate(monkeypatch):
    import time as real_time
    job = {"id": 3, "kind": "analysis", "status": "running", "progress": 0.25, "started": real_time.time() - 100}

    async def post(*segments, body=None):
        return {"job": dict(job)}

    async def waited(j, seconds, ctx):
        return j, 0.0

    async def same(j, *a, **k):
        return j

    async def nothing(*a, **k):
        return None

    async def feats():
        return ["yara"]

    async def generation():
        return 1

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["yara"]}, {}
        if segments == ("jobs",):
            return [], {}
        raise srv.CdexpApiError(404, "no_route", "not faked")

    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_waited", waited)
    monkeypatch.setattr(srv, "_finished", same)
    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv, "_cost_note", nothing)
    out = await srv.cdexp_run_analysis(disk="d", volume="0", kind="yara", options={"rules": "rule a {condition: true}"},
                                       wait_seconds=0)
    assert 250 <= out["estimated_seconds_left"] <= 350 and out["estimate_note"] == srv.ESTIMATE_NOTE
    assert srv._time_left({**job, "kind": "index"}) == {}


@pytest.mark.parametrize("unread", [True, False])
async def test_the_sticky_file_count_is_a_floor_with_the_unread_flag(monkeypatch, unread):
    path = "/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"

    async def get(*segments, params=None):
        if segments[-1:] == ("find",):
            return [{"path": path, "kind": "file"}], {"X-Cdexp-Unread": "1" if unread else "0"}
        raise srv.CdexpApiError(404, "no_route", "not faked")

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_has_cache", {})
    monkeypatch.setattr(srv, "_has_facts", {})
    words = await srv._cost_words("sticky-notes", "d", "0")
    assert ("at least 1 such file(s)" in words) == unread and (srv.STICKY_FLOOR_WORDS in words) == unread
    assert "holds" in words


def test_clearing_jobs_keeps_the_paces(monkeypatch):
    for name in ("_prefetch_pace", "_lnk_pace", "_nonzero_pace"):
        monkeypatch.setattr(srv, name, {})
    srv._prefetch_pace["d"] = (1.0, 5.0)
    srv._lnk_pace[("d", "0")] = (1.0, 5.0)
    srv._nonzero_pace[("d", "0")] = (1e6, 0.5, 5.0)
    srv._forget_jobs({"1-1"})
    assert srv._prefetch_pace and srv._lnk_pace and srv._nonzero_pace
