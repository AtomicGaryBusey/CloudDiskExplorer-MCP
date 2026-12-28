"""cdexp_open_inner's text said until 2026-12-27 that an image with a parent, a backing file or extents of its own is refused, and qcow v1 and
an encrypted qcow2 too. cdexp opens them since 2026-12-03 (the files by their names, beside the image): what the text says now, on real images."""

from __future__ import annotations

import gzip
import subprocess
import tarfile

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

FIXTURES = CDEXP_SRC / "tests" / "fixtures"
SETS = {"qcow2": "qcow-sets.tar.gz", "qcow1": "qcow1-sets.tar.gz"}


@pytest.fixture
async def folder(call, cdexp_env, tmp_path):
    """A volume with cdexp's sets of images, each in a folder, and one child alone."""
    inside = tmp_path / "in"
    for name, archive in SETS.items():
        with tarfile.open(FIXTURES / archive) as t:
            t.extractall(inside / name, filter="data")
    (inside / "alone").mkdir()
    (inside / "alone" / "child.qcow2").write_bytes((inside / "qcow2" / "child.qcow2").read_bytes())
    (inside / "locked.qcow2").write_bytes(gzip.open(FIXTURES / "qcow-luks.qcow2.gz").read())
    with tarfile.open(tmp_path / "all.tar", "w") as t:
        t.add(inside, arcname="vm")
    subprocess.run([str(CDEXP), "add", "siblings", str(tmp_path / "all.tar")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk="siblings", volume="0", wait_seconds=60)
    yield lambda path: call("cdexp_open_inner", disk="siblings", volume="0", path=f"/vm/{path}")
    for disk in (await call("cdexp_list_disks"))["disks"]:  # cdexp keeps at most 32 of them open
        if srv.INNER_NAME.fullmatch(disk["name"]):
            await call("cdexp_close_inner", disk=disk["name"])
    subprocess.run([str(CDEXP), "remove", "siblings"], env=cdexp_env, check=True, capture_output=True)


async def test_files_beside_the_image_are_found_and_a_missing_one_is_said(folder):
    for path, parent in (("qcow2/child.qcow2", "base.qcow2"), ("qcow2/onraw.qcow2", "raw.img"), ("qcow1/child.qcow", "base.qcow")):
        opened = await folder(path)
        assert f"backing file '{parent}'" in opened["image"], path
    with pytest.raises(ToolFailed, match="base.qcow2"):
        await folder("alone/child.qcow2")


async def test_an_encrypted_one_answers_with_the_name_to_unlock(folder):
    with pytest.raises(ToolFailed, match=r"inner-[0-9a-f]{12} is an encrypted qcow2.*\[image_locked\].*cdexp_unlock"):
        await folder("locked.qcow2")


async def test_the_text_no_longer_refuses_them():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_open_inner")
    text = tool.input_schema["properties"]["path"]["description"]
    assert "read alone" not in text and "never looked for" not in text and "encrypted qcow2" not in text
    assert "found by their names in the same folder of the same volume" in text and "image_locked" in text
