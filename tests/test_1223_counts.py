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


# -- hunt 1, item 9: a COLUMN.KEY no row has -----------------------------------------------------------------------------

EVENTS = [{"n": 0, "data": '{"LogonType": 3, "TargetUserName": "bob"}'}, {"n": 1, "data": {"TargetUserName": None}},
          {"n": 2, "data": None}, {"n": 3, "data": "{not json"}, {"n": 4, "data": '{"LogonType": 2}'}]


async def test_a_key_no_row_has_is_named_with_the_nearest_seen(call, monkeypatch):
    _job(monkeypatch, EVENTS, "evtx", ["evtx"])
    out = await _page(call, where={"data.targetusername": "bob", "n": {"gte": 0}, "data.LogonType": {"exists": True}})
    absent = out["where_keys_absent"]
    assert absent == {"_untrusted": srv.UNTRUSTED, "data.targetusername": ["TargetUserName"]}
    assert out["where_keys_absent_note"] == srv.WHERE_KEYS_ABSENT_NOTE
    assert out["matched"] == 0 and out["where_columns_filled"] == {"n": 5, "data.LogonType": 2}  # not called an empty column
    out = await _page(call, where={"data.zzz": "bob"})
    assert out["where_keys_absent"]["data.zzz"] == [] and "where_columns_filled" not in out
    out = await _page(call, where={"data.zzz": {"exists": False}}, count_only=True)
    assert out["matched"] == 5 and "data.zzz" in out["where_keys_absent"]  # every row passes, and why


async def test_a_key_a_row_has_is_not_named(call, monkeypatch):
    _job(monkeypatch, EVENTS, "evtx", ["evtx"])
    out = await _page(call, where={"data.TargetUserName": "alice"})
    assert out["where_columns_filled"] == {"data.TargetUserName": 1} and "where_keys_absent" not in out
    _job(monkeypatch, EVENTS[1:2], "evtx", ["evtx"])  # there, and null
    out = await _page(call, where={"data.TargetUserName": "alice"})
    assert out["where_columns_filled"] == {"data.TargetUserName": 0} and "where_keys_absent" not in out
    _job(monkeypatch, [{"a.b": None}], "evtx", ["evtx"])  # a column of that very name
    assert "where_keys_absent" not in await _page(call, where={"a.b": "x"})
    names = [{"names_json": '[{"name": "a"}, 5, {"state": "s"}]'}, "not a row"]
    _job(monkeypatch, names[:1], "ext-deleted", ["ext-deleted"])
    assert "where_keys_absent" not in await _page(call, where={"names_json.state": "zz"})
    assert (await _page(call, where={"names_json.stat": "zz"}))["where_keys_absent"]["names_json.stat"] == ["state"]
    assert srv._keys_there(names[1], "a.b") == ()


async def test_the_nearest_key_is_found_in_any_case_and_a_plain_column_is_no_key(call, monkeypatch):
    _job(monkeypatch, [{"n": 1, "data": {"SID": 1, "LogonType": 2}}], "evtx", ["evtx"])
    out = await _page(call, where={"data.sid": 1, "data.LOGONTYPE": 2})
    assert out["where_keys_absent"] == {"_untrusted": srv.UNTRUSTED, "data.sid": ["SID"], "data.LOGONTYPE": ["LogonType"]}
    _job(monkeypatch, [{"n": 1, "path": "/a"}, {"n": 2}], "evtx", ["evtx"])
    out = await _page(call, where={"path": "zz"}, rows_from=1)  # the one row read has no such cell
    assert out["rows_read"] == 1 and "where_keys_absent" not in out and out["where_columns_filled"] == {"path": 0}


async def test_nothing_is_said_of_keys_where_no_row_was_read(call, monkeypatch):
    _job(monkeypatch, EVENTS, "evtx", ["evtx"])
    monkeypatch.setattr(srv, "JOB_WHERE_SECONDS", -1)
    assert "where_keys_absent" not in await _page(call, where={"data.zzz": "bob"})


def test_the_keys_seen_are_bounded_scrubbed_and_cut(monkeypatch):
    import time
    where = {"data.name0": "x"}
    found = srv._Matched(0, 9, time.monotonic() + 60, where)
    monkeypatch.setattr(srv, "KEYS_SEEN_MAX", 3)
    found.feed([{"data": {f"k{i}": 1}} for i in range(9)], srv._where_tests(where))
    assert list(found.keys_absent["data.name0"]) == ["k0", "k1", "k2"]
    found.keys_absent["data.name0"] = {"name1": None}
    found.scrub = lambda text: text.upper() + "!" * 99
    assert found.nearest_keys("data.name0") == [("NAME1" + "!" * 99)[:srv.VALUE_SEEN_CHARS]]


# -- hunt 1, item 10: a pattern that let no row be read ------------------------------------------------------------------

@pytest.mark.parametrize("more", [{}, {"count_only": True}, {"distinct": "n"}])
@pytest.mark.parametrize("start", [0, 2])
async def test_a_pattern_too_slow_to_read_a_row_is_not_answered_with_the_same_call(call, monkeypatch, start, more):
    _job(monkeypatch, [{"n": i, "body": "x"} for i in range(5)], "mail", ["mail"])

    def too_slow(self, index, texts):
        raise srv.textutil.MatchTimeout()
    monkeypatch.setattr(srv.textutil.MatchProcess, "search", too_slow)
    out = await _page(call, where={"body": {"regex": ".*a.*b"}}, **({"rows_from": start} if start else {}), **more)
    assert out["timed_out"] is True and out["rows_read"] == 0 and out["rows_not_read"] == 5 - start
    assert "next_rows_from" not in out and "next_page" not in out
    assert out["rows_not_read_note"] == srv.PATTERN_TOO_SLOW_NOTE.format(seconds=srv.JOB_WHERE_SECONDS)
    assert "simplify the pattern" in out["rows_not_read_note"] and "says nothing" in out["rows_not_read_note"]
    assert "Call again" not in out["capped_note"] and "before any row was read" in out["capped_note"]
    counted = (await _page(call, where={"body": {"regex": ".*a.*b"}}, columns_only=True))["where_count"]
    assert counted["timed_out"] is True and "next_rows_from" not in counted


async def test_a_pattern_that_ran_out_after_some_rows_still_says_where_to_go_on(call, monkeypatch):
    _job(monkeypatch, [{"n": i, "body": "x"} for i in range(srv.RESULT_MAX + 5)], "mail", ["mail"])
    real, calls = srv.textutil.MatchProcess.search, []

    def second_page_slow(self, index, texts):
        calls.append(1)
        if len(calls) > 1:
            raise srv.textutil.MatchTimeout()
        return real(self, index, texts)
    monkeypatch.setattr(srv.textutil.MatchProcess, "search", second_page_slow)
    out = await _page(call, where={"body": {"regex": "y"}})
    assert out["timed_out"] is True and out["next_rows_from"] == out["rows_read"] == srv.RESULT_MAX
    assert "rows_from: next_rows_from" in out["capped_note"] and out["next_page"]["rows_from"] == srv.RESULT_MAX


# -- evaluation backlog, items 8 and 11 ----------------------------------------------------------------------------------

def test_launcheds_paths_are_kept_whole_as_the_help_says_of_paths():
    paths = " | ".join("C:\\Program Files\\Some Vendor\\tool.exe" for _ in range(4))
    assert srv._cut_cells([{"paths": paths, "folders": paths}], 40) == (
        [{"paths": paths, "folders": paths[:40] + srv.CELL_CUT_MARK}], 1)


async def test_a_text_logs_count_gives_the_jobs_summary(call, monkeypatch):
    rows = [{"message": "m"}] * 3
    summary = {"notes": ["3 text log(s)"], "chat_identities": [{"nick": "EVIDENCE"}]}
    _job(monkeypatch, rows, "text-logs", ["text-logs"], summary=summary)
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("3 text", "THREE text"))
    out = await _page(call, count_only=True)
    assert out["matched"] == 3 and out["_untrusted"] == srv.UNTRUSTED
    assert out["summary"] == {"notes": ["THREE text log(s)"], "chat_identities": [{"nick": "EVIDENCE"}]}
    assert "summary" not in await _page(call, count_only=True, offset=1)
    assert "summary" not in await _page(call, count_only=True, where={"message": "m"})  # a where's count is asked often
    _job(monkeypatch, rows, "text-logs", ["text-logs"], summary={"notes": ["x" * srv.PAGE_BUDGET]})
    out = await _page(call, count_only=True)
    assert "summary" not in out and out["summary_note"] == srv.SUMMARY_LONG_NOTE and out["matched"] == 3
    _job(monkeypatch, rows, "journal", ["journal"], summary=summary)
    assert "summary" not in await _page(call, count_only=True)
