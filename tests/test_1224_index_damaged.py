"""An index build that could not read folders though every read was answered (cdexp 3287c588, source-failures): they are
damaged on the volume, so nothing says to build the index again."""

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
NEW = [srv.SOURCE_FAILURES_FEATURE]


@pytest.mark.parametrize("features, more, damaged", [
    (NEW, {}, True), (NEW, UNANSWERED, False), ([], {}, False), (None, {}, False), (NEW, {"status": "running"}, False)])
def test_only_a_finished_build_whose_every_read_was_answered_is_of_a_damaged_volume(monkeypatch, features, more, damaged):
    monkeypatch.setattr(srv, "_features_seen", features)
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
    monkeypatch.setattr(srv, "_features_seen", NEW)
    said = srv._index_seen({"id": "1-5", "kind": "index", "status": "done", "disk": "pc", "volume": "1", "finished": 6.0,
                            "message": "Indexed in 1s (9 names, 2 unreadable directories)"})
    assert said["incomplete_note"] == srv.INDEX_INCOMPLETE_NOTE


async def test_a_real_damaged_folder_is_not_built_again(call, cdexp_env, tmp_path):
    """ext4-inline, with the first entry of one of /large's blocks given a length of 0."""
    if srv.SOURCE_FAILURES_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp does not say what its source did not give")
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
    assert job["status"] == "done" and job["unreadable_paths"] == ["/large"] and job["incomplete_note"] == srv.INDEX_DAMAGED_NOTE
    listed = await call("cdexp_ls", disk="damagedext", volume=volume, path="/")
    assert listed["index_warning"] == srv.INDEX_DAMAGED_WARNING
