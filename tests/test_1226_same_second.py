"""where: eq with a time to the second does not match a time in that second with a fraction, and says so."""

import pytest
from test_1227_round import _where

import clouddiskexplorer_mcp.server as srv

T = "2026-01-02T10:15:33Z"
ROWS = [{"at": "2026-01-02T10:15:33.1234567Z", "n": 1}, {"at": "2026-01-02T10:15:33.5Z", "n": 2},
        {"at": "2026-01-02T10:15:34.1Z", "n": 3}, {"at": None, "n": 4}, {"at": 5, "n": 5}]
KEYS = {"where_same_second", "where_same_second_note"}


@pytest.mark.parametrize("test", [{"eq": T}, {"in": [T]}, {"in": ["2020-01-01T00:00:00Z", T]}])
@pytest.mark.parametrize("more", [{}, {"count_only": True}])
async def test_cells_in_that_second_are_counted_and_not_called_absent(call, monkeypatch, test, more):
    out = await _where(call, monkeypatch, ROWS, {"at": test}, **more)
    assert out["matched"] == 0 and out["where_same_second"] == {"at": 2}
    assert out["where_same_second_note"] == srv.WHERE_SECONDS_NOTE and "where_absent_columns" not in out


async def test_the_test_it_names_finds_them(call, monkeypatch):
    out = await _where(call, monkeypatch, ROWS, {"at": {"gte": T, "lte": T}})
    assert [r["n"] for r in out["rows"]] == [1, 2] and not KEYS & set(out)


async def test_also_beside_a_row_that_matched(call, monkeypatch):
    out = await _where(call, monkeypatch, [{"at": T, "n": 0}, *ROWS], {"at": {"eq": T}})
    assert out["matched"] == 1 and out["where_same_second"] == {"at": 2}


@pytest.mark.parametrize("rows, test", [
    (ROWS, {"eq": "2026-01-02T10:15:33.5Z"}), (ROWS, {"eq": "2026-01-02T10:15:33"}), (ROWS, {"eq": "2026-01-02T10:15:35Z"}),
    (ROWS, {"gte": T}), (ROWS, {"in": [5, "x"]}), ([{"at": T}], {"eq": T}),
    ([{"at": T[:19] + ", about. so"}, {"at": T[:19] + "+02:00"}], {"eq": T})])
async def test_nothing_is_said_otherwise(call, monkeypatch, rows, test):
    assert not KEYS & set(await _where(call, monkeypatch, rows, {"at": test}))


async def test_another_time_is_still_absent(call, monkeypatch):
    out = await _where(call, monkeypatch, ROWS, {"at": {"eq": "2026-01-02T10:15:35Z"}})
    assert out["where_absent_columns"] == ["at"]
