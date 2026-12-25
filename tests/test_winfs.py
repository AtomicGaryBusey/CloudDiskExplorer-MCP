"""Overnight item e (owner decision 2026-12-03): the export folder rules on Windows, by handle (winfs). Windows only:
run by the Windows machines (Cloud Disk Explorer (RTX), (Windows x86))."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from clouddiskexplorer_mcp import export, winfs

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only: the handle layer (winfs)")


def _junction(link, target):
    # A junction needs no privilege (a file symbolic link does without Developer Mode).
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


def test_a_new_folder_is_made_and_held(tmp_path):
    target, folder = export.open_folder(tmp_path, "case/usb")
    try:
        assert target.is_dir() and (target / export.LOG_NAME).is_file()
        with pytest.raises(PermissionError):  # held without FILE_SHARE_DELETE: not renamed while open
            os.rename(target, tmp_path / "case" / "moved")
    finally:
        export.close_dir(folder)
    os.rename(target, tmp_path / "case" / "moved")  # free once closed


@pytest.mark.parametrize("again", ["case/usb", "CASE/USB", "case/Usb"])
def test_a_folder_is_never_reused_in_any_case(tmp_path, again):
    export.close_dir(export.open_folder(tmp_path, "case/usb")[1])
    with pytest.raises(export.ExportError, match="already exists"):
        export.open_folder(tmp_path, again)


def test_a_junction_on_the_way_is_refused(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _junction(tmp_path / "case", elsewhere)
    with pytest.raises(export.ExportError, match="symbolic link or a file"):
        export.open_folder(tmp_path, "case/usb")
    assert list(elsewhere.iterdir()) == []  # nothing made through it


def test_a_file_on_the_way_is_refused(tmp_path):
    (tmp_path / "case").write_bytes(b"x")
    with pytest.raises(export.ExportError, match="symbolic link or a file"):
        export.open_folder(tmp_path, "case/usb")


def test_an_earlier_exports_folder_is_not_entered(tmp_path):
    export.close_dir(export.open_folder(tmp_path, "case")[1])
    with pytest.raises(export.ExportError, match="earlier export"):
        export.open_folder(tmp_path, "case/more")


def test_files_by_handle_create_append_rehash(tmp_path):
    target, folder = export.open_folder(tmp_path, "r")
    try:
        fd = export.create_file_at(folder, "range.bin")
        export.write_all(fd, b"hello world")
        os.fsync(fd)
        assert isinstance(export.free_space(fd), int)
        os.close(fd)
        with pytest.raises(FileExistsError):
            export.create_file_at(folder, "range.bin")  # never an existing file
        found = export.rehash_at(folder, "range.bin")
        assert found["bytes"] == 11
        log = export.At(folder, export.LOG_NAME, target / export.LOG_NAME)
        export.append([log], [{"record": "a"}])
        export.append([log], [{"record": "b"}])
        assert (target / export.LOG_NAME).read_text().splitlines() == ['{"record": "a"}', '{"record": "b"}']
    finally:
        export.close_dir(folder)


def test_a_junction_at_the_roots_private_folder_is_refused(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    _junction(root / export.PRIVATE, elsewhere)
    with pytest.raises(export.ExportError, match="symbolic link"):
        export.root_log(root)


def test_a_root_log_by_path_appends(tmp_path):
    log = export.root_log(tmp_path)
    export.append([log], [{"record": "x"}])
    assert log.read_text() == '{"record": "x"}\n'


# -- own backlog item 4 (2026-12-03): what this server makes is private, as cdexp's own private files are ------------

def _sddl(path) -> str:
    """The access list of `path` as SDDL, read as cdexp's private.access_list reads it (GetNamedSecurityInfoW, then
    ConvertSecurityDescriptorToStringSecurityDescriptorW), with no subprocess: powershell.exe 5.1 started from
    PowerShell 7 inherits its PSModulePath and cannot load Get-Acl (RTX's run of 499a407)."""
    import ctypes
    from ctypes import wintypes
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32.GetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                               ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                               ctypes.POINTER(ctypes.c_void_p)]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(wintypes.ULONG)]
    advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    descriptor, text = ctypes.c_void_p(), wintypes.LPWSTR()
    # SE_FILE_OBJECT (1), DACL_SECURITY_INFORMATION (4)
    status = advapi32.GetNamedSecurityInfoW(str(path), 1, 4, None, None, None, None, ctypes.byref(descriptor))
    if status != 0:
        raise ctypes.WinError(status)
    try:
        if not advapi32.ConvertSecurityDescriptorToStringSecurityDescriptorW(descriptor, 1, 4, ctypes.byref(text),
                                                                             None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return text.value
        finally:
            kernel32.LocalFree(text)
    finally:
        kernel32.LocalFree(descriptor)


def _trustees(sddl: str) -> tuple[str, set[str]]:
    """The DACL's flags (after D:, before the first entry) and the SIDs it allows; no deny entry may be there."""
    import re
    dacl = sddl[sddl.index("D:") + 2:].split("S:", 1)[0]
    flags = dacl.split("(", 1)[0]
    assert "(D;" not in dacl, sddl
    return flags, set(re.findall(r"\(A;[^;]*;[^;]*;[^;]*;[^;]*;([^)]+)\)", dacl))


def _private_to_this_user(trustees: set[str]) -> bool:
    allowed = {winfs.user_sid(), "SY", "BA"}
    return bool(trustees) and trustees <= allowed and winfs.user_sid() in trustees


def test_a_folder_made_here_is_private_and_passes_it_on(tmp_path):
    target, folder = export.open_folder(tmp_path, "case/usb")
    try:
        for made in (tmp_path / "case", target):  # every part this server made
            flags, trustees = _trustees(_sddl(made))
            assert "P" in flags and _private_to_this_user(trustees), _sddl(made)
        flags, trustees = _trustees(_sddl(target / export.LOG_NAME))  # made by handle, with its own list
        assert "P" in flags and _private_to_this_user(trustees), _sddl(target / export.LOG_NAME)
        (target / "by-cdexp.txt").write_text("x")  # what cdexp's export writes there, by path: inherited
        flags, trustees = _trustees(_sddl(target / "by-cdexp.txt"))
        assert _private_to_this_user(trustees), _sddl(target / "by-cdexp.txt")
    finally:
        export.close_dir(folder)


def test_a_file_made_by_handle_is_private(tmp_path):
    target, folder = export.open_folder(tmp_path, "r")
    try:
        os.close(export.create_file_at(folder, "range.bin"))
        flags, trustees = _trustees(_sddl(target / "range.bin"))
        assert "P" in flags and _private_to_this_user(trustees), _sddl(target / "range.bin")
    finally:
        export.close_dir(folder)


def test_a_log_made_by_append_is_private_by_its_own_list(tmp_path):
    # cdexp's review of its port of winfs (2026-12-04): a file open_append_at or open_append makes gets the private
    # list itself, not by inheritance; the folder here is the test's, whose list is not the private one.
    folder = winfs.open_root(tmp_path)
    try:
        os.close(winfs.open_append_at(folder, "at.jsonl"))
    finally:
        winfs.close_dir(folder)
    os.close(winfs.open_append(tmp_path / "by-path.jsonl"))
    for name in ("at.jsonl", "by-path.jsonl"):
        flags, trustees = _trustees(_sddl(tmp_path / name))
        assert "P" in flags and _private_to_this_user(trustees), _sddl(tmp_path / name)


def test_a_name_beyond_the_basic_plane_is_made_whole(tmp_path):
    # cdexp's review of its port of winfs: the UNICODE_STRING's length counted characters, so an emoji's name was made
    # cut short. The name made must be exactly the one asked for.
    name = "case-\U0001f600-\U0001f4be"
    folder = winfs.open_root(tmp_path)
    try:
        winfs.mkdir_at(folder, name)
        os.close(winfs.create_file_at(folder, name + ".bin"))
    finally:
        winfs.close_dir(folder)
    assert sorted(os.listdir(tmp_path)) == sorted([name, name + ".bin"])


def test_an_existing_parent_keeps_its_own_list(tmp_path):
    (tmp_path / "shared").mkdir()
    before = _sddl(tmp_path / "shared")
    export.close_dir(export.open_folder(tmp_path, "shared/new")[1])
    assert _sddl(tmp_path / "shared") == before  # the examiner's folder is not changed


# -- private export roots (security review H2/H3): winfs.check_private ----------------------------------------------

def _private_root(tmp_path):
    from clouddiskexplorer_mcp.privateroot import check
    root = tmp_path / "root"
    root.mkdir()
    return root, check


def test_a_private_root_passes(tmp_path):
    root, check = _private_root(tmp_path)
    (root / "a").mkdir()
    check(root, ["a", "not-made-yet"])


def test_a_root_granting_everyone_modify_is_refused(tmp_path):
    from clouddiskexplorer_mcp.privateroot import NotPrivate
    root, check = _private_root(tmp_path)
    subprocess.run(["icacls", str(root), "/grant", "*S-1-1-0:(M)"], check=True, capture_output=True)
    with pytest.raises(NotPrivate, match="an ACL entry"):
        check(root)


def test_a_child_granting_everyone_full_control_is_refused(tmp_path):
    from clouddiskexplorer_mcp.privateroot import NotPrivate
    root, check = _private_root(tmp_path)
    (root / "a").mkdir()
    subprocess.run(["icacls", str(root / "a"), "/grant", "*S-1-1-0:(F)"], check=True, capture_output=True)
    with pytest.raises(NotPrivate, match="a: an ACL entry"):
        check(root, ["a"])


def test_a_junction_on_the_path_is_refused(tmp_path):
    from clouddiskexplorer_mcp.privateroot import NotPrivate
    root, check = _private_root(tmp_path)
    (tmp_path / "target").mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "j"), str(tmp_path / "target")], check=True,
                   capture_output=True)
    with pytest.raises(NotPrivate, match="a reparse point"):
        check(root, ["j"])
    with pytest.raises(NotPrivate, match="a reparse point"):
        check(root / "j")


# -- a log that others can read (security review acf_cd5d8564, owner decision 2026-12-25) ------------------------------------------------

def _grant(path, rights):
    subprocess.run(["icacls", str(path), "/grant", f"*S-1-5-32-545:{rights}"], check=True, capture_output=True)  # Users


@pytest.mark.parametrize("on", ["folder", "log", "both"])
def test_a_log_that_others_can_read_is_made_private(tmp_path, on):
    log = export.root_log(tmp_path)
    export.append([log], [{"record": "x"}])
    export.root_log(tmp_path)
    export.log_was_shared(tmp_path)
    (tmp_path / "other").mkdir()
    # Only a list that gives others something is replaced: mkdir(0o700)'s names the owner (OW), and is left as it is.
    folder = _sddl(log.parent) if on == "log" else winfs.private_sddl(True)
    for path, name in ((log.parent, "folder"), (log, "log"), (tmp_path / "other", "both")):
        if on in (name, "both"):
            _grant(path, "(R)")
    other = _sddl(tmp_path / "other")
    assert export.root_log(tmp_path) == log
    # SetNamedSecurityInfoW marks the list it sets auto-inherited (AI), which gives nobody anything; P is what protects it.
    assert _sddl(log.parent).replace("D:PAI(", "D:P(") == folder
    assert _sddl(log).replace("D:PAI(", "D:P(") == winfs.private_sddl(False)
    assert _sddl(tmp_path / "other") == other and log.read_text() == '{"record": "x"}\n'
    assert export.log_was_shared(tmp_path)
    export.root_log(tmp_path)
    assert not export.log_was_shared(tmp_path)
    export.append([log], [{"record": "y"}])


def test_an_access_list_that_cannot_be_changed_refuses_the_export(tmp_path, monkeypatch):
    export.root_log(tmp_path)

    def no(*_a):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(winfs, "make_private", no)
    with pytest.raises(export.ExportError, match="that cannot be changed"):
        export.root_log(tmp_path)
