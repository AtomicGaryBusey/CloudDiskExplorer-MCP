"""An index build that could not read folders, none for want of an answer from the source (its job's unanswered_dirs is 0):
they are damaged on the volume, so nothing says to build the index again. Without that count, it is not known."""

from __future__ import annotations

import gzip
import json
import struct
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

GAPS = {"id": "1-4", "kind": "index", "status": "done", "disk": "pc", "volume": "1", "finished": 5.0, "incomplete": True,
        "unreadable_dirs": 2, "unreadable_paths": ["/a"]}
UNANSWERED = {"source_failures": {"reads": 1, "files": 0, "paths": []}}
DAMAGE = {"unanswered_dirs": 0}


@pytest.mark.parametrize("more, damaged", [
    (DAMAGE, True), ({}, False), ({"unanswered_dirs": 1}, False), ({"unanswered_dirs": None}, False), ({"unanswered_dirs": False}, False),
    ({**DAMAGE, **UNANSWERED}, False), ({**DAMAGE, "status": "running"}, False)])
def test_only_a_finished_build_with_none_unanswered_is_of_a_damaged_volume(monkeypatch, more, damaged):
    """No unanswered_dirs, on a cdexp with source-failures too, is not known: never told not to build again."""
    monkeypatch.setattr(srv, "_features_seen", [srv.SOURCE_FAILURES_FEATURE])
    said = srv._index_seen({**GAPS, **more})
    assert said["incomplete_note"] == (srv.INDEX_DAMAGED_NOTE if damaged else srv.INDEX_INCOMPLETE_NOTE)
    if "status" not in more:
        warned = srv._index_gaps_warning("pc", "1", "/a")
        assert warned["index_warning"] == (srv.INDEX_DAMAGED_WARNING if damaged else srv.INDEX_WARNING)
        assert warned["unreadable_dirs"] == 2 and warned["not_read"] is True


def test_the_words_say_not_to_build_it_again():
    for words in (srv.INDEX_DAMAGED_NOTE, srv.INDEX_DAMAGED_WARNING):
        assert "rebuild: true" not in words and "damaged on the volume itself" in words and "eport that they could not be read" in words


def test_messages_alone_never_call_a_volume_damaged(monkeypatch):
    monkeypatch.setattr(srv, "_features_seen", [srv.SOURCE_FAILURES_FEATURE])
    said = srv._index_seen({"id": "1-5", "kind": "index", "status": "done", "disk": "pc", "volume": "1", "finished": 6.0,
                            "message": "Indexed in 1s (9 names, 2 unreadable directories)"})
    assert said["incomplete_note"] == srv.INDEX_INCOMPLETE_NOTE


async def test_a_real_damaged_folder_is_not_built_again_where_cdexp_counts_them(call, cdexp_env, tmp_path):
    """ext4-inline, with the first entry of one of /large's blocks given a length of 0."""
    fixtures = CDEXP_SRC / "tests" / "fixtures"
    data = bytearray(gzip.decompress((fixtures / "ext4-inline.img.gz").read_bytes()))
    names = json.loads((fixtures / "ext-directories.json").read_text(encoding="utf-8"))["ext4-inline"]
    name = next(p for p in names if p.startswith("/large/")).rsplit("/", 1)[1].encode()
    size = 1024 << struct.unpack_from("<I", data, 1024 + 24)[0]
    block = data.index(bytes([len(name), 1]) + name) // size * size
    struct.pack_into("<H", data, block + 4, 0)
    image = tmp_path / "damaged.img"
    image.write_bytes(data)
    subprocess.run([str(CDEXP), "add", "damagedext", str(image)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk="damagedext"))["volumes"][0]["label"]
    built = await call("cdexp_index_volume", disk="damagedext", volume=volume, wait_seconds=60)
    job = built["job"]
    assert job["status"] == "done" and job["unreadable_paths"] == ["/large"]
    counted = job.get("unanswered_dirs") == 0  # a cdexp whose index job does not have it: not known
    assert job["incomplete_note"] == (srv.INDEX_PART_NOTE if job.get("partial_dirs") else srv.INDEX_DAMAGED_NOTE if counted
                                      else srv.INDEX_INCOMPLETE_NOTE)
    listed = await call("cdexp_ls", disk="damagedext", volume=volume, path="/")
    assert listed["index_warning"] == (srv.INDEX_PART_WARNING if job.get("partial_dirs") else srv.INDEX_DAMAGED_WARNING if counted
                                       else srv.INDEX_WARNING)
