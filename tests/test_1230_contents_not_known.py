"""A file with no block whose attributes are damaged: whether its contents are in another layer of a container's overlay is not known. It read
as zeros. cdexp refuses it (feature overlay-metacopy-erofs), and no tool here may give its zeros or their hash."""

from __future__ import annotations

import csv
import json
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


async def test_the_other_tools_that_read_contents_refuse_them_too(call, damaged):
    where, paths = damaged
    for tool, more in (("cdexp_read_files", {"paths": paths}), ("cdexp_file_types", {"items": [{"path": p} for p in paths]})):
        items = (await call(tool, **more, **where))["items"]
        assert [i["path"] for i in items] == paths and all(SAID in i["error"] and set(i) == {"path", "error"} for i in items)
    with pytest.raises(ToolFailed, match=SAID):
        await call("cdexp_read_file", path="/upper/mode.txt", variant="raw", **where)
    searched = await call("cdexp_search_files", pattern="zzz", under="/upper", **where)
    skipped = {f["path"]: f["error"] for f in searched["files_skipped"]}
    assert set(paths) <= set(skipped) and all(SAID in skipped[p] for p in paths) and not searched.get("only_zeros_files")


async def test_an_export_of_their_folder_copies_the_others_alone(call, damaged, export_root):  # noqa: F811
    where, paths = damaged
    await call("cdexp_export", paths=["/upper"], folder="whole", purpose="a test of a folder", wait_seconds=60, **where)
    folder = export_root / "whole"
    copied = {"/" + f.relative_to(folder).as_posix() for f in (folder / "upper").rglob("*") if f.is_file()}
    assert copied == {"/upper/added.txt", "/upper/written.txt", "/upper/replaced/new.txt"}
    with (folder / "cdexp-manifest.csv").open(newline="", encoding="utf-8") as file:
        rows = {r["path"]: r for r in csv.DictReader(file)}
    assert set(paths) <= set(rows) and {p for p, r in rows.items() if r["sha256"]} == copied
    assert all(SAID in rows[p]["notes"] and "NOT EXPORTED" in rows[p]["notes"] and not (rows[p]["output"] or rows[p]["size"]) for p in paths)
    logged = [json.loads(line) for line in (folder / "cdexp-mcp-provenance.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["record"] for r in logged].count("not_exported") == len(rows) - len(copied) and logged[-1]["verified"] == len(copied)
