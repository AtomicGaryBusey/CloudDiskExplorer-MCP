"""Round r1203's server fixes (scores/r1203/score-r1203.md, section 4a, in the eval data)."""

from __future__ import annotations

import pytest
from test_round26 import _job
from test_round27 import FsVolume

import clouddiskexplorer_mcp.server as srv

DRIVE = [{"source": "snapshot.db", "event": "cloud entry", "name": "a.doc", "doc_id": "d1", "checksum": "c" * 32,
          "shared": 1},
         {"source": "snapshot.db", "event": "cloud entry", "name": "b.doc", "doc_id": "d2", "checksum": None,
          "shared": 0},
         {"source": "sync_log.log", "event": "sync", "name": "c", "doc_id": "d9", "checksum": "x", "shared": 1}]


# -- 3: the shadow copy's Drive checksum ------------------------------------------------------------------------------

@pytest.mark.parametrize("volume, read_with", [("2@vss1", True), ("2", False)])
async def test_a_drive_page_that_leaves_out_the_checksum_says_so(call, monkeypatch, volume, read_with):
    _job(monkeypatch, DRIVE, "google-drive", ["google-drive"], FsVolume("ntfs"), place=("pc", volume))
    out = await call("cdexp_job_results", job_id="1-1", columns=["source", "name", "event"])
    # cloud entries only (the sync log row's values are not counted), and a shared of 0 is no data
    assert out["substance_left_out"] == {"checksum": 1, "doc_id": 2, "shared": 1}
    assert ("read_with" in out) == read_with
    if read_with:
        assert out["read_with"]["why"] == srv.DRIVE_CHECKSUM_WHY and out["read_with"]["arguments"]["job_id"] == "1-1"


async def test_a_drive_page_showing_the_checksum_says_nothing(call, monkeypatch):
    _job(monkeypatch, DRIVE, "google-drive", ["google-drive"], FsVolume("ntfs"), place=("pc", "2@vss1"))
    out = await call("cdexp_job_results", job_id="1-1", columns=["name", "checksum", "doc_id", "shared"])
    assert "substance_left_out" not in out and "read_with" not in out


@pytest.mark.parametrize("value, empty", [(None, True), ("", True), ("0", True), (0, True), (False, True), ([], True),
                                          ({}, True), (1, False), (True, False), ("abc", False), (0.5, False)])
def test_what_counts_as_no_data(value, empty):
    assert srv._substance_empty(value) is empty


# -- 5: repeated searches point at search_once -----------------------------------------------------------------------

SEARCHES = [{"kind": "search", "time": "t", "search_terms": "qzxv kwyj"},
            {"kind": "search", "time": "t", "search_terms": "QZXV Kwyj"},
            {"kind": "visit", "time": "t", "search_terms": None},
            {"kind": "search", "time": "t", "search_terms": "ftk"}]


def _browser(monkeypatch, options, features=("browser-history", srv.SEARCH_ONCE_FEATURE)):
    _job(monkeypatch, SEARCHES, "browser-history", list(features), FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "browser-history", options)


async def test_repeated_searches_give_the_run_with_search_once(call, monkeypatch):
    _browser(monkeypatch, {"after": "2021-01-01"})
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["search_once_call"] == {"tool": "cdexp_run_analysis", "arguments": {
        "disk": "pc", "volume": "2", "kind": "browser-history",
        "options": {"after": "2021-01-01", "search_once": True}}}
    assert out["search_once_note"] == srv.SEARCH_ONCE_NOTE.format(n=1) and "qzxv" not in out["search_once_note"].casefold()


@pytest.mark.parametrize("options, features, rows", [
    ({"search_once": True}, ("browser-history", srv.SEARCH_ONCE_FEATURE), SEARCHES),  # already run so
    ({}, ("browser-history",), SEARCHES),  # cdexp without it
    ({}, ("browser-history", srv.SEARCH_ONCE_FEATURE), SEARCHES[2:]),  # nothing repeated
])
async def test_no_search_once_call_where_it_would_not_help(call, monkeypatch, options, features, rows):
    _job(monkeypatch, rows, "browser-history", list(features), FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "browser-history", options)
    out = await call("cdexp_job_results", job_id="1-1")
    assert "search_once_call" not in out


async def test_no_search_once_call_for_a_job_this_server_did_not_start(call, monkeypatch):
    _job(monkeypatch, SEARCHES, "browser-history", ["browser-history", srv.SEARCH_ONCE_FEATURE], FsVolume("ntfs"))
    srv._runs.pop("1-1", None)
    assert "search_once_call" not in await call("cdexp_job_results", job_id="1-1")


# -- 6: confirm_cost inside options ------------------------------------------------------------------------------------

async def test_confirm_cost_inside_options_is_told_where_it_goes(call, monkeypatch):
    from test_round26 import _features
    _features(monkeypatch, ["prefetch"])
    with pytest.raises(Exception, match="confirm_cost goes beside options"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="prefetch", options={"confirm_cost": "cost-x"})


async def test_the_refusal_says_confirm_cost_is_beside_options(call, monkeypatch):
    from test_round26 import _features
    _features(monkeypatch, ["prefetch"])

    async def costly(*args, **kwargs):
        return "refused for its cost"

    async def alone(*args, **kwargs):
        return None

    monkeypatch.setattr(srv, "_too_costly", costly)
    monkeypatch.setattr(srv, "_concurrent_refusal", alone)
    with pytest.raises(Exception) as refused:
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="prefetch")
    assert srv.CONFIRM_BESIDE_OPTIONS in str(refused.value) and "beside options" in srv.CONFIRM_BESIDE_OPTIONS


# -- 10: a folder read as a file ---------------------------------------------------------------------------------------

def test_is_directory_points_at_ls():
    text = srv._describe(srv.CdexpApiError(400, "is_directory", "/etc/cron.d is a directory; use export"))
    assert text.endswith(srv.IS_DIRECTORY_NOTE) and "cdexp_ls" in srv.IS_DIRECTORY_NOTE
    assert srv.IS_DIRECTORY_NOTE not in srv._describe(srv.CdexpApiError(400, "bad_request", "x"))
