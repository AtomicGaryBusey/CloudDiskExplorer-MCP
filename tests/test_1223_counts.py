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
