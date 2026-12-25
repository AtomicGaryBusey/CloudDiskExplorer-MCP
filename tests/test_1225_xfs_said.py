"""cdexp bccfce8e (xfs-checksums-said): an XFS file whose inode fails its checksum is marked in a read, a hash and an export."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

WRONG = "its checksum is wrong, so it was damaged or changed after Linux wrote it"


@pytest.mark.parametrize("words", [
    f"inode 131 at byte 67072 of the volume: {WRONG}",
    f"inode 131 at byte 67072 of the volume: {WRONG}. 2 more finding(s) on what it is read through (check-volume lists them)",
    "inode 131 at byte 67072 of the volume says that it is of version 2, which a version 5 volume does not have",
    f"inode 131: a block of its list of extents at byte 4096 of the volume: {WRONG}",
    "inode 131: a block of its list of extents is not in the volume",
    "inode 131: its list of extents has level 9 and 3 records, which cannot be",
    "inode 131: an extent of 4 blocks at file system block 99 is not in the volume"])
def test_each_xfs_sentence_is_damage(words):
    assert srv._row_damage({"notes": f"saved as a_1; {words}"}) == {"read_past_damage": words}
    assert srv._damage_passed({"X-Cdexp-Damage-Passed": srv.quote(words)}) == {"damage_passed": True}


@pytest.mark.parametrize("words", ["inode 131 of 200", "inode 131: more than 9 extents: the rest not followed"])
def test_other_words_of_an_inode_are_not(words):
    assert srv._row_damage({"notes": words}) == {}


@pytest.mark.parametrize("harmed", [False, True])
async def test_a_file_whose_inode_was_changed(call, cdexp_env, tmp_path, monkeypatch, harmed):
    if not await srv._declared("xfs-checksums-said"):
        pytest.skip("this cdexp does not say it of a file")
    raw = bytearray(lzma.open(CDEXP_SRC / "tests" / "fixtures" / "xfs-deleted.img.xz").read())
    image, root, name = tmp_path / "xfs.img", tmp_path / "out", f"xfs-said-{harmed}"
    image.write_bytes(raw)

    async def add(as_name):
        subprocess.run([str(CDEXP), "add", as_name, str(image)], env=cdexp_env, check=True, capture_output=True)
        await call("cdexp_index_volume", disk=as_name, volume="0", wait_seconds=120)
    await add(f"{name}-whole")
    files = [f for f in (await call("cdexp_find", disk=f"{name}-whole", volume="0", kind=["file"]))["entries"] if f["size"]]
    file, other = files[0], files[1]
    inode = int(file["ref"]).to_bytes(8, "big")
    at = next(a for a in range(0, len(raw), 512) if raw[a:a + 2] == b"IN" and raw[a + 152:a + 160] == inode)
    raw[at + 47] ^= harmed  # in a time of it
    image = tmp_path / "xfs-2.img"
    image.write_bytes(raw)
    await add(name)
    where = {"disk": name, "volume": "0"}
    read = await call("cdexp_read_file", **where, path=file["path"])
    hashed = await call("cdexp_hash_files", **where, paths=[file["path"], other["path"]])
    marks = {f["path"]: f.get("damage_passed") for f in hashed["items"]}
    assert marks == {file["path"]: True if harmed else None, other["path"]: None}
    assert read.get("damage_passed") == marks[file["path"]]
    root.mkdir(mode=0o700)
    monkeypatch.setenv("CDEXP_MCP_EXPORT_ROOT", str(root))
    out = (await call("cdexp_export", **where, paths=[file["path"], other["path"]], folder="x", purpose="test", wait_seconds=60))["export"]
    said = {f["path"]: f.get("read_past_damage") for f in out["exported"]}
    assert out["verified"] == 2 and said[other["path"]] is None and out.get("read_past_damage") == (1 if harmed else None)
    assert (WRONG in said[file["path"]]) if harmed else said[file["path"]] is None
