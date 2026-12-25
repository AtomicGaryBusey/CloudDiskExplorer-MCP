"""cdexp 10fbf9c0: a Btrfs tree block that is damaged is read from its second copy; what cdexp says of it reaches the agent."""

from __future__ import annotations

import gzip
import hashlib
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

NODE = 16384


@pytest.mark.parametrize("copies", [0, 1, 2])
async def test_what_a_damaged_tree_block_leaves_known_is_said(call, cdexp_env, tmp_path, copies):
    if "def damage_said" not in (CDEXP_SRC / "cdexp" / "btrfs.py").read_text(encoding="utf-8"):
        pytest.skip("this cdexp does not check Btrfs' tree blocks")
    raw = bytearray(gzip.open(CDEXP_SRC / "tests" / "fixtures" / "btrfs-plain.img.gz").read())
    places, at = [], -1
    while (at := raw.find(b"hello.txt", at + 1)) >= 0:
        places.append(at)
    blocks = sorted({p // NODE for p in places})
    assert len(blocks) == 2  # the top level's leaf and its second copy
    for place in places:
        if place // NODE in blocks[:copies]:
            raw[place] = ord("j")
    image = tmp_path / "btrfs.img"
    image.write_bytes(raw)
    name = f"btrfs-copies-{copies}"
    subprocess.run([str(CDEXP), "add", name, str(image)], env=cdexp_env, check=True, capture_output=True)
    built = await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=120)
    notes = (await call("cdexp_volume_info", disk=name, volume="0")).get("notes") or []
    found = await call("cdexp_find", disk=name, volume="0", pattern="*ello.txt")
    if copies == 2 and "partial_dirs" in built["job"]:
        assert built["job"]["partial_dirs"] == 3 and built["job"]["incomplete_note"] == srv.INDEX_PART_NOTE
        assert found["index_warning"] == srv.INDEX_PART_WARNING and found["partial_dirs"] == 3
        root = await call("cdexp_ls", disk=name, volume="0", path="/")
        assert root["not_read_note"] == srv.NOT_READ_PART_NOTE and len(root["entries"]) == 5
    entry = (await call("cdexp_stat", disk=name, volume="0", path="/dir/nested.txt"))["entry"]
    said = "damaged in the first copy and read from another" if copies == 1 else "damaged in every copy"
    for lines in (built.get("problems") or [], notes):
        assert [said in line for line in lines if "tree blocks" in line] == ([True] if copies else []), lines
    assert [e["name"] for e in found["entries"]] == ["jello.txt" if copies == 2 else "hello.txt"]
    assert ("damaged in every copy" in entry.get("entry_note", "")) == (copies == 2)
    if await srv._declared(srv.DAMAGE_PASSED_FEATURE):
        for tool, args in (("cdexp_read_file", {"path": "/dir/nested.txt"}), ("cdexp_hash_files", {"paths": ["/dir/nested.txt"]}),
                           ("cdexp_search_file", {"path": "/dir/nested.txt", "pattern": "nest"})):
            assert ("damage_passed_note" in await call(tool, disk=name, volume="0", **args)) == (copies == 2), tool
    assert ("index_warning" in found) == (copies == 2) and found.get("not_read", False) == (copies == 2)


async def test_a_hash_sets_row_says_it_too(call, cdexp_env, tmp_path):
    """hashset's note, shown where only a hash is asked for (the "Not done" of the second FAT's entry)."""
    if "def damage_said" not in (CDEXP_SRC / "cdexp" / "btrfs.py").read_text(encoding="utf-8"):
        pytest.skip("this cdexp does not check Btrfs' tree blocks")
    raw = gzip.open(CDEXP_SRC / "tests" / "fixtures" / "btrfs-plain.img.gz").read()
    image = tmp_path / "btrfs.img"
    image.write_bytes(raw.replace(b"hello.txt", b"jello.txt"))  # in both copies
    listed = tmp_path / "set.txt"
    listed.write_text(hashlib.sha256(b"nested\n").hexdigest() + "\n")
    for args in (["add", "btrfs-set", str(image)], ["hashsets", "add", "btrfs-set", str(listed), "--known-good"]):
        subprocess.run([str(CDEXP), *args], env=cdexp_env, check=True, capture_output=True)
    try:
        await call("cdexp_index_volume", disk="btrfs-set", volume="0", wait_seconds=120)
        job = (await call("cdexp_run_analysis", disk="btrfs-set", volume="0", kind="hashset", wait_seconds=120,
                          options={"show": "all", "sets": ["btrfs-set"]}))["job"]
        page = await call("cdexp_job_results", job_id=job["id"], columns=["path", "sha256"])
        row = next(r for r in page["rows"] if r["path"] == "/dir/nested.txt")
        assert row["sha256"] == hashlib.sha256(b"nested\n").hexdigest() and "damaged in every copy" in row["note"]
    finally:
        subprocess.run([str(CDEXP), "hashsets", "remove", "btrfs-set"], env=cdexp_env, check=True, capture_output=True)


@pytest.mark.parametrize("which, mark", [("contents", "damage_passed"), ("checksums", "sectors_unchecked"), (None, None)])
async def test_a_files_sectors_are_held_against_their_checksums(call, monkeypatch, cdexp_env, tmp_path, which, mark):
    """cdexp e9a1adac: a byte changed in the file's contents, or in both copies of the checksum tree's block."""
    if not await srv._declared(srv.BTRFS_CONTENTS_FEATURE):
        pytest.skip("this cdexp does not check Btrfs files' contents")
    big = bytes(range(256)) * 4096  # /big.bin of cdexp's fixture
    raw = bytearray(gzip.open(CDEXP_SRC / "tests" / "fixtures" / "btrfs-plain.img.gz").read())
    at = raw.find(big[:8192])
    assert at > 0
    if which == "contents":
        raw[at + 3 * 4096 + 7] ^= 1
    if which == "checksums":  # the checksum tree is tree 7: a leaf's owner, at 88 of its header, level 0 at 100
        leaves = [n for n in range(0, len(raw), NODE) if raw[n + 88:n + 96] == (7).to_bytes(8, "little") and raw[n + 100] == 0
                  and int.from_bytes(raw[n + 96:n + 100], "little")]
        assert leaves
        for n in leaves:
            raw[n + 32 + 16 + 8 + 8 + 1] ^= 1  # within the chunk tree's ID, which only the block's own checksum covers
    image = tmp_path / "btrfs.img"
    image.write_bytes(raw)
    name = f"btrfs-sectors-{which}"
    subprocess.run([str(CDEXP), "add", name, str(image)], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=120)
    out = await call("cdexp_hash_files", disk=name, volume="0", paths=["/big.bin"])
    item, = out["items"]
    assert [m for m in srv.DAMAGE_NOTES if m in item] == ([mark] if mark else []), out
    assert [m for m in srv.DAMAGE_NOTES if f"{m}_note" in out] == ([mark] if mark else [])
    assert (item["sha256"] == hashlib.sha256(big).hexdigest()) == (which != "contents")
    monkeypatch.setattr(srv, "DAMAGE_READ_AHEAD", 0)  # and the entry, asked again, says it as the header did
    await srv._damage_later(told := {}, item["bytes"], name, "0", {"path": "/big.bin"})
    assert srv._damage_passed(told) == ({mark: True} if mark else {})
