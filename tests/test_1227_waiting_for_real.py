"""What takes a remembered warning off while a disk's source does not answer (Codex's review of a81b22e3): cdexp's real list, given
from its cache while a read of the disk waits for a web source that answers 503. The warnings themselves are put there by the
tests, as if an earlier answer had told of them: a real cdexp was not seen to change its mind of a volume. Lists that are
not whole are made up, and tested in test_1227_volumes_not_read.py and test_1227_image_cut.py."""

from __future__ import annotations

import asyncio
import lzma
import os
import subprocess
import time

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC, cdexp_wrapper
from test_1224_live_source import Source

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.process import CdexpServer

MIB = 1 << 20
FAR = 48 * MIB  # after the file system, where nothing has been read
READERS = {"disk_info": lambda call, disk: call("cdexp_disk_info", disk=disk), "index_problems": lambda call, disk: srv._index_problems(disk, "0"),
           "journal_look": lambda call, disk: srv._journal_look(disk, "0")}


@pytest.fixture
def slow(cdexp_server, cdexp_env, tmp_path, monkeypatch):
    """A cdexp gui of its own, which waits 4 s at a time for a source that does not answer."""
    if not CDEXP_PYTHON.exists():
        pytest.skip("cdexp's Python is not beside its command")
    wrapper = cdexp_wrapper(tmp_path, "import sys\nfrom cdexp import blob, cli\n"
                                      "blob.STATUS_WAITS, blob.PATIENT_WAITS = (0, 0, 0, 0), (4,) * 8\nsys.exit(cli.main())\n")
    server = CdexpServer(executable=wrapper, env=cdexp_env)
    monkeypatch.setattr(srv.client, "server", server)
    source = Source()
    yield source
    source.gone = False
    server.stop()
    source.httpd.shutdown()
    source.httpd.server_close()


async def _until(disk, waiting):
    ends = time.monotonic() + 30
    while time.monotonic() < ends:
        info, _ = await srv.client.get("disks", disk)
        if bool(info.get("source_waiting")) == waiting:
            return info
        await asyncio.sleep(0.05)
    raise AssertionError(f"source_waiting did not become {waiting}")


def _remember(disk):
    srv._volume_problems[disk, "0"] = 7
    srv._volumes_unread[disk, "0"] = True
    srv._images_cut[disk] = "image_incomplete"
    srv._journal_looked.clear()


def _kept(disk):
    return (srv._volume_problems.get((disk, "0")), (disk, "0") in srv._volumes_unread, disk in srv._images_cut)


@pytest.mark.parametrize("indexed, fixture, journal", [
    (True, "kernel-ext4-cut.img.xz", True), (True, "kernel-ext4.img.xz", False), (False, "kernel-ext4.img.xz", "omitted")])
async def test_cdexps_own_cached_list_takes_nothing_off_while_it_waits(call, cdexp_env, slow, indexed, fixture, journal):
    path = CDEXP_SRC / "tests" / "fixtures" / fixture
    if not path.is_file():
        pytest.skip(f"this cdexp has no {fixture}")
    fs = lzma.decompress(path.read_bytes())
    assert len(fs) < FAR - 8 * MIB
    slow.data = fs.ljust(FAR, b"\0") + os.urandom(16 * MIB)
    disk = f"wait{indexed:d}{str(journal)[:2]}".lower()
    subprocess.run([str(CDEXP), "add", disk, slow.url], env=cdexp_env, check=True, capture_output=True)
    if "index-problems" not in (await srv._features() or []):
        pytest.skip("this cdexp's list tells no problems")
    if indexed:
        await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    answering = await call("cdexp_disk_info", disk=disk)
    assert "source_waiting" not in answering and not answering.get("image_incomplete_note")
    slow.gone = True
    held = asyncio.create_task(call("cdexp_search_bytes", disk=disk, pattern="nothing-holds-this", start=FAR + 8 * MIB, length=MIB))
    try:
        listed = await _until(disk, True)
        row = next(v for v in listed["volumes"] if v["label"] == "0")  # the real layout, from the cache
        assert (row["fs_type"], row.get("journal_not_replayed", "omitted")) == ("ext", journal)
        for name, read in READERS.items():
            _remember(disk)
            srv._journal_set((disk, "0"), srv._journal_behind)
            await read(call, disk)
            assert _kept(disk) == (7, True, True), name
            if name != "index_problems":  # it looks at no journal: only a real false takes that warning off, waiting or not
                assert ((disk, "0") in srv._journal_behind) is (journal is not False), name
        assert (await srv.client.get("disks", disk))[0].get("source_waiting")  # it waited all the while
    finally:
        slow.gone = False
        await asyncio.wait_for(asyncio.gather(held, return_exceptions=True), 60)
    await _until(disk, False)
    for name, read in READERS.items():
        _remember(disk)
        await read(call, disk)
        assert _kept(disk) == (None, False, False), name
