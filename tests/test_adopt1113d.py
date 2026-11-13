"""cdexp adoptions (2026-11-13, 4): backlog items 73 and 74.

73. GET disks/{disk}/unread (cdexp 5032cd3, feature unread-route): cdexp_hash_range, cdexp_hash_ranges,
    cdexp_export_range, cdexp_read_bytes and cdexp_search_bytes ask it for their exact range (runs too) and say when
    the range holds the image's zeros; the udf-history row overlap stays for an older cdexp only. known false says
    nothing, and a failure of the route never fails the call. recovery-unread-bytes: fat-orphans', ext-deleted's,
    f2fs-deleted's and reiserfs-deleted's rows carry unread_bytes as udf-history's do: counted, marked on each page,
    flagged.
74. deleted_as' "recycled: deleted from inside a Recycle Bin" counts as recycled; the help says it is an inference.
    Linux network reads systemd-networkd's .network files (help only).
And cdexp 4e9c049: udf-history's read phase gives "B of T bytes", estimated by bytes as fat-orphans' is."""
from __future__ import annotations

import asyncio
import hashlib
import json

import pytest
from test_adopt1113c import UDF_ROWS, _declares
from test_backlog7172 import _job as _running, _udf_read, clock  # noqa: F401 - clock is a fixture
from test_export import _records, export_root  # noqa: F401 - export_root is a fixture
from test_round26 import _done, _job
from test_tools import FLOPPY

from clouddiskexplorer_mcp import export
import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_flag_checked", "_results_read",
                 "_row_counts_cache", "_unread_extents", "_phases"):
        monkeypatch.setattr(srv, name, {})


def _answer(parts, total=None, truncated=False, count=None, **more):
    return {"volume": None, "offset": 0, "length": 1, "known": True,
            "unread_bytes": sum(n for _, n in parts) if total is None else total,
            "range_count": len(parts) if count is None else count,
            "ranges": [{"offset": a, "length": n} for a, n in parts], "truncated": truncated, **more}


def _route(monkeypatch, answer, real=None):
    """cdexp's unread route: answer(offset, length, volume) gives its body (an exception is raised). Other routes go
    to real (the live cdexp), or fail."""
    asked = []
    other = srv.client.get

    async def get(*segments, params=None, **kwargs):
        if segments[-1:] == ("unread",):
            asked.append((segments[1], params.get("volume"), int(params["offset"]), int(params["length"])))
            body = answer(int(params["offset"]), int(params["length"]), params.get("volume"))
            if isinstance(body, BaseException):
                raise body
            return body, {}
        if real:
            return await other(*segments, params=params, **kwargs)
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)
    return asked


def _image(unread):
    """An image whose unread sectors are the ranges unread [(offset, length)], answered as cdexp does (clipped to the
    range asked, joined)."""
    def answer(offset, length, volume):
        parts = [(max(a, offset), min(a + n, offset + length) - max(a, offset)) for a, n in unread
                 if max(a, offset) < min(a + n, offset + length)]
        return {**_answer(parts), "offset": offset, "length": length, "volume": volume}
    return answer


# -- 73: the route, read strictly ----------------------------------------------------------------------------------

async def test_one_range_is_asked_exactly_and_its_unread_bytes_given(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    asked = _route(monkeypatch, _image([(4096, 512), (9000, 100)]))
    out = await srv._image_unread("pc", "1", [(4000, 5200)])
    assert asked == [("pc", "1", 4000, 5200)]
    assert out == {"unread_bytes": 612, "unread_ranges": [{"offset": 4096, "length": 512},
                                                          {"offset": 9000, "length": 100}],
                   "unread_range_count": 2, "image_unread_note": srv.IMAGE_UNREAD_NOTE}


async def test_the_disk_is_asked_without_a_volume(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    seen = []

    async def get(*segments, params=None, **kwargs):
        seen.append(dict(params))
        return _answer([]), {}

    monkeypatch.setattr(srv.client, "get", get)
    await srv._image_unread("pc", "", [(5, 10)])
    assert seen == [{"offset": "5", "length": "10"}]


@pytest.mark.parametrize("body", [
    {"known": False, "unread_bytes": None, "ranges": [], "truncated": False, "note": "a raw image"},
    {**_answer([(0, 10)]), "known": "true"},
    {**_answer([(0, 10)]), "truncated": None},
    {**_answer([(0, 10)]), "unread_bytes": -1},
    {**_answer([(0, 10)]), "unread_bytes": -1, "truncated": True},
    {**_answer([(0, 10)]), "range_count": -1},
    {**_answer([(0, 10)]), "unread_bytes": True},
    {**_answer([(0, 10)]), "range_count": None},
    {**_answer([(0, 10)]), "ranges": None},
    {**_answer([(0, 10)]), "ranges": [{"offset": 0, "length": 0}]},
    {**_answer([(0, 10)]), "ranges": [{"offset": "x", "length": 10}]},
    {**_answer([(0, 10)]), "ranges": ["0+10"]},
    _answer([(0, 10)], total=11),  # a list that does not add up to its own count
    [],
    srv.CdexpApiError(400, "offset 9 is past the end", "past_end"),
    RuntimeError("anything"),
    TimeoutError(),
])
async def test_what_is_not_known_or_no_answer_gives_nothing(monkeypatch, body):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    _route(monkeypatch, lambda *_: body)
    assert await srv._image_unread("pc", "1", [(0, 10)]) == {}

    async def overlap(*args):
        return {"unread_rows_overlapped": 1}

    monkeypatch.setattr(srv, "_unread_overlap", overlap)
    assert await srv._range_unread("pc", "1", [(0, 10)]) == {}  # never the rows' overlap in its place


async def test_a_cut_list_still_gives_cdexps_count_and_parts_clipped_to_the_range(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    asked = _route(monkeypatch, lambda *_: _answer([(10, 10), (0, 30), (40, 10), (45, 1)], total=5000,
                                                   truncated=True, count=1200))
    out = await srv._image_unread("pc", "1", [(20, 25)])
    assert asked == [("pc", "1", 20, 25)]  # one range is never asked again in parts
    assert out["unread_bytes"] == 5000 and out["unread_range_count"] == 1200
    # a part that only touches the range is none of it; one past its end is cut there
    assert out["unread_ranges"] == [{"offset": 20, "length": 10}, {"offset": 40, "length": 5}]
    _route(monkeypatch, lambda *_: _answer([(0, 30)], total=31))  # not cut: the list must add up
    assert await srv._image_unread("pc", "1", [(0, 30)]) == {}


async def test_big_numbers_arrive_as_text_and_are_read(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    big = 2 ** 60
    _route(monkeypatch, lambda *_: {**_answer([]), "unread_bytes": "512", "range_count": "1",
                                    "ranges": [{"offset": str(big), "length": "512"}]})
    out = await srv._image_unread("pc", "", [(big, 4096)])
    assert out["unread_bytes"] == 512 and out["unread_ranges"] == [{"offset": big, "length": 512}]


async def test_none_unread_and_empty_spans_give_nothing(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    asked = _route(monkeypatch, _image([(9000, 10)]))
    assert await srv._image_unread("pc", "1", [(0, 100)]) == {}
    assert await srv._image_unread("pc", "1", [(0, 0)]) == {} and asked == [("pc", "1", 0, 100)]


async def test_without_the_feature_none_and_the_rows_overlap_instead(monkeypatch):
    _declares(monkeypatch)
    asked = _route(monkeypatch, _image([(0, 10)]))
    assert await srv._image_unread("pc", "1", [(0, 10)]) is None and asked == []
    called = []

    async def overlap(disk, volume, spans):
        called.append(spans)
        return {"unread_rows_overlapped": 1}

    monkeypatch.setattr(srv, "_unread_overlap", overlap)
    assert await srv._range_unread("pc", "1", [(0, 10)]) == {"unread_rows_overlapped": 1} and called
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    called.clear()
    assert (await srv._range_unread("pc", "1", [(0, 10)]))["unread_bytes"] == 10 and not called


async def test_the_route_is_bounded_in_time(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    monkeypatch.setattr(srv, "UNREAD_ROUTE_SECONDS", 0.05)

    async def get(*segments, params=None, **kwargs):
        await asyncio.sleep(5)

    monkeypatch.setattr(srv.client, "get", get)
    assert await asyncio.wait_for(srv._image_unread("pc", "1", [(0, 10)]), 2) == {}


async def test_ranges_shown_are_cut_and_counted(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    _route(monkeypatch, _image([(i * 10, 5) for i in range(30)]))
    out = await srv._image_unread("pc", "1", [(0, 300)])
    assert len(out["unread_ranges"]) == srv.UNREAD_RANGES_SHOWN == 20 and out["unread_range_count"] == 30
    assert out["unread_bytes"] == 150 and out["unread_ranges"][-1] == {"offset": 190, "length": 5}
    out = await srv._image_unread("pc", "1", [(0, 300)], shown=2)
    assert out["unread_ranges"] == [{"offset": 0, "length": 5}, {"offset": 10, "length": 5}]


# -- 73: runs ------------------------------------------------------------------------------------------------------

async def test_runs_are_asked_as_one_span_and_each_runs_share_counted_in_their_order(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    asked = _route(monkeypatch, _image([(100, 50), (500, 1000)]))
    out = await srv._image_unread("pc", "1", [(1000, 100), (120, 10), (2000, 10)])
    assert asked == [("pc", "1", 120, 1890)]  # from the first byte of any run to the last
    assert out["unread_bytes"] == 110 and out["unread_range_count"] == 2
    assert out["unread_ranges"] == [{"offset": 1000, "length": 100}, {"offset": 120, "length": 10}]
    # unread bytes between the runs are no run's
    _route(monkeypatch, _image([(200, 50)]))
    assert await srv._image_unread("pc", "1", [(100, 50), (300, 50)]) == {}


async def test_a_run_given_twice_counts_twice_as_it_is_hashed_twice(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    _route(monkeypatch, _image([(0, 10)]))
    assert (await srv._image_unread("pc", "1", [(0, 10), (0, 10)]))["unread_bytes"] == 20


async def test_runs_whose_span_list_was_cut_are_asked_one_by_one(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)

    def answer(offset, length, volume):
        if length > 100:  # the span: a list cut by cdexp
            return _answer([(0, 1)], total=9999, truncated=True, count=5000)
        return _answer([(offset, 3)], count=7)

    asked = _route(monkeypatch, answer)
    out = await srv._image_unread("pc", "1", [(0, 10), (1000, 10)])
    assert asked == [("pc", "1", 0, 1010), ("pc", "1", 0, 10), ("pc", "1", 1000, 10)]
    assert out["unread_bytes"] == 6 and out["unread_range_count"] == 14
    assert out["unread_ranges"] == [{"offset": 0, "length": 3}, {"offset": 1000, "length": 3}]
    _route(monkeypatch, lambda o, n, v: answer(o, n, v) if n > 100 or o == 0 else {"known": False})
    assert await srv._image_unread("pc", "1", [(0, 10), (1000, 10)]) == {}  # one run not known: none


async def test_past_the_runs_asked_one_by_one_the_count_is_at_least(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    monkeypatch.setattr(srv, "UNREAD_RUNS_ASKED", 2)

    def answer(offset, length, volume):
        if length > 100:
            return _answer([(0, 1)], total=9999, truncated=True)
        return _answer([(offset, 1)])

    asked = _route(monkeypatch, answer)
    out = await srv._image_unread("pc", "1", [(0, 10), (200, 10), (400, 10)])
    assert len(asked) == 3 and out["unread_bytes_at_least"] == 2 and "unread_bytes" not in out
    _route(monkeypatch, answer)
    out = await srv._image_unread("pc", "1", [(0, 10), (200, 10)])
    assert out["unread_bytes"] == 2 and "unread_bytes_at_least" not in out


# -- 73: the tools ---------------------------------------------------------------------------------------------------

def test_the_note_is_fixed_words_saying_the_image_not_the_medium():
    note = srv.IMAGE_UNREAD_NOTE
    assert "the image holds zeros there, not the source medium's bytes" in note
    assert "never the medium's or a file's own" in note and "{" not in note
    assert srv.UNREAD_ROUTE_FEATURE == "unread-route"


async def test_hash_range_and_read_bytes_say_so_on_a_live_cdexp(call, monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE, "raw-read")
    asked = _route(monkeypatch, _image([(100, 12)]), real=True)
    out = await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, offset="0", length=512)
    assert out["unread_bytes"] == 12 and out["image_unread_note"] == srv.IMAGE_UNREAD_NOTE
    assert asked[-1] == ("hidden", FLOPPY, 0, 512) and "sha256" in out and "unread_rows_overlapped" not in out
    out = await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, runs="0+50;90+20")
    assert asked[-1] == ("hidden", FLOPPY, 0, 110) and out["unread_bytes"] == 10  # 100 to 110, in the second run
    out = await call("cdexp_read_bytes", disk="hidden", volume=FLOPPY, offset="64", length=64)
    assert asked[-1] == ("hidden", FLOPPY, 64, 64) and out["unread_bytes"] == 12
    assert list(out).index("unread_bytes") < list(out).index("hexdump")
    out = await call("cdexp_read_bytes", disk="hidden", volume=FLOPPY, offset="64", length=64, encoding="base64")
    assert out["unread_bytes"] == 12 and out["returned"] == 64
    out = await call("cdexp_read_bytes", disk="hidden", volume=FLOPPY, runs="0+50;100+5")
    assert asked[-1] == ("hidden", FLOPPY, 0, 105) and out["unread_bytes"] == 5
    out = await call("cdexp_read_bytes", disk="hidden", volume=FLOPPY, offset="0", length=64)
    assert "unread_bytes" not in out and "image_unread_note" not in out
    out = await call("cdexp_read_bytes", disk="hidden", volume=FLOPPY, offset="96", length=64, decode="fat")
    assert asked[-1] == ("hidden", FLOPPY, 96, 64) and out["unread_bytes"] == 12
    asked = _route(monkeypatch, _image([(1474550, 4)]), real=True)  # the bytes read, not those asked for, at the end
    out = await call("cdexp_read_bytes", disk="hidden", volume=FLOPPY, offset="1474550", length=64)
    assert out["read"] == 10 and out["unread_bytes"] == 4 and asked[-1] == ("hidden", FLOPPY, 1474550, 10)


async def test_a_real_raw_image_is_not_known_and_says_nothing(call):
    data, _ = await srv.client.get("disks", "hidden", "unread", params={"offset": "0", "length": "512",
                                                                       "volume": FLOPPY})
    assert data["known"] is False and data["unread_bytes"] is None
    out = await call("cdexp_hash_range", disk="hidden", volume=FLOPPY, offset="0", length=512)
    assert not [k for k in out if "unread" in k]


async def test_search_bytes_says_so_for_the_bytes_it_searched(call, monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE, "raw-read")
    asked = _route(monkeypatch, _image([(1000, 24)] + [(2000 + 10 * i, 1) for i in range(10)]), real=True)
    out = await call("cdexp_search_bytes", disk="hidden", volume=FLOPPY, pattern="no such text here", length=4096)
    assert asked[-1] == ("hidden", FLOPPY, 0, out["bytes_scanned"]) and out["bytes_scanned"] == 4096
    assert out["unread_bytes"] == 34 and out["unread_range_count"] == 11
    assert len(out["unread_ranges"]) == srv.SEARCH_UNREAD_SHOWN == 5
    assert out["image_unread_note"] == srv.IMAGE_UNREAD_NOTE and "not_seen" in out
    out = await call("cdexp_search_bytes", disk="hidden", volume=FLOPPY, pattern="no such text here", start="512",
                     length=256, count_only=True)
    assert asked[-1] == ("hidden", FLOPPY, 512, 256) and "unread_bytes" not in out
    out = await call("cdexp_search_bytes", disk="hidden", volume=FLOPPY, pattern="no such text here",
                     start="1474460", length=4096)
    assert out["bytes_scanned"] == 100 and asked[-1] == ("hidden", FLOPPY, 1474460, 100)
    assert set(srv.SEARCH_UNREAD_ROOM) == {"unread_bytes_at_least", "unread_range_count", "unread_ranges",
                                           "image_unread_note"}
    assert len(srv.SEARCH_UNREAD_ROOM["unread_ranges"]) == srv.SEARCH_UNREAD_SHOWN


def test_the_search_page_keeps_room_for_the_unread_fields():
    import inspect
    assert "**SEARCH_UNREAD_ROOM" in inspect.getsource(srv.cdexp_search_bytes)


async def test_export_range_records_it_in_its_logs(call, export_root, monkeypatch):  # noqa: F811
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE, "raw-read")
    _route(monkeypatch, _image([(20, 8)]), real=True)
    out = await call("cdexp_export_range", disk="hidden", volume=FLOPPY, offset="0", length=64, folder="unread",
                     purpose="a range with unread sectors")
    assert out["status"] == "done" and out["unread_bytes"] == 8 and out["image_unread_note"] == srv.IMAGE_UNREAD_NOTE
    start, record, end = _records(export_root / "unread" / export.LOG_NAME)
    assert start["unread_bytes"] == 8 and record["unread_bytes"] == 8
    assert record["unread_ranges"] == [{"offset": 20, "length": 8}]
    assert record["hashes"]["sha256"] == out["sha256"]


def _ranges_items(monkeypatch):
    async def require(feature, since=""):
        return None

    async def size(disk, volume, offset, deadline):
        return 10 ** 9

    async def hash_one(disk, volume, start, length, runs_given, *args, **kwargs):
        if start == 99:
            return {"error": "past the end"}
        return {"offset": start, "length": length, "size": 10 ** 9, "bytes": length, "md5": "0" * 32,
                "sha1": "0" * 40, "sha256": hashlib.sha256(b"").hexdigest()}

    monkeypatch.setattr(srv, "_require", require)
    monkeypatch.setattr(srv, "_range_size", size)
    monkeypatch.setattr(srv, "_hash_one", hash_one)


async def test_hash_ranges_items_each_ask_their_own_range(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    _ranges_items(monkeypatch)
    asked = _route(monkeypatch, _image([(4096, 10)]))
    index = []

    async def no_index(*args):
        index.append(args)
        return [], []

    monkeypatch.setattr(srv, "_unread_index", no_index)
    items = [srv.RangeItem(offset="4096", length=100), srv.RangeItem(offset="8192", length=10),
             srv.RangeItem(runs="4000+100;4100+50"), srv.RangeItem(offset="99", length=5000)]
    out = await srv.cdexp_hash_ranges(disk="pc", volume="1", items=items)
    assert asked == [("pc", "1", 4096, 100), ("pc", "1", 8192, 10), ("pc", "1", 4000, 150)]  # an error: not asked
    assert [{k: v for k, v in item.items() if "unread" in k} for item in out["items"]] == [
        {"unread_bytes": 10, "unread_range_count": 1}, {}, {"unread_bytes": 10, "unread_range_count": 2}, {}]
    assert out["image_unread_note"] == srv.IMAGE_UNREAD_NOTE and index == []  # the rows' overlap only when older
    assert srv.UNREAD_ITEM_KEYS == ("unread_bytes", "unread_bytes_at_least", "unread_range_count")


async def test_hash_ranges_says_nothing_where_no_item_holds_unread_bytes(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    _ranges_items(monkeypatch)
    _route(monkeypatch, _image([]))
    out = await srv.cdexp_hash_ranges(disk="pc", volume="1", items=[srv.RangeItem(offset="0", length=10)])
    assert not [k for k in out if "unread" in k] and not [k for k in out["items"][0] if "unread" in k]


async def test_hash_ranges_at_least_is_noted_too(monkeypatch):
    _declares(monkeypatch, srv.UNREAD_ROUTE_FEATURE)
    _ranges_items(monkeypatch)

    async def image(*args, **kwargs):
        return {"unread_bytes_at_least": 3, "unread_ranges": [], "unread_range_count": 3,
                "image_unread_note": srv.IMAGE_UNREAD_NOTE}

    monkeypatch.setattr(srv, "_image_unread", image)
    out = await srv.cdexp_hash_ranges(disk="pc", volume="1", items=[srv.RangeItem(offset="0", length=10)])
    assert out["items"][0]["unread_bytes_at_least"] == 3 and "unread_ranges" not in out["items"][0]
    assert out["image_unread_note"] == srv.IMAGE_UNREAD_NOTE and "image_unread_note" not in out["items"][0]


async def test_hash_ranges_asks_whether_the_route_is_declared_once(monkeypatch):
    _ranges_items(monkeypatch)
    asked = []

    async def has(feature):
        asked.append(feature)
        return False

    monkeypatch.setattr(srv, "_declared", has)

    async def no_index(*args):
        return [], []

    monkeypatch.setattr(srv, "_unread_index", no_index)
    items = [srv.RangeItem(offset=str(i), length=1) for i in range(3)]
    await srv.cdexp_hash_ranges(disk="pc", volume="1", items=items)
    assert asked.count(srv.UNREAD_ROUTE_FEATURE) == 1


# -- 73: recovery-unread-bytes -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["fat-orphans", "ext-deleted", "f2fs-deleted", "reiserfs-deleted"])
async def test_each_recovery_kinds_rows_with_unread_bytes_are_counted_and_flagged(monkeypatch, kind):
    _job(monkeypatch, UDF_ROWS, kind, [kind, "recovery-unread-bytes"], summary={"notes": []})
    out = await srv._finished(_done(kind))
    assert out["unread_bytes_rows"] == 1 and out["unread_bytes_note"] == srv.UNREAD_BYTES_NOTE
    assert {"flag": "unread_bytes_rows", "count": 1} in srv._flag_checked["1-1"]
    assert srv._unread_shown(kind, UDF_ROWS)["unread_bytes_shown"] == [0]


async def test_udf_historys_rows_are_not_counted_again(monkeypatch):
    assert "udf-history" in srv.UNREAD_ROW_KINDS and "udf-history" not in srv.UNREAD_COUNTED_KINDS
    _job(monkeypatch, UDF_ROWS * 2, "udf-history", ["udf-history"], summary={"rows_with_unread_bytes": 5, "notes": []})
    out = await srv._finished(_done("udf-history"))
    assert out["unread_bytes_rows"] == 5  # its summary's count, not the rows'


def test_a_recovery_counter_gives_both_counts_and_others_one():
    rows = [{"unread_bytes": 4, "type_mismatch": "x"}, {"unread_bytes": "9"}, {"unread_bytes": 0}, "x", None]
    assert srv.ROW_COUNTERS["fat-orphans"](rows) == {"type_mismatches": 1, "unread_bytes_rows": 2}
    assert srv.ROW_COUNTERS["udf-history"](rows) == {"type_mismatches": 1}


async def test_both_counts_ride_with_their_notes_and_the_part_read_is_at_least(monkeypatch):
    async def gen():
        return 1

    monkeypatch.setattr(srv.client, "generation", gen)
    rows = [{"unread_bytes": 4, "type_mismatch": "x"}]
    out = await srv._row_counts("1-1", "ext-deleted", rows, 1)
    assert out == {"type_mismatches": 1, "type_mismatches_note": srv.TYPE_MISMATCHES_NOTE,
                   "unread_bytes_rows": 1, "unread_bytes_note": srv.UNREAD_BYTES_NOTE}
    srv._row_counts_cache.clear()
    out = await srv._row_counts("1-2", "ext-deleted", [{"unread_bytes": 4}], None)
    assert out == {"unread_bytes_rows": 1, "unread_bytes_note": srv.UNREAD_BYTES_NOTE}
    srv._row_counts_cache.clear()
    monkeypatch.setattr(srv, "ROW_COUNTS_SECONDS", -1.0)
    out = await srv._row_counts("1-3", "ext-deleted", [{"unread_bytes": 4}], 10)
    assert out == {"unread_bytes_rows_at_least": 1, "unread_bytes_note": srv.UNREAD_BYTES_NOTE}
    flags = srv._flags_of(out, {})
    assert {"flag": "unread_bytes_rows", "count_at_least": 1} in flags
    assert "unread_bytes_rows_at_least" in srv.UNREAD_BYTES_TOP


def test_the_help_of_each_recovery_kind_names_unread_bytes():
    for kind in srv.UNREAD_COUNTED_KINDS:
        assert "recovery-unread-bytes" in srv.ANALYSIS_HELP[kind] and "unread_bytes_rows" in srv.ANALYSIS_HELP[kind]
    assert "source medium's bytes" in srv.UNREAD_BYTES_NOTE and "disc's" not in srv.UNREAD_BYTES_NOTE


# -- 74 ------------------------------------------------------------------------------------------------------------

def test_deleted_from_inside_a_bin_counts_as_recycled():
    # cdexp counts the text before deleted_as' first colon: "recycled: deleted from inside a Recycle Bin, ..." is
    # recycled, as a rename into the bin is.
    life = "recycled: deleted from inside a Recycle Bin, at /$Recycle.Bin/S-1/$R1/a.txt (the bin emptied)"
    kind = life.split(":", 1)[0]
    out = srv._deleted_as_counts({"deleted_as": {kind: 3, "deleted": 2}})
    assert out["deleted_as_counts"] == {"recycled": 3, "deleted": 2}
    assert "recycled: deleted from inside a Recycle Bin" in out["deleted_as_note"]
    assert "inference from where it lay" in out["deleted_as_note"]
    help_ = srv.ANALYSIS_HELP["journal"]
    assert "deleted from inside a Recycle Bin" in help_ and "an inference from where it lay, and counted as recycled" in help_


async def test_the_network_description_names_networkd():
    tools = {t.name: t for t in await srv.mcp.list_tools()}
    assert " ".join(srv.cdexp_network.__doc__.split()).count("NetworkManager's connections, systemd-networkd's .network files") == 1
    assert len(tools["cdexp_network"].description) < 1848


# -- cdexp 4e9c049: udf-history's read phase by bytes ----------------------------------------------------------------

def test_udf_historys_read_phase_with_its_bytes_is_estimated_by_them(clock):  # noqa: F811
    assert srv._time_left(_running(_udf_read(0, 50, 0, 1000000), analysis="udf-history")) == {
        "estimate_later_note": srv.ESTIMATE_LATER_NOTE}
    clock.now = 1020.0
    out = srv._time_left(_running(_udf_read(49, 50, 100000, 1000000), analysis="udf-history"))
    assert out == {"estimated_seconds_left": 180, "estimate_note": srv.ESTIMATE_BYTES_NOTE}
    clock.now = 1040.0  # the older form, with no total: no estimate, and its note
    out = srv._time_left({**_running(_udf_read(10, 50, 300000), analysis="udf-history"), "id": "1-5"})
    assert out == {"estimate_phase_note": srv.ESTIMATE_NO_BYTES_NOTE}


def test_the_tool_descriptions_stay_whole():
    for tool in asyncio.run(srv.mcp.list_tools()):
        assert len(tool.description) < 1848, tool.name


def test_no_feature_text_names_a_case():
    for text in (srv.IMAGE_UNREAD_NOTE, srv.UNREAD_BYTES_NOTE, json.dumps(srv.SEARCH_UNREAD_ROOM)):
        assert "rm3" not in text and "Leakage" not in text
