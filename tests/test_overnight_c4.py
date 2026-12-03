"""Overnight item c4 (2026-12-03): recovery_note kept (jffs2-deleted, qnx-deleted), the build and whether a case is open
(info-build, case-status), and help for columns cdexp added since ff679557."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import server as srv


def test_recovery_note_is_kept_and_a_field():
    entry = {"path": "/a", "deleted": True, "recovery_note": "read from the inode's nodes still on the flash"}
    assert srv._brief(entry)["recovery_note"] == entry["recovery_note"]
    assert "recovery_note" not in srv._brief({"path": "/b"})
    assert "recovery_note" in srv.EntryField.__args__


def _info(monkeypatch, info, case=None):
    asked = []

    async def get(*segments, params=None, **_kw):
        asked.append(segments)
        if segments == ("info",):
            return info, {}
        if segments == ("case",):
            if isinstance(case, Exception):
                raise case
            return case, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)
    return asked


BUILD = {"version": "0.1.0.dev0+g9c8f1be0.dirty", "commit": "9c8f1be0" * 5, "dirty": True,
         "libraries": {"dissect.ntfs": "3.1"}}


async def test_server_info_gives_the_build(call, monkeypatch):
    _info(monkeypatch, {"version": "0.1.0", "features": [], "build": BUILD})
    out = await call("cdexp_server_info")
    assert out["build"] == {"version": BUILD["version"], "dirty": True}  # no libraries


@pytest.mark.parametrize("build, shown", [({"version": "x" * 101, "dirty": "yes"}, None),
                                          ({"version": "1.0\n", "dirty": None}, {"dirty": None}),
                                          ("1.0", None)])
def test_a_build_not_as_cdexp_sends_it_is_left_out(build, shown):
    assert srv._build_info({"build": build}) == ({"build": shown} if shown else {})


@pytest.mark.parametrize("case, want", [
    ({"open": True, "name": "Smith v Jones", "authority": "warrant 7", "record": "/cases/x.jsonl"},
     {"case_open": True, "case_open_note": srv.CASE_OPEN_NOTE}),
    ({"open": False}, {"case_open": False}),
    ({"open": "yes"}, {}),
    (srv.CdexpApiError(500, "error", "boom"), {})])
async def test_case_open_is_a_boolean_only(call, monkeypatch, case, want):
    _info(monkeypatch, {"version": "0.1.0", "features": [srv.CASE_FEATURE]}, case)
    out = await call("cdexp_server_info")
    got = {k: out[k] for k in ("case_open", "case_open_note") if k in out}
    assert got == want
    assert "Smith" not in str(out) and "warrant" not in str(out) and "/cases/" not in str(out)


async def test_case_not_asked_without_the_feature(call, monkeypatch):
    asked = _info(monkeypatch, {"version": "0.1.0", "features": []}, {"open": True})
    out = await call("cdexp_server_info")
    assert ("case",) not in asked and "case_open" not in out


@pytest.mark.parametrize("kind, words", [("xfs-log", "attributes_from"), ("clock-changes", "past_old_by"),
                                         ("explorer", "opened"), ("nonzero-map", "bytes_not_stored"),
                                         ("shellbags", "MTP")])
def test_help_names_the_new_columns(kind, words):
    assert words in srv.ANALYSIS_HELP[kind]


def test_usb_names_mount_paired_by():
    assert "mount_paired_by" in srv.cdexp_usb.__doc__
