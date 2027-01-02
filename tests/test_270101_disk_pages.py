"""cdexp_disk_info of a disk with very many partitions: in pages (2027-01-01; one answer had 1.5 MB)."""

from __future__ import annotations

import struct
import subprocess
import zlib

import pytest
from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv


def _gpt(count):
    size = 4 << 20
    entries = b"".join(bytes(range(16)) + struct.pack("<I", i + 1) + b"u" * 12 + struct.pack("<QQQ", 2000 + i, 2000 + i, 0)
                       + f"part {i}".ljust(36).encode("utf-16-le") for i in range(count))
    head = struct.pack("<8sIIIIQQQQ16sQIII", b"EFI PART", 0x10000, 92, 0, 0, 1, size // 512 - 1, 64, size // 512 - 2, b"d" * 16, 2, count, 128, zlib.crc32(entries))
    disk = bytearray(size)
    disk[446:462] = struct.pack("<B3sB3sII", 0, b"\0\2\0", 0xEE, b"\xff" * 3, 1, size // 512 - 1)
    disk[510:512] = b"\x55\xaa"
    disk[512:604] = head[:16] + struct.pack("<I", zlib.crc32(head)) + head[20:]
    disk[1024:1024 + len(entries)] = entries
    return bytes(disk)


@pytest.mark.parametrize("count", [3, 128, 700])
async def test_every_volume_and_entry_comes_once(call, cdexp_env, tmp_path, count):
    (tmp_path / "many.img").write_bytes(_gpt(count))
    subprocess.run([str(CDEXP), "add", f"many{count}", str(tmp_path / "many.img")], env=cdexp_env, check=True, capture_output=True)
    labels, entries, offset, pages = [], [], 0, 0
    while offset is not None:
        out = await call("cdexp_disk_info", disk=f"many{count}", **({"offset": offset} if offset else {}))
        assert srv._sent_bytes(out) <= srv.PAGE_BUDGET and out["size"] == 4 << 20
        labels += [v["label"] for v in out["volumes"]]
        entries += [str(e) for e in out["partition_table"]["entries"]]
        offset, pages = out.get("next_offset"), pages + 1
        assert ("pages_note" in out) is (count > 3) and out.get("volumes_total", count) == count
    assert len(labels) == len(set(labels)) == count and len(entries) == len(set(entries)) == count and (pages > 1) is (count > 3)
    with pytest.raises(Exception, match=f"offset {count} is past the end: this disk has {count} volumes"):
        await call("cdexp_disk_info", disk=f"many{count}", offset=count)


def test_a_disk_without_a_table_and_one_very_large_volume():
    big = {"volumes": [{"label": "0", "description": "x" * 50_000}, {"label": "1"}]}
    first = srv._disk_page(big, 0)
    assert [v["label"] for v in first["volumes"]] == ["0"] and first["next_offset"] == 1 and "partition_table" not in first
    assert srv._disk_page(big, 1)["volumes"] == [{"label": "1"}] and srv._disk_page(big, 1)["next_offset"] is None


@pytest.mark.parametrize("table", [None, {"kind": "none"}])
def test_no_entries_are_said_where_cdexp_gives_none(table):
    data = {"volumes": [{"label": str(n), "description": "x" * 900} for n in range(60)], "partition_table": table}
    page = srv._disk_page(data, 0)
    assert page["next_offset"] and page["partition_table"] == table and "entries" not in page["pages_note"]


def test_the_shorter_list_ends_first():
    data = {"volumes": [{"label": str(n), "description": "x" * 900} for n in range(60)], "partition_table": {"kind": "GPT", "entries": [{"n": 1}]}}
    first = srv._disk_page(data, 0)
    assert "entries (entries_total)" in first["pages_note"]
    second = srv._disk_page(data, first["next_offset"])
    assert second["partition_table"] == {"kind": "GPT", "entries_total": 1, "entries": []} and second["volumes"][-1]["label"] == "59"
