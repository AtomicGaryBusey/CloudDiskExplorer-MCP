"""Overnight item a (2026-12-03): cdexp b28f61cd (slack-live-namesake) and caf9494b (xfs-log log_volume).

A deleted ext or XFS name ls lists from a folder's directory blocks has no index entry and often no ref; where a live
file of that folder has the same name, its path opens the live file. cdexp marks such rows (live_namesake) and takes
deleted on entry and download-ticket. Here: the rows are counted with a note, and cdexp_stat and cdexp_read_file take
deleted (refused where cdexp does not declare the feature: an older cdexp ignores it and gives the live file)."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import server as srv

FEATURE = srv.SLACK_NAMESAKE_FEATURE


def _row(key, namesake, **more):
    return {"path": "/d/a.txt", "deleted": True, "ref": None, "carved": "x",
            key: {"inode": 12, "live_namesake": namesake, **more}}


def test_rows_with_a_live_namesake_are_counted():
    rows = [_row("ext_recovery", 40), _row("xfs_recovery", 41), _row("ext_recovery", None),
            _row("xfs_recovery", None), {"path": "/d/b", "ref": "7"}, "not a row"]
    out = srv._shared_inodes(rows)
    assert out["live_namesake_rows"] == 2 and out["live_namesake_note"] == srv.LIVE_NAMESAKE_NOTE
    assert "deleted: true" in srv.LIVE_NAMESAKE_NOTE
    assert srv._shared_inodes([_row("ext_recovery", None)]) == {}
    # inode 0 is a number cdexp could give: counted (only null means no namesake)
    assert srv._live_namesakes([_row("ext_recovery", 0)])["live_namesake_rows"] == 1


def _cdexp(monkeypatch, features, seen):
    async def feats():
        return features

    async def get(*segments, params=None, **_kw):
        seen.append(("get", segments[-1], dict(params or {})))
        if segments[-1] == "entry":
            return {"path": "/d/a.txt", "size": 5, "deleted": True}, {}
        if segments[-1] == "metadata":
            return {"fs_type": "ext"}, {}
        return {}, {}

    async def post(*segments, body=None):
        seen.append(("post", segments[-1], dict(body or {})))
        return {"ticket": "t0"}

    async def chunks(segments, ticket, params=None, headers=None):
        seen.append(("chunks", ticket, dict(params or {})))
        yield b"hello"

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)


async def test_stat_sends_deleted_only_when_asked(call, monkeypatch):
    seen = []
    _cdexp(monkeypatch, [FEATURE], seen)
    await call("cdexp_stat", disk="d", volume="1", path="/d/a.txt", deleted=True)
    await call("cdexp_stat", disk="d", volume="1", path="/d/a.txt")
    entries = [params for kind, route, params in seen if route == "entry"]
    assert entries[0].get("deleted") == "1" and "deleted" not in entries[1]


async def test_read_file_binds_deleted_into_the_ticket(call, monkeypatch):
    seen = []
    _cdexp(monkeypatch, [FEATURE, "download-range"], seen)
    out = await call("cdexp_read_file", disk="d", volume="1", path="/d/a.txt", deleted=True)
    assert out["bytes"] == 5
    tickets = [body for kind, route, body in seen if route == "download-ticket"]
    assert tickets and all(body.get("deleted") is True for body in tickets)
    seen.clear()
    await call("cdexp_read_file", disk="d", volume="1", path="/d/a.txt", deleted=True, tail=True, max_bytes=4)
    assert [params for kind, route, params in seen if route == "entry"][0].get("deleted") == "1"
    assert all(body.get("deleted") is True for kind, route, body in seen if route == "download-ticket")
    seen.clear()
    await call("cdexp_read_file", disk="d", volume="1", path="/d/a.txt")
    assert all("deleted" not in body for kind, route, body in seen if route == "download-ticket")


@pytest.mark.parametrize("tool", ["cdexp_stat", "cdexp_read_file"])
async def test_deleted_is_refused_without_the_feature(call, monkeypatch, tool):
    seen = []
    _cdexp(monkeypatch, ["download-range"], seen)
    with pytest.raises(Exception, match=FEATURE):
        await call(tool, disk="d", volume="1", path="/d/a.txt", deleted=True)
    assert not [s for s in seen if s[1] in ("entry", "download-ticket")]  # nothing asked of cdexp


# -- xfs-log log_volume ------------------------------------------------------------------------------------------------

def test_log_volume_is_an_option_and_narrows_nothing():
    assert "log_volume" in srv.ANALYSIS_OPTIONS["xfs-log"]
    assert "log_volume" in srv.NOT_NARROWING
    assert "log_volume" in srv.ANALYSIS_HELP["xfs-log"]


@pytest.mark.parametrize("value", ["", "  ", 3, None, ["1"], "a\0b"])
def test_log_volume_must_be_a_label(value):
    with pytest.raises(Exception, match="log_volume"):
        srv._check_options("xfs-log", {"log_volume": value}, set())
    srv._check_options("xfs-log", {"log_volume": "2"}, set())


@pytest.mark.parametrize("features, refused", [(["xfs-log"], True), (["xfs-log", "info-build"], False)])
async def test_log_volume_needs_a_cdexp_that_has_it(call, monkeypatch, features, refused):
    posted = []

    async def feats():
        return features

    async def get(*segments, params=None, **_kw):
        if segments[-1] == "metadata":
            return {"fs_type": "xfs"}, {}
        if segments == ("jobs",):
            return [], {}
        if segments[:2] == ("disks", "d") and len(segments) == 2:
            return {"volumes": [{"label": "1", "fs_type": "xfs"}, {"label": "2"}]}, {}
        return {}, {}

    async def post(*segments, body=None):
        posted.append(body)
        raise srv.CdexpApiError(400, "bad_request", "stop here: the post is what this test looks at")

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    args = dict(disk="d", volume="1", kind="xfs-log", options={"log_volume": "2"}, wait_seconds=0)
    if refused:
        with pytest.raises(Exception, match="caf9494b"):
            await call("cdexp_run_analysis", **args)
        assert not posted
    else:
        try:
            await call("cdexp_run_analysis", **args)
        except Exception as exc:  # anything after the post is not this test's
            assert "caf9494b" not in str(exc)
        assert posted and posted[0]["log_volume"] == "2"


@pytest.mark.parametrize("features", [["xfs-log", "xfs-log-volume"], ["xfs-log", "info-build"]])
async def test_log_volume_is_taken_by_its_own_feature_or_the_proxy(call, monkeypatch, features):
    posted = []

    async def feats():
        return features

    async def get(*segments, params=None, **_kw):
        if segments == ("jobs",):
            return [], {}
        if segments[:2] == ("disks", "d") and len(segments) == 2:
            return {"volumes": [{"label": "1", "fs_type": "xfs"}, {"label": "2"}]}, {}
        return {"fs_type": "xfs"}, {}

    async def post(*segments, body=None):
        posted.append(body)
        raise srv.CdexpApiError(400, "bad_request", "stop here")

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    try:
        await call("cdexp_run_analysis", disk="d", volume="1", kind="xfs-log", options={"log_volume": "2"},
                   wait_seconds=0)
    except Exception as exc:
        assert "caf9494b" not in str(exc)
    assert posted and posted[0]["log_volume"] == "2"
