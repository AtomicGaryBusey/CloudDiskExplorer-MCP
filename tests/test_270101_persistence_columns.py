"""persistence on Windows: the columns that only macOS fills are left out of a page unless asked for (28% of a real list's bytes)."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv

ALL = ["kind", "program", *srv.PERSISTENCE_MACOS_COLUMNS, "created", "registry_key", "target_state"]
ROW = {**dict.fromkeys(ALL), "kind": "service", "program": "a.exe", "registry_key": "K"}


async def _page(call, monkeypatch, rows, summary, **asked):
    from test_r1104 import _generation, _job
    _job(monkeypatch, rows, "persistence", [], summary=summary)
    _generation(monkeypatch)
    return await call("cdexp_job_results", job_id="1-1", **asked)


async def test_a_windows_page_leaves_them_out_and_says_so(call, monkeypatch):
    page = await _page(call, monkeypatch, [ROW, ROW], {"system": "windows"})
    kept = ["kind", "program", "created", "registry_key", "target_state"]  # a null that Windows can fill stays
    assert page["columns_default"] == kept and [list(r) for r in page["rows"]] == [kept, kept]
    assert [c["key"] for c in page["columns"]] == kept and page["columns_note"] == srv.PERSISTENCE_COLUMNS_NOTE


async def test_one_that_holds_a_value_is_given(call, monkeypatch):
    page = await _page(call, monkeypatch, [ROW, {**ROW, "developer": "someone"}], {"system": "windows"})
    assert [r["developer"] for r in page["rows"]] == [None, "someone"] and "team_id" not in page["rows"][0]
    full = {**ROW, **dict.fromkeys(srv.PERSISTENCE_MACOS_COLUMNS, False)}  # false is a value too
    page = await _page(call, monkeypatch, [full], {"system": "windows"})
    assert list(page["rows"][0]) == ALL and "columns_default" not in page


@pytest.mark.parametrize("summary", [{"system": "macos"}, {"system": "windows and macos"}, {"system": "linux"}, {}])
async def test_every_other_volume_keeps_all(call, monkeypatch, summary):
    page = await _page(call, monkeypatch, [ROW], summary)
    assert list(page["rows"][0]) == ALL and "columns_default" not in page and "columns_note" not in page


async def test_a_page_with_no_row_says_nothing_of_its_columns(call, monkeypatch):
    page = await _page(call, monkeypatch, [ROW], {"system": "windows"}, where={"kind": "driver"})
    assert page["rows"] == [] and "columns_note" not in page and "columns_default" not in page


async def test_columns_asked_for_are_given(call, monkeypatch):
    page = await _page(call, monkeypatch, [ROW], {"system": "windows"}, columns=["kind", "team_id"])
    assert page["rows"] == [{"kind": "service", "team_id": None}] and "columns_default" not in page


def test_no_other_kind_is_touched():
    page = {"analysis": "tasks", "summary": {"system": "windows"}, "columns": [{"key": k} for k in ALL]}
    assert srv._persistence_columns(page, [ROW]) == [] and srv._persistence_columns({**page, "analysis": "persistence", "summary": None}, [ROW]) == []
    assert all(k in srv.PERSISTENCE_COLUMNS_NOTE or k.startswith("btm_") for k in srv.PERSISTENCE_MACOS_COLUMNS)
