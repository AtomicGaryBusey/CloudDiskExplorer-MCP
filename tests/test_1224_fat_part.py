"""A FAT folder that cdexp read in part (feature fat-damaged-folders) is not said to be listed as empty."""

from __future__ import annotations

import gzip
import struct
import subprocess
from urllib.parse import quote

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv


async def test_a_folder_read_in_part_says_so(call, cdexp_env, tmp_path):
    if "fat-damaged-folders" not in (await srv._features() or []):
        pytest.skip("this cdexp does not list what is left of a damaged FAT folder")
    image = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "floppy-1440.img.gz").read_bytes()))
    sector, _, reserved, fats, _, _, _, fat = struct.unpack_from("<HBHBHHBH", image, 11)
    root = (reserved + fats * fat) * sector
    image[root + 64:root + 128] = b"\xff\x01\x9c" * 21 + b"\x07"  # the root folder's third and fourth entries
    path = tmp_path / "part.img"
    path.write_bytes(image)
    subprocess.run([str(CDEXP), "add", "fatpart", str(path)], env=cdexp_env, check=True, capture_output=True)
    built = await call("cdexp_index_volume", disk="fatpart", volume="0", wait_seconds=60)
    assert built["job"]["unreadable_paths"] == ["/"] and "read in part" in built["job"]["incomplete_note"]
    out = await call("cdexp_ls", disk="fatpart", volume="0", path="/")
    assert "README.TXT" in [e["name"] for e in out["entries"]] and "in part" in out["note"]
    assert out["not_read"] is True and out["not_read_note"] == srv.NOT_READ_PART_NOTE and out["total_at_least"] is True
    srv._incomplete.clear()  # a server that did not see the build
    assert (await call("cdexp_ls", disk="fatpart", volume="0", path="/"))["not_read_note"] == srv.NOT_READ_PART_NOTE


@pytest.mark.parametrize("note, flag, said", [
    ("this directory could not be read when the index was built (in part: x): y", "1", True),
    ("this directory could not be read when the index was built (in part: x): y", "0", False),
    ("another note; this directory could not be read when the index was built (in part: x): y", "1", True),
    ("this directory could not be read when the index was built (timeout; in part: x): y", "1", False),
    ("/this directory could not be read when the index was built (in part: x): y", "1", False),  # a folder's own name
    # its words since cdexp 9c84d85d (partial-dirs)
    ("this directory was read in part when the index was built (x): some of its entries can be missing", "1", True),
    ("another note; this directory was read in part when the index was built (x): y", "1", True),
    ("this directory was read in part when the index was built (x): y", "0", False),
    ("/this directory was read in part when the index was built (x): y", "1", False),
    (None, "1", False)])
async def test_only_cdexps_own_words_on_this_folder_count(call, monkeypatch, note, flag, said):
    async def get(*segments, **kwargs):
        if segments[-1] == "ls":
            return [], {srv.UNREAD_HEADER: flag, **({"X-Cdexp-Note": quote(note)} if note else {})}
        return {"features": [srv.UNREAD_FLAG], "volumes": []}, {}

    async def declared(feature):
        return feature == srv.UNREAD_FLAG
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_declared", declared)
    out = await call("cdexp_ls", disk="d", volume="0", path="/a")
    assert (out.get("not_read_note") == srv.NOT_READ_PART_NOTE) is said
