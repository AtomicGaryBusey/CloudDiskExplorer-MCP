"""Fixes from eval round 22, and cdexp f0b1ecb adopted (prefetch name, exif with no path)."""
from __future__ import annotations

from conftest import posix_shell_only

import collections
import pathlib
import random
import subprocess

import pytest
from conftest import ToolFailed, cost_token
from test_tools import (DRAWN_ENCODINGS, FAT, HELLO, _chain, _cut_literals, _disk_in_memory, _finditer, _literals,
                        _search_bytes)

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import textutil


def _job(monkeypatch, rows: list[dict], analysis: str, notes: list[str] | None = None) -> None:
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": []}, {}
        at, limit = int(params["offset"]), int(params["limit"])
        return {"analysis": analysis, "total": len(rows), "offset": at,
                "columns": [{"key": k, "label": k} for k in (list(rows[0]) if rows else [])],
                "rows": rows[at:at + limit], "summary": {"notes": list(notes or ["a note"]), "lines": 1}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


def _done(job_id: str, analysis: str) -> dict:
    return {"id": job_id, "kind": "analysis", "status": "done", "analysis": analysis, "result": {"rows": 0}}


# -- 1: not and not_prefix take a list ---------------------------------------------------------------------------

LOG = [{"n": i, "program": p, "path": q} for i, (p, q) in enumerate([
    ("CRON", "/var/log/syslog"), ("sshd: authentication failure", "/var/log/auth.log"), ("sshd: accepted", "/var/log/auth.log"),
    ("kernel", "/Windows/x"), (None, None), ("su", "/Users/a/AppData/Local/x"), ("sudo", "/Users/a/Desktop/y")])]


@pytest.mark.parametrize("where, matched", [
    ({"program": {"not": ["cron", "Authentication fail"]}}, [2, 3, 5, 6]),
    ({"program": {"not": ["cron"]}}, [1, 2, 3, 5, 6]),
    ({"program": {"not": "cron"}}, [1, 2, 3, 5, 6]),  # one text still works
    ({"path": {"not_prefix": ["/windows/", "/USERS/A/APPDATA/"]}}, [0, 1, 2, 6]),
    ({"path": {"not_prefix": ["/var/log/", "/windows"], "not": ["desktop"]}}, [5]),
])
async def test_not_and_not_prefix_take_a_list_none_of_which_may_match(call, monkeypatch, where, matched):
    _job(monkeypatch, LOG, "text-logs")
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert [r["n"] for r in out["rows"]] == matched
    assert out["dropped_null"] == {next(iter(where)): 1}  # the null row passes no not test, a list included


@pytest.mark.parametrize("where, message", [
    ({"n": {"not": []}}, "where n: `not` needs 1 to 100 values (given 0 values)"),
    ({"n": {"not_prefix": ["x"] * 101}}, "where n: `not_prefix` needs 1 to 100 values (given 101 values)"),
    ({"n": {"not": ["a", ""]}}, "where n: `not` takes texts of 1 to 1024 characters (given a list whose item 1 is a "
                                "string)"),
    ({"n": {"not": ["a", 5]}}, "where n: `not` takes texts of 1 to 1024 characters (given a list whose item 1 is an "
                               "integer)"),
    ({"n": {"not_prefix": {"SECRET": 1}}}, "where n: `not_prefix` takes text of 1 to 1024 characters, or a list of 1 "
                                           "to 100 of them (given an object)"),
])
async def test_not_lists_are_checked_like_in(call, monkeypatch, where, message):
    _job(monkeypatch, LOG, "text-logs")
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_job_results", job_id="1-1", where=where)
    assert str(exc.value).endswith(message) and "SECRET" not in str(exc.value)


# -- 2: contains and not_contains, for list cells ------------------------------------------------------------------

JOURNAL = [{"n": 0, "reasons": ["BASIC_INFO_CHANGE", "CLOSE"]}, {"n": 1, "reasons": ["FILE_CREATE", "CLOSE"]},
           {"n": 2, "reasons": ["DATA_EXTEND"]}, {"n": 3, "reasons": None}, {"n": 4, "reasons": "file_create"},
           {"n": 5, "reasons": []}, {"n": 6, "reasons": [1102, "x"]}]


@pytest.mark.parametrize("where, matched", [
    ({"reasons": {"contains": "close"}}, [0, 1]),
    ({"reasons": {"contains": ["close", "file_create"]}}, [1]),  # each of them
    ({"reasons": {"contains": "FILE_CREATE"}}, [1, 4]),  # a cell that is no list is a list of that one value
    ({"reasons": {"contains": "CLOS"}}, []),  # elements equal, not containing
    ({"reasons": {"not_contains": "BASIC_INFO_CHANGE"}}, [1, 2, 4, 5, 6]),
    ({"reasons": {"not_contains": ["basic_info_change", "data_extend"]}}, [1, 4, 5, 6]),  # none of them
    ({"reasons": {"contains": 1102}}, [6]), ({"reasons": {"contains": "1102"}}, [6]),  # numbers as numbers
    # Today's text test on a list: its JSON text. A plain string finds an element containing it...
    ({"reasons": "FILE_CREATE"}, [1, 4]),
    # ... and the CLI's "A | B" form matches nothing (round 22: 182 rows came back through a not of it).
    ({"reasons": "BASIC_INFO_CHANGE | CLOSE"}, []),
    ({"reasons": {"not": "BASIC_INFO_CHANGE | CLOSE"}}, [0, 1, 2, 4, 5, 6]),
])
async def test_contains_tests_a_list_cells_elements(call, monkeypatch, where, matched):
    _job(monkeypatch, JOURNAL, "journal")
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert [r["n"] for r in out["rows"]] == matched


@pytest.mark.parametrize("where, noted", [
    ({"reasons": "BASIC_INFO_CHANGE | CLOSE"}, True), ({"reasons": {"not": "A, B"}}, True),
    ({"reasons": {"eq": "CLOSE"}}, True), ({"reasons": "CLOSE"}, False), ({"reasons": {"contains": "CLOSE"}}, False),
    ({"n": {"not": "1 | 2"}}, False),  # not a list column
])
async def test_a_text_test_on_list_cells_points_at_contains(call, monkeypatch, where, noted):
    _job(monkeypatch, JOURNAL, "journal")
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert out.get("where_list_note") == (srv.WHERE_LIST_NOTE if noted else None)
    assert out.get("where_list_columns") == (["reasons"] if noted else None)
    for words in ('{"contains": V}', '{"not_contains": V}', "JSON text", '"A | B"'):
        assert words in srv.WHERE_LIST_NOTE


async def test_contains_errors_and_null_cells(call, monkeypatch):
    _job(monkeypatch, JOURNAL, "journal")
    out = await call("cdexp_job_results", job_id="1-1", where={"reasons": {"not_contains": "CLOSE"}})
    assert 3 not in [r["n"] for r in out["rows"]] and out["dropped_null"] == {"reasons": 1}
    for where, message in [
        ({"reasons": {"contains": []}}, "where reasons: `contains` needs 1 to 100 values (given 0 values)"),
        ({"reasons": {"not_contains": [{"SECRET": 1}]}}, "where reasons: `not_contains` takes numbers, text (at most "
                                                         "1024 characters), true or false (given a list whose item 0 "
                                                         "is an object)"),
        ({"reasons": {"contains": {"SECRET": 1}}}, "where reasons: `contains` takes a number, text (at most 1024 "
                                                   "characters), true or false, or a list of 1 to 100 of them (given "
                                                   "an object)"),
        ({"reasons": {"exists": False, "contains": "x"}}, "where reasons: exists: false matches null cells only"),
    ]:
        with pytest.raises(ToolFailed) as exc:
            await call("cdexp_job_results", job_id="1-1", where=where)
        assert message in str(exc.value) and "SECRET" not in str(exc.value)


async def test_where_schema_and_description_show_the_new_tests():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_job_results")
    where = tool.input_schema["properties"]["where"]
    tests = next(b for b in where["anyOf"][0]["additionalProperties"]["anyOf"] if "properties" in b)["properties"]
    assert {"contains", "not_contains", "not", "not_prefix"} <= set(tests)
    assert any(b.get("type") == "array" for b in tests["not"]["anyOf"])
    for words in ('{"not": ["A", "B"]}', '"contains"', '"not_contains"', "journal reasons", "JSON text"):
        assert words in where["description"]


# -- 6 and 7: count_only and max_cell_chars on cdexp_job_results ---------------------------------------------------

async def test_job_results_count_only_gives_the_count_and_no_rows(call, monkeypatch):
    _job(monkeypatch, LOG, "text-logs")
    out = await call("cdexp_job_results", job_id="1-1", where={"path": "/var/log/"}, count_only=True)
    assert out["matched"] == 3 and out["rows_read"] == 7 and out["capped"] is False and "rows" not in out
    # Round r1223, item 11: a text-logs count gives the job's summary too (2026-12-23), still with no rows.
    assert await call("cdexp_job_results", job_id="1-1", count_only=True) == {
        "_untrusted": srv.UNTRUSTED, "analysis": "text-logs", "total": 7, "matched": 7,
        "summary": {"lines": 1, "notes": ["a note"]}}
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 4)
    monkeypatch.setattr(srv, "RESULT_MAX", 4)
    capped = await call("cdexp_job_results", job_id="1-1", where={"path": "/var/log/"}, count_only=True)
    assert capped["capped"] and capped["next_rows_from"] == 4 and "capped_note" in capped and "rows" not in capped
    with pytest.raises(ToolFailed, match="count_only gives a count and no rows, and distinct counts each value"):
        await call("cdexp_job_results", job_id="1-1", count_only=True, distinct="path")
    # Round 23: columns with count_only are left aside, not refused (test_round23 has the rest).
    assert (await call("cdexp_job_results", job_id="1-1", count_only=True, columns=["n"]))["ignored"] == ["columns"]


async def test_max_cell_chars_cuts_long_text_cells_with_a_fixed_mark(call, monkeypatch):
    rows = [{"n": 1, "url": "data:" + "A" * 500, "short": "ok", "data": {"k": "v" * 500}},
            {"n": 2, "url": "http://x/", "short": None, "data": None}]
    _job(monkeypatch, rows, "browser-history")
    out = await call("cdexp_job_results", job_id="1-1", max_cell_chars=20)
    assert out["rows"][0]["url"] == "data:" + "A" * 15 + srv.CELL_CUT_MARK and out["rows"][1]["url"] == "http://x/"
    assert out["rows"][0]["data"] == {"k": "v" * 500}  # text cells only
    assert out["cells_cut"] == 1 and out["cells_cut_note"] == srv.CELLS_CUT_NOTE and out["max_cell_chars"] == 20
    whole = await call("cdexp_job_results", job_id="1-1")
    assert whole["rows"][0]["url"] == rows[0]["url"] and "cells_cut" not in whole
    none_cut = await call("cdexp_job_results", job_id="1-1", max_cell_chars=1000)
    assert none_cut["cells_cut"] == 0 and "cells_cut_note" not in none_cut
    with pytest.raises(ToolFailed):
        await call("cdexp_job_results", job_id="1-1", max_cell_chars=5)


# -- 3: cdexp f0b1ecb: prefetch name, exif with no path; their costs ---------------------------------------------

def _runs(monkeypatch, size: int, features: list[str], prefetch_files: int = 0) -> list:
    started = []

    async def post(*segments, body=None):
        started.append(body)
        return {"job": {"id": "990", "kind": "analysis", "status": "running", "analysis": segments[-1]}}

    async def get(*segments, params=None):
        if segments == ("disks", "meta"):
            return {"volumes": [{"label": "0", "size": size}]}, {}
        if segments[-1] == "find":
            assert params["pattern"] == "*.pf" and params["under"] == "/Windows/Prefetch" and params["deleted"] == "0"
            return [{"path": f"/Windows/Prefetch/A{i}.EXE-1.pf", "kind": "file"} for i in range(prefetch_files)], {}
        if segments == ("info",):
            return {"features": features}, {}
        if segments[-1] == "ls":  # round r1226, item 9: a refused exif lists the user's folder
            return [{"name": "Pictures", "kind": "dir", "deleted": False}], {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_server_filters", {})
    return started


NEW = ["prefetch", "prefetch-names", "exif", "exif-default-path", "find-filters"]


async def test_prefetch_name_is_sent_as_a_list_and_needs_the_feature(call, monkeypatch):
    started = _runs(monkeypatch, 1 << 30, NEW)
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch", options={"name": "powershell*"})
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch", options={"name": ["a*", "b.exe"]})
    assert started == [{"name": ["powershell*"]}, {"name": ["a*", "b.exe"]}]
    for name in ("", [], ["a", ""], [1], ["x"] * 65):
        with pytest.raises(ToolFailed, match="prefetch name: an executable name pattern"):
            await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch", options={"name": name})
    _runs(monkeypatch, 1 << 30, ["prefetch"])
    with pytest.raises(ToolFailed, match="no prefetch-names support .*f0b1ecb"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch", options={"name": "a*"})
    assert "name" in srv.ANALYSIS_OPTIONS["prefetch"] and "prefetch-names" in srv.ANALYSIS_HELP["prefetch"]
    assert "name (" in srv.COST_NOTES["prefetch"] and "f0b1ecb" in srv.COST_NOTES["prefetch"]


@pytest.mark.parametrize("options", [{}, {"path": ""}, {"path": []}, {"path": ["  "]}])
async def test_exif_with_no_path_reads_the_whole_volume_where_cdexp_can(call, monkeypatch, options):
    started = _runs(monkeypatch, 1 << 30, NEW)
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="exif", options=options)
    assert started == [{}]  # no path sent: every image-named file
    _runs(monkeypatch, 1 << 30, ["exif"])
    with pytest.raises(ToolFailed, match="exif needs path with this cdexp.*f0b1ecb"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="exif", options=options)
    assert "exif-default-path" in srv.ANALYSIS_HELP["exif"] and "path (required)" not in srv.ANALYSIS_HELP["exif"]


@pytest.mark.parametrize("kind, options, size, pf, refused", [
    ("exif", {}, 64 << 30, 0, True),  # the whole volume
    ("exif", {"path": "/Users/John Doe"}, 64 << 30, 0, True),  # one user's folder (round 22: over 8 minutes)
    ("exif", {"path": "/Documents and Settings/x/"}, 64 << 30, 0, True),
    ("exif", {"path": "/Users/John Doe/Pictures"}, 64 << 30, 0, False),
    ("exif", {}, 1 << 30, 0, False),
    ("prefetch", {}, 64 << 30, 151, True),
    ("prefetch", {}, 64 << 30, 150, False),
    ("prefetch", {}, 1 << 30, 500, False),
    ("prefetch", {"name": "cmd.exe"}, 64 << 30, 500, False),
    ("prefetch", {"path": "/Windows/Prefetch/CMD.EXE-1.pf"}, 64 << 30, 500, False),
])
async def test_wide_exif_and_large_prefetch_need_confirm_cost(call, monkeypatch, kind, options, size, pf, refused):
    started = _runs(monkeypatch, size, NEW, pf)
    if not refused:
        out = await call("cdexp_run_analysis", disk="meta", volume="0", kind=kind, options=options)
        assert len(started) == 1
        if kind == "prefetch" and options:  # narrowed: no cost note
            assert "cost_note" not in out
        return
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind=kind, options=options)
    assert srv.COST_REFUSED[kind].rsplit(" To run it anyway", 1)[0] in str(failed.value) and not started
    assert ("/Pictures" in str(failed.value).split("next_call", 1)[-1]) is (kind == "exif" and "path" in options)
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind=kind, options=options,
                     confirm_cost=cost_token(str(failed.value)))
    assert out["cost_note"] == srv.COST_NOTES[kind] and len(started) == 1 and "confirm_cost" not in started[0]
    assert "name (" in srv.COST_REFUSED["prefetch"] and "one user's folder" in srv.COST_REFUSED["exif"]


async def test_prefetch_count_unknown_never_refuses(call, monkeypatch):
    started = _runs(monkeypatch, 64 << 30, ["prefetch"], 500)  # no find-filters: the count is not known
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch")
    assert len(started) == 1 and out["cost_note"] == srv.COST_NOTES["prefetch"]


async def test_exif_progress_and_cancel_are_named():
    # cdexp f0b1ecb makes exif report progress and stop at a cancel: cdexp_cancel_job already asks it to.
    assert "cdexp_cancel_job" in srv.ANALYSIS_HELP["exif"] and "cdexp_cancel_job" in srv.COST_NOTES["exif"]


# -- 4: a CD-ROM target alone is a disc read, not burned ---------------------------------------------------------

@pytest.mark.parametrize("rows, note", [
    ([{"target_path": "D:\\setup.exe", "drive_type": "CD-ROM"}], "cdrom"),
    ([{"target_path": "D:\\setup.exe", "drive_type": "CD-ROM"},
      {"target_path": "C:\\Users\\x\\AppData\\Local\\Microsoft\\Windows\\Burn\\Burn\\a.jpg", "drive_type": "fixed"}],
     "burn"),  # the staging folder wins
    ([{"target_path": "C:\\x", "drive_type": "fixed"}], None),
])
async def test_cd_rom_targets_say_read_and_name_what_shows_a_burn(call, monkeypatch, rows, note):
    _job(monkeypatch, rows, "lnk")
    out = await call("cdexp_job_results", job_id="1-1")
    assert out.get("burn_note") == {"cdrom": srv.BURN_CDROM_NOTE, "burn": srv.BURN_NOTE, None: None}[note]
    finished = await srv._finished(_done("1-9", "lnk"))
    assert finished.get("burn_note") == out.get("burn_note")
    for words in ("read here, not that one was written", "Burn/Burn", "DAT#####.tmp", 'providers ["cdrom"]'):
        assert words in srv.BURN_CDROM_NOTE
    assert "CD-ROM target" not in srv.BURN_NOTE


# -- 5: per-pattern counts ---------------------------------------------------------------------------------------

def test_searcher_counts_each_literal_of_a_list():
    data = b"WordDocument xx Workbook WordDocument w\x00o\x00r\x00k\x00b\x00o\x00o\x00k\x00"
    needles = textutil.needles(["WordDocument", "Workbook"], ["utf-8", "utf-16le"], False, False)
    searcher = textutil.Searcher(needles, 0, 10, count_only=True)
    searcher.feed(data, True)
    assert searcher.counts == {"utf-8": 3, "utf-16le": 1} and searcher.pattern_counts == [2, 2]
    one = textutil.Searcher(textutil.needles("Workbook", ["utf-8"], False, False), 0, 10, count_only=True)
    one.feed(data, True)
    assert one.pattern_counts is None


@pytest.mark.parametrize("seed", range(12))
async def test_search_bytes_counts_by_pattern_chained_are_finditers(monkeypatch, seed):
    """Chained count_only calls over seeded in-memory disks: counts_by_pattern summed is, per literal, re.finditer's
    count of matches its alternation chose that literal for (any encoding), and sums to count."""
    rng = random.Random(seed)
    for _ in range(60):
        disk = bytes(rng.choice(b"aAb\x00 \xc3\xa9\xe9") for _ in range(rng.randint(1, 80)))
        _disk_in_memory(monkeypatch, disk, rng.randint(1, 20))
        kw = dict(pattern=rng.choice([_literals, _cut_literals])(rng), encodings=rng.choice(DRAWN_ENCODINGS),
                  max_matches=1, context=rng.choice([0, 0, 1]),
                  length=rng.choice([None, rng.randint(1, 30)]), align=rng.choice([1, 1, 2, 3]), max_seconds=300)
        total = [0] * len(kw["pattern"])
        start, resume = 0, None
        while start is not None:
            out = await _search_bytes(start=start, resume=resume, count_only=True, **kw)
            assert sum(out["counts_by_pattern"]) == out["count"]
            total = [a + b for a, b in zip(total, out["counts_by_pattern"])]
            start, resume = out["next_start"], out["resume"]
        want = collections.Counter(i for _, _, i in _finditer(disk, **kw))
        assert total == [want.get(i, 0) for i in range(len(kw["pattern"]))], (disk, kw)


async def test_one_literal_has_no_counts_by_pattern(monkeypatch):
    _disk_in_memory(monkeypatch, b"aa ba", 3)
    assert "counts_by_pattern" not in await _search_bytes(pattern="a", count_only=True)
    listed = await _search_bytes(pattern=["a"], count_only=True)
    assert listed["counts_by_pattern"] == [listed["count"]] == [3]


async def test_search_file_counts_by_pattern(call):
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=30)
    out = await call("cdexp_search_file", disk="fat", volume="0", path="/README.TXT", pattern=["hello", "floppy"],
                     count_only=True)
    assert out["counts_by_pattern"] == [1, 1] and out["count"] == 2


# -- 8: search_bytes points at a recovered job it could use ------------------------------------------------------

async def test_search_bytes_names_a_finished_recovery_job_of_that_volume(call, monkeypatch):
    label = "at:1048576"
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    job = (await call("cdexp_run_analysis", disk="hidden", volume=label, kind="fat-orphans", wait_seconds=30))["job"]
    assert job["status"] == "done" and job["result"]["rows"] == 0
    args = {"pattern": "hello from a floppy", "encodings": ["utf-8"], "case_sensitive": True}
    # Round 38, item 6: a job with no rows places nothing, and is not named.
    assert "recovered_job" not in await call("cdexp_search_bytes", disk="hidden", volume=label, **args)
    real = srv._recovered_job

    async def with_rows(*a, **k):  # the same job, as if it had found files
        return {**await real(*a, **k), "rows": 3}

    monkeypatch.setattr(srv, "_recovered_job", with_rows)
    on_volume = await call("cdexp_search_bytes", disk="hidden", volume=label, **args)
    assert on_volume["matches"][0]["offset"] == HELLO - FAT
    assert on_volume["recovered_job"] == job["id"] and on_volume["recovered_note"] == srv.RECOVERED_HINT_NOTE
    assert (await call("cdexp_search_bytes", disk="hidden", **args))["recovered_job"] == job["id"]  # disk-wide
    given = await call("cdexp_search_bytes", disk="hidden", volume=label, recovered=job["id"], **args)
    assert "recovered_job" not in given and "recovered" in given
    other = await call("cdexp_search_bytes", disk="fat", volume="0", **args)  # another disk: its job is not this one's
    assert other.get("recovered_job") != job["id"]
    nothing = await call("cdexp_search_bytes", disk="hidden", volume=label, pattern="no such text here", encodings=["utf-8"])
    assert "recovered_job" not in nothing
    assert srv._size(on_volume) <= srv.PAGE_BUDGET


async def test_owner_names_a_finished_recovery_job_where_an_offset_has_no_file(call, monkeypatch):
    label = "at:1048576"
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    job = (await call("cdexp_run_analysis", disk="hidden", volume=label, kind="fat-orphans", wait_seconds=30))["job"]
    ask = {"disk": "hidden", "volume": label, "wait_seconds": 60}
    empty = await call("cdexp_owner", offsets=[0], **ask)
    assert not empty["rows"][0].get("path") and "recovered_job" not in empty  # the job has no rows
    real = srv._recovered_job

    async def with_rows(*a, **k):
        return {**await real(*a, **k), "rows": 3}

    monkeypatch.setattr(srv, "_recovered_job", with_rows)
    for offsets in ([0], [HELLO - FAT, 0]):
        out = await call("cdexp_owner", offsets=offsets, **ask)
        assert out["recovered_job"] == job["id"] and out["recovered_note"] == srv.OWNER_RECOVERED_HINT_NOTE
        assert len(out["rows"]) == len(offsets)
    held = await call("cdexp_owner", offsets=[HELLO - FAT], **ask)
    assert held["rows"][0]["path"] and "recovered_job" not in held  # every offset has its file
    given = await call("cdexp_owner", offsets=[0], recovered=job["id"], **ask)
    assert "recovered_job" not in given and "recovered" in given


# -- 9: evtx's order, and check-archive's options -----------------------------------------------------------------

async def test_evtx_out_of_time_order_points_at_sort(call, monkeypatch):
    rows = [{"time_created": "2015-01-05T00:00:00Z", "n": 1}, {"time_created": "2015-01-02T00:00:00Z", "n": 2}]
    _job(monkeypatch, rows, "evtx")
    assert (await call("cdexp_job_results", job_id="1-1"))["evtx_sort_note"] == srv.EVTX_SORT_NOTE
    _job(monkeypatch, rows[::-1], "evtx")
    assert "evtx_sort_note" not in await call("cdexp_job_results", job_id="1-1")
    _job(monkeypatch, rows, "evtx")
    srv._remember_options("1-81", {"sort": "time"})
    assert "evtx_sort_note" not in await srv._finished(_done("1-81", "evtx"))
    srv._remember_options("1-82", {})
    assert (await srv._finished(_done("1-82", "evtx")))["evtx_sort_note"] == srv.EVTX_SORT_NOTE
    assert 'sort: "time"' in srv.EVTX_SORT_NOTE


async def test_check_archive_with_options_names_zipscan(call, monkeypatch):
    # Round 38: cdexp ea9f681 takes path; a cdexp without it (no burns declared, the proxy) is refused, naming zipscan.
    features = await srv._features()

    async def older():
        return [f for f in features if f != srv.CHECK_ARCHIVE_PATH_FEATURE]

    monkeypatch.setattr(srv, "_features", older)
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="check-archive", options={"path": "/x.zip"})
    assert srv.CHECK_ARCHIVE_NO_PATH in str(failed.value) and "kind zipscan with path" in str(failed.value)


# -- 10: the harness's working directories name no case ---------------------------------------------------------

def test_the_harness_runs_each_case_in_a_neutral_folder_and_maps_it(tmp_path):
    root = pathlib.Path(__file__).parent.parent
    script = str(root / "evals/realworld/run.sh")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "CDEXP_MCP_CDEXP": str(tmp_path / "no-cdexp")}
    # cdexp is missing, so setup fails at its first `cdexp add`: after the map is written and the first folder made.
    posix_shell_only()
    run = subprocess.run(["sh", script, str(tmp_path / "out")], capture_output=True, text=True,
                         env={**env, "CASES": "data-leakage-pc hacking-case"})
    assert run.returncode != 0
    out = tmp_path / "out"
    assert (out / "cases.tsv").read_text() == "case6\tdata-leakage-pc\ncase1\thacking-case\n"
    assert {p.name for p in out.iterdir() if p.is_dir()} <= {"case1", "case6"}
    text = (root / "evals/realworld/run.sh").read_text()
    assert '(cd "$dir" && claude -p' in text and 'cd "$OUT/$task"' not in text
    bad = subprocess.run(["sh", script, str(tmp_path / "out2")], capture_output=True, text=True,
                         env={**env, "CASES": "no-such-case"})
    assert bad.returncode == 2 and "unknown case: no-such-case" in bad.stderr


# -- 11: cdexp 0fac667: doc-meta recovered -------------------------------------------------------------------------

async def test_doc_meta_recovered_is_a_boolean_gated_by_its_feature(call, monkeypatch):
    started = _runs(monkeypatch, 1 << 30, ["doc-meta", srv.DOC_META_RECOVERED_FEATURE])
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta", options={"recovered": True})
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta", options={"recovered": False})
    assert started == [{"recovered": True}, {"recovered": False}]
    with pytest.raises(ToolFailed, match=r"doc-meta recovered: true or false \(here a boolean, not a job ID.*given a "
                                         r"string"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta", options={"recovered": "1-3"})
    _runs(monkeypatch, 1 << 30, ["doc-meta"])
    with pytest.raises(ToolFailed, match="no doc-meta-recovered support.*0fac667"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta", options={"recovered": True})
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta", options={"recovered": False})  # no ask
    help_ = srv.ANALYSIS_HELP["doc-meta"]
    assert "recovered (doc-meta-recovered" in help_ and "a boolean, unlike the job ID" in help_


@pytest.mark.parametrize("fs_type, noted", [("ext4", True), ("fat", False), (None, False)])
async def test_doc_meta_recovered_on_ext_carries_a_cost_note(call, monkeypatch, fs_type, noted):
    async def post(*segments, body=None):
        return {"job": {"id": "991", "kind": "analysis", "status": "running", "analysis": "doc-meta"}}

    async def get(*segments, params=None):
        if segments == ("disks", "meta"):
            return {"volumes": [{"label": "0", "size": 1 << 30, "fs_type": fs_type}]}, {}
        return {"features": ["doc-meta", srv.DOC_META_RECOVERED_FEATURE]}, {}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta", options={"recovered": True})
    assert out.get("cost_note") == (srv.DOC_META_EXT_COST_NOTE if noted else None)
    assert "cost_note" not in await call("cdexp_run_analysis", disk="meta", volume="0", kind="doc-meta")


@pytest.mark.parametrize("options, declared, note", [
    ({"path": "/x", "by_content": True}, True, "first+by_content"),
    ({"path": "/x", "by_content": True}, False, "by_content"),
    ({"path": "/x"}, True, "first+empty"),
    ({}, True, "first"),
    ({}, False, None),
    ({"recovered": True}, True, None),
    ({"path": "/x", "recovered": True}, True, "empty"),
    ({"path": "/x"}, "ntfs", "empty"),  # review: no recovery to run there, deleted files are indexed
    ({}, "apfs", None), ({}, "unknown", None), ({}, "udf", "first"), ({}, "exfat", "first"),
])
async def test_empty_doc_meta_points_at_recovered_first_where_cdexp_has_it(monkeypatch, options, declared, note):
    fs_type = declared if isinstance(declared, str) else "fat"
    declared = bool(declared)
    _job(monkeypatch, [], "doc-meta")
    results = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "d"):
            return {"volumes": [{"label": "0", "fs_type": None if fs_type == "unknown" else fs_type}]}, {}
        return await results(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)

    async def features():
        return [srv.DOC_META_RECOVERED_FEATURE, srv.DOC_META_BY_CONTENT_FEATURE] if declared else ["doc-meta"]

    monkeypatch.setattr(srv, "_features", features)
    srv._remember_options("1-91", options)
    out = await srv._finished({**_done("1-91", "doc-meta"), "disk": "d", "volume": "0"})
    first = srv.DOC_META_RECOVERED_FIRST
    want = {"first+by_content": first + srv.DOC_META_BY_CONTENT_EMPTY_NOTE,
            "by_content": srv.DOC_META_BY_CONTENT_EMPTY_NOTE, "first+empty": first + srv.DOC_META_EMPTY_NOTE,
            "first": first.strip(), "empty": srv.DOC_META_EMPTY_NOTE, None: None}[note]
    assert out.get("doc_meta_note") == want
    if note and note.startswith("first+"):  # recovered: true before the hand routes
        assert want.index("recovered: true") < want.index("cdexp_file_types") < len(want)


# -- review of round 22 ---------------------------------------------------------------------------------------------

async def test_a_longer_literal_cut_at_the_reads_end_is_not_overtaken(monkeypatch):
    # ["a", "bab"] over b"xxbab" chained with length 1: the read of call 1 stopped at "xxba", and a final feed there
    # took a@3, so bab@2 (finditer's only match) was skipped. The stream ending where the read was asked to is no end.
    disk = b"xxbab"
    _disk_in_memory(monkeypatch, disk, 64)
    kw = dict(pattern=["a", "bab"], encodings=["utf-8"], context=0, case_sensitive=True, length=1, max_matches=50)
    assert await _chain(len(disk), **kw) == [(2, "utf-8", 1)] == _finditer(disk, **kw)
    counts, start, resume = [0, 0], 0, None
    while start is not None:
        out = await _search_bytes(start=start, resume=resume, count_only=True, **kw)
        counts = [a + b for a, b in zip(counts, out["counts_by_pattern"])]
        start, resume = out["next_start"], out["resume"]
    assert counts == [0, 1]


@pytest.mark.parametrize("seed", range(8))
async def test_cut_literals_chained_report_finditers_matches(monkeypatch, seed):
    """Seeded: short literals before longer ones holding them, small lengths and contexts, so the read often stops
    inside the longer one; every match once, as re.finditer over the alternation (with case and align drawn)."""
    rng = random.Random(1000 + seed)
    for _ in range(40):
        disk = bytes(rng.choice(b"ab\x00x") for _ in range(rng.randint(1, 30)))
        _disk_in_memory(monkeypatch, disk, rng.randint(1, 16))
        kw = dict(pattern=_cut_literals(rng), encodings=rng.choice([["utf-8"], None, ["latin-1"]]),
                  max_matches=rng.randint(1, 4), context=rng.choice([0, 0, 1, 2]), length=rng.randint(1, 6),
                  align=rng.choice([1, 1, 2]))
        assert await _chain(len(disk), **kw) == _finditer(disk, **kw), (disk, kw)


@pytest.mark.parametrize("key, value, kept", [
    ("ref", "123456789012345678901234", True), ("data_runs", "4096+512;" * 10, True), ("sha256", "ab" * 32, True),
    ("first_offset", "1" * 30, True), ("target_path", "C:/" + "x" * 40, True), ("note", "9" * 40, True),
    ("note", "deadbeef" * 5, True), ("url", "data:" + "A" * 40, False), ("subject", "words " * 10, False),  # round 26: a note is never cut
])
async def test_max_cell_chars_never_cuts_identifiers(call, monkeypatch, key, value, kept):
    _job(monkeypatch, [{"n": 1, key: value}], "mail")
    out = await call("cdexp_job_results", job_id="1-1", max_cell_chars=16)
    assert (out["rows"][0][key] == value) == kept and out["cells_cut"] == (0 if kept else 1)


@pytest.mark.parametrize("where, matched", [
    ({"ok": True}, [0]), ({"ok": {"eq": False}}, [1]), ({"ok": {"in": [True]}}, [0]),
    ({"ok": {"contains": True}}, [0, 5]), ({"ok": {"not_in": [True]}}, [1, 2, 3, 4, 5]),
    ({"ok": {"eq": "true"}}, [0, 2, 3]),  # text eq still compares as text, ignoring case
])
async def test_true_and_false_match_only_json_booleans(call, monkeypatch, where, matched):
    rows = [{"n": 0, "ok": True}, {"n": 1, "ok": False}, {"n": 2, "ok": "TRUE"}, {"n": 3, "ok": "true"},
            {"n": 4, "ok": "False"}, {"n": 5, "ok": [True, "x"]}]
    _job(monkeypatch, rows, "evtx")
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert [r["n"] for r in out["rows"]] == matched
