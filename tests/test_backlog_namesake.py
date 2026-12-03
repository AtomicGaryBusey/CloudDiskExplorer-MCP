"""Own backlog item 1 (2026-12-03): deleted (cdexp b28f61cd, slack-live-namesake) on every tool that reads a file by
path, so a deleted ext or XFS slack name is never answered with the live file of the same name. Overnight item a gave
it to cdexp_stat and cdexp_read_file; here cdexp_read_files, cdexp_hash_files, cdexp_search_file, cdexp_file_types'
path items and cdexp_export (deleted_names)."""

from __future__ import annotations

import pytest
from conftest import ToolFailed

from clouddiskexplorer_mcp import export, server as srv

FEATURE = srv.SLACK_NAMESAKE_FEATURE


@pytest.fixture
def export_root(tmp_path, monkeypatch):
    root = tmp_path / "exports"
    root.mkdir()
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    return root.resolve()


def _cdexp(monkeypatch, features):
    seen = []

    async def feats():
        return features

    async def get(*segments, params=None, **_kw):
        seen.append(("get", segments[-1], dict(params or {})))
        if segments == ("info",):
            return {"version": "x", "features": features}, {}
        if segments == ("disks",):
            return [{"name": "d", "description": "/images/d.dd"}], {}
        if segments == ("disks", "d"):
            return {"volumes": [{"label": "1", "fs_type": "ext"}]}, {}
        if segments[-1] == "entry":
            return {"path": "/d/a.txt", "size": 5, "deleted": True}, {}
        return {}, {}

    async def post(*segments, body=None):
        seen.append(("post", segments[-1], body))
        if segments[-1] == "export":
            raise srv.CdexpApiError(400, "bad_request", "stop here: the body is what this test looks at")
        return {"ticket": "t"}

    async def chunks(segments, ticket, params=None, headers=None):
        yield b"hello"

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    return seen


def _tickets(seen):
    return [body for kind, route, body in seen if route == "download-ticket"]


CALLS = [("cdexp_read_files", {"paths": ["/d/a.txt", "/d/b.txt"]}),
         ("cdexp_hash_files", {"paths": ["/d/a.txt"]}),
         ("cdexp_search_file", {"path": "/d/a.txt", "pattern": "hello"})]


@pytest.mark.parametrize("tool, args", CALLS)
async def test_deleted_reaches_every_ticket(call, monkeypatch, tool, args):
    seen = _cdexp(monkeypatch, [FEATURE, "download-range", "download-range-to-eof"])
    await call(tool, disk="d", volume="1", deleted=True, **args)
    assert _tickets(seen) and all(body.get("deleted") is True for body in _tickets(seen))
    entries = [params for kind, route, params in seen if route == "entry"]
    assert all(params.get("deleted") == "1" for params in entries)  # the hash's size check too
    seen.clear()
    await call(tool, disk="d", volume="1", **args)
    assert all("deleted" not in body for body in _tickets(seen))


@pytest.mark.parametrize("tool, args", CALLS)
async def test_refused_without_the_feature(call, monkeypatch, tool, args):
    seen = _cdexp(monkeypatch, ["download-range"])
    with pytest.raises(ToolFailed, match=FEATURE):
        await call(tool, disk="d", volume="1", deleted=True, **args)
    assert not _tickets(seen)


async def test_file_types_takes_it_per_item(call, monkeypatch):
    seen = _cdexp(monkeypatch, [FEATURE, "file-types", "download-range"])
    await call("cdexp_file_types", disk="d", volume="1",
               items=[{"path": "/d/a.txt", "deleted": True}, {"path": "/d/b.txt"}])
    tickets = _tickets(seen)
    assert [body.get("deleted") for body in tickets] == [True, None]
    entries = [params for kind, route, params in seen if route == "entry"]
    assert entries[0].get("deleted") is True and "deleted" not in entries[1]  # sent as "1" by the client
    with pytest.raises(ToolFailed, match="deleted goes with path"):
        await call("cdexp_file_types", disk="d", volume="1", items=[{"offset": "0", "deleted": True}])


async def test_file_types_refused_without_the_feature(call, monkeypatch):
    seen = _cdexp(monkeypatch, ["file-types"])
    with pytest.raises(ToolFailed, match=FEATURE):
        await call("cdexp_file_types", disk="d", volume="1", items=[{"path": "/d/a.txt", "deleted": True}])
    assert not _tickets(seen)


async def test_export_sends_each_path_as_a_deleted_one(call, monkeypatch, export_root):
    seen = _cdexp(monkeypatch, [FEATURE])
    with pytest.raises(ToolFailed, match="stop here"):
        await call("cdexp_export", disk="d", volume="1", paths=["/d/a.txt", "/d/b.txt"], purpose="slack names",
                   folder="n1", deleted_names=True)
    body = [b for kind, route, b in seen if route == "export"][0]
    assert body["paths"] == [{"path": "/d/a.txt", "deleted": True}, {"path": "/d/b.txt", "deleted": True}]
    assert body["deleted"] is False  # the other option, deleted files under folders, is untouched
    with pytest.raises(ToolFailed, match="stop here"):
        await call("cdexp_export", disk="d", volume="1", paths=["/d/a.txt"], purpose="plain", folder="n2")
    assert [b for kind, route, b in seen if route == "export"][1]["paths"] == ["/d/a.txt"]


async def test_export_refused_without_the_feature_before_a_folder(call, monkeypatch, export_root):
    _cdexp(monkeypatch, [])
    with pytest.raises(ToolFailed, match=FEATURE):
        await call("cdexp_export", disk="d", volume="1", paths=["/d/a.txt"], purpose="slack names", folder="n3",
                   deleted_names=True)
    assert not (export_root / "n3").exists()


def test_the_note_names_every_tool():
    for words in ("cdexp_read_files", "cdexp_hash_files", "cdexp_search_file", "cdexp_file_types", "deleted_names"):
        assert words in srv.LIVE_NAMESAKE_NOTE


def test_an_item_not_read_is_given_back_as_it_was_given():
    # 90f1aa3 shipped not_read items with a new "deleted": false (test_small2_1112 caught it, after the commit).
    plain, slack = srv.TypeItem(offset="200"), srv.TypeItem(path="/d/a.txt", deleted=True)
    assert plain.model_dump(exclude_defaults=True) == {"offset": "200"}
    assert slack.model_dump(exclude_defaults=True) == {"path": "/d/a.txt", "deleted": True}
