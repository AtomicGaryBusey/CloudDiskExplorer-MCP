"""cdexp_ls takes rows_as "names", as cdexp_find does: a large folder's names alone, on one page."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import ToolFailed  # noqa: I001


def _row(name, kind="file", **more):
    return {"path": f"/d/{name}", "name": name, "kind": kind, "size": 1, "deleted": False, "ref": 5,
            "mtime": "2004-08-20T15:14:00Z", **more}


def _folder(monkeypatch, rows):
    """cdexp's ls of /d: its rows by limit and offset, as cdexp pages them."""
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "ls":
            return await real(*segments, **({"params": params} if params else {}))
        listed = rows if params["deleted"] else [r for r in rows if not r["deleted"]]
        part = listed[params["offset"]:params["offset"] + params["limit"]]
        return [dict(r) for r in part], {"X-Cdexp-Truncated": "1"} if params["offset"] + len(part) < len(listed) else {}

    monkeypatch.setattr(srv.client, "get", get)


async def _ls(call, **more):
    return await call("cdexp_ls", disk="floppy", volume="0", path="/d", **more)


def _names(out):
    return [n for f in out["entries_by_folder"] for key, names in f.items() if key != "path" and not key.startswith("_") for n in names]


async def test_a_folders_names_by_what_they_are(call, monkeypatch):
    _folder(monkeypatch, [_row("sub", "dir"), _row("a.txt"), _row("a.txt", stream="s"), _row("old.txt", deleted=True)])
    out = await _ls(call, rows_as="names")
    assert out["entries_by_folder"] == [
        {"path": "/d", "folder_names": ["sub"], "names": ["a.txt"], "stream_names": ["a.txt:s"], "deleted_names": ["old.txt"]}]
    assert out["entries_by_folder_note"] == srv.LS_NAMES_NOTE and "entries" not in out and "names_note" not in out
    assert out["count"] == out["total"] == 4 and out["next_offset"] is None and "stopped" not in out
    assert "find" not in srv.LS_NAMES_NOTE.replace("cdexp_find", "") and "the folder's path once" in srv.LS_NAMES_NOTE


@pytest.mark.parametrize("deleted", ["include", "only"])
async def test_a_large_folder_on_few_pages(call, monkeypatch, deleted):
    rows = [_row(f"message number {i:05}.eml", deleted=True) for i in range(2500)]
    _folder(monkeypatch, rows)
    first = await _ls(call, deleted=deleted)
    assert len(first["entries"]) <= 200 and first["names_note"] == srv.LS_NAMES_OFFER
    got, at, pages = [], 0, 0
    while at is not None:
        out = await _ls(call, deleted=deleted, rows_as="names", offset=at)  # the default limit is not a limit here
        assert srv._sent_bytes(out) <= srv.PAGE_BUDGET + 1500 and "names_note" not in out and "stopped_note" not in out
        assert out["count"] == len(_names(out)) and (out.get("stopped") == "page_budget") == (out["next_offset"] is not None)
        got += _names(out)
        assert out["next_offset"] in (None, len(got))
        at, pages = out["next_offset"], pages + 1
    assert got == [r["name"] for r in rows] and 2 <= pages <= 4
    some = await _ls(call, deleted=deleted, rows_as="names", limit=30, offset=10)
    assert _names(some) == got[10:40] and some["next_offset"] == 40 and "stopped" not in some
    assert "names_note" not in await _ls(call, deleted=deleted, offset=200)


async def test_a_files_own_path(call, monkeypatch):
    _folder(monkeypatch, [_row("a.txt")])
    out = await call("cdexp_ls", disk="floppy", volume="0", path="/d/a.txt", rows_as="names")
    assert out["entries_by_folder"] == [{"path": "/d", "names": ["a.txt"]}] and out["total"] == 1


async def test_names_with_other_fields_is_refused(call):
    for more in ({"fields": ["size"]}, {"full": True}, {"types": True}):
        with pytest.raises(ToolFailed, match="leave out fields, full and types"):
            await _ls(call, rows_as="names", **more)


async def test_a_real_folder(call):
    volume = (await call("cdexp_disk_info", disk="floppy"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="floppy", volume=volume, wait_seconds=60)
    whole = await call("cdexp_ls", disk="floppy", volume=volume)
    out = await call("cdexp_ls", disk="floppy", volume=volume, rows_as="names")
    assert sorted(_names(out)) == sorted(e["path"].rsplit("/", 1)[-1] for e in whole["entries"]) and _names(out)


async def test_a_listing_of_objects_keeps_its_limit_and_a_whole_one_offers_nothing(call, monkeypatch):
    _folder(monkeypatch, [_row(f"{i}") for i in range(300)])
    out = await _ls(call, fields=["kind"], rows_as="table")
    assert out["count"] == srv.LS_DEFAULT == 200 and out["next_offset"] == 200 and "stopped" not in out
    assert "names_note" not in await _ls(call, limit=300, fields=["kind"], rows_as="table")
