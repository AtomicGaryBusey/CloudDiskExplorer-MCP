"""cdexp d8cc5578: a FAT file whose 8.3 entry was overwritten (its long name is left) is no empty file of 1980: nothing but its name is known.
Each tool says so or refuses."""

from __future__ import annotations

import gzip
import json
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed
from test_export import export_root  # noqa: F401

import clouddiskexplorer_mcp.server as srv

NAME = "/A long file name.txt"
LOST = "the 8.3 entry that should follow its long name holds nothing or is a deleted one: its size, times and contents are not known"


async def test_every_tool_says_it_of_a_real_volume(call, cdexp_env, tmp_path, export_root):  # noqa: F811
    if "NO_SHORT_ENTRY" not in (CDEXP_SRC / "cdexp" / "unread.py").read_text(encoding="utf-8"):
        pytest.skip("this cdexp lists such a file as an empty one")
    data = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "floppy-1440.img.gz").read_bytes()))
    refs = {}
    for name in ("fatwhole", "fatlost"):
        image = tmp_path / f"{name}.img"
        if refs:
            at = int(refs[NAME])
            assert at % 512 == 0 and data[at - 32 + 11] == 0x0F  # the long name is in the sector before
            data[at:at + 512] = bytes(512)
        image.write_bytes(data)
        subprocess.run([str(CDEXP), "add", name, str(image)], env=cdexp_env, check=True, capture_output=True)
        [volume] = [v["label"] for v in (await call("cdexp_disk_info", disk=name))["volumes"]]
        on = {"disk": name, "volume": volume}
        built = await call("cdexp_index_volume", **on, wait_seconds=60)
        listed = await call("cdexp_ls", **on, path="/")
        refs = refs or {e["path"]: e["ref"] for e in listed["entries"]}
    assert LOST in json.dumps(built["problems"]) and "/" in built["job"]["unreadable_paths"]
    [entry] = [e for e in listed["entries"] if e["path"] == NAME]
    assert entry["kind"] == "other" and LOST in entry["entry_note"]
    stat = await call("cdexp_stat", **on, path=NAME)
    assert LOST in stat["entry"]["entry_note"]
    assert LOST in json.dumps(await call("cdexp_find", **on, pattern="A long file name.txt", kind=["other"], fields=["size"]))
    assert "1980" not in json.dumps([entry, stat])
    none = await call("cdexp_find", **on, pattern="zz*")  # "/" was read in part, by damage: no rebuild brings the rest back
    assert none["matched"] == 0 and none["not_read_note"] == srv.FIND_DAMAGED_NONE
    with pytest.raises(ToolFailed) as missing:
        await call("cdexp_stat", **on, path="/gone.txt")
    assert srv.NOT_FOUND_DAMAGED_NOTE in str(missing.value) and srv.NOT_FOUND_UNREAD_NOTE not in str(missing.value)
    assert (await call("cdexp_find", **on, pattern="zz*", under="/gone"))["not_read_note"] == srv.FIND_DAMAGED_NONE
    for tool, given in [("cdexp_read_file", {}), ("cdexp_search_file", {"pattern": "x"})]:
        with pytest.raises(ToolFailed, match="its size, times and contents are not known"):
            await call(tool, **on, path=NAME, **given)
    for tool in ("cdexp_read_files", "cdexp_hash_files"):
        [item] = (await call(tool, **on, paths=[NAME]))["items"]
        assert LOST in item["error"] and not {"sha256", "content", "data"} & set(item)
    whole = (await call("cdexp_export", **on, paths=["/"], folder="all", purpose="a test", wait_seconds=30))["export"]
    assert whole["left_out"] == {"other": 1} and "whose record on the disk is lost" in whole["left_out_note"]
    assert NAME not in [f["path"] for f in whole["exported"]]
    named = (await call("cdexp_export", **on, paths=[NAME], folder="named", purpose="a test", wait_seconds=30))["export"]
    assert [f["path"] for f in named["not_exported"]] == [NAME] and LOST in named["not_exported"][0]["reason"]
