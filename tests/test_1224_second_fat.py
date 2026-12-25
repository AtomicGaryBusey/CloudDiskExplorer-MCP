"""cdexp e6049205 (second-fat-said): a FAT file read through the second FAT says so, beside its bytes, hash and matches."""

from __future__ import annotations

import gzip
import struct
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_r1221 import RECOVERY_READS, _recovering

import clouddiskexplorer_mcp.server as srv

BOTH = ("deleted-clusters-in-use", srv.SECOND_FAT_FEATURE)
SAID = {"links_from_second": 1, "links": 3}
NOT_KNOWN = {"links_from_second": None, "links": None}


@pytest.mark.parametrize("value, said", [
    ("1 3", SAID), ("3 3", {"links_from_second": 3, "links": 3}), ("4 3", NOT_KNOWN), ("0 3", NOT_KNOWN), ("", NOT_KNOWN),
    ("unknown", NOT_KNOWN), ("1 3 5", NOT_KNOWN), (None, None)])
def test_the_header_is_read_strictly_and_never_dropped(value, said):
    assert srv._second_fat({} if value is None else {"X-Cdexp-SECOND-Fat": value}) == ({"second_fat": said} if said else {})


@pytest.mark.parametrize("tool, args", RECOVERY_READS)
async def test_the_bytes_and_the_hash_say_it(call, monkeypatch, tool, args):
    _recovering(monkeypatch, {"X-Cdexp-Second-Fat": "1 3"}, features=BOTH)
    out = await call(tool, disk="pc", volume="1", **args)
    assert out["second_fat_note"] == srv.SECOND_FAT_NOTE and "recovery_note" not in out
    assert [i["second_fat"] for i in out.get("items", [out])] == [SAID] * len(args.get("paths") or args.get("items") or [1])
    _recovering(monkeypatch, {}, features=BOTH)
    assert "second_fat" not in str(await call(tool, disk="pc", volume="1", **args))


async def test_a_match_says_it(call, monkeypatch):
    ask = {"disk": "pc", "volume": "1", "path": "/a", "pattern": "ell"}
    _recovering(monkeypatch, {"X-Cdexp-Second-Fat": "1 3"}, features=BOTH)
    out = await call("cdexp_search_file", **ask)
    assert out["second_fat"] == SAID and out["second_fat_note"] == srv.SECOND_FAT_NOTE
    _recovering(monkeypatch, {}, features=BOTH)
    assert "second_fat" not in str(await call("cdexp_search_file", **ask))


@pytest.mark.parametrize("features", [BOTH, BOTH[:1]])
async def test_a_live_file_among_those_searched_says_it(call, monkeypatch, features):
    asked = _recovering(monkeypatch, {"X-Cdexp-Second-Fat": "1 3"}, features=features)

    async def found(*_a, **_k):
        return ([{"path": "/live", "ref": 1, "size": 5, "deleted": False, "kind": "file"}], False, True)

    monkeypatch.setattr(srv, "_select", found)
    out = await call("cdexp_search_files", disk="pc", volume="1", pattern="ell", name="*")
    new = features == BOTH
    assert asked == [new] and out["files"][0].get("second_fat") == (SAID if new else None)
    assert (srv.SECOND_FAT_NOTE in out.get("notes", [])) is new


async def test_a_page_of_hashes_leaves_room_for_both_notes(monkeypatch):
    """A page of deleted files and of live ones read through the second FAT has both notes: here every item has both."""
    _recovering(monkeypatch, {"X-Cdexp-Second-Fat": "9 9", "X-Cdexp-Recovery": "9 9"}, features=BOTH)
    hashed = []
    real = srv._download_resumed
    monkeypatch.setattr(srv, "_download_resumed", lambda *a, **k: hashed.append(1) or real(*a, **k))
    full = set()
    for length in range(1, 600, 3):
        hashed.clear()
        out = await srv.cdexp_hash_files("pc", "1", ["/" + "x" * length + f"{i:02}" for i in range(50)])
        assert len(hashed) == len(out["items"]), length  # none hashed and then given back
        full.add(len(out["items"]) == 50)
    assert full == {True, False}


async def test_a_real_file_whose_link_only_the_second_fat_has(call, cdexp_env, tmp_path):
    """fat32-names with TWO.TXT in clusters 200 and 300, and the first FAT's sector with that link zeroed."""
    if srv.SECOND_FAT_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp sends no X-Cdexp-Second-Fat")
    data = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "fat32-names.img.gz").read_bytes()))
    first, second, clusters = 512 + 32 * 512, 512 + 662 * 512, 512 + 1292 * 512
    root = clusters
    free = next(at for at in range(root, root + 512, 32) if not data[at])
    data[free:free + 32] = struct.pack("<11sB8xHHHHI", b"TWO     TXT", 0x20, 0, 0, 0x5000, 200, 1000)
    for fat in (first, second):
        struct.pack_into("<I", data, fat + 4 * 200, 300)
        struct.pack_into("<I", data, fat + 4 * 300, 0x0FFFFFFF)
    data[clusters + 198 * 512:clusters + 199 * 512] = b"a" * 512
    data[clusters + 298 * 512:clusters + 299 * 512] = b"b" * 512
    data[first + 512:first + 1024] = bytes(512)
    image = tmp_path / "second.img"
    image.write_bytes(data)
    subprocess.run([str(CDEXP), "add", "secondfat", str(image)], env=cdexp_env, check=True, capture_output=True)
    volume = next(v["label"] for v in (await call("cdexp_disk_info", disk="secondfat"))["volumes"] if v["fs_type"] == "fat")
    where = {"disk": "secondfat", "volume": volume}
    await call("cdexp_index_volume", **where, wait_seconds=60)
    said = {"links_from_second": 1, "links": 1}
    read = await call("cdexp_read_file", **where, path="/TWO.TXT", offset=508, max_bytes=8)
    assert read["second_fat"] == said and "aaaabbbb" in str(read)
    hashed = await call("cdexp_hash_files", **where, paths=["/TWO.TXT"])
    assert hashed["items"][0]["second_fat"] == said and hashed["second_fat_note"] == srv.SECOND_FAT_NOTE
    many = await call("cdexp_search_files", **where, pattern="abb", name="TWO.TXT")
    assert many["files"][0]["second_fat"] == said and srv.SECOND_FAT_NOTE in many["notes"]
    if "second-fat-entry-note" in (await srv._features() or []):  # cdexp says the same in its own words where nothing is read
        stat = await call("cdexp_stat", **where, path="/TWO.TXT")
        assert "second FAT" in (stat.get("entry_note") or stat["entry"]["entry_note"])
