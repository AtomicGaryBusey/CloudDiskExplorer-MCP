"""Entries under a folder whose own MFT record is damaged say what their path is (cdexp's ntfs-damaged-records)."""

from __future__ import annotations

import gzip
import struct
import subprocess
import tarfile

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

FOLDER = "/$Orphan/(MFT record 64, sequence 1)"


@pytest.fixture
async def damaged(call, cdexp_env, tmp_path):
    if "ntfs-damaged-records" not in (await srv._features() or []):
        pytest.skip("this cdexp does not list what is left around damaged MFT records")
    image = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ntfs-slack.img.gz").read_bytes()))
    sector, per_cluster = struct.unpack_from("<HB", image, 11)
    record = struct.unpack_from("<Q", image, 48)[0] * sector * per_cluster + 64 * 1024  # the folder /big
    image[record + 20:record + 1024] = b"\xff" * 1004
    path = tmp_path / "lost.img"
    path.write_bytes(image)
    subprocess.run([str(CDEXP), "add", "lostfolder", str(path)], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk="lostfolder", volume="0", wait_seconds=60)
    return {"disk": "lostfolder", "volume": "0"}


async def test_what_lies_under_a_lost_folder_says_so(call, damaged):
    listed = await call("cdexp_ls", path=FOLDER, limit=3, **damaged)
    found = await call("cdexp_find", pattern="file-001.txt", **damaged)
    one = await call("cdexp_stat", path=FOLDER + "/file-001.txt", **damaged)
    assert (listed["lost_folder_rows"], found["lost_folder_rows"], one["lost_folder_rows"]) == (3, 1, 1)
    assert {o["lost_folder_note"] for o in (listed, found, one)} == {srv.LOST_FOLDER_NOTE}
    assert found["entries"][0]["path"] == FOLDER + "/file-001.txt" and found["entries"][0]["deleted"] is False


async def test_the_volume_says_how_many_records_are_damaged(call, damaged):
    if "index-warnings-kept" not in (await srv._features() or []):
        pytest.skip("this cdexp keeps an index build's warnings in its log only")
    volume = (await call("cdexp_disk_info", disk=damaged["disk"]))["volumes"][0]
    built = await call("cdexp_index_volume", rebuild=True, wait_seconds=60, **damaged)
    assert volume["problems"] == built["problems"] and volume["problem_count"] == 3
    for said, problem in zip(("could not be parsed", "hold nothing that can be read", "1 folder(s) whose MFT record is damaged"),
                             volume["problems"], strict=True):
        assert said in problem


async def test_the_folder_itself_and_other_entries_do_not(call, damaged):
    orphans = await call("cdexp_ls", path="/$Orphan", **damaged)
    assert "is damaged" in orphans["entries"][0]["entry_note"] and "lost_folder_rows" not in orphans
    assert "lost_folder_rows" not in await call("cdexp_ls", path="/other", **damaged)


async def test_the_names_view_says_it_too(call, damaged):
    named = await call("cdexp_find", pattern="file-00*", rows_as="names", **damaged)
    assert named["lost_folder_rows"] == sum(len(f["names"]) for f in named["entries_by_folder"]) > 1
    assert named["lost_folder_note"] == srv.LOST_FOLDER_NOTE


async def test_a_full_names_page_has_room_for_the_note(call, damaged, monkeypatch):
    monkeypatch.setattr(srv, "PAGE_BUDGET", 4000)
    monkeypatch.setattr(srv, "FIND_NAMES_ROOM", 700)
    named = await call("cdexp_find", pattern="file-*", rows_as="names", **damaged)
    assert named["stopped"] == "page_budget" and named["lost_folder_rows"] and srv._sent_bytes(named) <= 4000


async def test_only_a_path_below_such_a_folder_counts(call, damaged):
    rows = [{"path": p} for p in (FOLDER, "/$Orphan/a.txt", "/x" + FOLDER + "/a", "/$Orphan/(MFT record 7)/a", None)]
    assert await srv._lost_folders([*rows, None, {}], *damaged.values()) == {}
    assert (await srv._lost_folders([*rows, {"path": FOLDER + "/a/b"}], *damaged.values()))["lost_folder_rows"] == 1


async def test_a_folder_of_that_name_on_the_disk_is_no_lost_folder(call, cdexp_env, tmp_path):
    path = tmp_path / "spoof.tar"
    with tarfile.open(path, "w") as tar:
        tar.addfile(tarfile.TarInfo(FOLDER[1:] + "/a.txt"))
    subprocess.run([str(CDEXP), "add", "spoofed", str(path)], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk="spoofed", volume="0", wait_seconds=60)
    found = await call("cdexp_find", pattern="a.txt", disk="spoofed", volume="0")
    assert found["entries"][0]["path"] == FOLDER + "/a.txt" and "lost_folder_rows" not in found


async def test_a_folder_that_cannot_be_asked_of_is_counted_apart(monkeypatch):
    asked = []

    async def get(*_segments, params=None):
        asked.append(params["path"])
        if params["path"].endswith("(MFT record 1, sequence 1)"):
            raise RuntimeError("no")
        return {"entry_note": srv.LOST_FOLDER_MARK + "is lost" if params["path"].endswith("(MFT record 2, sequence 1)") else None}, {}

    monkeypatch.setattr(srv.client, "get", get)
    rows = [{"path": f"/$Orphan/(MFT record {n}, sequence 1)/a"} for n in range(1, srv.LOST_FOLDERS_ASKED + 3)]
    assert await srv._lost_folders(rows * 2, "d", "0") == {
        "lost_folder_rows": 2, "lost_folder_note": srv.LOST_FOLDER_NOTE,
        "lost_folder_unchecked_rows": 6, "lost_folder_unchecked_note": srv.LOST_FOLDER_UNCHECKED_NOTE}
    assert len(asked) == srv.LOST_FOLDERS_ASKED
    # Nine folders of the disk's own with such names, and one that cannot be looked at: nothing is said to be damaged.
    assert "lost_folder_rows" not in await srv._lost_folders(rows[2:], "d", "0") and "lost_folder_rows" not in await srv._lost_folders(rows[:1], "d", "0")
    assert await srv._lost_folders(rows[2:4], "d", "0") == {} and "damaged, but a folder on the disk" in srv.LOST_FOLDER_UNCHECKED_NOTE
