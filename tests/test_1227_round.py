"""Fixes from the evaluation round on mcp-stable-20261224d: a where that tests a column of words for true or false."""

from __future__ import annotations

import pytest
from test_r1112 import _job

import clouddiskexplorer_mcp.server as srv

WORDS = [{"kept": "live", "n": 1}, {"kept": "missing", "n": 2}, {"kept": "live", "n": 3}, {"kept": None, "n": 4}]


async def _where(call, monkeypatch, rows, where, **more):
    _job(monkeypatch, rows, "search-index", ["search-index"])
    return await call("cdexp_job_results", job_id="1-1", where=where, **more)


@pytest.mark.parametrize("values", [[True], [False], [True, False]])
@pytest.mark.parametrize("more", [{}, {"count_only": True}])
async def test_not_in_true_on_a_column_of_words_says_that_it_left_nothing_out(call, monkeypatch, values, more):
    out = await _where(call, monkeypatch, WORDS, {"kept": {"not_in": values}}, **more)
    assert out["matched"] == 3 and out["dropped_null"] == {"kept": 1}
    assert out["where_bool_not_columns"] == ["kept"] and out["where_bool_not_note"] == srv.WHERE_BOOL_NOT_NOTE
    assert out["where_values_seen"] == {"_untrusted": srv.UNTRUSTED, "kept": ["live", "missing"]}
    assert out["where_values_seen_note"] == srv.WHERE_VALUES_SEEN_NOTE and "where_bool_columns" not in out


@pytest.mark.parametrize("rows, where", [
    ([{"kept": True}, {"kept": "live"}], {"kept": {"not_in": [True]}}),  # true and false are there
    ([{"kept": "live"}, {"kept": False}], {"kept": {"not_in": [True]}}),
    ([{"kept": None}], {"kept": {"not_in": [True]}}),  # nothing to judge by
    (WORDS, {"kept": {"not_in": ["live"]}}),
    (WORDS, {"kept": {"not_in": [True, "live"]}}),  # the text did leave rows out
    (WORDS, {"n": {"gte": 2}})])
async def test_no_word_where_the_test_could_work(call, monkeypatch, rows, where):
    out = await _where(call, monkeypatch, rows, where)
    assert not {"where_bool_not_columns", "where_bool_not_note", "where_values_seen"} & set(out)


@pytest.mark.parametrize("where", [{"kept": True}, {"kept": {"eq": False}}, {"kept": {"in": [True]}}, {"kept": {"in": [False, True]}}])
async def test_true_that_matched_nothing_gives_the_words_there(call, monkeypatch, where):
    out = await _where(call, monkeypatch, WORDS, where)
    assert out["matched"] == 0 and out["where_bool_columns"] == ["kept"] and out["where_bool_note"] == srv.WHERE_BOOL_NOTE
    assert out["where_values_seen"]["kept"] == ["live", "missing"] and "where_bool_not_columns" not in out


async def test_a_text_among_the_values_is_no_test_of_true_alone(call, monkeypatch):
    out = await _where(call, monkeypatch, WORDS, {"kept": {"in": [True, "gone"]}})
    assert out["matched"] == 0 and "where_bool_columns" not in out and out["where_absent_columns"] == ["kept"]


async def test_many_words_are_not_listed_and_numbers_are_not_words(call, monkeypatch):
    many = [{"kept": f"w{i:02}"} for i in range(srv.VALUES_SEEN_MAX + 1)]
    out = await _where(call, monkeypatch, many, {"kept": {"not_in": [True]}})
    assert out["where_bool_not_columns"] == ["kept"] and "where_values_seen" not in out
    out = await _where(call, monkeypatch, [{"kept": 1}, {"kept": 0}], {"kept": {"not_in": [True]}})
    assert out["matched"] == 2 and out["where_bool_not_columns"] == ["kept"] and "where_values_seen" not in out
