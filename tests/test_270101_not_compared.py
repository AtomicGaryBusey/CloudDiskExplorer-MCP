"""cdexp's feature launched-not-compared (c003751d): a program that only a jump list shows is not "ran, and not installed"."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv

OLD, NEW = srv.RAN_JUMP_LISTS_NOTE, srv.RAN_NOT_COMPARED_NOTE
READ = {"programs_not_read": [], "programs_accounts_left_out": False}


@pytest.mark.parametrize("summary, note, flagged", [
    ({**READ, "ran_not_installed": ["a", "b"], "jump_list_programs": 3}, OLD, 2),
    ({**READ, "ran_not_installed": ["a"], "jump_list_programs": 0}, None, None), ({**READ, "ran_not_installed": ["a"]}, None, None),
    ({**READ, "ran_not_installed": [], "jump_list_programs": 3}, None, None), ({"jump_list_programs": 3}, None, None),
    ({**READ, "ran_not_installed": ["a"], "ran_not_compared": [], "jump_list_programs": 3}, None, None),
    ({**READ, "ran_not_installed": ["a"], "ran_not_compared": ["c"], "jump_list_programs": 3}, NEW, None),
    ({**READ, "ran_not_installed": [], "ran_not_compared": None, "jump_list_programs": 3}, NEW, None)])
async def test_the_job_its_pages_and_the_flag_say_it(call, monkeypatch, summary, note, flagged):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    _job(monkeypatch, [], "launched", [], summary=summary)
    _generation(monkeypatch)
    for answer in (await srv._finished(_done("launched")), await call("cdexp_job_results", job_id="1-1")):
        assert answer.get("ran_not_compared_note") == note
    assert srv._summary_flags("launched", summary) == ([{"flag": "not_installed_unsure", "count": flagged}] if flagged else [])
    assert "ran_not_compared_note" in srv.ROW_COUNTS_TOP and "ran_not_compared_note" in srv.FLAG_NOTES["not_installed_unsure"]
    assert srv._ran_not_installed("execution", summary) == {}


def test_the_help_says_what_an_older_cdexp_gives_wrong():
    assert "compared with nothing" in srv.ANALYSIS_HELP["launched"]
    assert "a time that is not when the subscription was made" in srv.ANALYSIS_HELP["persistence"] and "StartOverride" in srv.ANALYSIS_HELP["persistence"]
