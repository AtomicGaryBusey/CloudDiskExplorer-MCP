"""cdexp 10fbf9c0: a Btrfs tree block that is damaged is read from its second copy; what cdexp says of it reaches the agent."""

from __future__ import annotations

import gzip
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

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
    entry = (await call("cdexp_stat", disk=name, volume="0", path="/dir/nested.txt"))["entry"]
    said = "damaged in the first copy and read from another" if copies == 1 else "damaged in every copy"
    for lines in (built.get("problems") or [], notes):
        assert [said in line for line in lines if "tree blocks" in line] == ([True] if copies else []), lines
    assert [e["name"] for e in found["entries"]] == ["jello.txt" if copies == 2 else "hello.txt"]
    assert ("damaged in every copy" in entry.get("entry_note", "")) == (copies == 2)
    assert ("index_warning" in found) == (copies == 2) and found.get("not_read", False) == (copies == 2)
