"""cdexp 7bd57f33 (fat-orphans' unplaced_geometries, and what was tried) and f48637d1 (a session's until_earlier_seconds)."""

from __future__ import annotations

import struct

import pytest
from conftest import CDEXP_SRC
from test_zgx_1223_batch2 import MIB, _add, _slot

import clouddiskexplorer_mcp.server as srv


async def test_two_directories_of_an_earlier_format_tell_its_geometry(call, cdexp_env, tmp_path):
    image = bytearray(16 * MIB)
    image[:62] = struct.pack("<3s8sHBHBHHBHHHIIBBBI11s8s", b"\xeb\x3c\x90", b"MSDOS5.0", 512, 4, 4, 2, 512, 32768, 0xF8,
                             32, 63, 255, 0, 0, 0x80, 0, 0x29, 1, b"NO NAME    ", b"FAT16   ")
    image[510:512] = b"\x55\xaa"
    for fat in (4, 36):
        image[fat * 512:fat * 512 + 4] = b"\xf8\xff\xff\xff"
    first = (4 + 2 * 32 + 32) * 512 + 38 * 2048
    for at, own in ((first, 30), (first + 2048, 32)):  # clusters of 1,024 bytes
        directory = _slot(b".          ", own) + _slot(b"..         ", 0) + _slot(b"REPORT  DOC", 60, 0x20, 100)
        image[at:at + len(directory)] = directory
    name = _add(cdexp_env, tmp_path, "two-formats", bytes(image))
    await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=60)
    job = (await call("cdexp_run_analysis", disk=name, volume="0", kind="fat-orphans", wait_seconds=60))["job"]
    page = await call("cdexp_job_results", job_id=job["id"])
    assert job["status"] == "done" and page["summary"]["unplaced_directories"] == 2
    if "unplaced_geometries" not in (CDEXP_SRC / "cdexp" / "analyses" / "recovery.py").read_text(encoding="utf-8"):
        assert "unplaced_geometries" not in page["summary"]
        return
    assert page["summary"]["unplaced_geometries"] == [{"cluster_size": 1024, "data_start": first - 28 * 1024, "directories": 2}]
    assert all("does not fit this volume's geometry" in r["contents"] for r in page["rows"] if r["kind"] == "dir")


async def test_the_texts_say_what_was_tried_and_name_the_fields(call):
    told = (await call("cdexp_analysis_help", kind="fat-orphans"))["help"]
    assert "unplaced_geometries" in told and "does not fit this volume's geometry" in told
    for text in (told, srv.RECOVERED_NO_GEOMETRY_NOTE):
        assert "known FAT geometry" not in text and "known geometry" not in text.replace("of_no_known_geometry", "")
    assert "until_earlier_seconds" in (await call("cdexp_analysis_help", kind="clock-changes"))["help"]


def test_the_fields_are_cdexps_own():
    runs = (CDEXP_SRC / "cdexp" / "analyses" / "winruns.py").read_text(encoding="utf-8")
    if "until_earlier_seconds" not in runs:
        pytest.skip("this cdexp has no until_earlier_seconds")
    assert 'out[-1]["until_earlier_seconds"]' in runs
