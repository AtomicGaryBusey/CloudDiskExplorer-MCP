"""cdexp 4209abdd: an ext file whose inode reads as zeros (a bad sector copied as zeros) is no empty file: nothing but its name is known. Each
tool says so or refuses, and a size of 0 asked for alone brings the reason."""

from __future__ import annotations

import gzip
import json
import subprocess

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

LOST = "its inode holds nothing, as where it was overwritten: its size, times and contents are not known"
FIND = """
import sys
from cdexp import cli, disk
volume = disk.volumes(cli.open_any(sys.argv[1]))[0]
raw = volume.fs.get(sys.argv[2]).inode.dumps()[:volume.fs.sb.s_inode_size]
data = open(sys.argv[1], "rb").read()
assert data.count(raw) == 1
print(data.find(raw), len(raw))
"""


@pytest.mark.parametrize("field", ["size", "kind", "link", "owner", "unix_owner", "times", "mtime", "atime"])
def test_the_note_comes_with_a_field_that_it_bears_on(field):
    entry = {"path": "/a", "ref": 5, "size": 0, "entry_note": LOST}
    assert srv._shape(entry, False, [field])["entry_note"] == LOST
    assert "entry_note" not in srv._shape({**entry, "entry_note": None}, False, [field])
    assert srv._shape(entry, False, ["ref"]) == {"path": "/a", "ref": 5}


async def test_every_tool_says_it_of_a_real_volume(call, cdexp_env, tmp_path):
    if "inode_lost" not in (CDEXP_SRC / "cdexp" / "files.py").read_text(encoding="utf-8"):
        pytest.skip("this cdexp lists such a file as an empty one")
    image = tmp_path / "x.img"
    data = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ext4-inline.img.gz").read_bytes()))
    image.write_bytes(data)
    for path in ("/bytes-1", "/several"):
        found = subprocess.run([str(CDEXP_PYTHON), "-c", FIND, str(image), path], env=cdexp_env, check=True, capture_output=True, text=True)
        at, size = map(int, found.stdout.split())
        data[at:at + size] = bytes(size)
    image.write_bytes(data)
    subprocess.run([str(CDEXP), "add", "lostinode", str(image)], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "lostinode", "volume": "0"}
    built = await call("cdexp_index_volume", **on, wait_seconds=60)
    assert f"/bytes-1: {LOST}" in built["problems"] and built["job"]["unreadable_paths"] == ["/several"]
    entries = {e["path"]: e for e in (await call("cdexp_ls", **on, path="/"))["entries"]}
    assert [(entries[p]["kind"], entries[p]["entry_note"]) for p in ("/bytes-1", "/several")] == [("file", LOST), ("dir", LOST)]
    assert entries["/bytes-0"]["size"] == 0 and "entry_note" not in entries["/bytes-0"]  # a file that is empty
    assert (await call("cdexp_ls", **on, path="/several"))["not_read"] is True
    for how in ({}, {"rows_as": "table"}):
        assert LOST in json.dumps(await call("cdexp_find", **on, pattern="bytes-1", fields=["size"], **how))
    assert (await call("cdexp_stat", **on, path="/bytes-1"))["entry"]["entry_note"] == LOST
    for tool, given in [("cdexp_read_file", {"path": "/bytes-1"}), ("cdexp_search_file", {"path": "/bytes-1", "pattern": "x"})]:
        with pytest.raises(ToolFailed, match="its inode holds nothing"):
            await call(tool, **on, **given)
    for tool in ("cdexp_read_files", "cdexp_hash_files"):
        [item] = (await call(tool, **on, paths=["/bytes-1"]))["items"]
        assert LOST in item["error"] and not {"sha256", "content"} & set(item)
    [skipped] = (await call("cdexp_search_files", **on, pattern="x", name="bytes-1"))["files_skipped"]
    assert LOST in skipped["error"]
