"""Owner decision (2026-12-04): an export root inside a folder a cloud service syncs is warned of, not refused (RTX
found Documents redirected to OneDrive passing the private check)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from test_export import _finished, export_root  # noqa: F401  (the fixture)

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export


def test_onedrive_folders_from_its_own_variables(tmp_path, monkeypatch):
    for v in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    assert export.cloud_synced(tmp_path / "x") is None
    monkeypatch.setenv("OneDriveCommercial", str(tmp_path / "od"))
    assert export.cloud_synced(tmp_path / "od" / "Documents" / "exports") == "OneDrive"
    assert export.cloud_synced(tmp_path / "od") == "OneDrive"
    assert export.cloud_synced(tmp_path / "od2" / "exports") is None  # a prefix of the name is not inside


def test_macos_file_provider_and_icloud_folders(tmp_path, monkeypatch):
    for v in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        monkeypatch.delenv(v, raising=False)
    home = tmp_path / "home"
    (home / "Library" / "CloudStorage" / "Dropbox-Personal").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    assert export.cloud_synced(home / "Library" / "CloudStorage" / "Dropbox-Personal" / "ex") == "Dropbox"
    assert export.cloud_synced(home / "Library" / "Mobile Documents" / "com~apple~CloudDocs" / "ex") == "iCloud Drive"
    assert export.cloud_synced(home / "Documents" / "ex") is None


async def test_an_export_into_a_synced_root_says_so(call, indexed_ntfs, export_root, monkeypatch):
    monkeypatch.setenv("OneDrive", str(export_root.parent))
    out = await call("cdexp_export_range", disk=indexed_ntfs, volume="0", offset="0", length=16,
                     purpose="the cloud root test", folder="r")
    assert "OneDrive" in out["root_note"] and "leaves this machine" in out["root_note"]
    started = await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                         purpose="the cloud root test", folder="f")
    assert "OneDrive" in started["root_note"]
    await _finished(call, started)
    monkeypatch.delenv("OneDrive")
    out = await call("cdexp_export_range", disk=indexed_ntfs, volume="0", offset="0", length=16,
                     purpose="the cloud root test", folder="r2")
    assert "root_note" not in out


async def test_an_export_that_makes_the_log_private_says_so_once(call, export_root):
    if sys.platform == "win32":
        pytest.skip("POSIX")
    (export_root / export.PRIVATE).mkdir()
    os.chmod(export_root / export.PRIVATE, 0o755)
    first, second = [await call("cdexp_export_range", disk="fat", folder=name, offset="0", length=512,
                                purpose="the log test") for name in ("one", "two")]
    assert first["log_note"] == srv.LOG_MADE_PRIVATE_NOTE and "log_note" not in second
