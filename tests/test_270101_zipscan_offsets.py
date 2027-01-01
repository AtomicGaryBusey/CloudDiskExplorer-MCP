"""zipscan's offsets and what each is counted from (cdexp 1c71aa54, feature zipscan-offset-base): the help's words, read back from a disk."""

from __future__ import annotations

import gzip
import struct
import subprocess

from conftest import CDEXP, FIXTURES, ZIP_BYTES

import clouddiskexplorer_mcp.server as srv

START = 2 << 20


async def test_each_offset_reads_the_member_as_the_help_says(call, cdexp_env, tmp_path):
    floppy = bytearray(gzip.decompress((FIXTURES / "floppy-1440.img.gz").read_bytes()))
    at = len(floppy) - (8 << 10)
    floppy[at:at + len(ZIP_BYTES)] = ZIP_BYTES
    mbr = bytearray(512)
    mbr[446:462] = struct.pack("<B3sB3sII", 0, b"\0\0\0", 0x0C, b"\0\0\0", START // 512, len(floppy) // 512)
    mbr[510:512] = b"\x55\xaa"
    image = tmp_path / "zipped.img"
    image.write_bytes(bytes(mbr) + bytes(START - 512) + floppy)
    subprocess.run([str(CDEXP), "add", "zipped", str(image)], env=cdexp_env, check=True, capture_output=True)
    volume = next(v["label"] for v in (await call("cdexp_disk_info", disk="zipped"))["volumes"] if v["fs_type"].startswith("fat"))
    await call("cdexp_index_volume", disk="zipped", volume=volume, wait_seconds=30)

    async def rows(options):
        out = await call("cdexp_run_analysis", disk="zipped", volume=volume, kind="zipscan", options=options, wait_seconds=30)
        return [r for r in (await call("cdexp_job_results", job_id=out["job"]["id"]))["rows"] if r["record"] == "both"]

    async def read(place, offset):
        out = await call("cdexp_read_bytes", disk="zipped", volume=place, offset=offset, length=4, encoding="hex")
        return bytes.fromhex(out["data"])

    row = (await rows({"offset": at - 512}))[0]
    assert (row["offset_base"], row["offset"], row["volume_offset"]) == ("disk", START + at, at)
    assert await read("", row["offset"]) == await read(volume, row["volume_offset"]) == b"PK\x03\x04"
    assert row["data_offset"] - row["volume_data_offset"] == row["central_offset"] - row["volume_central_offset"] == START
    whole = (await rows({"disk_offset": START + at - 512}))[0]
    assert whole["offset_base"] == "disk" and whole["offset"] == row["offset"] and whole["volume_offset"] is None
    help_ = srv.ANALYSIS_HELP["zipscan"]
    for column in ("offset_base", "volume_offset", "volume_data_offset", "volume_central_offset", "next_volume_offset"):
        assert column in help_
