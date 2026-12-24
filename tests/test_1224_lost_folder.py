"""Entries under a folder whose own MFT record is damaged say what their path is (cdexp's ntfs-damaged-records)."""

from __future__ import annotations

import gzip
import struct
import subprocess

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


def test_only_a_path_below_such_a_folder_counts():
    rows = [{"path": p} for p in (FOLDER, "/$Orphan/a.txt", "/x" + FOLDER + "/a", "/$Orphan/(MFT record 7)/a", None)]
    assert srv._lost_folders([*rows, None, {}]) == {}
    assert srv._lost_folders([*rows, {"path": FOLDER + "/a/b"}])["lost_folder_rows"] == 1
