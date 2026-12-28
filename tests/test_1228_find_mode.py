"""cdexp_find's mode where the text once said that it does not work: HFS+ (any cdexp with find-mode), and an ISO's Rock Ridge tree (3186ae96)."""

from __future__ import annotations

import gzip
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

FIXTURES = CDEXP_SRC / "tests" / "fixtures"


async def _open(call, cdexp_env, tmp_path, name, fixture):
    path = tmp_path / fixture.removesuffix(".gz")
    path.write_bytes(gzip.decompress((FIXTURES / fixture).read_bytes()))
    subprocess.run([str(CDEXP), "add", name, str(path)], env=cdexp_env, check=True, capture_output=True)
    volumes = (await call("cdexp_disk_info", disk=name))["volumes"]
    for volume in volumes:
        await call("cdexp_index_volume", disk=name, volume=volume["label"], wait_seconds=60)
    return [v["label"] for v in volumes]


async def test_on_hfs_plus(call, cdexp_env, tmp_path):
    if not (FIXTURES / "hfs-links-mac.img.gz").exists():
        pytest.skip("no such image in this cdexp")
    label, = await _open(call, cdexp_env, tmp_path, "modehfs", "hfs-links-mac.img.gz")
    readable = await call("cdexp_find", disk="modehfs", volume=label, pattern="*.txt", mode="0400", streams=False)
    assert {"/a.txt", "/b.txt"} <= {e["path"] for e in readable["entries"]}
    assert (await call("cdexp_find", disk="modehfs", volume=label, pattern="*.txt", mode="setuid"))["matched"] == 0


async def test_on_rock_ridge_or_refused(call, cdexp_env, tmp_path):
    label = (await _open(call, cdexp_env, tmp_path, "modeiso", "optical-xorriso.iso.gz"))[0]
    if "rock-ridge-owner" not in (await srv._features() or []):
        with pytest.raises(ToolFailed, match="no POSIX mode"):
            await call("cdexp_find", disk="modeiso", volume=label, mode="0400")
        return
    entries = (await call("cdexp_find", disk="modeiso", volume=label, mode="0400", kind=["file"], full=True))["entries"]
    assert entries and all(e["attributes"][-1].startswith("mode -r") and set(e["unix_owner"]) == {"uid", "gid"} for e in entries)


async def test_the_text_leaves_out_no_mac():
    text = srv.mcp._tool_manager.get_tool("cdexp_find").parameters["properties"]["mode"]["description"]
    assert "HFS+, APFS, ext, XFS" in text and "only" not in text
