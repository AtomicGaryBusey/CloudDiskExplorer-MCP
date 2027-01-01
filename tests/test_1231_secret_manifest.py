"""The owner's test of 2026-12-31: an export's log lines for its files named the source that the export's own record hides."""

from __future__ import annotations

import json

import pytest

import clouddiskexplorer_mcp.server as srv

URL = "https://example.test/a-path-that-is-the-secret/disk.vhd"
REF = "op://Vault/disk/url"


@pytest.fixture
def opened(monkeypatch):
    monkeypatch.setattr(srv, "_secret_disks", {"held": REF})
    monkeypatch.setattr(srv, "_secret_children", {"inside": (srv.client.server.generation, REF)})


@pytest.mark.parametrize("disk, image", [
    ("held", srv.SECRET_SOURCE.format(ref=REF)), ("inside", srv.SECRET_CHILD_SOURCE.format(ref=REF)), ("saved", URL)])
async def test_a_files_record_hides_a_secret_disks_source_and_no_others(opened, tmp_path, disk, image):
    out = tmp_path / "a"
    out.write_bytes(b"x")
    row = {"source": URL, "path": "/a", "output": str(out), "size": "1", "volume": "0"}
    made = await srv._file_record(disk, "0", "1-1", row, tmp_path)
    left = srv._not_exported_record(disk, "0", "1-1", {**row, "output": "", "notes": "not exported: x"})
    assert made["source"]["image"] == left["source"]["image"] == image
    assert ("example.test" in json.dumps([made, left])) is (disk == "saved")
