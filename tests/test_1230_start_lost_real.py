"""The disk stops answering after cdexp did the work: the job, its rows, the matches and the bytes are kept, and the answer says that the
volume's start is not known. The work is real (cdexp's own); only the request for the volume's start fails."""

from __future__ import annotations

import struct

import pytest

import clouddiskexplorer_mcp.server as srv
from test_zgx_1223_batch2 import _add, _slot

WORK = {"analysis", "bytes", "raw-ticket"}


@pytest.fixture
def stops_answering(monkeypatch):
    """After cdexp has begun the work, each request for the disk's volumes fails, as a source that is gone does."""
    real, state = {n: getattr(srv.client, n) for n in ("get", "post")}, {"worked": False, "refused": 0}

    def made(name):
        async def request(*segments, **kwargs):
            if name == "get" and state["worked"] and len(segments) == 2 and segments[0] == "disks":
                state["refused"] += 1
                raise srv.CdexpApiError(502, "source", "the disk's source does not answer")
            out = await real[name](*segments, **kwargs)
            state["worked"] = state["worked"] or bool(WORK & {str(s) for s in segments})
            return out
        return request

    def start():
        for name in real:
            monkeypatch.setattr(srv.client, name, made(name))
        return state

    def stop():
        for name, was in real.items():
            monkeypatch.setattr(srv.client, name, was)

    state["start"], state["stop"] = start, stop
    return state


def _says_unknown(out):
    assert "volume_disk_offset" not in out and "could not be read" in out["volume_disk_offset_unknown"]


@pytest.fixture
async def orphans(call, cdexp_env, tmp_path):
    """A FAT16 volume (16 MiB, 2 KiB clusters) with one orphaned folder that names one file."""
    image = bytearray(16 << 20)
    image[:62] = struct.pack("<3s8sHBHBHHBHHHIIBBBI11s8s", b"\xeb\x3c\x90", b"MSDOS5.0", 512, 4, 4, 2, 512, 32768, 0xF8,
                             32, 63, 255, 0, 0, 0x80, 0, 0x29, 1, b"NO NAME    ", b"FAT16   ")
    image[510:512] = b"\x55\xaa"
    for fat in (4, 36):
        image[fat * 512:fat * 512 + 4] = b"\xf8\xff\xff\xff"
    data = (4 + 2 * 32 + 32) * 512
    for cluster, content in ((20, _slot(b".          ", 20) + _slot(b"..         ", 0) + _slot(b"KEPT    TXT", 21, 0x20, 300)),
                             (21, b"kept text\n" * 30)):
        image[data + (cluster - 2) * 2048:data + (cluster - 2) * 2048 + len(content)] = content
    name = _add(cdexp_env, tmp_path, "lost-start", bytes(image))
    await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=60)
    return name


async def test_an_analysis_keeps_its_job_and_its_rows(call, orphans, stops_answering):
    asked = {"disk": orphans, "volume": "0", "kind": "fat-orphans", "wait_seconds": 60}
    whole = await call("cdexp_run_analysis", **asked)
    rows = (await call("cdexp_job_results", job_id=whole["job"]["id"]))["rows"]
    assert rows and whole["volume_disk_offset"] >= 0
    stops_answering["start"]()
    out = await call("cdexp_run_analysis", **asked)
    assert stops_answering["refused"]
    _says_unknown(out)
    job = out["job"]["id"]
    assert job != whole["job"]["id"]
    # Kept while the disk is gone, and after it is back.
    for back in (False, True):
        if back:
            stops_answering["stop"]()
        assert (await call("cdexp_job_status", job_id=job, wait_seconds=30))["status"] == "done"
        assert (await call("cdexp_job_results", job_id=job))["rows"] == rows


@pytest.mark.parametrize("tool, args, kept", [
    ("cdexp_search_bytes", {"pattern": "NTFS", "length": 512}, ("matches", "bytes_scanned")),
    ("cdexp_read_bytes", {"offset": "0", "length": 16}, ("read", "hexdump")),
    ("cdexp_read_bytes", {"runs": "0+8;16+8"}, ("read", "hexdump")),
])
async def test_a_search_and_a_read_keep_what_they_read(call, stops_answering, tool, args, kept):
    whole = await call(tool, disk="ntfs", volume="0", **args)
    assert whole["volume_disk_offset"] >= 0 and all(whole[k] for k in kept)
    stops_answering["start"]()
    out = await call(tool, disk="ntfs", volume="0", **args)
    assert stops_answering["refused"]
    _says_unknown(out)
    assert {k: out[k] for k in kept} == {k: whole[k] for k in kept}
