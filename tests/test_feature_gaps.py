"""cdexp features no note named (found 2026-12-03 by comparing cdexp's FEATURES with this server): download-hashes
(an open case records a sha256 per download), jffs2-xattr (attribute_history) and recycle-bin-shadow-records."""

from __future__ import annotations

import pytest
from test_overnight_c4 import _info

from clouddiskexplorer_mcp import server as srv


@pytest.mark.parametrize("features, said", [([srv.CASE_FEATURE, srv.DOWNLOAD_HASHES_FEATURE], True),
                                            ([srv.CASE_FEATURE], False)])
async def test_an_open_case_says_downloads_are_hashed_where_cdexp_records_it(call, monkeypatch, features, said):
    _info(monkeypatch, {"version": "0.1.0", "features": features}, {"open": True})
    out = await call("cdexp_server_info")
    assert out["case_open_note"] == srv.CASE_OPEN_NOTE + (srv.CASE_DOWNLOADS_HASHED if said else "")


async def test_a_closed_case_says_nothing_of_hashes(call, monkeypatch):
    _info(monkeypatch, {"version": "0.1.0", "features": [srv.CASE_FEATURE, srv.DOWNLOAD_HASHES_FEATURE]},
          {"open": False})
    out = await call("cdexp_server_info")
    assert out["case_open"] is False and "case_open_note" not in out


def test_attribute_history_is_a_field_and_its_help_says_what_it_is():
    assert "attribute_history" in srv.EntryField.__args__
    entry = {"path": "/a", "attribute_history": [{"name": "user.x", "value": "old", "state": "removed"}], "size": 1}
    assert srv._shape(entry, False, ["attribute_history"]) == {"path": "/a", "attribute_history": entry["attribute_history"]}
    assert "attribute_history (JFFS2" in srv.Fields.__metadata__[0].description


def test_recycle_bin_help_names_records_only_in_a_shadow_copy():
    assert "LABEL@vssN:/path" in srv.ANALYSIS_HELP["recycle-bin"]
