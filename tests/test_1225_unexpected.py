"""cdexp bc5b1ed7 (search-errors-unexpected): the files that a grep or yara job left before their end lead what is said of it."""

from __future__ import annotations

import pytest
from test_1224_source_failures import _done
from test_r1112 import _job

import clouddiskexplorer_mcp.server as srv

SAID = {"errors_unexpected": 2, "errors_unexpected_note": srv.ERRORS_UNEXPECTED_NOTE}
ROWS = [{"path": f"/{n}"} for n in range(3)]


@pytest.mark.parametrize("kind", ["grep", "yara"])
async def test_the_job_its_pages_and_its_flag_say_it(call, monkeypatch, kind):
    _job(monkeypatch, ROWS, kind, [], summary={"notes": ["n"], "errors_unexpected": 2})
    done = await srv._finished(_done(kind))
    assert list(done)[:2] == list(SAID) and {k: done[k] for k in SAID} == SAID
    for offset in (0, 1):
        page = await call("cdexp_job_results", job_id="1-1", offset=offset, limit=1)
        assert page["errors_unexpected"] == 2  # on each page; its note once a job
        assert page.get("errors_unexpected_note") == srv.ERRORS_UNEXPECTED_NOTE or "errors_unexpected_note" in page["notes_given_on_job"]
        assert list(page).index("errors_unexpected") < list(page).index("rows")
    assert {"flag": "errors_unexpected", "count": 2} in srv._flag_checked["1-1"]
    assert srv.FLAG_NOTES["errors_unexpected"] == srv.ERRORS_UNEXPECTED_NOTE


async def test_no_match_at_all_says_it_too(call, monkeypatch):
    _job(monkeypatch, [], "grep", [], summary={"notes": ["n"], "errors_unexpected": 2})
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["errors_unexpected"] == 2 and page["rows"] == []


@pytest.mark.parametrize("value", [None, 0, True, "2 files", -1])
async def test_nothing_is_said_without_a_count(call, monkeypatch, value):
    _job(monkeypatch, ROWS, "grep", [], summary={"notes": ["n"], **({} if value is None else {"errors_unexpected": value})})
    assert "errors_unexpected_note" not in await srv._finished(_done("grep"))
    assert "errors_unexpected_note" not in await call("cdexp_job_results", job_id="1-1")
    assert not any(f["flag"] == "errors_unexpected" for f in srv._flag_checked.get("1-1", []))


def test_it_leads_where_a_result_is_ordered():
    assert set(SAID) <= set(srv.READ_FAILURES_TOP)
