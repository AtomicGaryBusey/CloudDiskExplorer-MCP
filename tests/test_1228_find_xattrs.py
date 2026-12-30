"""cdexp_find's with_ ea, user-ea and acl on ext and XFS (cdexp bde8fb83, find-xattrs), and the refusal of a filter that an older cdexp does not
look for on a file system: it gave an empty list there, which reads as "no file here has one"."""

from __future__ import annotations

import json
import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

FIXTURES = CDEXP_SRC / "tests" / "fixtures"


@pytest.fixture(params=["ext4", "xfs5"])
async def linux(request, call, cdexp_env, tmp_path):
    source = FIXTURES / f"xattrs-{request.param}.img.xz"
    if not source.exists():
        pytest.skip("this cdexp has no such images")
    name = f"fx{request.param}"
    path = tmp_path / f"{name}.img"
    path.write_bytes(lzma.open(source).read())
    subprocess.run([str(CDEXP), "add", name, str(path)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk=name))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=name, volume=volume, wait_seconds=60)
    yield {"disk": name, "volume": volume}, json.loads(lzma.open(FIXTURES / "xattrs-linux.json.xz").read())[request.param]


async def test_real_files_are_found_by_their_attributes(call, linux):
    place, want = linux
    if srv.FIND_XATTRS_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp does not search them")
    # On XFS Linux gives one ACL under two names, system.posix_acl_* and trusted.SGI_ACL_* (as it is stored): cdexp gives the stored one
    stored = any(n.startswith("trusted.SGI_ACL_") for names in want.values() for n in names)
    want = {p: [n for n in names if not (stored and n.startswith("system.posix_acl_"))] for p, names in want.items()}
    tests = {"ea": lambda n: True, "user-ea": lambda n: n.startswith("user."), "acl": lambda n: n.startswith(("system.posix_acl_", "trusted.SGI_ACL_"))}
    for word, has in tests.items():
        out = await call("cdexp_find", with_=[word], limit=5000, **place)
        have = {p for p, names in want.items() if any(has(n) for n in names)}
        assert have and have == {e["path"] for e in out["entries"] if e["path"] in want}, word
        assert "entries looked at" in out["note"] and "not_read" not in out and out["incomplete"] is False
        for entry in out["entries"]:
            assert all(has(n) for n in entry["xattr_names"]) and entry["xattr_count"] >= len(entry["xattr_names"]) > 0  # those asked for
            assert entry["path"] not in want or entry["xattr_count"] == sum(has(n) for n in want[entry["path"]])
    table = await call("cdexp_find", with_=["acl"], rows_as="table", fields=["xattr_names", "xattr_count"], **place)
    assert "xattr_names" in json.dumps(table)
    with pytest.raises(ToolFailed, match="NTFS"):
        await call("cdexp_find", with_=["txf"], **place)


async def test_an_older_cdexps_empty_list_is_refused(call, linux, monkeypatch):
    place, _ = linux
    features = [f for f in await srv._features() if f != srv.FIND_XATTRS_FEATURE]

    async def older():
        return features

    monkeypatch.setattr(srv, "_features", older)
    with pytest.raises(ToolFailed, match="looks for ea on NTFS only, and this volume is (ext|xfs): not searched; cdexp_stat lists"):
        await call("cdexp_find", with_=["ea"], **place)
    with pytest.raises(ToolFailed, match="txf on NTFS and mixed-utc-offsets on exFAT only.*not searched$"):
        await call("cdexp_find", with_=["txf", "mixed-utc-offsets", "truncated-times"], **place)
    for word in srv.FIND_WITH_LINUX:
        with pytest.raises(ToolFailed, match="find-xattrs.*bde8fb83"):
            await call("cdexp_find", with_=[word], **place)
    assert (await call("cdexp_find", with_=["truncated-times"], **place))["incomplete"] is False


def _answers(monkeypatch, features, rows, fs_type, headers=None):
    asked = []

    async def get(*segments, params=None):
        if segments[-1] == "find":
            asked.append(params)
            return [dict(row) for row in rows], headers or {}
        return {"volumes": [{"label": "1", "fs_type": fs_type}] if fs_type else [], "layout_skipped": "x"}, {}

    async def declared():
        return ["find-filters", "utc-offsets", *features]

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", declared)
    monkeypatch.setattr(srv, "_find_filters_server_side", lambda *_a: _true())
    return asked


async def _true():
    return True


ROW = {"path": "/a", "name": "a", "kind": "file", "size": 1, "ref": 5}


@pytest.mark.parametrize("fs_type, word", [("ntfs", "ea"), ("ntfs", "txf"), ("exfat", "mixed-utc-offsets")])
async def test_an_older_cdexp_is_asked_where_it_looks(call, monkeypatch, fs_type, word):
    asked = _answers(monkeypatch, [], [], fs_type)
    out = await call("cdexp_find", disk="d", volume="1", with_=[word])
    assert [a["with"] for a in asked] == [word] and "with_note" not in out


async def test_a_file_system_not_known_is_searched_and_an_empty_list_said(call, monkeypatch):
    asked = _answers(monkeypatch, [], [], None)
    out = await call("cdexp_find", disk="d", volume="1", with_=["ea"])
    assert asked and "ea on NTFS only" in out["with_note"] and "no sign that none" in out["with_note"]
    _answers(monkeypatch, [], [ROW], None)
    assert "with_note" not in await call("cdexp_find", disk="d", volume="1", with_=["ea"])
    _answers(monkeypatch, [srv.FIND_XATTRS_FEATURE], [], None)
    assert "with_note" not in await call("cdexp_find", disk="d", volume="1", with_=["ea"])


async def test_a_search_that_stopped_reading_is_not_said_to_match_5000(call, monkeypatch):
    cut = {"X-Cdexp-Truncated": "1", "X-Cdexp-Note": "by extended attribute: 9 entries looked at, 0 with what was asked for; 4 more NOT looked at"}
    for words, features, said in ((["ea"], True, True), (["user-ea"], True, True), (["acl", "truncated-times"], True, True), (["metacopy"], True, True),
                                  (["truncated-times"], True, False), (["ea"], False, False)):
        _answers(monkeypatch, [srv.FIND_XATTRS_FEATURE, srv.FIND_METACOPY_FEATURE] if features else [], [], "ntfs", cut)
        out = await call("cdexp_find", disk="d", volume="1", with_=words)
        assert out["incomplete"] is True and (out["warning"] == srv.FIND_WITH_CUT) is said, words
        assert "4 more NOT looked at" in out["note"]
