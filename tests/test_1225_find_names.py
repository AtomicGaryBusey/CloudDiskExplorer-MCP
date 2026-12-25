"""Round r1228, item 2: a find's whole list as names under their folders, where a page of entries held a third of it;
and what ext-deleted's earlier_files: false can leave out."""

from __future__ import annotations

import json

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import ToolFailed  # noqa: I001


def _select(monkeypatch, rows):
    async def select(*args, **kwargs):
        return [dict(r) for r in rows], False, True
    monkeypatch.setattr(srv, "_select", select)


def _row(path, kind="file", **more):
    return {"path": path, "name": path.rsplit("/", 1)[-1], "kind": kind, "size": 1, "deleted": False, "ref": 5, **more}


ROWS = [_row("/a", "dir"), _row("/a/b", "dir"), _row("/a/b/x.txt"), _row("/a/gone", "dir", deleted=True),
        _row("/a/old.txt", deleted=True), _row("/a/y.txt"), _row("/a/y.txt", stream="Zone.Identifier"),
        _row("/a/z.txt", stream="s", deleted=True), _row("/a/z", "symlink"), _row("/top.txt")]


async def _find(call, **more):
    return await call("cdexp_find", disk="laptop", volume="1", **more)


def _paths(out):
    return [(f["path"].rstrip("/") + "/" + n, key) for f in out["entries_by_folder"] for key, names in f.items()
            if key != "path" and not key.startswith("_") for n in names]


async def test_names_come_once_under_their_folder_by_what_they_are(call, monkeypatch):
    _select(monkeypatch, ROWS)
    out = await _find(call, rows_as="names")
    assert out["entries_by_folder"] == [
        {"path": "/", "folder_names": ["a"], "names": ["top.txt"]},
        {"path": "/a", "folder_names": ["b"], "deleted_folder_names": ["gone"], "deleted_names": ["old.txt"],
         "names": ["y.txt", "z"], "stream_names": ["y.txt:Zone.Identifier"], "deleted_stream_names": ["z.txt:s"]},
        {"path": "/a/b", "names": ["x.txt"]}]
    assert out["entries_by_folder_note"] == srv.FIND_NAMES_NOTE and "entries" not in out
    assert out["matched"] == len(ROWS) and out["next_offset"] is None and "stopped" not in out


async def test_a_list_that_took_four_pages_fits_one(call, monkeypatch):
    rows = [_row(f"/My Documents/TOOLS/set{i // 40:02}/readme file {i:04}.txt", btime="2004-08-20T15:14:00Z",
                 mtime="2004-08-20T15:14:00Z") for i in range(800)]
    _select(monkeypatch, rows)
    table = await _find(call, rows_as="table", fields=["size", "btime", "mtime"], limit=5000)
    assert len(table["entries"]) < 400
    out = await _find(call, rows_as="names")  # the default limit is not a limit here
    assert [p for p, _ in _paths(out)] == [r["path"] for r in rows] and out["next_offset"] is None
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET
    some = await _find(call, rows_as="names", limit=30)
    assert len(_paths(some)) == 30 and some["next_offset"] == 30 and "stopped" not in some


async def test_pages_of_names_join_to_the_whole_list(call, monkeypatch):
    rows = [_row(f"/f{i % 7}/{'n' * 90}\u202e{i:05}") for i in range(1500)]  # each with its escaped form beside it
    _select(monkeypatch, rows)
    got, at, pages = [], 0, 0
    while at is not None:
        out = await _find(call, rows_as="names", offset=at)
        assert srv._sent_bytes(srv._with_display(out)) <= srv.PAGE_BUDGET + 1500
        assert out["stopped"] == "page_budget" if out["next_offset"] else "stopped" not in out
        got += [p for p, _ in _paths(out)]
        assert out["next_offset"] is None or out["next_offset"] == len(got)
        at, pages = out["next_offset"], pages + 1
    assert sorted(got) == sorted(r["path"] for r in rows) and pages > 2
    assert "_display" in json.dumps(out)


async def test_one_name_longer_than_a_page_still_moves_on(call, monkeypatch):
    _select(monkeypatch, [_row("/" + "n" * 60_000), _row("/z")])
    out = await _find(call, rows_as="names")
    assert out["next_offset"] == 1 and len(_paths(out)) == 1


async def test_a_first_page_that_is_not_the_end_names_it(call, monkeypatch):
    _select(monkeypatch, [_row(f"/d/f{i:04}") for i in range(300)])
    out = await _find(call)
    assert out["next_offset"] and out["names_note"] == srv.FIND_NAMES_OFFER.format(n=300)
    second = await _find(call, offset=200, limit=50)
    assert second["next_offset"] == 250 and "names_note" not in second
    assert "names_note" not in await _find(call, rows_as="names", limit=5)
    _select(monkeypatch, [_row("/d/f")])
    assert "names_note" not in await _find(call)


async def test_names_with_fields_or_full_is_refused(call, monkeypatch):
    _select(monkeypatch, ROWS)
    for more in ({"fields": ["size"]}, {"full": True}):
        with pytest.raises(ToolFailed, match="rows_as names gives names only"):
            await _find(call, rows_as="names", **more)


def test_the_earlier_files_offer_says_they_can_be_files_of_their_own():
    assert "deleted file of its own" in srv.EARLIER_FILES_NOTE and "likely_name" in srv.EARLIER_FILES_NOTE
