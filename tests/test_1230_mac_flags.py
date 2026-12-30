"""The flags of a Mac's files (cdexp fcd706b8, mac-flags): what a Finder does not show, and what only a cloud service has. An empty list of
a folder that macOS marks dataless reads as "the folder is empty"."""

from __future__ import annotations

import gzip
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

DATALESS = "dataless (its contents are not on this disk)"


@pytest.fixture
async def mac(call, cdexp_env, tmp_path):
    """An HFS+ volume that a Mac made, with an empty folder /hidden."""
    if srv.MAC_FLAGS_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp does not read them")
    (tmp_path / "m.img").write_bytes(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "hfs-finder.img.gz").read_bytes()))
    subprocess.run([str(CDEXP), "add", "macflags", str(tmp_path / "m.img")], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk="macflags"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="macflags", volume=volume, wait_seconds=60)
    return {"disk": "macflags", "volume": volume}


def _mark(monkeypatch, paths, fail=None):
    """cdexp's own answers, with the mark on these paths: no program can set it on a real disk."""
    get, asked = srv.client.get, []

    async def marked(*segments, **more):
        path = (more.get("params") or {}).get("path")
        if segments[-1] == "entry":
            asked.append(path)
            if fail:
                raise fail
        body, headers = await get(*segments, **more)
        if segments[-1] == "entry" and path in paths:
            body = {**body, "mac_flags": ["hidden", DATALESS]}
        return body, headers

    monkeypatch.setattr(srv.client, "get", marked)
    return asked


async def test_hidden_files_are_found_and_their_flags_shown(call, mac):
    found = await call("cdexp_find", with_=["mac-hidden"], **mac)
    rows = {e["path"]: e["mac_flags"] for e in found["entries"]}
    assert "/hidden" in rows and "/masked" not in rows and all("hidden" in flags for flags in rows.values())
    assert (await call("cdexp_find", with_=["mac-dataless"], **mac))["entries"] == []
    listed = {e["path"]: e for e in (await call("cdexp_ls", path="/", **mac))["entries"]}
    assert "hidden" in listed["/hidden"]["mac_flags"] and "mac_flags" not in listed["/masked"]  # none: not sent
    only = await call("cdexp_ls", path="/", fields=["mac_flags"], **mac)
    assert {e["path"]: e["mac_flags"] for e in only["entries"]}["/masked"] == []


async def test_the_owner_of_a_file_on_a_macs_disk(call, mac):
    """cdexp 8a802180, mac-owner."""
    if "mac-owner" not in await srv._features():
        pytest.skip("this cdexp does not read them")
    entry = (await call("cdexp_stat", path="/masked", **mac))["entry"]
    row = {e["path"]: e for e in (await call("cdexp_ls", path="/", **mac))["entries"]}["/masked"]
    assert set(entry["unix_owner"]) == {"uid", "gid"} and row["unix_owner"] == entry["unix_owner"]


async def test_an_empty_list_of_a_folder_whose_contents_are_in_the_cloud(call, mac, monkeypatch):
    empty = await call("cdexp_ls", path="/hidden", **mac)
    assert empty["entries"] == [] and "dataless" not in empty and "dataless_note" not in empty
    asked = _mark(monkeypatch, {"/hidden", "/masked"})
    told = await call("cdexp_ls", path="/hidden", **mac)
    assert told["dataless"] is True and told["dataless_note"] == srv.DATALESS_FOLDER_NOTE
    asked.clear()
    await call("cdexp_ls", path="/", **mac)
    assert asked == []  # the root has no such mark
    assert (await call("cdexp_stat", path="/hidden", **mac))["dataless_note"] == srv.DATALESS_FOLDER_NOTE
    assert (await call("cdexp_stat", path="/masked", **mac))["dataless_note"] == srv.DATALESS_FILE_NOTE
    assert "dataless_note" not in await call("cdexp_stat", path="/name-000.txt", **mac)


async def test_a_short_list_of_a_folder_whose_contents_are_partly_in_the_cloud(call, mac, monkeypatch):
    asked = _mark(monkeypatch, {"/hidden"})
    get = srv.client.get

    async def with_entries(*segments, **more):  # what is in the root, as what macOS has fetched of /hidden
        if segments[-1] == "ls":
            more = {**more, "params": {**more["params"], "path": "/"}}
        return await get(*segments, **more)

    monkeypatch.setattr(srv.client, "get", with_entries)
    told = await call("cdexp_ls", path="/hidden", limit=2, **mac)
    assert len(told["entries"]) == 2 and told["dataless"] is True and told["dataless_note"] == srv.DATALESS_FOLDER_NOTE
    assert asked == ["/hidden"]
    asked.clear()
    later = await call("cdexp_ls", path="/hidden", limit=2, offset=2, **mac)
    assert later["entries"] and "dataless" not in later and asked == []  # said on the first page alone

    marked = srv.client.get

    async def not_a_mac(*segments, **more):  # rows as on any other file system, which have no such field
        body, headers = await marked(*segments, **more)
        if segments[-1] == "ls":
            body = [{k: v for k, v in row.items() if k != "mac_flags"} for row in body]
        return body, headers

    monkeypatch.setattr(srv.client, "get", not_a_mac)
    assert "dataless" not in await call("cdexp_ls", path="/hidden", limit=2, **mac) and asked == []


async def test_the_look_at_an_empty_folder_never_fails_the_list(call, mac, monkeypatch):
    for error in (srv.CdexpApiError(500, "error", "no"), TimeoutError()):
        _mark(monkeypatch, set(), fail=error)
        assert (await call("cdexp_ls", path="/hidden", **mac))["entries"] == []


async def test_an_older_cdexps_empty_folder_costs_no_second_read(call, mac, monkeypatch):
    asked, features = _mark(monkeypatch, {"/hidden"}), [f for f in await srv._features() if f != srv.MAC_FLAGS_FEATURE]

    async def older():
        return features

    monkeypatch.setattr(srv, "_features", older)
    assert "dataless" not in await call("cdexp_ls", path="/hidden", **mac) and asked == []


async def test_an_older_cdexp_is_not_asked(call, monkeypatch):
    async def older():
        return ["find-filters"]

    monkeypatch.setattr(srv, "_features", older)
    for word in srv.FIND_WITH_MAC:
        with pytest.raises(ToolFailed, match="mac-flags.*fcd706b8"):
            await call("cdexp_find", disk="floppy", volume="0", with_=[word])


def test_only_a_list_with_the_word_is_the_mark():
    assert srv._dataless({"mac_flags": [DATALESS]}) and not srv._dataless({"mac_flags": ["hidden"]})
    assert not any(srv._dataless(e) for e in ({}, None, {"mac_flags": None}, {"mac_flags": DATALESS}, {"mac_flags": [1]}))
