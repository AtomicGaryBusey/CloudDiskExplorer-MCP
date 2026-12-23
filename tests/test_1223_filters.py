"""How cdexp_job_results' where tests match (the 2026-12-23 hunt): times with fractions, hash-like texts, backslashes in
JSON cells, Unicode forms, mail's store numbers and joined columns."""
from __future__ import annotations

import json

import pytest

import clouddiskexplorer_mcp.server as srv


def _kept(cells, test):
    tests = srv._where_tests({"c": test})
    found = srv._Matched(0, len(cells), srv.time.monotonic() + 20, tests)
    rows = [{"c": c, "n": i} for i, c in enumerate(cells)]
    try:
        assert found.feed(rows, tests) == len(rows)
    finally:
        srv._close_matcher(found)
    return [r["n"] for r in found.kept]


# -- item 1: a time bound without a fraction ----------------------------------------------------------------------------

TIMES = ["2015-03-25T10:15:32.9999999Z", "2015-03-25T10:15:33Z", "2015-03-25T10:15:33.1234567Z",
         "2015-03-25T10:15:33.5Z", "2015-03-25T10:15:34Z", "2015-03-26T00:00:00.5000000Z", None]


@pytest.mark.parametrize("test, kept", [
    ({"gte": "2015-03-25T10:15:33Z", "lt": "2015-03-26T00:00:00Z"}, [1, 2, 3, 4]),
    ({"gte": "2015-03-25T10:15:33Z", "lte": "2015-03-25T10:15:33Z"}, [1, 2, 3]),  # the whole second
    ({"gt": "2015-03-25T10:15:33Z"}, [2, 3, 4, 5]),
    ({"gt": "2015-03-25T10:15:33Z", "lte": "2015-03-25T10:15:33Z"}, [2, 3]),
    ({"lt": "2015-03-25T10:15:33Z"}, [0]),
    ({"lte": "2015-03-25T10:15:33.123456700Z"}, [0, 1, 2]),  # a fraction given: that instant, however long it is written
    ({"gte": "2015-03-25T10:15:33.12345670Z", "lt": "2015-03-25T10:15:33.50Z"}, [2]),
    ({"gte": "2015-03-26"}, [5]),  # a date alone stays text
    ({"lte": "2015-03-25T10:15:33"}, [0]),  # another form: text
])
def test_full_utc_times_order_by_instant(test, kept):
    assert _kept(TIMES, test) == kept


def test_a_cell_in_another_form_is_compared_as_text():
    assert _kept(["2015-03-25T10:15:33+00:00", "2015-03-25T10:15:33Z"], {"gte": "2015-03-25T10:15:33Z"}) == [1]


def test_distincts_first_and_last_times_are_by_instant():
    found = srv._Matched(0, 9, float("inf"), distinct="c")
    for when in ("2021-01-01T00:00:01.5Z", "2021-01-01T00:00:01Z", "2021-01-01T00:00:01.25Z"):
        found._tally({"c": "a", "time": when})
    value = found.distinct_values(0, 9)["values"][0]
    assert (value["first_time"], value["last_time"]) == ("2021-01-01T00:00:01Z", "2021-01-01T00:00:01.5Z")


def test_the_range_seen_is_by_instant():
    tests = srv._where_tests({"c": {"gte": "2022-01-01T00:00:00Z"}})
    found = srv._Matched(0, 9, float("inf"), tests)
    found.feed([{"c": "2021-01-01T00:00:01.5Z"}, {"c": "2021-01-01T00:00:01Z"}], tests)
    seen = found.report()["where_range_seen"]["c"]
    assert seen == {"least": "2021-01-01T00:00:01Z", "most": "2021-01-01T00:00:01.5Z"}


# -- item 2: hash-like texts and versions are texts -----------------------------------------------------------------------

@pytest.mark.parametrize("cells, test, kept", [
    (["52E41234", "61E41777"], {"eq": "52E41234"}, [0]),
    (["52E41234", "61E41777"], {"eq": "52e41234"}, [0]),
    (["0E123456", "0E999999"], {"in": ["0E123456"]}, [0]),
    (["52E41234", "61E41777"], {"not_in": ["52E41234"]}, [1]),
    (["0E123456", 0], {"eq": 0}, [1]),  # nor against a number
    (["1.10", "1.1"], {"eq": "1.1"}, [1]),
    (["0012", "12", 12], {"eq": "12"}, [1, 2]),
    (["0012", "12", 12], {"eq": 12}, [1, 2]),
    ([9007199254740993, "9007199254740993", "9007199254740992"], {"eq": 9007199254740993}, [0, 1]),
    ([9007199254740993, "9007199254740993", "9007199254740992"], {"eq": "9007199254740993"}, [0, 1]),
    ([1.5, "1.5"], {"eq": "1.5"}, [0, 1]),
    ([1.5], {"eq": "1.50"}, [0]), (["1.50"], {"eq": 1.5}, [0]),  # a number and a text: as numbers
    ([["52E41234"], ["61E41777"]], {"contains": "52E41234"}, [0]),
    (["52E41234", "61E41777"], {"gt": "52E41234"}, [1]),  # as text, not two infinities
    (["9", "10", 11], {"gte": "10"}, [1, 2]),  # decimal texts still order as numbers
])
def test_two_texts_are_equal_only_as_text(cells, test, kept):
    assert _kept(cells, test) == kept
