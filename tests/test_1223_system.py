"""Hunt 3 (2026-12-23): the tools that sum up a system."""
import json
import struct
import subprocess

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError
from conftest import CDEXP, CDEXP_PYTHON, FIXTURES, _archive


def _fat16(tree: dict[str, bytes], sectors: int = 40000) -> bytearray:
    """A FAT16 volume of {'A/B/C.TXT': bytes}, names 8.3 and upper-case."""
    per, fat_sectors, root_at = 4, 64, (1 + 2 * 64) * 512
    data_at = root_at + 512 * 32
    image = bytearray(sectors * 512)
    boot = struct.pack("<3s8sHBHBHHBHHHII", b"\xeb\x3c\x90", b"MSDOS5.0", 512, per, 1, 2, 512, sectors, 0xF8,
                       fat_sectors, 63, 255, 0, 0)
    boot += struct.pack("<BBBI11s8s", 0x80, 0, 0x29, 0x12345678, b"NO NAME    ", b"FAT16   ")
    image[:len(boot)] = boot
    image[510:512] = b"\x55\xaa"
    fat = [0xFFF8, 0xFFFF]

    def put(data: bytes) -> int:
        count, first = max(1, -(-len(data) // (per * 512))), len(fat)
        fat.extend(first + i + 1 if i < count - 1 else 0xFFFF for i in range(count))
        at = data_at + (first - 2) * per * 512
        image[at:at + len(data)] = data
        return first

    def entry(name: str, attributes: int, cluster: int, size: int) -> bytes:
        stem, _, suffix = name.partition(".")
        return struct.pack("<8s3sB10sHHHI", stem.ljust(8).encode(), suffix.ljust(3).encode(), attributes, b"\0" * 10,
                           0x7000, 0x4A21, cluster, size)

    dots = struct.pack("<11sB10sHHHI", b".".ljust(11), 0x10, b"\0" * 10, 0x7000, 0x4A21, 0, 0) \
        + struct.pack("<11sB10sHHHI", b"..".ljust(11), 0x10, b"\0" * 10, 0x7000, 0x4A21, 0, 0)

    def folder(items: dict) -> bytes:
        return b"".join(entry(name, 0x10, put(dots + folder(item)), 0) if isinstance(item, dict)
                        else entry(name, 0x20, put(item), len(item)) for name, item in items.items())

    nested: dict = {}
    for path, data in tree.items():
        *folders, name = path.split("/")
        at = nested
        for part in folders:
            at = at.setdefault(part, {})
        at[name] = data
    root = folder(nested)
    image[root_at:root_at + len(root)] = root
    table = struct.pack(f"<{len(fat)}H", *fat)
    for copy in (0, 1):
        at = (1 + copy * fat_sectors) * 512
        image[at:at + len(table)] = table
    return image


def _add(cdexp_env, name, path) -> None:
    subprocess.run([str(CDEXP), "add", name, str(path)], env=cdexp_env, check=True, capture_output=True)


def _remove(cdexp_env, name) -> None:
    subprocess.run([str(CDEXP), "remove", name], env=cdexp_env, check=True, capture_output=True)


HIVES = b"regf" + b"\0" * 600
WINDOWS_TREE = {**{f"WINDOWS/SYSTEM32/CONFIG/{h}": HIVES for h in ("SAM", "SYSTEM", "SOFTWARE")}, "B.TXT": b"b",
                "DOCS/A.TXT": b"a"}


@pytest.fixture
def disk_of(call, cdexp_env, tmp_path):
    """Add a FAT volume whose `unread` folder's entry points past the volume's end, and index it."""
    added = []

    async def make(name: str, tree: dict[str, bytes], unread: str | None) -> tuple[str, dict]:
        image = _fat16(tree)
        if unread:
            at = image.find(unread.ljust(11).encode(), 129 * 512)
            image[at + 26:at + 28] = b"\xf0\xff"
        path = tmp_path / f"{name}.img"
        path.write_bytes(image)
        _add(cdexp_env, name, path)
        added.append(name)
        label = (await call("cdexp_disk_info", disk=name))["volumes"][0]["label"]
        return label, (await call("cdexp_index_volume", disk=name, volume=label, rebuild=True, wait_seconds=60))["job"]

    yield make
    for name in added:
        _remove(cdexp_env, name)


# -- cdexp's own headers are read --------------------------------------------------------------------------------------

async def test_a_real_answers_headers_are_read(call, disk_of):
    label, _ = await disk_of("gaph", {"DOCS/A.TXT": b"a", "B.TXT": b"b"}, "DOCS")
    _, headers = await srv.client.get("disks", "gaph", "volumes", label, "find", params={"pattern": "*.zzz"})
    assert srv._find_unread(headers) and srv._find_partial(headers)
    assert await srv._volume_check("gaph", label, "vista") is None  # the folder can be in the one not read: not "no"
    whole, _ = await disk_of("nogap", {"DOCS/A.TXT": b"a"}, None)
    _, headers = await srv.client.get("disks", "nogap", "volumes", whole, "find", params={"pattern": "*.zzz"})
    assert not srv._find_partial(headers) and await srv._volume_check("nogap", whole, "vista") is False
    cut = type(headers)({"X-Cdexp-Truncated": "1", "X-Cdexp-Unread": "0"})
    assert srv._find_partial(cut) and not srv._find_unread(cut)
