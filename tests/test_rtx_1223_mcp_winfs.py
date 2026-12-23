"""Windows file handling of the export folders, from a review on Windows 11 ARM64 (2026-12-23): winfs, privateroot and
export with long paths, short names, access lists and files others hold open. The Windows cases skip elsewhere."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from clouddiskexplorer_mcp import export, privateroot, winfs

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows only: its paths and access lists")
EVERYONE = "*S-1-1-0"


def _long(path) -> str:
    return "\\\\?\\" + str(path)


def _below(base: Path, length: int) -> str:
    """A relative folder of two parts whose whole path below `base` is `length` characters."""
    left = length - len(str(base)) - 1
    return "p" * (left // 2) + "/" + "q" * (left - left // 2 - 1)


def _icacls(path, *args: str) -> None:
    subprocess.run(["icacls", str(path), *args], check=True, capture_output=True)


def _records(log: Path) -> list[dict]:
    with open(_long(log), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


@pytest.fixture
def export_root(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "r"
    root.mkdir()
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    return root.resolve()


# -- paths of 260 characters and more, where LongPathsEnabled is off (Windows' default) ------------------------------

@windows
@pytest.mark.parametrize("path, opened", [
    ("C:\\x\\" + "a" * 234, "C:\\x\\" + "a" * 234),  # 239
    ("C:\\x\\" + "a" * 235, "\\\\?\\C:\\x\\" + "a" * 235),
    ("C:\\x\\" + "\U0001f600" * 118, "\\\\?\\C:\\x\\" + "\U0001f600" * 118),  # 123 characters, 241 UTF-16 units
    ("\\\\server\\share\\" + "a" * 240, "\\\\?\\UNC\\server\\share\\" + "a" * 240),
    ("\\\\?\\C:\\" + "a" * 250, "\\\\?\\C:\\" + "a" * 250)],
    ids=["239 units", "240 units", "units not characters", "UNC", "already extended"])
def test_a_long_path_is_opened_in_its_extended_form(path, opened):
    assert winfs.extended(path) == opened and winfs.plain(opened) == winfs.plain(path)


@windows
@pytest.mark.parametrize("length", [200, 245, 258, 300])
async def test_an_export_into_a_long_folder_is_copied_verified_and_logged(call, indexed_ntfs, export_root, length):
    folder = _below(export_root, length)
    out = await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                     purpose="a long folder", folder=folder, wait_seconds=30)
    if "export" not in out:
        out = await call("cdexp_job_status", job_id=out["job"]["id"], wait_seconds=30)
    assert out["export"]["status"] == "done" and out["export"]["verified"] == 1, out["export"]
    target = export_root / folder
    assert len(str(target)) == length and out["export"]["provenance_logs"][0] == str(target / export.LOG_NAME)
    records = ["export", "file", "end"]
    assert [r["record"] for r in _records(target / export.LOG_NAME)] == records
    assert [r["record"] for r in _records(export_root / export.PRIVATE / export.LOG_NAME)] == ["export_request", *records]


@windows
def test_a_long_exported_file_is_verified_and_one_outside_is_not_read(tmp_path):
    inside, outside = tmp_path / "in", tmp_path / "out"
    row = {"size": "3", **{k: getattr(hashlib, k)(b"abc").hexdigest() for k in ("md5", "sha1", "sha256")}}
    for folder, verified in ((inside, True), (outside, False)):
        file = folder / _below(folder, 290)
        os.makedirs(_long(file.parent))
        with open(_long(file), "wb") as f:
            f.write(b"abc")
        for output in (str(file), _long(file)):
            for held in (inside, Path(_long(inside))):
                assert export.verify({**row, "output": output}, held)["verified"] is verified


@windows
def test_a_long_component_another_principal_can_change_is_refused(tmp_path):
    rel = _below(tmp_path, 300)
    os.makedirs(_long(tmp_path / rel))
    privateroot.check(tmp_path, [rel])
    _icacls(_long(tmp_path / rel), "/grant", f"{EVERYONE}:(F)")
    with pytest.raises(privateroot.NotPrivate, match="another principal"):
        privateroot.check(tmp_path, [rel])


@windows
def test_a_root_of_a_long_path(tmp_path, monkeypatch):
    root = tmp_path / _below(tmp_path, 280)
    os.makedirs(_long(root))
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    base = export.root()
    assert base == root and isinstance(export.free_space(base), int)
    log = export.root_log(base)
    export.append([log], [{"record": "x"}])
    assert log == root / export.PRIVATE / export.LOG_NAME and _records(log) == [{"record": "x"}]
    assert export.folder(base, "case") == root / "case"
    os.unlink(_long(log))
    os.mkdir(_long(log))
    with pytest.raises(export.ExportError, match="not a regular file"):
        export.root_log(base)
    _icacls(_long(root), "/grant", f"{EVERYONE}:(F)")
    with pytest.raises(export.ExportError, match="another principal"):
        export.root()


# -- what cannot be examined is refused, never taken as missing -------------------------------------------------------

@windows
def test_a_component_that_cannot_be_examined_is_refused(tmp_path):
    parent, child = tmp_path / "p", tmp_path / "p" / "c"
    child.mkdir(parents=True)
    me = f"*{winfs.user_sid()}"
    _icacls(child, "/grant", f"{EVERYONE}:(F)")
    _icacls(child, "/deny", f"{me}:(RA)")
    _icacls(parent, "/deny", f"{me}:(RD)")  # else its listing gives the child's attributes
    try:
        assert not os.path.lexists(child)
        with pytest.raises(privateroot.NotPrivate, match="cannot be examined"):
            privateroot.check(tmp_path, ["p/c"])
    finally:
        _icacls(parent, "/remove:d", me)
        _icacls(child, "/remove:d", me)
    (tmp_path / "f").write_bytes(b"")
    privateroot.check(tmp_path, ["p/none", "none/c", "p/a?b", "f/c"])  # nothing of these names: no component to examine
