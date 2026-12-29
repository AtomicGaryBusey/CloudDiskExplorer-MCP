"""A device or a pipe is hashed, read and searched as no data, and says that it is no empty file."""

from __future__ import annotations

import lzma
import inspect
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

SEARCH = {name: p.default for name, p in inspect.signature(srv.cdexp_search_file).parameters.items() if p.default is not p.empty}
SEARCH.update(disk="d", volume="0", path="/a")
NOTHING = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


async def test_a_pipe_and_a_device_are_no_empty_files(call, cdexp_env, tmp_path, monkeypatch):
    (tmp_path / "x.img").write_bytes(lzma.decompress((CDEXP_SRC / "tests" / "fixtures" / "jffs2-kernel.img.xz").read_bytes()))
    subprocess.run([str(CDEXP), "add", "hashother", str(tmp_path / "x.img")], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "hashother", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    entries = (await call("cdexp_find", **on, pattern="*", kind=["other", "file"], limit=500))["entries"]
    others = [e["path"] for e in entries if e["kind"] == "other"]
    assert {p.rpartition("/")[2] for p in others} >= {"null", "fifo"}
    whole = next(e["path"] for e in entries if e["kind"] == "file" and e["size"])
    out = await call("cdexp_hash_files", **on, paths=[*others, whole])
    assert [(i["sha256"], i["kind"], i["data_is"]) for i in out["items"][:-1]] == [(NOTHING, "other", "empty")] * len(others)
    assert "kind" not in out["items"][-1] and out["items"][-1]["sha256"] != NOTHING
    assert out["kind_note"] == srv.NO_FILE_NOTE
    assert "kind_note" not in await call("cdexp_hash_files", **on, paths=[whole])
    for tool, given in [("cdexp_read_file", {}), ("cdexp_search_file", {"pattern": "x"})]:
        said = await call(tool, **on, path=others[0], **given)
        assert (said["kind"], said["kind_note"]) == ("other", srv.NO_FILE_NOTE)
        assert "kind_note" not in await call(tool, **on, path=whole, **given)
    past = await call("cdexp_read_file", **on, path=whole, offset=1 << 30)
    assert past["bytes"] == 0 and "kind_note" not in past
    monkeypatch.setattr(srv, "_download_kind", lambda *_a, **_k: {"kind": "other"})  # of an entry that has bytes
    assert "kind_note" not in await call("cdexp_read_file", **on, path=whole)
    monkeypatch.undo()
    assert (await call("cdexp_read_files", **on, paths=[others[0]]))["kind_note"] == srv.NO_FILE_NOTE


@pytest.mark.parametrize("kind, chunks, said", [("other", (), True), ("other", (b"abc",), False), ("file", (), False)])
async def test_a_search_says_it_only_where_there_was_nothing(monkeypatch, kind, chunks, said):
    async def yes(*_a):
        return True

    searched = []

    async def stream(*_a, told, **_k):
        told["X-Cdexp-Kind"] = kind
        searched.append(1)
        return sum(map(len, chunks)), True, None, [], {"utf16": False}
    monkeypatch.setattr(srv, "_declared", yes)
    monkeypatch.setattr(srv, "_search_stream", stream)
    monkeypatch.setattr(srv, "_text_logs_note", nothing)
    monkeypatch.setattr(srv, "_log_time_note", nothing)
    out = await srv.cdexp_search_file(**{**SEARCH, "pattern": "x"})
    assert searched and ("kind_note" in out) is said is (out.get("kind") == "other")


async def nothing(*_a):
    return {}


async def test_a_file_that_is_empty_is_only_that(call, monkeypatch):
    items = [{"path": "/a", "bytes": 0}, {"path": "/l", "kind": "symlink", "bytes": 0}, {"path": "/o", "kind": "other", "bytes": 3}]
    assert "kind_note" not in srv._batch(items, ["/a", "/l", "/o"], "not_hashed")


def _cdexp(monkeypatch, kind, chunks=()):
    """cdexp's answers: every entry of this kind, with these bytes. The paths read, in order."""
    read = []

    async def get(*parts, params=None, **_k):
        read.append(params["path"])
        return {"kind": kind, "size": 0}, {}

    async def post(*_a, **_k):
        return {"ticket": "t"}

    async def stream(*_a, **_k):
        for chunk in chunks:
            yield chunk

    async def old(*_a):
        return False
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_download_resumed", stream)
    monkeypatch.setattr(srv, "_declared", old)  # no marks, whose room would hide what is short here
    return read


async def _hashed(paths):
    return await srv.cdexp_hash_files(disk="d", volume="0", paths=paths, max_bytes=9, crc32=False, max_seconds=60, deleted=False)


async def test_only_an_entry_of_that_kind_that_gave_nothing(monkeypatch):
    for kind, chunks, said in [("file", (), False), ("dir", (), False), ("other", (b"abc",), False), ("other", (), True)]:
        _cdexp(monkeypatch, kind, chunks)
        out = await _hashed(["/a"])
        assert (out["items"][0].get("kind") == "other") is said is ("kind_note" in out)


async def test_a_page_of_such_entries_is_not_hashed_and_then_given_back(monkeypatch):
    """The room kept for an entry counts its kind and the note, so none that was read is dropped, nor the list of the rest."""
    read = _cdexp(monkeypatch, "other")
    for length in range(100, 420):
        read.clear()
        out = await _hashed([f"/{n:03}" + "x" * length for n in range(100)])
        assert len(out["items"]) == len(read) and out["kind_note"] and (len(read) == 1 or out["not_hashed"] is not None)
