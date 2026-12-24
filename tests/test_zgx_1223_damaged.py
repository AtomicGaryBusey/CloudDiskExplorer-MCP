"""cdexp's batch of 2026-12-23 to 7b51b379: what cannot be read of a disk, files whose archive ends inside them, and links
whose target could not be read, as this server says them."""

import gzip
import io
import lzma
import random
import struct
import subprocess
import tarfile
import zlib

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import CDEXP, FIXTURES

MIB, CLUSTER = 1 << 20, 65536


async def _need(feature: str) -> None:
    if feature not in (await srv._features() or []):
        pytest.skip(f"cdexp without {feature}")


@pytest.fixture
def add(cdexp_env, tmp_path):
    made = []

    def run(name: str, data: bytes, filename: str) -> str:
        (tmp_path / filename).write_bytes(data)
        subprocess.run([str(CDEXP), "add", name, str(tmp_path / filename)], env=cdexp_env, check=True, capture_output=True)
        made.append(name)
        return name
    yield run
    for name in made:
        subprocess.run([str(CDEXP), "remove", name], env=cdexp_env, capture_output=True)


# -- check-disk on an image with a damaged place -----------------------------------------------------------------------

def _qcow2(raw: bytes, damaged: int | None = None) -> bytes:
    """raw as a qcow2, with the table entry of cluster `damaged` pointing where no cluster can start."""
    count = len(raw) // CLUSTER
    header = struct.pack(">4sIQIIQIIQQIIQ", b"QFI\xfb", 2, 0, 0, 16, len(raw), 0, 1, CLUSTER, 0, 0, 0, 0)
    entries = [(1 << 63) | ((3 + n) * CLUSTER + (512 if n == damaged else 0)) for n in range(count)]
    return b"".join(part.ljust(CLUSTER, b"\0") for part in (
        header, struct.pack(">Q", (1 << 63) | 2 * CLUSTER), struct.pack(f">{count}Q", *entries))) + raw


def _mbr_disk() -> bytes:
    raw = bytearray(4 * MIB)
    raw[446:462] = struct.pack("<B3sB3sII", 0, b"\0" * 3, 0x83, b"\0" * 3, 2048, 2048)
    raw[510:512] = b"\x55\xaa"
    raw[3 * MIB:3 * MIB + 512] = bytes(n * 7 % 253 + 1 for n in range(512))
    return bytes(raw)


async def test_check_disk_says_first_what_it_could_not_read(call, add):
    await _need("check-disk-not-readable")
    whole = await call("cdexp_run_analysis", disk=add("dmgok", _qcow2(_mbr_disk()), "ok.qcow2"), kind="check-disk",
                       wait_seconds=60)
    assert whole["job"]["status"] == "done" and "disk_not_read" not in str(whole)
    disk = add("dmgbad", _qcow2(_mbr_disk(), damaged=40), "bad.qcow2")  # 2.5 MiB: after the partition
    out = await call("cdexp_run_analysis", disk=disk, kind="check-disk", wait_seconds=60)
    job = out["job"]
    assert out["disk_not_read"] == {"regions": 1, "bytes": CLUSTER} and out["disk_not_read_note"] == srv.DISK_NOT_READ_NOTE
    assert (await call("cdexp_job_status", job_id=job["id"]))["disk_not_read"] == {"regions": 1, "bytes": CLUSTER}
    page = await call("cdexp_job_results", job_id=job["id"])
    assert page["disk_not_read"] == {"regions": 1, "bytes": CLUSTER}
    [row] = [r for r in page["rows"] if r["what"].startswith("not readable: ")]
    assert (row["offset"], row["length"], row["nonzero"], row["finding"]) == (40 * CLUSTER, CLUSTER, None, True)
    assert any(r["offset"] == 3 * MIB and r["nonzero"] for r in page["rows"])  # what lies after it is still found
    flags = [f for item in (await call("cdexp_flagged"))["flagged"] if item["job_id"] == job["id"] for f in
             item.get("flags", [item])]
    assert {"flag": "disk_not_read", "regions": 1, "bytes": CLUSTER}.items() <= flags[0].items()


@pytest.mark.parametrize("summary, said", [
    ({"not readable": "2 region(s), 1024 bytes outside partitions: what they hold is not known"}, {"regions": 2, "bytes": 1024}),
    ({"not readable": "some of it"}, {"regions": None, "bytes": None}),
    ({"not readable in a volume": "512 bytes at byte 0 (/a/secret.qcow2)"}, {"in_a_volume": True}),
    ({"incomplete": "part x.003 is missing"}, {"incomplete": True}),
    ({"unexplained": "0 region(s), 0 bytes"}, {}), (None, {})])
def test_what_check_disk_could_not_read_by_its_summary(summary, said):
    assert srv._disk_not_read(summary) == said
    out = srv._unread_note("check-disk", summary)
    assert out == ({"disk_not_read": said, "disk_not_read_note": srv.DISK_NOT_READ_NOTE} if said else {})
    assert srv._unread_note("check-image", summary) == {}


async def test_the_help_says_a_place_that_was_not_read_is_not_zero(call):
    told = str(await call("cdexp_analysis_help", kind="check-disk"))
    assert "not readable: " in told and "never zero" in told
