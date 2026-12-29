"""cdexp 7e9ca69b: an ext volume that lost its superblock opens by a copy, in which Linux keeps neither how it was last unmounted nor what is
free: those are null. Nothing here takes a null for clean, for not clean, or for a count; the journal itself says whether it is in place."""

from __future__ import annotations

import gzip
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv


async def test_what_a_copy_does_not_know_is_not_said(call, cdexp_env, tmp_path):
    if not (CDEXP_SRC / "tests" / "test_ext_copies.py").exists():
        pytest.skip("this cdexp does not open such a volume")
    data = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "prealloc-ext4.img.gz").read_bytes()))
    data[1024:2048] = bytes(1024)
    image = tmp_path / "x.img"
    image.write_bytes(data)
    subprocess.run([str(CDEXP), "add", "extcopy", str(image)], env=cdexp_env, check=True, capture_output=True)
    on = {"disk": "extcopy", "volume": "0"}
    built = await call("cdexp_index_volume", **on, wait_seconds=60)
    assert any("opened by the copy of it at byte" in p for p in built["problems"])
    said = await call("cdexp_volume_info", **on)
    assert [said["fields"][k] for k in ("clean_unmount", "state", "free_bytes")] == [None] * 3 and said["fields"]["journal_clean"] is True
    found = await call("cdexp_find", **on, pattern="*")
    assert found["entries"] and not [k for k in found if k.startswith("journal")]
    why = await srv._free_search_why("extcopy", "0")
    assert "the volume's size (an upper bound" in why and srv.FREE_LAG_WORDS not in why
    flagged = await call("cdexp_flagged")
    assert {"flag": "volume_problems", **on, "count": 1} in flagged["flagged"]
