"""cdexp 900dd255: on HFS+, a damaged attributes file made every file with an extended attribute an empty one, with an empty file's hash."""

from __future__ import annotations

import gzip
import hashlib
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

UNREAD = "its extended attributes could not be read, and are not listed"


async def test_a_damaged_attributes_file_leaves_the_files_their_contents(call, cdexp_env, tmp_path):
    if UNREAD not in "".join(p.read_text(encoding="utf-8") for p in (CDEXP_SRC / "cdexp").glob("*.py")):
        pytest.skip("this cdexp gives such files as empty")
    raw = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "hfs-finder.img.gz").read_bytes()))
    named = "com.apple".encode("utf-16-be")
    found = {}
    for name in ("sound", "harmed"):
        if name == "harmed":  # the first sector of the attributes' first leaf node
            at = raw.index(named) // 4096 * 4096
            raw[at:at + 512] = bytes(512)
        (tmp_path / f"{name}.img").write_bytes(raw)
        subprocess.run([str(CDEXP), "add", f"hfs-{name}", str(tmp_path / f"{name}.img")], env=cdexp_env, check=True, capture_output=True)
        on = {"disk": f"hfs-{name}", "volume": "0"}
        await call("cdexp_index_volume", **on, wait_seconds=60)
        size = (await call("cdexp_find", **on, pattern="old.txt", fields=["size"]))["entries"][0]
        [item] = (await call("cdexp_hash_files", **on, paths=["/old.txt"]))["items"]
        found[name] = (size["size"], item["bytes"], item["sha256"])
        assert (UNREAD in size.get("entry_note", "")) is (name == "harmed")
    assert found["harmed"] == found["sound"] and found["sound"][0] > 0
    assert found["harmed"][2] != hashlib.sha256().hexdigest()
