"""cdexp's batch 29c45212..a0f3432f, the clock and the hashed diff's estimate (features clock-after-correction,
clock-estimate-bounds, registry-clock-corrected and diff-hash-estimate)."""

import pytest

import conftest
from clouddiskexplorer_mcp import server as srv

T = "2021-05-01T10:00:00Z"
E = "2021-05-01T08:00:02Z"


def _row(verdict, **more):
    return {"time": T, "utc": T, "verdict": verdict, "corrected": None, "note": "a note", **more}


def _checked(*rows):
    return srv._checked_times({"checked_times": list(rows)})


# -- check_times: after_correction, and estimated ----------------------------------------------------------------------

def test_a_time_after_a_correction_keeps_its_verdict():
    out = _checked(_row("after_correction", estimated=None))
    assert out["checked_times"] == [{"time": T, "utc": T, "verdict": "after_correction", "corrected": None, "note": "a note"}]
    note = out["checked_times_note"]
    assert "after_correction: written after a logged change set the clock" in note and "the log does not show" in note
    assert '"after_correction"' in conftest.cdexp_ops_text()


def test_a_verdict_this_server_does_not_know_is_not_checked_and_the_note_covers_it():
    out = _checked(_row("something_new", estimated=E))
    assert out["checked_times"][0]["verdict"] == "not_checked" and "estimated" not in out["checked_times"][0]
    assert "gave an answer this server does not know" in out["checked_times_note"]


@pytest.mark.parametrize("verdict, shown", [("estimated", True), ("measured", True), ("after_correction", False),
                                            ("corrected", False)])
def test_an_estimated_time_is_given_only_with_a_verdict_that_offers_one(verdict, shown):
    row = _checked(_row(verdict, estimated=E))["checked_times"][0]
    assert row.get("estimated") == (E if shown else None) and ("estimated" in row) is shown
    assert row["corrected"] is None


@pytest.mark.parametrize("row, warned", [(_row("estimated"), True), (_row("estimated", estimated=E), False),
                                         (_row("measured"), False), (_row("not_known"), False)])
def test_an_older_cdexps_estimate_comes_with_its_limit(row, warned):
    out = _checked(row)
    assert (srv.ESTIMATE_UNBOUNDED_NOTE in out["checked_times_note"]) is warned
    assert ("estimated" in out["checked_times"][0]) is ("estimated" in row)


def test_one_older_estimate_among_several_times_is_warned_of():
    assert srv.ESTIMATE_UNBOUNDED_NOTE in _checked(_row("estimated"), _row("not_known"))["checked_times_note"]


def test_cdexps_text_of_a_time_is_scrubbed(monkeypatch):
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("secret", "[hidden]"))
    row = _checked(_row("estimated", estimated="secret", note="a secret note"))["checked_times"][0]
    assert row["estimated"] == "[hidden]" and row["note"] == "a [hidden] note"


def test_the_help_says_what_changed_with_the_bounds():
    text = srv.ANALYSIS_HELP["clock-changes"]
    for word in ("clock-after-correction", "after_correction", "clock-estimate-bounds", "most_fast_seconds", "set_clock_read"):
        assert word in text
        assert word in conftest.cdexp_ops_text() or word.startswith("clock-")
    assert "not corrected, estimated TIME" in srv.ANALYSIS_HELP["timeline"]
