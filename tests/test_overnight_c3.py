"""Overnight item c3 (2026-12-03, cdexp 30413110, feature find-excludes): cdexp_find and cdexp_search_files take a list of
up to 64 exclude patterns, sent repeated; more than one is refused where cdexp does not declare the feature (it would use
the last only); an older cdexp that filters here applies them all here."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import client, server as srv


def test_a_list_parameter_is_sent_repeated():
    assert client._query({"exclude": ["/a*", "/b*"], "pattern": "*"}) == {"exclude": ["/a*", "/b*"], "pattern": "*"}
    assert client._query({"exclude": ("/a*",)}) == {"exclude": ["/a*"]}
    assert client._query({"x": True, "y": 3, "z": None}) == {"x": "1", "y": "3"}


def test_excludes_are_stripped_and_bounded():
    assert srv._excludes("  /a*  ") == ["/a*"] and srv._excludes("") == [] and srv._excludes([" ", "/b"]) == ["/b"]
    assert len(srv._excludes(["/x"] * 64)) == 64
    with pytest.raises(Exception, match="at most 64"):
        srv._excludes(["/x"] * 65)


async def test_find_leaves_out_what_any_pattern_matches(call, indexed_ntfs):
    every = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="renamed-20*", fields=["name"])
    paths = {e["path"] for e in every["entries"]}
    assert {"/big/renamed-201.txt", "/big/renamed-202.txt"} <= paths and len(paths) > 2
    out = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="renamed-20*", fields=["name"],
                     exclude=["*/renamed-201.txt", "/BIG/renamed-202.TXT"])
    kept = {e["path"] for e in out["entries"]}
    assert kept == paths - {"/big/renamed-201.txt", "/big/renamed-202.txt"}


def _cdexp(monkeypatch, features, rows, server_side=True):
    asked = []

    async def feats():
        return features

    async def side(disk, volume):
        return server_side

    async def get(*segments, params=None, **_kw):
        if segments[-1] == "find":
            asked.append(dict(params or {}))
            return rows, {}
        return {"volumes": [{"label": "0", "fs_type": "ntfs"}]}, {}

    monkeypatch.setattr(srv, "_features", feats)
    monkeypatch.setattr(srv, "_find_filters_server_side", side)
    monkeypatch.setattr(srv.client, "get", get)
    return asked


async def test_more_than_one_needs_the_feature(monkeypatch):
    asked = _cdexp(monkeypatch, ["find-filters"], [])
    with pytest.raises(Exception, match=srv.FIND_EXCLUDES_FEATURE):
        await srv._select("d", "0", "*", "include", "/", None, ["/a*", "/b*"])
    assert not asked
    await srv._select("d", "0", "*", "include", "/", None, ["/a*"])  # one is as before
    assert asked[-1]["exclude"] == "/a*"


async def test_a_list_is_sent_where_declared(monkeypatch):
    asked = _cdexp(monkeypatch, ["find-filters", srv.FIND_EXCLUDES_FEATURE], [])
    await srv._select("d", "0", "*", "include", "/", None, ["/a*", " ", "/b*"])
    assert asked[-1]["exclude"] == ["/a*", "/b*"]
    await srv._select("d", "0", "*", "include", "/", None, [" "])
    assert "exclude" not in asked[-1]


async def test_an_older_cdexp_filtering_here_applies_them_all(monkeypatch):
    rows = [{"path": p} for p in ("/a/1", "/b/2", "/c/3")]
    asked = _cdexp(monkeypatch, [], rows, server_side=False)
    out, _, _ = await srv._select("d", "0", "*", "include", "/", None, ["/a/*", "/B/*"])
    assert [r["path"] for r in out] == ["/c/3"] and "exclude" not in asked[-1]


async def test_search_files_takes_a_list(call, indexed_ntfs):
    out = await call("cdexp_search_files", disk=indexed_ntfs, volume="0", pattern="file 201", name="*.txt",
                     exclude=["/$*", "/big/renamed-2*"], max_files=50)
    assert not any(f["path"].startswith("/big/renamed-2") for f in out["files"])
