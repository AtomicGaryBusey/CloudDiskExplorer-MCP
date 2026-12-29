"""cdexp 0b4e55c7: what an ext entry is comes from its inode. Where the folder that names it says another type, entry_note says so, and the
entry is found, read and hashed as what its inode is."""

from __future__ import annotations

import hashlib
import lzma
import struct
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC


async def test_an_entry_is_what_its_inode_says(call, cdexp_env, tmp_path):
    if not (CDEXP_SRC / "tests" / "test_ext_types.py").exists():
        pytest.skip("this cdexp takes the type from the folder")
    data = bytearray(lzma.decompress((CDEXP_SRC / "tests" / "fixtures" / "ext4-fast-folder-x.img.xz").read_bytes()))
    changed = 0
    for name, kind, told in ((b"a", 1, 7), (b"d", 2, 1)):  # a file named as a link, a folder named as a file
        entry = struct.pack("<BB", len(name), kind) + name + b"\0"
        at = data.find(entry)
        while at >= 0:
            data[at + 1] = told
            changed += 1
            at = data.find(entry, at + 1)
    assert changed >= 2
    (tmp_path / "t.img").write_bytes(data)
    subprocess.run([str(CDEXP), "add", "exttypes", str(tmp_path / "t.img")], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "exttypes", "volume": "0"}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    kinds = {e["path"]: e["kind"] for e in (await call("cdexp_find", **on, pattern="*"))["entries"]}
    assert (kinds["/a"], kinds["/d"]) == ("file", "dir") and [p for p in kinds if p.startswith("/d/")]
    for path, folder, own in (("/a", "symbolic link", "file"), ("/d", "file", "folder")):
        entry = (await call("cdexp_stat", **on, path=path))["entry"]
        assert f"its folder names it as a {folder}, and its inode is a {own}'s" in entry["entry_note"]
    asked = await call("cdexp_find", **on, pattern="a", fields=["path", "kind"])
    assert [("entry_note" in e) for e in asked["entries"] if e["path"] == "/a"] == [True]
    [hashed] = (await call("cdexp_hash_files", **on, paths=["/a"]))["items"]
    size = (await call("cdexp_stat", **on, path="/a"))["entry"]["size"]
    assert (hashed["sha256"] == hashlib.sha256(b"").hexdigest()) is (size == 0) and "kind_note" not in hashed
