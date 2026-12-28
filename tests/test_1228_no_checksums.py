"""cdexp bdcf863f: a Btrfs file written without checksums says so in entry_note and in an export's notes. That is no damage."""

from __future__ import annotations

import gzip
import subprocess
from urllib.parse import unquote

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

SAID = ("Btrfs keeps no checksums of this file's contents (it was written with nodatacow or nodatasum, as journals and virtual machines' "
        "disks often are), so damage or a change in them does not show")
DAMAGED = "2 of the sectors read of this file fail their checksum (logical address 0x1000, 0x2000)"


@pytest.mark.parametrize("note, damage", [(SAID, None), (f"{DAMAGED}; {SAID}", DAMAGED)])
async def test_it_is_not_taken_for_damage(monkeypatch, note, damage):
    async def declared(_feature):
        return True

    async def get(*_segments, params=None):
        return {"entry_note": note}, {}

    monkeypatch.setattr(srv, "_declared", declared)
    monkeypatch.setattr(srv.client, "get", get)
    told: dict[str, str] = {}
    await srv._damage_later(told, srv.DAMAGE_READ_AHEAD + 1, "d", "0", {"path": "/j", "ref": 5})
    assert unquote(told.get("X-Cdexp-Damage-Passed", "")) == (damage or "")
    assert srv._damage_passed(told) == ({"damage_passed": True} if damage else {})
    assert srv._row_damage({"notes": note}) == ({"read_past_damage": damage} if damage else {})


async def test_a_volume_that_linux_made(call, cdexp_env, tmp_path, monkeypatch):
    packed = CDEXP_SRC / "tests" / "fixtures" / "btrfs-nodatacow.img.gz"
    if not packed.is_file():
        pytest.skip("this cdexp does not say which Btrfs files have no checksums")
    (tmp_path / "vm.img").write_bytes(gzip.open(packed).read())
    root = tmp_path / "out"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("CDEXP_MCP_EXPORT_ROOT", str(root))
    on = {"disk": "btrfs-nodatacow", "volume": "0"}
    subprocess.run([str(CDEXP), "add", on["disk"], str(tmp_path / "vm.img")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", **on, wait_seconds=120)
    for path, note in (("/vm/disk.txt", SAID), ("/plain.txt", None)):
        assert (await call("cdexp_stat", **on, path=path))["entry"].get("entry_note") == note
        for tool, args in (("cdexp_read_file", {"path": path}), ("cdexp_hash_files", {"paths": [path]})):
            assert "damage_passed" not in str(await call(tool, **on, **args)), tool
    out = await call("cdexp_export", **on, paths=["/vm/disk.txt", "/plain.txt"], folder="x", purpose="test", wait_seconds=60)
    assert out["export"]["verified"] == 2 and "read_past_damage" not in str(out)
    manifest, = root.rglob(srv.export.MANIFEST_NAME)
    assert manifest.read_text(encoding="utf-8").count("Btrfs keeps no checksums") == 1  # so the export's notes did have it
