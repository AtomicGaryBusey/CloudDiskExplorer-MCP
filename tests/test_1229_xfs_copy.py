"""cdexp 7e9ca69b: an XFS volume that lost its superblock, alone or with the inode header after it, opens by a copy. Its files are the ones it had
before, with their contents, and the answers say how it was opened."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC


@pytest.mark.parametrize("lost", [1, 8])  # sectors: 8 are one of a disk with sectors of 4,096 bytes
async def test_its_files_are_the_same_and_it_says_how_it_was_opened(call, cdexp_env, tmp_path, lost):
    if not (CDEXP_SRC / "tests" / "test_xfs_group_headers.py").exists():
        pytest.skip("this cdexp does not open such a volume")
    data = bytearray(lzma.decompress((CDEXP_SRC / "tests" / "fixtures" / "xattrs-xfs5.img.xz").read_bytes()))
    seen = {}
    for name in (f"xfswhole{lost}", f"xfslost{lost}"):
        if seen:
            data[:lost * 512] = bytes(lost * 512)
        image = tmp_path / f"{name}.img"
        image.write_bytes(data)
        subprocess.run([str(CDEXP), "add", name, str(image)], env=cdexp_env, check=True, capture_output=True)
        [volume] = [v["label"] for v in (await call("cdexp_disk_info", disk=name))["volumes"] if v["fs_type"] == "xfs"]
        on = {"disk": name, "volume": volume}
        built = await call("cdexp_index_volume", **on, wait_seconds=60)
        found = await call("cdexp_find", **on, pattern="*", kind=["file"])
        paths = [e["path"] for e in found["entries"]]
        assert paths and found["next_offset"] is None
        hashed = await call("cdexp_hash_files", **on, paths=paths[:20])
        seen[name] = [(e["path"], e["size"], e["ref"]) for e in found["entries"]], [(i["path"], i["sha256"]) for i in hashed["items"]]
    assert seen[f"xfswhole{lost}"] == seen[f"xfslost{lost}"]
    said = " ".join(built["problems"])
    assert "the superblock of an XFS volume, at byte 0, is all zeros: opened by the copy of it at byte" in said
    assert ("inode header (AGI) of its first allocation group" in said) is (lost == 8)
    assert "journal_warning" not in found and "journal_unknown" not in found
