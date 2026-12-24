"""A real export of a file that cdexp cannot copy: it is told and logged apart, with the reason, and never as a copy."""

from __future__ import annotations

import gzip
import json
import struct
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_export import _finished, export_root  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export


async def test_a_file_cdexp_cannot_copy_is_logged_as_not_exported(call, cdexp_env, tmp_path, export_root):  # noqa: F811
    """floppy-1440, with README.TXT's first cluster past the volume's last one."""
    image = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "floppy-1440.img.gz").read_bytes()))
    sector, _, reserved, fats, _, _, _, fat = struct.unpack_from("<HBHBHHBH", image, 11)
    root = (reserved + fats * fat) * sector
    entry = image.index(b"README  TXT", root)
    struct.pack_into("<H", image, entry + 26, 0xFE0)
    path = tmp_path / "gone.img"
    path.write_bytes(image)
    subprocess.run([str(CDEXP), "add", "gonefile", str(path)], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk="gonefile", volume="0", wait_seconds=60)
    files = [e["path"] for e in (await call("cdexp_find", disk="gonefile", volume="0", kind=["file"], limit=50))["entries"]]
    other = next(p for p in files if p != "/README.TXT")
    out = await _finished(call, await call("cdexp_export", disk="gonefile", volume="0", paths=["/README.TXT", other],
                                           purpose="one that cannot be read", folder="gone", wait_seconds=30))
    said = out["export"]
    assert said["not_exported_count"] == 1 and said["not_exported"][0]["path"] == "/README.TXT" and said["not_exported"][0]["reason"]
    assert said["not_exported_note"] == srv.NOT_EXPORTED_NOTE and [f["path"] for f in said["exported"]] == [other]
    for log in (export_root / "gone" / export.LOG_NAME, export_root / export.PRIVATE / export.LOG_NAME):
        records = [json.loads(line) for line in log.read_text().splitlines()]
        gone = [r for r in records if r["record"] == "not_exported"]
        assert [r["source"]["path"] for r in gone] == ["/README.TXT"] and "hashes" not in gone[0] and gone[0]["reason"].startswith("NOT EXPORTED")
        assert (records[-1]["record"], records[-1]["files"], records[-1]["not_exported"]) == ("end", 1, 1)
