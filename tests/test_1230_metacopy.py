"""Files of a container's upper layer that overlayfs marks as metadata only: cdexp f63f9ac7 finds them, and refuses to read one that has
no block. Before, each gave zeros, with a hash. The images are cdexp's, made by a real Linux."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

REFUSED = {f"/upper/{n}" for n in ("mode.txt", "owner.txt", "renamed.txt", "small.txt", "hole.bin")} | {"/hand/user", "/hand/nested"}
READ = {"/hand/reserved", "/hand/whole", "/hand/tail", "/hand/inline", "/hand/empty"}  # marked, and nothing is missing


@pytest.fixture(params=["ext4", "xfs", "btrfs", "f2fs", "erofs"])
async def overlay(request, call, cdexp_env, tmp_path):
    source = CDEXP_SRC / "tests" / "fixtures" / f"kernel-overlay-{request.param}.img.xz"
    if not source.exists():
        pytest.skip("this cdexp has no such image")
    name = f"overlay{request.param}"
    (tmp_path / "d.img").write_bytes(lzma.decompress(source.read_bytes()))
    subprocess.run([str(CDEXP), "add", name, str(tmp_path / "d.img")], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk=name))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=name, volume=volume, wait_seconds=60)
    return {"disk": name, "volume": volume}


async def test_they_are_found_and_never_read_as_zeros(call, overlay):
    kept_none = {"/hand/reserved"} if overlay["disk"].endswith("erofs") else set()  # EROFS cannot reserve a block: it has none there
    refused, read = REFUSED | kept_none, READ - kept_none
    found = await call("cdexp_find", with_=["metacopy"], **overlay)
    assert {e["path"] for e in found["entries"]} == refused | read and found["incomplete"] is False
    assert all(any("metacopy" in n for n in e["xattr_names"]) for e in found["entries"])
    hashed = {i["path"]: i for i in (await call("cdexp_hash_files", paths=sorted(refused | read), **overlay))["items"]}
    assert {p for p, i in hashed.items() if "sha256" in i} == read
    assert all("metadata only" in hashed[p]["error"] and "data_is" not in hashed[p] for p in refused)
    for tool, more in (("cdexp_read_file", {}), ("cdexp_search_file", {"pattern": "x"})):
        with pytest.raises(ToolFailed, match="metadata only"):
            await call(tool, path="/upper/mode.txt", **more, **overlay)


async def test_a_cdexp_that_does_not_look_for_them_is_not_asked(call, monkeypatch):
    async def older():
        return ["find-filters", srv.FIND_XATTRS_FEATURE]

    monkeypatch.setattr(srv, "_features", older)
    with pytest.raises(ToolFailed, match="overlay-metacopy.*f63f9ac7"):
        await call("cdexp_find", disk="floppy", volume="0", with_=["metacopy"])
