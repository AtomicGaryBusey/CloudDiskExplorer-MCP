"""cdexp main's work of 2026-12-05/06 (asked by Cloud Disk Explorer (Mac)): find's mode (find-mode), ext and XFS
entries' unix_owner (unix-owner), exFAT's writer_utc_offsets (writer-utc-offsets), persistence's Linux setuid rows and
text-logs' IRC client chat logs (help)."""
from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv


async def _find(call, monkeypatch, features, **arguments):
    sent = {}

    async def feats():
        return features

    async def select(disk, volume, pattern, deleted, under, kind, exclude, with_, utc_offset, extra, notes):
        sent.update(extra)
        return [], False, True

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv, "_select", select)
    out = await call("cdexp_find", disk="pc", volume="2", under="/", **arguments)
    return out, sent


async def test_find_sends_mode_where_cdexp_declares_it(call, monkeypatch):
    out, sent = await _find(call, monkeypatch, ["find-mode"], mode=" setuid ")
    assert sent["mode"] == "setuid"


async def test_find_refuses_mode_without_the_feature(call, monkeypatch):
    with pytest.raises(Exception, match="find-mode"):
        await _find(call, monkeypatch, ["find-filters"], mode="4000")


async def test_no_mode_is_sent_when_none_is_given(call, monkeypatch):
    out, sent = await _find(call, monkeypatch, [], mode="  ")
    assert "mode" not in sent


def test_the_brief_keeps_unix_owner_and_writer_offsets():
    entry = {"path": "/a", "name": "a", "unix_owner": {"uid": 0, "gid": 0},
             "writer_utc_offsets": {"mtime": {"offset": -420, "basis": "macOS wrote this entry and inverts the sign"}}}
    brief = srv._brief(entry)
    assert brief["unix_owner"] == {"uid": 0, "gid": 0} and brief["writer_utc_offsets"] == entry["writer_utc_offsets"]
    assert "unix_owner" not in srv._brief({"path": "/b", "name": "b"})


def test_the_fields_and_help_name_them():
    assert {"unix_owner", "writer_utc_offsets"} <= set(srv.EntryField.__args__)
    assert "setuid file" in srv.ANALYSIS_HELP["persistence"] and "IRC client's chat logs" in srv.ANALYSIS_HELP["text-logs"]
