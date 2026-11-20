"""Backlog items 76 to 79 (cdexp 382a1f8..f24224f).

76. _image_unread: a cut list of a span of runs is read on from the end of its last part; unread_ranges and
    unread_range_count are the disk's or volume's ranges, each once, joined; with unread-many (79) the runs are asked
    in one request per 256, so each run's unread_bytes is cdexp's own.
77. apfs-extents: APFS files have places, so nonzero-map's live is offered there and its bounds given;
    fat-folders-live: what the not_live note says of FAT and exFAT folders.
78. find-shared: `shared` on cdexp_ls and cdexp_find, and what a hashed diff's whole-volume excludes take off where
    files can share extents; job-busy-seconds: a running analysis's estimate from its busy time.
79. recovery-unread-rows: a finished recovery job's own count of its rows with unread bytes."""
from __future__ import annotations

import asyncio
import math
import random

import pytest
from test_adopt1113b import MAP_ROWS, MAP_SUMMARY, _live_calls
from test_adopt1113c import ROOT, UDF_ROWS, _declares, _fs
from test_backlog7172 import _job as _running, clock  # noqa: F401 - clock is a fixture
from test_batchA import OPTIONS, _bytes_gate
from test_batchA import _file as _row
from test_lows import REAL_SHARES
from test_r1112 import MAP_JOB, _cdexp_jobs
from test_round26 import Volume, _done, _job
from test_round28 import _generation, _real_features
from test_tools import FLOPPY

import clouddiskexplorer_mcp.server as srv
from conftest import ToolFailed


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_job_options", "_flag_checked", "_results_read",
                 "_row_counts_cache", "_unread_extents", "_phases", "_offers", "_job_offers", "_not_recovered_kept"):
        monkeypatch.setattr(srv, name, {})


def test_cdexp_declares_every_feature_adopted_and_the_readme_names_each():
    real = _real_features(burns=True)
    readme = (ROOT / "README.md").read_text()
    for feature in ("apfs-extents", "fat-folders-live", "find-shared", "job-busy-seconds", "unread-many",
                    "recovery-unread-rows"):
        assert feature in real, feature
        assert f"feature `{feature}`" in readme, feature
    assert (srv.APFS_EXTENTS_FEATURE, srv.FAT_FOLDERS_FEATURE, srv.FIND_SHARED, srv.UNREAD_MANY_FEATURE) == (
        "apfs-extents", "fat-folders-live", "find-shared", "unread-many")


# -- 76 and 79: the image's unread ranges --------------------------------------------------------------------------

class Image:
    """cdexp's unread route over an image whose unread ranges are `unread` [(offset, length)], answered as cdexp
    answers: the ranges clipped to the range asked, ascending and joined, the first `limit` listed, the bytes and
    the count of them all. `spoil(n, body)` changes the nth request's body (from 0)."""

    def __init__(self, unread, limit=1000, spoil=None):
        self.unread, self.limit, self.spoil, self.asked = srv._joined(unread), limit, spoil, []

    def one(self, offset, length, volume=None):
        parts = [(max(a, offset), min(a + n, offset + length) - max(a, offset)) for a, n in self.unread
                 if max(a, offset) < min(a + n, offset + length)]
        return {"volume": volume, "offset": offset, "length": length, "known": True,
                "unread_bytes": sum(n for _, n in parts), "range_count": len(parts),
                "ranges": [{"offset": a, "length": n} for a, n in parts[:self.limit]],
                "truncated": len(parts) > self.limit}

    async def get(self, *segments, params=None, **kwargs):
        assert segments == ("disks", "pc", "unread"), segments
        if "ranges" in params:
            assert "offset" not in params and "length" not in params  # cdexp refuses both
            runs = [tuple(map(int, part.split(":"))) for part in params["ranges"].split(",")]
            assert len(runs) <= 256  # cdexp's MAX_UNREAD_ASKED
            self.asked.append(runs)
            each = [self.one(a, n, params.get("volume")) for a, n in runs]
            body = {"volume": params.get("volume"), "known": True,
                    "unread_bytes": sum(e["unread_bytes"] for e in each), "results": each}
        else:
            self.asked.append((int(params["offset"]), int(params["length"])))
            body = self.one(int(params["offset"]), int(params["length"]), params.get("volume"))
        if self.spoil is not None:
            body = self.spoil(len(self.asked) - 1, body)
        if isinstance(body, BaseException):
            raise body
        return body, {}


def _image(monkeypatch, unread, many=False, **more):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE, *([srv.UNREAD_MANY_FEATURE] if many else []))
    image = Image(unread, **more)
    monkeypatch.setattr(srv.client, "get", image.get)
    return image


def _truth(unread, runs):
    """(the runs' unread bytes, each run's counted; the disk's unread ranges within the runs, joined), by bytes."""
    bad = {b for a, n in unread for b in range(a, a + n)}
    total = sum(1 for a, n in runs for b in range(a, a + n) if b in bad)
    hit = sorted({b for a, n in runs for b in range(a, a + n) if b in bad})
    ranges = []
    for b in hit:
        if ranges and ranges[-1][0] + ranges[-1][1] == b:
            ranges[-1][1] += 1
        else:
            ranges.append([b, 1])
    return total, [{"offset": a, "length": n} for a, n in ranges]


def test_joined_gives_each_byte_once_in_order():
    assert srv._joined([(10, 5), (0, 3), (3, 2), (12, 10), (30, 1)]) == [(0, 5), (10, 12), (30, 1)]
    assert srv._joined([]) == []


async def test_a_cut_list_of_a_span_of_runs_is_read_on_from_its_last_part(monkeypatch):
    unread = [(10 * i, 4) for i in range(10)]  # 0-4, 10-14, ... 90-94
    image = _image(monkeypatch, unread, limit=4)
    out = await srv._image_unread("pc", "1", [(0, 50), (60, 40)])
    # the span, then from the end of the last part listed (34) to the span's end, and again (74)
    assert image.asked == [(0, 100), (34, 66), (74, 26)]
    total, ranges = _truth(unread, [(0, 50), (60, 40)])
    assert out == {"unread_bytes": total, "unread_ranges": ranges, "unread_range_count": 9,
                   "image_unread_note": srv.IMAGE_UNREAD_NOTE}
    assert total == 36


async def test_one_range_is_never_read_on_its_count_is_cdexps(monkeypatch):
    image = _image(monkeypatch, [(10 * i, 4) for i in range(10)], limit=4, many=True)
    out = await srv._image_unread("pc", "1", [(0, 100)])
    assert image.asked == [(0, 100)]  # not as ranges either: one range is asked as offset and length
    assert out["unread_bytes"] == 40 and out["unread_range_count"] == 10 and len(out["unread_ranges"]) == 4


@pytest.mark.parametrize("many", [False, True])
@pytest.mark.parametrize("seed", range(60))
async def test_runs_give_the_truth_whatever_cdexp_cuts(monkeypatch, many, seed):
    rng = random.Random(seed)
    unread = [(rng.randrange(0, 400), rng.randrange(1, 12)) for _ in range(rng.randrange(0, 30))]
    runs = [(rng.randrange(0, 380), rng.randrange(1, 40)) for _ in range(rng.randrange(2, 7))]
    if rng.random() < 0.3:
        runs.append(runs[0])  # a run given twice is read twice
    if rng.random() < 0.3:
        runs.append((runs[1][0] + runs[1][1], 5))  # a run that follows another on the disk
    monkeypatch.setattr(srv, "UNREAD_PAGES_MAX", 1000)
    image = _image(monkeypatch, unread, many=many, limit=rng.randrange(1, 5))
    out = await srv._image_unread("pc", "1", runs, shown=1000)
    total, ranges = _truth(unread, runs)
    if not total:
        assert out == {}
    else:
        assert out == {"unread_bytes": total, "unread_ranges": ranges, "unread_range_count": len(ranges),
                       "image_unread_note": srv.IMAGE_UNREAD_NOTE}
    assert isinstance(image.asked[0], list) is many


async def test_a_part_across_two_runs_that_touch_is_one_range_and_a_run_twice_counts_its_bytes_twice(monkeypatch):
    _image(monkeypatch, [(90, 20), (300, 5)])
    out = await srv._image_unread("pc", "1", [(300, 10), (100, 50), (50, 50), (300, 10)])
    assert out["unread_ranges"] == [{"offset": 90, "length": 20}, {"offset": 300, "length": 5}]  # the disk's order
    assert out["unread_range_count"] == 2 and out["unread_bytes"] == 30  # 300 to 305 read twice
    assert "each once" in srv.IMAGE_UNREAD_NOTE and "counts twice" in srv.IMAGE_UNREAD_NOTE


async def test_with_unread_many_runs_are_asked_in_requests_of_256(monkeypatch):
    image = _image(monkeypatch, [(5, 1), (3000, 2)], many=True)
    runs = [(10 * i, 6) for i in range(600)]
    seen = []
    get = image.get

    async def spy(*segments, params=None, **kwargs):
        seen.append(dict(params))
        return await get(*segments, params=params, **kwargs)

    monkeypatch.setattr(srv.client, "get", spy)
    out = await srv._image_unread("pc", "1", runs)
    assert [len(a) for a in image.asked] == [256, 256, 88] and sum(image.asked, []) == runs
    assert seen[0]["ranges"].startswith("0:6,10:6,20:6,") and seen[0]["volume"] == "1"
    assert out["unread_bytes"] == 3 and out["unread_range_count"] == 2
    seen.clear()
    await srv._image_unread("pc", "", runs[:2])
    assert seen == [{"ranges": "0:6,10:6"}]  # the disk: no volume


async def test_with_unread_many_each_runs_cut_list_is_read_on_and_its_bytes_are_cdexps(monkeypatch):
    unread = [(2 * i, 1) for i in range(40)]
    image = _image(monkeypatch, unread, many=True, limit=3)
    out = await srv._image_unread("pc", "1", [(0, 10), (40, 12)], shown=100)
    assert image.asked == [[(0, 10), (40, 12)], (5, 5), (45, 7)]
    total, ranges = _truth(unread, [(0, 10), (40, 12)])
    assert (out["unread_bytes"], out["unread_ranges"], out["unread_range_count"]) == (total, ranges, 11)
    # no request left to read the lists on: the bytes are still cdexp's own, the count is of the parts listed
    monkeypatch.setattr(srv, "UNREAD_PAGES_MAX", 1)
    image.asked.clear()
    out = await srv._image_unread("pc", "1", [(0, 10), (40, 12)], shown=100)
    assert len(image.asked) == 2 and out["unread_bytes"] == total and "unread_bytes_at_least" not in out
    assert out["unread_range_count_at_least"] == 3 + 5 and "unread_range_count" not in out


async def test_a_span_not_read_whole_gives_what_its_listed_parts_show_as_at_least(monkeypatch):
    unread = [(10 * i, 4) for i in range(10)]
    monkeypatch.setattr(srv, "UNREAD_PAGES_MAX", 1)
    image = _image(monkeypatch, unread, limit=4)
    out = await srv._image_unread("pc", "1", [(0, 50), (60, 40)])
    assert image.asked == [(0, 100), (34, 66)]  # eight parts listed, to 74
    assert out == {"unread_bytes_at_least": 28, "unread_ranges": out["unread_ranges"],
                   "unread_range_count_at_least": 7, "image_unread_note": srv.IMAGE_UNREAD_NOTE}
    assert out["unread_ranges"][-1] == {"offset": 70, "length": 4}
    monkeypatch.setattr(srv, "UNREAD_PAGES_MAX", 2)
    assert (await srv._image_unread("pc", "1", [(0, 50), (60, 40)]))["unread_bytes"] == 36


@pytest.mark.parametrize("second", [
    {"known": False, "unread_bytes": None, "ranges": [], "truncated": False},
    srv.CdexpApiError(400, "bad_request", "x"),
    RuntimeError("anything"),
    "empty",  # still cut, and nothing listed: no request would go further
    "short",  # the list read whole does not add up to cdexp's count for the span
])
async def test_a_page_that_fails_or_goes_nowhere_leaves_at_least(monkeypatch, second):
    def spoil(n, body):
        if n == 0:
            return body
        if second == "empty":
            return {**body, "ranges": [], "truncated": True}
        if second == "short":
            return {**body, "ranges": body["ranges"][:1], "unread_bytes": body["ranges"][0]["length"],
                    "truncated": False}
        return second

    image = _image(monkeypatch, [(10 * i, 4) for i in range(10)], limit=4, spoil=spoil)
    out = await srv._image_unread("pc", "1", [(0, 50), (60, 40)])
    assert len(image.asked) == 2  # never asked again after it
    assert "unread_bytes" not in out and "unread_range_count" not in out
    assert out["unread_bytes_at_least"] == (20 if second == "short" else 16)
    assert out["unread_range_count_at_least"] == (5 if second == "short" else 4)


async def test_the_time_running_out_while_a_list_is_read_on_keeps_the_first_answer(monkeypatch):
    monkeypatch.setattr(srv, "UNREAD_ROUTE_SECONDS", 0.2)
    image = _image(monkeypatch, [(10 * i, 4) for i in range(10)], limit=4)
    get = image.get

    async def slow(*segments, params=None, **kwargs):
        if image.asked:
            await asyncio.sleep(5)
        return await get(*segments, params=params, **kwargs)

    monkeypatch.setattr(srv.client, "get", slow)
    out = await srv._image_unread("pc", "1", [(0, 50), (60, 40)])
    assert image.asked == [(0, 100)] and out["unread_bytes_at_least"] == 16
    # while the first answer is awaited: nothing is known
    image.asked.append("x")
    assert await srv._image_unread("pc", "1", [(0, 50), (60, 40)]) == {}


@pytest.mark.parametrize("spoil", [
    lambda n, body: {**body, "results": body["results"][:1]},  # another number of ranges than asked
    lambda n, body: {**body, "results": [body["results"][0], {**body["results"][1], "known": False}]},
    lambda n, body: {**body, "results": body["results"] + body["results"]},
    lambda n, body: {**body, "results": None},
    lambda n, body: {"known": False, "unread_bytes": None, "note": "a raw image"},
    lambda n, body: srv.CdexpApiError(400, "past_end", "offset 9 is past the end"),
])
async def test_with_unread_many_an_answer_not_known_gives_nothing(monkeypatch, spoil):
    _image(monkeypatch, [(0, 100)], many=True, spoil=spoil)
    assert await srv._image_unread("pc", "1", [(0, 10), (20, 10)]) == {}


async def test_the_second_request_of_runs_not_known_gives_nothing(monkeypatch):
    monkeypatch.setattr(srv, "UNREAD_MANY_ASKED", 2)
    image = _image(monkeypatch, [(0, 100)], many=True,
                   spoil=lambda n, body: body if n == 0 else {**body, "results": []})
    assert await srv._image_unread("pc", "1", [(0, 10), (20, 10), (40, 10)]) == {}
    assert image.asked == [[(0, 10), (20, 10)], [(40, 10)]]


async def test_a_real_cdexp_takes_the_ranges_as_they_are_sent(call):
    # a raw image keeps no record: known false for each range, which is no answer (None), not a refusal (an error)
    assert "unread-many" in await srv._features()
    assert await srv._unread_many("hidden", FLOPPY, [(0, 512), (4096, 100)]) == [None, None]
    data, _ = await srv.client.get("disks", "hidden", "unread", params={"ranges": "0:512,4096:100", "volume": FLOPPY})
    assert data["known"] is False and [r["offset"] for r in data["results"]] == [0, 4096]
    assert [r["length"] for r in data["results"]] == [512, 100]


def test_a_hash_ranges_item_keeps_the_count_that_is_at_least():
    assert srv.UNREAD_ITEM_KEYS == ("unread_bytes", "unread_bytes_at_least", "unread_range_count",
                                    "unread_range_count_at_least")
    assert not hasattr(srv, "UNREAD_RUNS_ASKED")


# -- 79: a recovery job's own count of its rows with unread bytes ------------------------------------------------------

@pytest.mark.parametrize("analysis, summary, count", [
    ("fat-orphans", {"rows_with_unread_bytes": 5}, 5), ("udf-history", {"rows_with_unread_bytes": 0}, 0),
    ("ext-deleted", {"rows_with_unread_bytes": 0}, 0), ("f2fs-deleted", {"rows_with_unread_bytes": 7}, 7),
    ("reiserfs-deleted", {"rows_with_unread_bytes": 1}, 1), ("fat-orphans", {}, None), ("fat-orphans", None, None),
    ("fat-orphans", {"rows_with_unread_bytes": True}, None), ("fat-orphans", {"rows_with_unread_bytes": -1}, None),
    ("fat-orphans", {"rows_with_unread_bytes": "5"}, None), ("journal", {"rows_with_unread_bytes": 5}, None),
])
def test_the_summarys_count_is_read_strictly(analysis, summary, count):
    assert srv._summary_unread(analysis, summary) == count


@pytest.mark.parametrize("kind", ["fat-orphans", "ext-deleted", "f2fs-deleted", "reiserfs-deleted"])
async def test_the_summarys_count_replaces_the_rows_counted_here(monkeypatch, kind):
    _job(monkeypatch, UDF_ROWS, kind, [kind], summary={"rows_with_unread_bytes": 5, "notes": []})
    out = await srv._finished(_done(kind))
    assert out["unread_bytes_rows"] == 5 and out["unread_bytes_note"] == srv.UNREAD_BYTES_NOTE  # the rows say 1
    assert list(out).index("unread_bytes_rows") < list(out).index("id")
    assert {"flag": "unread_bytes_rows", "count": 5} in srv._flag_checked["1-1"]
    # cdexp's 0 (it counted every row) is none, whatever the rows read here say
    srv._row_counts_cache.clear()
    _job(monkeypatch, UDF_ROWS, kind, [kind], summary={"rows_with_unread_bytes": 0, "notes": []})
    out = await srv._finished(_done(kind))
    assert not [k for k in out if k.startswith("unread_bytes")]
    # no count in the summary (an older cdexp, or a job whose rows are not all produced): the rows are counted here
    srv._row_counts_cache.clear()
    _job(monkeypatch, UDF_ROWS, kind, [kind], summary={"notes": []})
    assert (await srv._finished(_done(kind)))["unread_bytes_rows"] == 1


async def test_with_the_summarys_count_no_at_least_count_rides_beside_it(monkeypatch):
    _generation(monkeypatch)
    monkeypatch.setattr(srv, "ROW_COUNTS_SECONDS", -1.0)  # not every row could be read
    rows = [{"unread_bytes": 4, "type_mismatch": "x"}]
    out = await srv._row_counts("1-1", "ext-deleted", rows, 10, {"rows_with_unread_bytes": 9})
    assert out == {"type_mismatches_at_least": 1, "type_mismatches_note": srv.TYPE_MISMATCHES_NOTE}
    out = await srv._row_counts("1-1", "ext-deleted", rows, 10, {"rows_with_unread_bytes": None})
    assert out["unread_bytes_rows_at_least"] == 1 and out["type_mismatches_at_least"] == 1


def test_each_recovery_kinds_help_names_the_summarys_count():
    for kind in srv.UNREAD_COUNTED_KINDS:
        assert "recovery-unread-rows" in srv.ANALYSIS_HELP[kind] and "f24224f" in srv.ANALYSIS_HELP[kind]
    assert "counts this job's rows" in srv.UNREAD_BYTES_NOTE  # true of cdexp's count and of this server's


# -- 77: APFS files' places, FAT and exFAT folders -------------------------------------------------------------------

@pytest.mark.parametrize("fs_type, declared, none", [
    ("apfs", False, True), ("apfs", True, False), ("ntfs", False, False), ("hfs", False, False), (None, False, False),
])
async def test_apfs_places_no_file_only_where_cdexp_does_not_declare_apfs_extents(monkeypatch, fs_type, declared, none):
    _declares(monkeypatch, *([srv.APFS_EXTENTS_FEATURE] if declared else ["nonzero-live"]))
    assert await srv._no_file_places(fs_type) is none


@pytest.mark.parametrize("declared", [True, False])
async def test_the_live_map_is_offered_on_apfs_where_its_files_are_placed(monkeypatch, declared):
    features = ["nonzero-map", "nonzero-live"] + (["apfs-extents"] if declared else [])
    _job(monkeypatch, MAP_ROWS, "nonzero-map", features, Volume(), summary=MAP_SUMMARY)
    _generation(monkeypatch)
    _fs(monkeypatch, "apfs")
    srv._job_options["1-1"] = {}
    assert await srv._volume_check("pc", "2", "locatable") is declared
    assert len(_live_calls(await srv._finished(_done("nonzero-map")))) == int(declared)


@pytest.mark.parametrize("declared, summary, bounds, noted", [
    (False, {"live_bytes": 0}, False, True), (True, {"live_bytes": 0}, True, False),
    (True, {"live_bytes": 0, "live_not_available": "apfs"}, False, False),  # cdexp's own word still decides
    (True, {"live": False}, False, False),
])
async def test_an_apfs_maps_live_counts_stand_where_cdexp_declares_apfs_extents(monkeypatch, declared, summary,
                                                                                 bounds, noted):
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": [{"offset": 0, "length": 100, "live_bytes": 0}]},
                              "1-2": {"kind": "udf-history", "rows": [{"data_runs": "0+40"}]}})
    _fs(monkeypatch, "apfs")
    _declares(monkeypatch, *([srv.APFS_EXTENTS_FEATURE] if declared else []))
    out = await srv._not_recovered(MAP_JOB, summary)
    assert ("not_live" in out["not_recovered"]) is bounds
    assert await srv._live_unplaced("pc", "1", summary) is not bounds
    assert ("live_note" in await srv._live_unplaced_note("pc", "1", summary)) is noted


def test_the_apfs_note_claims_no_version_it_cannot_know():
    note = srv.NONZERO_LIVE_UNPLACED_NOTE
    assert "does not declare apfs-extents" in note and "cannot tell whether any file was located" in note
    assert "before" not in note and "d6f6a47" not in note and "382a1f8" not in note


@pytest.mark.parametrize("declared", [True, False])
async def test_the_not_live_note_says_what_this_cdexp_counts_of_fat_folders(monkeypatch, declared):
    _cdexp_jobs(monkeypatch, {"1-1": {"kind": "nonzero-map", "rows": [{"offset": 0, "length": 100, "live_bytes": 0}]},
                              "1-2": {"kind": "udf-history", "rows": [{"data_runs": "0+40"}]}})
    _fs(monkeypatch, "fat")
    _declares(monkeypatch, *([srv.FAT_FOLDERS_FEATURE] if declared else []))
    note = (await srv._not_recovered(MAP_JOB, {}))["not_live_note"]
    assert note == srv.NOT_LIVE_NOTE.format(folders=srv.NOT_LIVE_FOLDERS[declared]) and "{" not in note
    assert ("upper bound that includes them" in note) is not declared
    assert ("XFS, FAT and exFAT" in note) is declared
    assert "HFS+ and APFS folders have no blocks of their own" in note and "not checked" in note


def test_the_nonzero_help_names_both_features_and_what_apfs_and_hfs_count():
    help_ = srv.ANALYSIS_HELP["nonzero-map"]
    for words in ("fat-folders-live", "apfs-extents", "HFS+ and APFS folders have no blocks of their own",
                  "compressed inside its own attribute", "encrypted bytes", "not checked by cdexp"):
        assert words in help_, words
    assert "on APFS cdexp places no file" not in help_


# -- 78: shared on ls and find ---------------------------------------------------------------------------------------

def test_the_field_shared_shows_its_three_keys():
    entry = {"path": "/a", "size": 3, "shared_bytes": 4096, "shared_with": ["/b"], "shared_with_more": 0, "ref": 9}
    assert srv._shape(entry, False, ["shared", "size"]) == {
        "path": "/a", "shared_bytes": 4096, "shared_with": ["/b"], "shared_with_more": 0, "shared_cut": None, "size": 3}
    assert srv._shape(entry, False, ["size"]) == {"path": "/a", "size": 3}
    assert "shared_bytes" not in srv._shape(entry, False, None)  # the summary: only when asked for


async def test_shared_is_sent_only_when_fields_name_it_and_refused_without_the_feature(monkeypatch):
    async def features():
        return ["find-allocated", "find-shared"]

    monkeypatch.setattr(srv, "_features", features)
    assert await srv._shared_param(["size", "shared"]) == {"shared": 1}
    assert await srv._shared_param(["size", "allocated"]) == {} and await srv._shared_param(None) == {}

    async def older():
        return ["find-allocated"]

    monkeypatch.setattr(srv, "_features", older)
    with pytest.raises(srv.ToolError, match="no find-shared support .*50f94aa"):
        await srv._shared_param(["shared"])
    assert await srv._shared_param(["size"]) == {}


def test_the_refusal_without_the_extent_table_says_what_builds_it():
    exc = srv.CdexpApiError(409, "extents_not_built", "shared needs the volume's extent table")
    text = srv._describe(exc)
    assert text.endswith("[extents_not_built]; " + srv.EXTENTS_NOT_BUILT_NOTE) and "cdexp_owner" in text
    assert srv.EXTENTS_NOT_BUILT_NOTE not in srv._describe(srv.CdexpApiError(409, "not_indexed", "x"))


async def test_shared_on_a_real_cdexp_is_refused_until_the_owner_table_is_built(call, indexed_meta):
    # (no other test runs the owner analysis on this disk, so its extent table is not built yet)
    disk, volume = indexed_meta, "0"
    with pytest.raises(ToolFailed, match="extents_not_built") as refused:
        await call("cdexp_find", disk=disk, volume=volume, pattern="*", fields=["shared"])
    assert srv.EXTENTS_NOT_BUILT_NOTE in str(refused.value)
    with pytest.raises(ToolFailed, match="extents_not_built"):
        await call("cdexp_ls", disk=disk, volume=volume, path="/", fields=["shared"])
    await call("cdexp_owner", disk=disk, volume=volume, offsets=[0], wait_seconds=120)
    found = await call("cdexp_find", disk=disk, volume=volume, pattern="*", fields=["shared", "kind"],
                       deleted="exclude", streams=False)
    files = [e for e in found["entries"] if e["kind"] == "file"]
    assert files and "_untrusted" in found
    for e in files:
        assert isinstance(e["shared_bytes"], int) and isinstance(e["shared_with"], list), e
        assert isinstance(e["shared_with_more"], int) and (e["shared_bytes"] > 0) is bool(e["shared_with"]), e
    folders = [e for e in found["entries"] if e["kind"] == "dir"]
    assert folders and all(e["shared_bytes"] is None and e["shared_with"] is None and e["shared_with_more"] is None
                           for e in folders)
    listed = await call("cdexp_ls", disk=disk, volume=volume, path="/", fields=["shared"])
    assert listed["entries"] and all(set(e) >= {"path", *srv.SHARED_KEYS} for e in listed["entries"])
    plain = await call("cdexp_find", disk=disk, volume=volume, pattern="*", fields=["size"])
    assert not any("shared_bytes" in e for e in plain["entries"])


# -- 78: what excluded files take off where files can share extents -----------------------------------------------------

def test_unshared_bytes_are_taken_off_and_one_file_whole_of_each_group_that_only_excluded_entries_hold():
    off = srv._shared_off
    assert off({}) == 0
    assert off({"/a": (100, 0, [])}) == 100  # shares nothing
    assert off({"/a": (100, 30, None)}) == 70  # shares 30 with an entry the diff reads (or not known): only its own
    assert off({"/a": (100, 100, ["/b"]), "/b": (100, 100, ["/a"])}) == 100  # two clones, both left out: once
    assert off({"/a": (100, 60, ["/b"]), "/b": (80, 60, ["/a"])}) == 40 + 20 + 60  # their union
    assert off({"/a": (100, 100, ["/b"]), "/b": (100, 100, None)}) == 100  # /b has another sharer: /a is still whole
    assert off({"/a": (100, 100, None), "/b": (100, 100, None)}) == 0  # both shared with files the diff reads
    # a chain: /a with /b, /b with /c: one group, one file whole, the others' own bytes
    assert off({"/a": (100, 50, ["/b"]), "/b": (100, 100, ["/a", "/c"]), "/c": (100, 50, ["/b"])}) == 50 + 0 + 50 + 100
    # two groups: one file whole of each
    assert off({"/a": (10, 10, ["/b"]), "/b": (10, 10, ["/a"]), "/c": (7, 7, ["/d"]), "/d": (7, 7, ["/c"])}) == 17
    assert off({"/a": (10, 30, [])}) == 10  # shared counts other streams too: never under 0, never over its allocated
    assert off({"/a": (100, 100, ["/gone"])}) == 100  # a sharer left out but not listed here: /a is whole all the same


def test_the_file_taken_whole_is_the_one_of_its_group_that_adds_most():
    # twenty groups of three clones' chains, the middle file sharing most: whatever order the files come in
    files = {}
    for g in range(20):
        a, b, c = (f"/g{g}/{name}" for name in "abc")
        files.update({a: (100, 10, [b]), b: (100, 60, [a, c]), c: (100, 50, [b])})
    assert srv._shared_off(files) == 20 * (90 + 40 + 50 + 60)


@pytest.mark.parametrize("seed", range(300))
def test_what_is_taken_off_never_passes_what_only_excluded_entries_hold(seed):
    rng = random.Random(seed)
    blocks = {f"/f{i}": frozenset(rng.sample(range(40), rng.randrange(0, 9))) for i in range(rng.randrange(1, 9))}
    for name in list(blocks)[:rng.randrange(0, 3)]:
        blocks[name + ".clone"] = blocks[name]
    excluded = {name for name in blocks if rng.random() < 0.6}
    files = {}
    for name in excluded:
        mine = blocks[name]
        sharers = sorted(other for other in blocks if other != name and blocks[other] & mine)
        held = len({b for other in sharers for b in blocks[other] & mine})
        files[name] = (len(mine), held, sharers if all(s in excluded for s in sharers) else None)
    kept = set().union(*(blocks[name] for name in blocks if name not in excluded))
    only = set().union(*(blocks[name] for name in excluded)) - kept
    off = srv._shared_off(files)
    assert off <= len(only)
    alone = sum(1 for b in only if sum(b in blocks[name] for name in blocks) == 1)
    assert off >= alone  # at least every byte one excluded file holds alone
    if all(sharers is not None and len(sharers) <= 1 for _, _, sharers in files.values()):
        assert off == len(only)  # pairs at most, each wholly left out: exact


def _shared_row(path, allocated, held, sharers, more=0):
    return {**_row(path, 1, allocated=allocated), "shared_bytes": held, "shared_with": sharers,
            "shared_with_more": more, "shared_cut": False}


def _shared_gate(monkeypatch, listings, fs="apfs", features=("find-shared", "find-shared-cut")):
    monkeypatch.setattr(srv, "_shares_extents", REAL_SHARES)
    _fs(monkeypatch, fs)
    return _bytes_gate(monkeypatch, {}, listings, features=features)[0]


async def test_excluded_clones_are_taken_off_once_where_cdexp_says_what_is_shared(monkeypatch):
    rows = [_shared_row("/vm/a.img", 100, 100, ["/vm/b.img"]), _shared_row("/vm/b.img", 100, 100, ["/vm/a.img"]),
            _shared_row("/vm/c.img", 50, 20, ["/keep/c.img"]), _shared_row("/vm/d.img", 9, 0, [])]
    finds = _shared_gate(monkeypatch, {("a", "/vm"): (rows, False)})
    assert await srv._excluded_bytes("a", "1", ["/vm/*"]) == 100 + 30 + 9
    assert finds == [("a", "*", "/vm", {"allocated": 1, "shared": 1})]


@pytest.mark.parametrize("change, off", [
    ({"shared_bytes": None}, 9), ({"shared_bytes": True}, 9), ({"allocated": None}, 9),
    ({"shared_with_more": 1}, 9), ({"shared_with_more": False}, 9), ({"shared_with_more": None}, 9),
    ({"shared_with": None}, 9), ({"shared_with": [7]}, 9), ({"shared_with": ["/keep/x"]}, 9),
    ({"shared_with": ["/vm/zz"]}, 109),  # a sharer the pattern leaves out, though no find listed it
    ({}, 109),
])
async def test_a_file_is_whole_only_where_every_sharer_is_known_and_left_out(monkeypatch, change, off):
    rows = [{**_shared_row("/vm/a.img", 100, 100, ["/vm/b.img"]), **change}, _shared_row("/vm/d.img", 9, 0, [])]
    _shared_gate(monkeypatch, {("a", "/vm"): (rows, False)})
    assert await srv._excluded_bytes("a", "1", ["/vm/*"]) == off


async def test_only_the_files_a_pattern_leaves_out_are_taken_off(monkeypatch):
    rows = [_shared_row("/vm/a.img", 9, 0, []), _shared_row("/vm/kept.img", 50, 0, [])]
    _shared_gate(monkeypatch, {("a", "/vm"): (rows, False)})  # the find lists the folder; the pattern names one file
    assert await srv._excluded_bytes("a", "1", ["/vm/a*"]) == 9


async def test_a_sharer_is_tested_against_every_exclude_not_only_those_sized(monkeypatch):
    rows = [_shared_row("/vm/a.img", 100, 100, ["/other/b.img"])]
    _shared_gate(monkeypatch, {("a", "/vm"): (rows, False)})
    many = ["/vm/*"] + [f"/none{i}" for i in range(srv.DIFF_EXCLUDES_SIZED)]
    assert await srv._excluded_bytes("a", "1", many) == 0
    assert await srv._excluded_bytes("a", "1", many + ["/OTHER/b.IMG"]) == 100  # as cdexp matches: any case


async def test_each_name_of_a_hard_linked_file_is_an_entry_of_its_own(monkeypatch):
    # two names of one file (one ref), both left out: once; one name kept by the diff: nothing
    rows = [{**_shared_row("/vm/a", 100, 100, ["/vm/b"]), "ref": 5}, {**_shared_row("/vm/b", 100, 100, ["/vm/a"]),
                                                                    "ref": 5}]
    _shared_gate(monkeypatch, {("a", "/vm"): (rows, False)})
    assert await srv._excluded_bytes("a", "1", ["/vm/*"]) == 100
    rows = [{**_shared_row("/vm/a", 100, 100, ["/keep/b"]), "ref": 5}]
    _shared_gate(monkeypatch, {("a", "/vm"): (rows, False)})
    assert await srv._excluded_bytes("a", "1", ["/vm/*"]) == 0


CUT = ("find-shared", "find-shared-cut")  # backlog item 84: shared is read only with shared_cut


@pytest.mark.parametrize("listing, features, fs, deleted, off", [
    (srv.CdexpApiError(409, "extents_not_built", "not built"), CUT, "apfs", False, 0),
    (srv.CdexpApiError(503, "source_waiting", "x"), CUT, "apfs", False, 9),  # that find only
    (RuntimeError("anything"), CUT, "apfs", False, 9),
    (None, (), "apfs", False, 0),  # no find-shared: nothing, as before
    (None, CUT, "apfs", True, 109),  # APFS has no deleted entries indexed
    (None, CUT, "xfs", True, 109),
    (None, CUT, "btrfs", True, 0), (None, CUT, "refs", True, 0),
    (None, CUT, "btrfs", False, 109),
    (None, CUT, "ntfs", False, 109),  # files share no extents: by ref, allocated alone
])
async def test_nothing_is_taken_off_without_the_table_the_feature_or_with_deleted_entries(monkeypatch, listing,
                                                                                          features, fs, deleted, off):
    rows = [_shared_row("/vm/a.img", 100, 100, ["/vm/b.img"])]
    finds = _shared_gate(monkeypatch, {("a", "/vm"): listing or (rows, False),
                                       ("a", "/"): ([_shared_row("/d.img", 9, 0, [])], False)}, fs, features)
    assert await srv._excluded_bytes("a", "1", ["/vm/*", "/d.img"], deleted=deleted) == off
    if fs == "ntfs":
        assert all(extra == {"allocated": 1} for *_, extra in finds)
    elif isinstance(listing, srv.CdexpApiError) and listing.code == "extents_not_built":
        assert len(finds) == 1  # no table: no other find is asked


async def test_a_find_of_every_file_or_one_cut_off_takes_nothing_off_there_too(monkeypatch):
    rows = [_shared_row("/vm/a.img", 100, 0, [])]
    finds = _shared_gate(monkeypatch, {("a", "/"): (rows, False), ("a", "/vm"): (rows, True)})
    assert await srv._excluded_bytes("a", "1", ["/*/a.img*", "/vm/*"]) == 0
    assert finds[0] == ("a", "*", "/", None)  # never allocated or shared of every file of the volume


async def test_cdexps_logical_totals_ask_no_shared(monkeypatch):
    finds = _shared_gate(monkeypatch, {("a", "/vm"): ([_row("/vm/a.img", 2, allocated=3)], False)})
    assert await srv._excluded_bytes("a", "1", ["/vm/*"], logical=True) == 2
    assert await srv._excluded_bytes("a", "1", ["/*"], root="/vm") == 2
    assert all(extra is None for *_, extra in finds)


async def test_the_gate_says_whether_the_diff_hashes_deleted_files(monkeypatch):
    _bytes_gate(monkeypatch, {}, features=())
    seen = []

    async def excluded(disk, volume, excludes, root="/", logical=False, deleted=False, no_table=None, fat_doubt=None):
        seen.append((disk, deleted))
        return 0

    async def root(disk, volume, given=None):
        return "/"

    monkeypatch.setattr(srv, "_tm_root", root)
    monkeypatch.setattr(srv, "_excluded_bytes", excluded)
    await srv._diff_hash_refusal("a", "1", {**OPTIONS, "exclude": ["/x"], "deleted": True})
    await srv._diff_hash_refusal("a", "1", {**OPTIONS, "exclude": ["/x"]})
    assert seen == [("a", True), ("b", True), ("a", False), ("b", False)]


# -- 78: a job's busy time -----------------------------------------------------------------------------------------------

def test_a_running_jobs_estimate_is_from_its_busy_time_where_cdexp_gives_it(clock):  # noqa: F811
    clock.now = 400.0
    job = _running("hashed 1 of 4", "diff", progress=0.25, started=0.0)
    assert srv._time_left(job) == {"estimated_seconds_left": 1200, "estimate_note": srv.ESTIMATE_NOTE}
    # 300 of its 400 s were a read waiting out an outage
    waited = {**job, "busy_seconds": 100.0, "outage_waited_seconds": 300.0}
    assert srv._time_left(waited) == {"estimated_seconds_left": 300, "estimate_note": srv.ESTIMATE_BUSY_NOTE}
    assert srv._time_left({**job, "busy_seconds": 399.5}) == {"estimated_seconds_left": 1198,
                                                             "estimate_note": srv.ESTIMATE_NOTE}  # no wait: its note
    for no_wait in (True, 0, 0.0, "300", None):
        assert srv._time_left({**job, "busy_seconds": 100, "outage_waited_seconds": no_wait}) == {
            "estimated_seconds_left": 300, "estimate_note": srv.ESTIMATE_NOTE}, no_wait
    assert srv._time_left({**job, "busy_seconds": 5.0, "outage_waited_seconds": 395.0}) == {}  # 5 s of work: too soon
    assert "busy_seconds" in srv.ESTIMATE_BUSY_NOTE and "err short" in srv.ESTIMATE_BUSY_NOTE


@pytest.mark.parametrize("busy", [True, False, -1, "100", None, math.nan, [100]])
def test_a_busy_time_that_is_no_time_is_not_used(clock, busy):  # noqa: F811
    clock.now = 400.0
    job = _running("hashed 1 of 4", "diff", progress=0.25, started=0.0, busy_seconds=busy,
                   outage_waited_seconds=300.0)
    assert srv._time_left(job) == {"estimated_seconds_left": 1200, "estimate_note": srv.ESTIMATE_NOTE}


def test_the_job_gives_cdexps_busy_and_waited_seconds_as_they_are():
    job = srv._job_out({"id": 3, "kind": "analysis", "status": "running", "busy_seconds": 12.5,
                        "outage_waited_seconds": 3.1}, 1)
    assert job["busy_seconds"] == 12.5 and job["outage_waited_seconds"] == 3.1 and job["id"] == "1-3"
