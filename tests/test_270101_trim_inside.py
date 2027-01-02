"""A long list that nobody named for the trim: it is cut, and the rest of its finding stays (2027-01-01)."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv

BUDGET = 20_000


def _trim(finding, keys=("users",)):
    data = {"found": [finding]}
    srv._trim_lists(data, keys, BUDGET, {"linux": "too large"})
    assert srv._size(data) <= BUDGET
    return data, data["found"][0]


@pytest.mark.parametrize("where", ["own", "object", "item"])
def test_the_rest_of_the_finding_stays(where):
    long = [{"n": n, "text": "x" * 80} for n in range(2000)]
    finding = {"system": "linux", "users": [{"name": "ann"}, {"name": "eve"}]}
    finding |= {"own": {"log": long}, "object": {"logs": {"log": long}}, "item": {"logs": [{"log": long}]}}[where]
    data, kept = _trim(finding)
    assert kept["users"] == [{"name": "ann"}, {"name": "eve"}] and "oversized" not in kept and data["trimmed_inside"] == srv.TRIM_NOTES["inner"]
    holder = {"own": kept, "object": kept.get("logs"), "item": (kept.get("logs") or [None])[0] if where == "item" else None}[where]
    assert holder["log_total"] == 2000 and holder["log"] == long[:len(holder["log"])] and srv._size(data) > BUDGET - srv.TRIM_REFILL_ROOM - 300  # given back as far as they fit


def test_short_lists_are_not_cut_for_a_long_text():
    data, kept = _trim({"system": "linux", "text": "x" * 90_000, "small": [1, 2, 3]})
    assert kept["small"] == [1, 2, 3] and "trimmed_inside" not in data and kept["text"].endswith(srv.TRIM_CUT)


def test_the_note_stays_whole_where_text_is_cut_too():
    data, kept = _trim({"system": "linux", "log": list(range(9000)), **{f"k{n}": "y" * 400 for n in range(60)}})
    assert data["trimmed_inside"] == srv.TRIM_NOTES["inner"] and "text_cut" in data and kept["k0"].endswith(srv.TRIM_CUT)


def test_this_servers_own_words_stay_whole():
    data = {"log_only_note": "n" * 300, "account_logs_cut": "c" * 300, "other": "o" * 300, "found": [{f"k{n}": "y" * 400 for n in range(60)}]}
    srv._trim_lists(data, (), BUDGET)
    assert data["log_only_note"] == "n" * 300 and data["account_logs_cut"] == "c" * 300 and data["other"].endswith(srv.TRIM_CUT)


def test_what_fits_is_left_alone():
    finding = {"system": "linux", "logs": {"log": ["x" * 50] * 100}}
    assert _trim(dict(finding)) == ({"found": [finding]}, finding)


def test_a_finding_that_nothing_can_make_fit_still_says_so():
    data, kept = _trim({"system": "linux", **{f"k{n}": "y" * 60 for n in range(900)}})
    assert kept == {"system": "linux", "oversized": "too large"} and "trimmed_inside" not in data
