"""cdexp 14fbbeaf: on Btrfs, a file whose first copy lies on a sector the acquisition could not read is whole where its checksums prove
the second one: its hash is the file's, and what is lost in both copies is said to be never read."""

from __future__ import annotations

import hashlib
import lzma
import os
import struct
import subprocess
import zlib

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import process

TEXT = b"".join(b"%d\n" % n for n in range(1, 6001))
CHUNK = 32768


def _e01(raw: bytes, lost: list[int]) -> bytes:
    """The bytes as an E01, whose error2 section lists the sector at each place of `lost` as not read."""
    def summed(body: bytes) -> bytes:
        return body + struct.pack("<I", zlib.adler32(body))

    def section(kind: bytes, body: bytes) -> bytes:
        after = len(out) if kind == b"done" else len(out) + 76 + len(body)
        return summed((kind.ljust(16, b"\0") + struct.pack("<QQ", after, 76 + len(body))).ljust(72, b"\0")) + body

    out = bytearray(b"EVF\x09\x0d\x0a\xff\x00" + struct.pack("<BHH", 1, 1, 0))
    volume = bytearray(1048)
    volume[0] = volume[36] = 1
    struct.pack_into("<IIIQ", volume, 4, len(raw) // CHUNK, CHUNK // 512, 512, len(raw) // 512)
    out += section(b"volume", summed(bytes(volume)))
    stored, places = bytearray(), []
    for at in range(0, len(raw), CHUNK):
        places.append(len(out) + 76 + len(stored) | 1 << 31)
        stored += zlib.compress(raw[at:at + CHUNK], 1)
    out += section(b"sectors", bytes(stored))
    table = summed(struct.pack("<IIQI", len(places), 0, 0, 0)) + summed(struct.pack(f"<{len(places)}I", *places))
    out += section(b"table", table)
    out += section(b"error2", summed(struct.pack("<I", len(lost)) + bytes(512)) +
                   summed(b"".join(struct.pack("<II", at // 512, 1) for at in lost)))
    return bytes(out + section(b"done", b""))


@pytest.mark.parametrize("copies", [1, 2])
async def test_what_the_second_copy_proves_is_the_files(call, tmp_path, monkeypatch, copies):
    packed = CDEXP_SRC / "tests" / "fixtures" / "btrfs-two-copies.img.xz"
    if not packed.is_file():
        pytest.skip("this cdexp does not tell the second copy's bytes from lost ones")
    raw = bytearray(lzma.decompress(packed.read_bytes()))
    places, at = [], -1
    while (at := raw.find(TEXT[:4096], at + 1)) >= 0:
        places.append(at)
    assert len(places) == 4  # the first copies of /plain.txt and of /unsummed/plain.txt, which has no checksums; then the second ones
    lost = places[:2 * copies]
    for place in lost:
        raw[place:place + 512] = bytes(512)
    (tmp_path / "two.E01").write_bytes(_e01(bytes(raw), lost))
    env = {**os.environ, "CDEXP_CONFIG": str(tmp_path / "config"), "CDEXP_CACHE": str(tmp_path / "cache")}
    subprocess.run([str(CDEXP), "add", "two", str(tmp_path / "two.E01")], env=env, check=True, capture_output=True)
    server = process.CdexpServer(executable=str(CDEXP), env=env)
    monkeypatch.setattr(srv.client, "server", server)
    on = {"disk": "two", "volume": "0"}
    try:
        info = await call("cdexp_disk_info", disk="two")
        await call("cdexp_index_volume", **on, wait_seconds=120)
        out = await call("cdexp_hash_files", **on, paths=["/plain.txt", "/unsummed/plain.txt"])
        read = await call("cdexp_read_file", **on, path="/plain.txt", max_bytes=16)
        stat = await call("cdexp_stat", **on, path="/plain.txt")
    finally:
        server.stop()
    assert info["acquisition_unread"] == {"recorded": True, "unread_bytes": 512 * len(lost), "range_count": len(lost)}
    summed, unsummed = out["items"]
    assert unsummed["never_read"] == {"bytes": 512} and unsummed["sha256"] != hashlib.sha256(TEXT).hexdigest()
    assert stat["entry"]["never_read"][0]["bytes"] is None  # which copy is sound is known only by reading it
    if copies == 1:
        assert summed["sha256"] == hashlib.sha256(TEXT).hexdigest() and read["data"].encode() == TEXT[:16]
        for said in (summed, read):
            assert said["second_copy_read"] is True and "never_read" not in said and "damage_passed" not in said
    else:
        assert summed["sha256"] != hashlib.sha256(TEXT).hexdigest()
        for said in (summed, read):
            assert said["never_read"]["bytes"] >= 512 and said["damage_passed"] is True and "second_copy_read" not in said
