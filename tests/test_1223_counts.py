"""The hunts of 2026-12-23: counts that say what they count, and silence that is not an answer (cdexp_job_results and
cdexp_flagged)."""
from __future__ import annotations

import json

import pytest
from conftest import ToolFailed
from test_round26 import _done, _job

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_results_read", "_flag_checked", "_flag_failed", "_offers", "_job_offers",
                 "_where_matched", "_read_as_next", "_plain_pages"):
        monkeypatch.setattr(srv, name, {})


async def _page(call, **asked):
    return await call("cdexp_job_results", job_id="1-1", **asked)


def _late_note(monkeypatch, size=5000):
    """A note added after the rows are fitted, so that the page gives rows back."""
    monkeypatch.setattr(srv, "_images_older", lambda *a: {"late_note": "x" * size})


# -- hunt 1, item 4: counts of the page's rows only --------------------------------------------------------------------

PAGES = [
    ("hashset", [{"path": f"/f{i}", "pad": "p" * 400, **({"known_bad": ["set"]} if i % 2 else {"known_bad": None})}
                 for i in range(300)], {}, "known_bad_rows", lambda r: bool(r["known_bad"])),
    ("prefetch", [{"n": i, "files": ["C:\\a", "C:\\b" * 100]} for i in range(300)],
     {"items": {"files": {"not_contains": "C:\\a"}}}, "items_left_out", lambda r: 1),
    ("evtx", [{"n": i, "data": "z" * (600 if i % 2 else 10)} for i in range(300)], {"max_cell_chars": 300}, "cells_cut",
     lambda r: r["data"].endswith(srv.CELL_CUT_MARK)),
    ("sqlite", [{"n": i, "values": "v" * (3000 if i % 2 else 10)} for i in range(200)], {}, "values_cut",
     lambda r: r["values"].endswith(srv.CELL_CUT_MARK)),
]


@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("rows_as", ["objects", "table"])
@pytest.mark.parametrize("analysis, rows, asked, key, counts", PAGES, ids=[p[3] for p in PAGES])
async def test_a_pages_counts_are_of_the_rows_on_it(call, monkeypatch, analysis, rows, asked, key, counts, rows_as, late):
    _job(monkeypatch, rows, analysis, [])
    fitted = len((await _page(call, limit=300, rows_as=rows_as, **asked))["rows"])
    if late:
        _late_note(monkeypatch)
    total, offset = 0, 0
    while offset is not None:
        out = await _page(call, limit=300, rows_as=rows_as, offset=offset, **asked)
        shown = out["rows"] if rows_as == "objects" else [dict(zip(out["table_columns"], r)) for r in out["rows"]]
        if not offset:
            assert len(shown) < len(rows) and (len(shown) < fitted) is late
        given = out.get(key, 0)
        given = given["files"] if key == "items_left_out" else given
        assert given == sum(map(counts, shown)), offset
        total, offset = total + given, out["next_offset"]
    assert total == (300 if key == "items_left_out" else len(rows) // 2)  # each row counted once over the pages


async def test_a_page_with_no_row_cut_says_so_without_the_cut_note(call, monkeypatch):
    _job(monkeypatch, [{"n": i, "data": "z" * (100 if i < 299 else 600)} for i in range(300)], "evtx", [])
    _late_note(monkeypatch, 35_000)
    out = await _page(call, limit=300, max_cell_chars=300)
    assert len(out["rows"]) < 299 and out["cells_cut"] == 0 and "cells_cut_note" not in out


async def test_the_repeats_a_page_offers_to_fold_are_counted_after_a_late_refit(call, monkeypatch):
    rows = [{"message": "Failed password for root", "file": "/l", "host": "h", "program": "sshd", "pad": "p" * 300}
            for _ in range(200)]
    _job(monkeypatch, rows, "text-logs", ["text-logs", "text-logs-collapse"])
    srv._remember_run("1-1", "pc", "2", "text-logs", {})
    _late_note(monkeypatch)
    out = await _page(call, limit=200)
    n = len(out["rows"]) - 1
    assert n < 150 and out["stopped"] == "page_budget"
    assert out["collapse_note"] == srv.COLLAPSE_NOTE.format(n=n) and out["messages_note"] == srv.MESSAGES_NOTE.format(n=n)
    keys = list(out)  # and they still come before the rows on such a page
    assert keys.index("messages_call") < keys.index("rows") and keys.index("collapse_note") < keys.index("rows")


async def test_a_status_says_which_rows_its_counts_are_of(monkeypatch):
    _job(monkeypatch, [{"path": f"/f{i}", "known_bad": ["set"]} for i in range(300)], "hashset", [])
    out = await srv._finished(_done("hashset"))
    assert out["known_bad_rows"] == srv.FINISHED_ROWS == 200
    assert "on this page" not in out["known_bad_note"] and "among this job's first 200 rows" in out["known_bad_note"]


def test_each_rows_cells_cut_are_counted_apart():
    each: list[int] = []
    rows, cut = srv._cut_cells(["not a row", {"a": "z" * 50, "b": "y" * 50}, {"a": "z"}, {"a": "x" * 50}], 20, each=each)
    assert each == [0, 2, 0, 1] and cut == 3 and len(rows) == 4


# -- hunt 1, item 5: the analyses that did not finish -------------------------------------------------------------------

def _listed(monkeypatch, jobs):
    from test_round28 import _generation, _jobs_listed
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, jobs)


def _ended(n, status, kind="mail", volume="2", **extra):
    return {"id": n, "kind": "analysis", "analysis": kind, "status": status, "disk": "pc", "volume": volume,
            "message": "EVIDENCE.pst could not be read", "result": None, **extra}


def _ran(n, kind="mail", volume="2", **options):
    srv._remember_run(f"1-{n}", "pc", volume, kind, options)


async def test_flagged_names_the_analyses_that_did_not_finish(call, monkeypatch):
    _listed(monkeypatch, [_ended(1, "error"), _ended(2, "cancelled", "evtx"), _ended(3, "running", "lnk"),
                          _ended(4, "cancelled", "journal", partial_rows=0, result={"rows": 0}),
                          _ended(5, "lost", "usb"), _ended(6, "error", "prefetch"), {**_ended(7, "error"), "kind": "index"}])
    for n, kind in ((1, "mail"), (2, "evtx"), (3, "lnk"), (4, "journal"), (5, "usb"), (7, "mail")):  # 6: not run here
        _ran(n, kind)
    out = await call("cdexp_flagged")
    assert out["not_finished"] == [{"job_id": "1-1", "kind": "mail", "status": "error"},
                                   {"job_id": "1-2", "kind": "evtx", "status": "cancelled"},
                                   {"job_id": "1-4", "kind": "journal", "status": "cancelled"},
                                   {"job_id": "1-5", "kind": "usb", "status": "unknown"}]
    assert out["not_finished_note"] == srv.NOT_FINISHED_NOTE and "not known" in srv.NOT_FINISHED_NOTE
    assert out["jobs_running"] == [{"job_id": "1-3", "kind": "lnk"}] and "EVIDENCE" not in json.dumps(out)


async def test_flagged_says_nothing_of_unfinished_jobs_where_there_are_none(call, monkeypatch):
    _listed(monkeypatch, [])
    assert not [k for k in await call("cdexp_flagged") if k.startswith("not_finished")]


@pytest.mark.parametrize("later, options, named", [
    (_ended(2, "done", result={"rows": 0}), {}, False),  # finished, read or not
    (_ended(2, "done", result={"rows": 9}), {"path": "/b"}, True),  # other options
    (_ended(2, "done", volume="3", result={"rows": 0}), {}, True), (_ended(2, "done", "lnk", result={"rows": 0}), {}, True),
    (_ended(2, "running"), {}, True), (_ended(2, "error"), {}, True)])
def test_a_later_finished_run_of_the_same_call_covers_one_that_did_not(later, options, named):
    _ran(1)
    _ran(2, later["analysis"], later["volume"], **options)
    assert ("1-1" in [j["job_id"] for j in srv._not_finished([_ended(1, "error"), later], 1)]) is named


def test_an_earlier_finished_run_does_not_cover_a_later_failure():
    _ran(1)
    _ran(2)
    assert [j["job_id"] for j in srv._not_finished([_ended(1, "done", result={"rows": 0}), _ended(2, "error")], 1)] == ["1-2"]


def test_a_cancelled_job_with_rows_kept_is_flagged_partial_and_not_named_again():
    _ran(1)
    assert srv._not_finished([_ended(1, "cancelled", partial_rows=4, result={"rows": 4})], 1) == []
    assert srv._not_finished(None, 1) == []


def test_the_unfinished_jobs_are_cut_to_the_page_with_their_count_and_never_to_none():
    ended = [{"job_id": f"1-{i}", "kind": "mail", "status": "error"} for i in range(3000)]
    out = srv._flagged_fitted({"flagged": [], "notes": {}, "not_finished": ended})
    assert 0 < len(out["not_finished"]) == 3000 - out["not_finished_left_out"]
    assert "not_finished_left_out" in out["left_out_note"] and srv._sent_bytes(out) <= srv.PAGE_BUDGET
    flag = next(iter(srv.FLAG_NOTES))
    flags = [{"flag": flag, "count": 1, "pad": "x" * 60} for _ in range(3000)]
    assert len(srv._flagged_fitted({"flagged": flags, "notes": {}, "not_finished": ended})["not_finished"]) == 1


# -- hunt 1, item 6: items on a wrong column, on no list, or beside what gives no rows -----------------------------------

LISTS = [{"n": i, "path": "/a | /b", "files": ["C:\\a", "C:\\b"], "names": None} for i in range(3)]
NOT_A = {"not_contains": "C:\\a"}


async def test_items_refuses_a_column_the_job_does_not_have(call, monkeypatch):
    _job(monkeypatch, LISTS, "prefetch", [])
    for column in ("filez", "files.x"):
        with pytest.raises(ToolFailed, match=f"no column '{column}'"):
            await _page(call, items={column: NOT_A})
    with pytest.raises(ToolFailed, match="nearest columns: 'filez': files"):
        await _page(call, items={"filez": NOT_A}, columns=["n", "filez"])
    _job(monkeypatch, [{"lnk_modified": "x", "target_modified": ["a", "b"]}], "lnk", [])
    alias = next(a for a, c in srv.COLUMN_ALIASES["lnk"].items() if c == "lnk_modified")
    out = await _page(call, items={alias: NOT_A})  # read as where reads it
    assert out["columns_read_as"] == {alias: "lnk_modified"} and out["items_no_list"] == ["lnk_modified"]


async def test_items_names_a_column_with_no_list_in_any_row_read(call, monkeypatch):
    _job(monkeypatch, LISTS, "prefetch", [])
    out = await _page(call, items={"files": NOT_A, "path": NOT_A, "names": NOT_A})
    assert out["items_no_list"] == ["path", "names"] and out["items_no_list_note"] == srv.ITEMS_NO_LIST_NOTE
    assert out["items_left_out"] == {"files": 3} and list(out).index("items_no_list") < list(out).index("rows")
    out = await _page(call, items={"files": {"not_contains": "zzz"}})
    assert out["items_left_out"] == {"files": 0} and "items_no_list" not in out
    out = await _page(call, items={"files": NOT_A}, columns=["n"])  # not shown: nothing left out of it
    assert out["items_no_list"] == ["files"] and out["items_left_out"] == {} and "columns leaves it out" in out["items_no_list_note"]
    _job(monkeypatch, [{**LISTS[0], "files": None}, LISTS[1]], "prefetch", [])
    assert "items_no_list" not in await _page(call, items={"files": NOT_A})  # one row's list is enough
    out = await _page(call, items={"files": NOT_A}, where={"n": 99})  # no row read: nothing is known of the column
    assert "items_no_list" not in out and out["items_left_out"] == {"files": 0}


async def test_items_beside_what_gives_no_rows_is_named_as_left_aside(call, monkeypatch):
    _job(monkeypatch, LISTS, "prefetch", [])
    out = await _page(call, items={"filez": NOT_A}, count_only=True)
    assert out["ignored"] == ["items"] and out["ignored_note"] == srv.COUNT_IGNORED_NOTE and out["matched"] == 3
    out = await _page(call, items={"files": NOT_A}, distinct="path", columns=["n"], max_cell_chars=20)
    assert out["ignored"] == ["columns", "max_cell_chars", "items"] and out["ignored_note"] == srv.DISTINCT_IGNORED_NOTE
    assert "ignored" not in await _page(call, distinct="path")
    out = await _page(call, items={"files": NOT_A}, columns_only=True)
    assert out["ignored"] == ["items"] and out["ignored_note"].startswith(srv.COLUMNS_IGNORED_NOTE)


async def test_items_refuses_two_names_of_one_column(call, monkeypatch):
    _job(monkeypatch, [{"lnk_modified": "x"}], "lnk", [])
    with pytest.raises(ToolFailed, match="items names one column twice"):
        await _page(call, items={"time": NOT_A, "lnk_mtime": NOT_A})


# -- hunt 1, item 7: a regex searches 65,536 characters of a cell, and says so ------------------------------------------

LONG = "z" * 70_000 + "wire transfer"
MAILS = [{"n": 0, "body": LONG}, {"n": 1, "body": "wire transfer"}, {"n": 2, "body": None}, {"n": 3, "body": LONG},
         {"n": 4, "body": "y" * srv.WHERE_REGEX_TEXT_MAX}]


@pytest.mark.parametrize("test, matched", [({"regex": "wire"}, 1), ({"not_regex": "wire"}, 3),
                                           ({"regex": "z|w", "not_regex": "wire"}, 2)])
async def test_cells_a_regex_read_only_in_part_are_counted(call, monkeypatch, test, matched):
    _job(monkeypatch, MAILS, "mail", ["mail"])
    out = await _page(call, where={"body": test}, columns=["n"])
    assert out["matched"] == matched and out["where_regex_cells_cut"] == 2  # a cell once, though two tests read it
    assert out["where_regex_cells_cut_note"] == srv.WHERE_REGEX_CUT_NOTE and "65536 characters" in srv.WHERE_REGEX_CUT_NOTE
    assert list(out).index("where_regex_cells_cut") < list(out).index("rows")
    for more in ({"count_only": True}, {"distinct": "n"}):
        assert (await _page(call, where={"body": test}, **more))["where_regex_cells_cut"] == 2
    counted = (await _page(call, where={"body": test}, columns_only=True))["where_count"]
    assert counted["where_regex_cells_cut"] == 2 and "where_regex_cells_cut_note" in counted


async def test_no_cell_is_counted_where_a_regex_read_them_whole(call, monkeypatch):
    _job(monkeypatch, MAILS, "mail", ["mail"])
    for where in ({"body": "wire"}, {"body": {"any": ["wire"]}}):
        out = await _page(call, where=where, columns=["n"])
        assert out["matched"] == 3 and "where_regex_cells_cut" not in out
    _job(monkeypatch, [MAILS[1], MAILS[4]], "mail", ["mail"])
    assert "where_regex_cells_cut" not in await _page(call, where={"body": {"regex": "wire"}})


def test_only_the_rows_looked_at_count_as_read_in_part(monkeypatch):
    import time
    where = {"body": srv.WhereTest(regex="wire")}
    found = srv._Matched(0, 9, time.monotonic() + 60, where)
    monkeypatch.setattr(found, "_feed", lambda rows, where: 1)  # the deadline passed after the first row
    assert found.feed([MAILS[0], MAILS[3]], where) == 1 and found.regex_cut == 1
    srv._close_matcher(found)
