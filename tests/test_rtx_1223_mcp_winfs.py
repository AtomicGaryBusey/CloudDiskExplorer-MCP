"""Windows file handling of the export folders, from a review on Windows 11 ARM64 (2026-12-23): winfs, privateroot and
export with long paths, short names, access lists and files others hold open. The Windows cases skip elsewhere."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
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
from conftest import ToolFailed


# -- a refusal says what is wrong, before anything is made -----------------------------------------------------------

@windows
async def test_a_folder_named_by_its_short_name_is_refused_with_its_own(call, indexed_ntfs, export_root):
    import ctypes
    own = export_root / "A long folder name"
    export.folder(export_root, "A long folder name/one")
    text = ctypes.create_unicode_buffer(600)
    ctypes.windll.kernel32.GetShortPathNameW(str(own), text, 600)
    short = Path(text.value).name
    if short == own.name:
        pytest.skip("this volume makes no short (8.3) names")
    with pytest.raises(ToolFailed, match="another name of the folder 'A long folder name'"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"], purpose="short name",
                   folder=f"{short}/two")
    assert os.listdir(own) == ["one"]
    assert export.folder(export_root, "A LONG folder name/two") == own / "two"  # another case is no other name


@windows
@pytest.mark.parametrize("tool", ["cdexp_export", "cdexp_export_range"])
@pytest.mark.parametrize("folder, said", [
    ("case/what?", "may not hold any of"), ("a|b", "may not hold any of"), ("case/NUL", "Windows reserves")])
async def test_a_name_windows_does_not_take_is_said_to_be_so(call, indexed_ntfs, export_root, tool, folder, said):
    asked = {"volume": "0", "paths": ["/big/renamed-201.txt"]} if tool == "cdexp_export" else {"offset": "0", "length": 16}
    with pytest.raises(ToolFailed, match=said):
        await call(tool, disk=indexed_ntfs, purpose="a bad name", folder=folder, **asked)
    assert os.listdir(export_root) == []


@windows
def test_a_folder_that_cannot_be_opened_is_not_called_a_link(tmp_path):
    export.folder(tmp_path, "case/one")
    me = f"*{winfs.user_sid()}"
    _icacls(tmp_path / "case", "/deny", f"{me}:(AD)")
    try:
        with pytest.raises(export.ExportError, match=r"'case' cannot be opened \(EACCES: Access is denied"):
            export.folder(tmp_path, "case/two")
    finally:
        _icacls(tmp_path / "case", "/remove:d", me)


@windows
async def test_a_folder_that_cannot_be_made_gives_the_reason(call, indexed_ntfs, export_root):
    log = export.root_log(export_root)
    me = f"*{winfs.user_sid()}"
    _icacls(export_root, "/deny", f"{me}:(AD)")
    try:
        with pytest.raises(ToolFailed, match=r"cannot create the export folder or its log \(EACCES: Access is denied"):
            await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"], purpose="denied",
                       folder="case")
    finally:
        _icacls(export_root, "/remove:d", me)
    assert log.parent.is_dir()


# -- a log another program is reading --------------------------------------------------------------------------------

def _hold(path):
    """`path` open for reading as many programs open it: others may read it, not write to it. A function closing it."""
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                     wintypes.DWORD, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.CreateFileW(str(path), 0x80000000, 0x1, None, 3, 0, None)  # GENERIC_READ, FILE_SHARE_READ
    assert handle != wintypes.HANDLE(-1).value
    return lambda: kernel32.CloseHandle(handle)


@windows
@pytest.mark.parametrize("held_folder", [False, True])
def test_an_append_waits_for_a_reader_that_does_not_share(tmp_path, monkeypatch, held_folder):
    import threading
    target, folder = export.open_folder(tmp_path, "case")
    try:
        path = target / export.LOG_NAME
        log = export.At(folder, export.LOG_NAME, path) if held_folder else path
        timer = threading.Timer(0.4, _hold(path))
        timer.start()
        export.append([log], [{"record": "after the reader"}])
        timer.join()
        assert _records(path) == [{"record": "after the reader"}]
        monkeypatch.setattr(winfs, "SHARE_WAIT", 0.2)
        close = _hold(path)
        try:
            with pytest.raises(export.AppendError, match="used by another process"):
                export.append([log], [{"record": "never"}])
        finally:
            close()
    finally:
        export.close_dir(folder)


# -- the cloud warning, whatever names the synced folder -------------------------------------------------------------

@windows
@pytest.mark.parametrize("extended_root", [False, True])
@pytest.mark.parametrize("named", ["itself", "junction", "short"])
def test_a_synced_folder_named_another_way_is_still_seen(tmp_path, monkeypatch, named, extended_root):
    import _winapi
    import ctypes
    synced = tmp_path / "OneDrive - Example"
    (synced / "exports").mkdir(parents=True)
    place = synced
    if named == "junction":
        place = tmp_path / "link"
        _winapi.CreateJunction(str(synced), str(place))
    elif named == "short":
        text = ctypes.create_unicode_buffer(600)
        ctypes.windll.kernel32.GetShortPathNameW(str(synced), text, 600)
        place = Path(text.value)
        if place.name == synced.name:
            pytest.skip("this volume makes no short (8.3) names")
    for name in ("OneDriveCommercial", "OneDriveConsumer"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OneDrive", str(place))
    for folder, service in ((synced / "exports", "OneDrive"), (tmp_path, None)):
        monkeypatch.setenv(export.ROOT_ENV, _long(folder) if extended_root else str(folder))
        assert export.cloud_synced(export.root()) == service


# -- a refused new folder is let go of (every platform) --------------------------------------------------------------

def test_a_new_folder_refused_after_it_is_made_is_not_kept_open(tmp_path, monkeypatch):
    import clouddiskexplorer_mcp.server as srv
    made = []

    def make(base, name):
        made.append(export.open_folder(base, name))
        return made[-1]

    def refuse(root, below=None):
        raise export.ExportError("not private")

    monkeypatch.setattr(export, "_private", refuse)
    with pytest.raises(export.ExportError, match="not private"):
        srv._new_folder(tmp_path.resolve(), "case", "d", "0", make)
    with pytest.raises(OSError):  # closed already
        export.close_dir(made[0][1])


# -- a log's lines keep their order when the server stops (every platform) -------------------------------------------

@pytest.mark.parametrize("held", ["export", "file"])
async def test_a_cancelled_exports_end_record_comes_last(tmp_path, monkeypatch, held):
    import asyncio
    import threading
    import clouddiskexplorer_mcp.server as srv
    written, waiting = [], threading.Event()

    def append(logs, records):  # `held`'s record waits, as for a program that reads the log without sharing it
        for record in records:
            if record["record"] == held:
                waiting.set()
                time.sleep(0.3)
            written.append(record["record"])

    async def job(job_id):
        return {"status": "running"}

    async def file_record(*args):
        return {"record": "file"}

    monkeypatch.setattr(export, "append", append)
    monkeypatch.setattr(export.Manifest, "new_rows", lambda self: [{}])
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_file_record", file_record)
    task = asyncio.create_task(srv._follow_export("1-1", "d", "0", tmp_path, [], {"record": "export"}))
    assert await asyncio.to_thread(waiting.wait, 10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.5)  # a record still waiting would be written now
    assert written == ["export", "end"] if held == "export" else written == ["export", "file", "end"]


# -- another account's rights over attributes ------------------------------------------------------------------------

@pytest.mark.parametrize("mask", [0x100, 0x10, 0x110], ids=["attributes", "extended attributes", "both"])
def test_a_right_to_write_attributes_matters_from_the_root_down(mask):
    assert winfs._dangerous(mask, True) and winfs._dangerous(mask | 0x120089, True)
    assert not winfs._dangerous(mask, False)  # above the root: as before


@windows
@pytest.mark.parametrize("right", ["(WA)", "(WEA)", "(OI)(CI)(IO)(WA)"])
def test_another_accounts_right_to_write_attributes_is_refused(tmp_path, monkeypatch, right):
    root = tmp_path / "r"
    root.mkdir()
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    export.folder(export.root(), "case/one")
    log = export.root_log(root)
    export.append([log], [{"record": "x"}])
    privateroot.check(root, ["case/one", f"{export.PRIVATE}/{export.LOG_NAME}"])  # what this server makes passes
    _icacls(tmp_path, "/grant", f"{EVERYONE}:(WA,WEA)")  # above the root
    _icacls(root, "/grant", f"{EVERYONE}:(RX)")
    privateroot.check(root, ["case/one"])
    changed = [root / "case" / "one", root / "case", root] + ([log] if right in ("(WA)", "(WEA)") else [])
    for path in changed:
        _icacls(path, "/grant", f"{EVERYONE}:{right}")
        with pytest.raises(export.ExportError, match='take "Write attributes" and "Write extended attributes" from'):
            export._private(root, ["case/one", f"{export.PRIVATE}/{export.LOG_NAME}"])
        _icacls(path, "/remove:g", EVERYONE)
    privateroot.check(root, ["case/one"])
    _icacls(root, "/grant", f"{EVERYONE}:(WA,WD)")  # more than attributes: the general reason
    with pytest.raises(privateroot.NotPrivate, match="lets another principal change it$"):
        privateroot.check(root)


# -- a root whose path holds a part ending in a space or a dot -------------------------------------------------------

@windows
@pytest.mark.parametrize("name", ["exports ", "exports."])
def test_a_root_with_a_part_ending_in_a_space_or_a_dot_is_refused(tmp_path, monkeypatch, name):
    os.makedirs(_long(tmp_path / name) + "\\in")
    (tmp_path / "exports").mkdir()
    for root in (tmp_path / name, tmp_path / name / "in", Path(_long(tmp_path / name)), Path(_long(tmp_path / name / "in"))):
        with pytest.raises(privateroot.NotPrivate, match="ends in a space or a dot: rename that folder"):
            privateroot.check(root)
    with pytest.raises(privateroot.NotPrivate, match="ends in a space or a dot"):
        privateroot.check(tmp_path, [f"{name}/in"])
    monkeypatch.setenv(export.ROOT_ENV, _long(tmp_path / name / "in"))
    with pytest.raises(export.ExportError, match="ends in a space or a dot"):
        export.root()
    privateroot.check(tmp_path / "exports", ["a.b c"])
