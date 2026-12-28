"""cdexp_find's with_ compressed-end (cdexp ec4fbf1e): the NTFS-compressed files whose contents every cdexp before 9f449d0f gave wrong."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

WRONG = {f"/c/{name}.bin" for name in ("half-1", "half-2", "half-17", "words-1", "words-17", "words-33")}


@pytest.fixture
async def place(call, cdexp_env, tmp_path):
    if srv.FIND_COMPRESSED_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp does not look for them")
    path = tmp_path / "ntfs-compressed.vhd"
    path.write_bytes(lzma.open(CDEXP_SRC / "tests" / "fixtures" / "ntfs-compressed.vhd.xz").read())
    subprocess.run([str(CDEXP), "add", "ntfscomp", str(path)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk="ntfscomp"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="ntfscomp", volume=volume, wait_seconds=60)
    return {"disk": "ntfscomp", "volume": volume}


async def test_it_lists_the_files_that_were_given_wrong(call, place):
    out = await call("cdexp_find", with_=["compressed-end"], **place)
    assert {row["path"] for row in out["entries"]} == WRONG and out["matched"] == len(WRONG)
    assert "whose contents cdexp gave wrong before 2026-12-28" in out["note"] and "warning" not in out
    assert not any("xattr_names" in row for row in out["entries"])


async def test_a_list_cut_short_is_said(call, place, monkeypatch):
    select = srv._select

    async def cut(*args, **kwargs):
        rows, _incomplete, server_side = await select(*args, **kwargs)
        return rows, True, server_side

    monkeypatch.setattr(srv, "_select", cut)
    assert (await call("cdexp_find", with_=["compressed-end"], **place))["warning"] == srv.FIND_WITH_CUT


async def test_another_file_system_is_refused_not_answered_with_none(call, place):
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=60)
    with pytest.raises(ToolFailed, match="--with compressed-end"):
        await call("cdexp_find", disk="fat", volume="0", with_=["compressed-end"])


async def test_an_older_cdexp_is_refused(monkeypatch):
    async def older():
        return [srv.FIND_XATTRS_FEATURE]

    monkeypatch.setattr(srv, "_features", older)
    with pytest.raises(Exception, match="ec4fbf1e"):
        await srv._find_with("pc", "2", ["compressed-end"])
