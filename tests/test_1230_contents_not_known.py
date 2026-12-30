"""A file with no block whose attributes are damaged: whether its contents are in another layer of a container's overlay is not known. It read
as zeros. cdexp refuses it (feature overlay-metacopy-erofs), and no tool here may give its zeros or their hash."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC, ToolFailed
from test_export import export_root  # noqa: F401

import clouddiskexplorer_mcp.server as srv

SAID = "it has no block, and its attributes could not all be read"
DAMAGE = """
import sys
from pathlib import Path
sys.path[:0] = [sys.argv[2], sys.argv[2] + "/tests"]
from test_overlayfs import _damaged
print(*sorted(_damaged(Path(sys.argv[1]), sys.argv[3])), sep="\\n")
"""


@pytest.fixture(params=["ext4", "erofs"])
async def damaged(request, call, cdexp_env, tmp_path):
    """cdexp's own overlay image, with the attributes of some of its metadata-only files damaged as its test does it."""
    source = CDEXP_SRC / "tests" / "fixtures" / f"kernel-overlay-{request.param}.img.xz"
    if "overlay-metacopy-erofs" not in (await srv._features() or []):
        pytest.skip("this cdexp reads them as zeros")
    image, name = tmp_path / "d.img", f"unsure{request.param}"
    image.write_bytes(lzma.decompress(source.read_bytes()))
    done = subprocess.run([str(CDEXP_PYTHON), "-c", DAMAGE, str(image), str(CDEXP_SRC), request.param], env=cdexp_env, check=True,
                          capture_output=True, text=True)
    subprocess.run([str(CDEXP), "add", name, str(image)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk=name))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=name, volume=volume, wait_seconds=60)
    return {"disk": name, "volume": volume}, done.stdout.split()


async def test_no_tool_gives_their_zeros(call, damaged):
    where, paths = damaged
    assert "/upper/mode.txt" in paths
    hashed = await call("cdexp_hash_files", paths=paths, **where)
    assert all(SAID in i["error"] and "sha256" not in i and "data_is" not in i for i in hashed["items"]) and len(hashed["items"]) == len(paths)
    for tool, more in (("cdexp_read_file", {}), ("cdexp_search_file", {"pattern": "x"})):
        with pytest.raises(ToolFailed, match=SAID):
            await call(tool, path="/upper/mode.txt", **more, **where)


async def test_an_export_leaves_them_out_and_says_so(call, damaged, export_root):  # noqa: F811
    where, paths = damaged
    out = await call("cdexp_export", paths=paths, folder="unsure", purpose="a test", wait_seconds=60, **where)
    assert not out["export"].get("exported") and SAID in str(out)
