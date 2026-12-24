r"""A disk image on a Windows share is read over a network, whether by \\SERVER\SHARE or by a mapped drive letter (D-303)."""

from __future__ import annotations

import sys

import pytest

import clouddiskexplorer_mcp.server as srv


@pytest.fixture
def drives(monkeypatch):
    asked = []

    def kind(root):
        asked.append(root)
        return {"Z:\\": 4, "C:\\": 3}.get(root, 1)
    monkeypatch.setattr(srv, "_drive_type", kind)
    return asked


@pytest.mark.parametrize("description, place", [
    (r"Z:\case\disk.vhd", "remote"), ("Z:/case/disk.vhd", "remote"), (r"C:\case\disk.vhd", "local"),
    (r"E:\disk.vhd", "local"), (r"parts:C:\a.001+Z:\a.002", "remote"), (r"parts:C:\a.001+C:\a.002", "local"),
    (r"inner:Z:\disk.vhd#/x/inner.img", "remote"), (r"inner:C:\disk.vhd#/x/inner.img", "local"),
    (r"\\nas\case\disk.vhd", "remote"), (r"\\?\UNC\nas\case\disk.vhd", "remote"), (r"\\?\unc\nas\case\disk.vhd", "remote"),
    (r"\\.\PhysicalDrive1", None), (r"\\?\C:\disk.vhd", None), ("/images/disk.vhd", "local"), ("https://h/x.vhd", "remote"),
    (r"parts:C:\a.001+inner:Z:\b.vhd", "remote"), ("chain:base+top", None), ("", None), (None, None)])
def test_where_a_source_is_read_from(drives, description, place):
    assert srv._place_of(description) == place


def test_the_drive_s_root_is_what_is_asked(drives):
    srv._place_of(r"Z:\case\disk.vhd")
    assert drives == ["Z:\\"]


def test_the_real_check():
    if sys.platform == "win32":
        import os
        assert srv._drive_type(os.environ["SystemDrive"] + "\\") == 3  # DRIVE_FIXED
    else:
        assert srv._drive_type("C:\\") == 0


def test_an_error_is_not_known(monkeypatch):
    import ctypes

    class Broken:
        def __getattr__(self, name):
            raise OSError("no such library")
    monkeypatch.setattr(ctypes, "windll", Broken(), raising=False)
    assert srv._drive_type("Z:\\") == 0


def test_windows_is_asked_with_the_root(monkeypatch):
    import ctypes
    from types import SimpleNamespace
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(
        GetDriveTypeW=lambda root: 4 if root.value == "Z:\\" else 3)), raising=False)
    assert srv._place_of(r"Z:\disk.vhd") == "remote" and srv._place_of(r"C:\disk.vhd") == "local"
