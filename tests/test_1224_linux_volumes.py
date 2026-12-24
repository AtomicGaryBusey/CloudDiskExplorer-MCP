"""LVM on a whole disk, as cdexp lists it since its feature volumes-as-linux: labels with a slash, through every way in."""

from __future__ import annotations

import gzip
import hashlib
import subprocess
from pathlib import Path

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export

FIXTURES = CDEXP_SRC / "tests" / "fixtures"
LV, AT = "lvm:vg_test/lv_test", 1 << 20  # Fox-IT's test image: one volume of 4 MiB, 1 MiB into the disk


@pytest.fixture
async def disk(tmp_path, cdexp_env):
    """A disk made of these bytes, saved; its name."""
    if "volumes-as-linux" not in (await srv._features() or []):
        pytest.skip("this cdexp does not read LVM on a whole disk")

    names = []

    def saved(name: str, data: bytes) -> str:
        names.append(name)  # one each: a name saved again gives the volumes listed before, until refresh
        image = tmp_path / f"{name}.img"
        image.write_bytes(data)
        subprocess.run([str(CDEXP), "add", name, str(image)], env=cdexp_env, check=True, capture_output=True)
        return name
    yield saved
    for name in names:
        subprocess.run([str(CDEXP), "remove", name], env=cdexp_env, capture_output=True)


async def test_a_logical_volume_is_read_like_any_other(call, disk, tmp_path, monkeypatch):
    data = bytearray(gzip.decompress((FIXTURES / "lvm.bin.gz").read_bytes()))
    floppy = gzip.decompress((FIXTURES / "floppy-1440.img.gz").read_bytes())
    data[AT:AT + len(floppy)] = floppy
    where = {"disk": disk("lvmdisk", data), "volume": LV}
    volumes = (await call("cdexp_disk_info", disk=where["disk"]))["volumes"]
    assert [(v["label"], v["offset"], v["fs_type"]) for v in volumes] == [("0", 0, None), (LV, AT, "fat")]
    await call("cdexp_index_volume", **where, wait_seconds=60)
    rows = (await call("cdexp_find", **where, pattern="*"))["entries"]
    file = next(r for r in rows if r["kind"] == "file" and r["size"] and not r["deleted"])
    assert file["path"] in [e["path"] for e in (await call("cdexp_ls", **where))["entries"]]
    hashed, = (await call("cdexp_hash_files", **where, paths=[file["path"]]))["items"]
    assert hashed["bytes"] == file["size"]
    got = await call("cdexp_hash_range", **where, offset=0, length=4096)
    assert got["sha256"] == hashlib.sha256(data[AT:AT + 4096]).hexdigest()
    root = tmp_path / "exports"
    root.mkdir()
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    out = await call("cdexp_export_range", **where, offset=0, length=4096, purpose="test")
    assert out["status"] == "done" and out["check"] == {"verified": True}
    written = Path(out["file"])  # one folder inside the root: the label's slash makes none of its own
    assert written.parent.parent == root.resolve() and "lvm-vg_test-lv_test" in written.name
    job = await call("cdexp_run_analysis", **where, kind="timeline", wait_seconds=60)
    assert job["job"]["status"] == "done" and job["job"]["volume"] == LV and job["job"]["result"]["rows"]


async def test_a_mirrors_member_is_read_through_its_array(call, disk):
    name = disk("mirror", gzip.decompress((FIXTURES / "md" / "fs-raid1-0.img.gz").read_bytes()))
    volumes = (await call("cdexp_disk_info", disk=name))["volumes"]
    array, = [v for v in volumes if v["label"] == "0:md"]
    # Whether this member is the current one is cdexp's to say, and must reach the agent.
    assert array["fs_type"] == "ext" and "the array went on without it if" in array["description"]
    listed = dict(reversed(line.split(maxsplit=1)) for line in (FIXTURES / "md" / "md-fs-files.txt").read_text().splitlines())
    await call("cdexp_index_volume", disk=name, volume="0:md", wait_seconds=60)
    got, = (await call("cdexp_hash_files", disk=name, volume="0:md", paths=["/docs/random.bin"]))["items"]
    assert got["sha256"] == listed["./docs/random.bin"]  # as Linux read it from the array
