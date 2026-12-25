"""Folders and files opened by handle on Windows, for the export folder rules (owner decision 2026-12-03).

On macOS and Linux, export.py makes and opens each part of an export folder inside the one before it with dir_fd and
O_NOFOLLOW, so a folder swapped for a link while an export runs redirects nothing. Windows has no dir_fd, and Python
cannot open a folder at all. This module does the same with the native API, through ctypes:

- A folder is opened with CreateFileW (FILE_FLAG_BACKUP_SEMANTICS) and FILE_FLAG_OPEN_REPARSE_POINT, so a junction or
  symbolic link is opened itself, never followed; one that is a reparse point is refused. It is held without
  FILE_SHARE_DELETE, so while this server holds it nobody can rename or delete it.
- A child is made or opened by NtCreateFile relative to its parent's handle (OBJECT_ATTRIBUTES.RootDirectory), by its
  name alone: FILE_CREATE fails if the name exists (in any case, on NTFS), and FILE_OPEN_REPARSE_POINT again opens a
  link itself, which is then refused.
- A file's handle becomes an ordinary descriptor (msvcrt.open_osfhandle), so os.write, os.fsync and os.close work on
  it as on POSIX. A folder's handle stays a handle (Dir), closed with close_dir.
- Each folder and file made here is created with a private access list (own backlog item 4, 2026-12-03), as cdexp
  gives its own private files (cdexp/private.py): protected from inheritance, full control for this user (by SID),
  SYSTEM and the Administrators group, nobody else; a folder's entries are inherited by what is made inside it (cdexp's
  export writes there). POSIX's 0700 and 0600, on Windows. A volume with no access lists (FAT, exFAT) keeps none.

Used only on Windows (export.py imports it there); it imports on any platform, so that the package's own checks can
read it, but every function needs Windows. Its tests run on the Windows machines (tests/test_winfs.py).
"""

from __future__ import annotations

import ctypes
import errno
import os
import time
from collections.abc import Callable
from ctypes import wintypes
from typing import Any

WINDOWS = os.name == "nt"
if WINDOWS:
    import msvcrt  # type: ignore[import-not-found]  # Windows only

# Access rights and flags (winnt.h, winbase.h, ntifs.h)
GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
SYNCHRONIZE, DELETE = 0x00100000, 0x00010000
FILE_READ_ATTRIBUTES, FILE_LIST_DIRECTORY, FILE_TRAVERSE = 0x0080, 0x0001, 0x0020
FILE_ADD_FILE, FILE_ADD_SUBDIRECTORY, FILE_APPEND_DATA = 0x0002, 0x0004, 0x0004
FILE_SHARE_READ, FILE_SHARE_WRITE = 0x1, 0x2
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT = 0x02000000, 0x00200000
FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_REPARSE_POINT, FILE_ATTRIBUTE_NORMAL = 0x10, 0x400, 0x80
# NtCreateFile dispositions and options
FILE_OPEN, FILE_CREATE, FILE_OPEN_IF = 1, 2, 3
FILE_DIRECTORY_FILE, FILE_NON_DIRECTORY_FILE = 0x00000001, 0x00000040
FILE_SYNCHRONOUS_IO_NONALERT, FILE_OPEN_REPARSE_POINT = 0x00000020, 0x00200000
OBJ_CASE_INSENSITIVE = 0x40
FILE_ATTRIBUTE_TAG_INFO = 9  # FILE_INFO_BY_HANDLE_CLASS FileAttributeTagInfo
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

DIR_ACCESS = (FILE_LIST_DIRECTORY | FILE_ADD_FILE | FILE_ADD_SUBDIRECTORY | FILE_TRAVERSE | FILE_READ_ATTRIBUTES
              | SYNCHRONIZE)
SHARE = FILE_SHARE_READ | FILE_SHARE_WRITE  # never FILE_SHARE_DELETE: a held folder or file is not renamed or deleted
OPTIONS = FILE_SYNCHRONOUS_IO_NONALERT | FILE_OPEN_REPARSE_POINT

STATUS_OBJECT_NAME_COLLISION = 0xC0000035
STATUS_OBJECT_NAME_NOT_FOUND = 0xC0000034
STATUS_OBJECT_PATH_NOT_FOUND = 0xC000003A
STATUS_NOT_A_DIRECTORY = 0xC0000103
STATUS_FILE_IS_A_DIRECTORY = 0xC00000BA


class UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", wintypes.LPWSTR)]


class OBJECT_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Length", wintypes.ULONG), ("RootDirectory", wintypes.HANDLE),
                ("ObjectName", ctypes.POINTER(UNICODE_STRING)), ("Attributes", wintypes.ULONG),
                ("SecurityDescriptor", ctypes.c_void_p), ("SecurityQualityOfService", ctypes.c_void_p)]


class IO_STATUS_BLOCK(ctypes.Structure):
    _fields_ = [("Status", ctypes.c_void_p), ("Information", ctypes.c_size_t)]


class FILE_ATTRIBUTE_TAG_INFO_T(ctypes.Structure):
    _fields_ = [("FileAttributes", wintypes.DWORD), ("ReparseTag", wintypes.DWORD)]


# Every function declares argtypes and restype: a handle left to ctypes' default int conversion overflows on 64-bit
# Windows (Cloud Disk Explorer (RTX)'s note, 2026-12-02).
def _declare() -> tuple[ctypes.WinDLL, ctypes.WinDLL, ctypes.WinDLL]:  # type: ignore[name-defined]
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    ntdll = ctypes.WinDLL("ntdll")  # type: ignore[attr-defined]
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
    k32.GetCurrentProcess.argtypes = []
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD)]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG)]
    advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    k32.LocalFree.restype = ctypes.c_void_p
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                 wintypes.DWORD, wintypes.HANDLE]
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.GetFileInformationByHandleEx.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.GetFileInformationByHandleEx.restype = wintypes.BOOL
    k32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    k32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
    k32.GetDiskFreeSpaceExW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_ulonglong),
                                         ctypes.POINTER(ctypes.c_ulonglong), ctypes.POINTER(ctypes.c_ulonglong)]
    k32.GetDiskFreeSpaceExW.restype = wintypes.BOOL
    ntdll.NtCreateFile.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD, ctypes.POINTER(OBJECT_ATTRIBUTES),
                                    ctypes.POINTER(IO_STATUS_BLOCK), ctypes.c_void_p, wintypes.ULONG, wintypes.ULONG,
                                    wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG]
    ntdll.NtCreateFile.restype = wintypes.LONG
    ntdll.RtlNtStatusToDosError.argtypes = [wintypes.LONG]
    ntdll.RtlNtStatusToDosError.restype = wintypes.ULONG
    return k32, ntdll, advapi32


if WINDOWS:
    _k32, _ntdll, _advapi32 = _declare()


# Without LongPathsEnabled (Windows' default) a Win32 call finds nothing at a path of 260 UTF-16 units or more, though
# NtCreateFile, which works by handle, makes folders there: so every call by path takes `extended`'s form of it.
LONG_PATH = 240  # as cdexp's winpath.LONG_PATH: a folder's own limit is 248
_EXTENDED, _EXTENDED_UNC = "\\\\?\\", "\\\\?\\UNC\\"


def extended(path: str | os.PathLike[str]) -> str:
    """The text to open `path` by: a long one (LONG_PATH) in its extended form (\\\\?\\C:\\..., \\\\?\\UNC\\server\\share\\...),
    which Windows opens whatever its length; a shorter one, or one already extended, as it is."""
    text = os.fspath(path)
    if text.startswith(_EXTENDED) or len(text.encode("utf-16-le", "surrogatepass")) // 2 < LONG_PATH:
        return text
    full = os.path.abspath(text)  # an extended path is taken literally: normalised first, as Windows does a plain one
    return _EXTENDED_UNC + full[2:] if full.startswith("\\\\") else _EXTENDED + full


def plain(path: str | os.PathLike[str]) -> str:
    """`path` without the extended form's prefix: to compare and to show, never to open."""
    text = os.fspath(path)
    if text.startswith(_EXTENDED_UNC):
        return "\\\\" + text[len(_EXTENDED_UNC):]
    return text[len(_EXTENDED):] if text.startswith(_EXTENDED) else text


_SID: list[str] = []


def user_sid() -> str:
    """This process's user, as a SID string (S-1-5-21-...): TOKEN_USER of the process's token."""
    if _SID:
        return _SID[0]
    token = wintypes.HANDLE()
    if not _advapi32.OpenProcessToken(_k32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD()
        _advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser: its size first
        buffer = ctypes.create_string_buffer(size.value)
        if not _advapi32.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]  # TOKEN_USER.User.Sid
        text = wintypes.LPWSTR()
        if not _advapi32.ConvertSidToStringSidW(ctypes.c_void_p(sid), ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            _SID.append(text.value)
        finally:
            _k32.LocalFree(text)
    finally:
        _k32.CloseHandle(token)
    return _SID[0]


def private_sddl(folder: bool) -> str:
    """cdexp's private access list (cdexp/private.py's _sddl): D:P, protected from inheritance; full access (FA) for
    this user, SYSTEM (SY) and Administrators (BA); a folder's entries inherited by files (OI) and folders (CI)."""
    inherit = "OICI" if folder else ""
    return f"D:P(A;{inherit};FA;;;{user_sid()})(A;{inherit};FA;;;SY)(A;{inherit};FA;;;BA)"


_DESCRIPTORS: dict[bool, ctypes.c_void_p] = {}


def _descriptor(folder: bool) -> ctypes.c_void_p:
    """The private security descriptor (self-relative), made once per kind and kept for the process's life."""
    if folder not in _DESCRIPTORS:
        pointer = ctypes.c_void_p()
        if not _advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(private_sddl(folder), 1,  # SDDL_REVISION_1
                                                                               ctypes.byref(pointer), None):
            raise ctypes.WinError(ctypes.get_last_error())
        _DESCRIPTORS[folder] = pointer
    return _DESCRIPTORS[folder]


class Dir:
    """An open folder's handle. Not a descriptor: close it with close_dir."""
    __slots__ = ("handle",)

    def __init__(self, handle: int):
        self.handle = handle

    def __repr__(self) -> str:
        return "Dir(closed)" if self.handle is None else f"Dir({self.handle:#x})"


def _status_error(status: int, name: str) -> OSError:
    status &= 0xFFFFFFFF
    if status == STATUS_OBJECT_NAME_COLLISION:
        return FileExistsError(errno.EEXIST, "it exists", name)
    if status in (STATUS_OBJECT_NAME_NOT_FOUND, STATUS_OBJECT_PATH_NOT_FOUND):
        return FileNotFoundError(errno.ENOENT, "not found", name)
    if status == STATUS_NOT_A_DIRECTORY:
        return NotADirectoryError(errno.ENOTDIR, "not a folder", name)
    if status == STATUS_FILE_IS_A_DIRECTORY:
        return IsADirectoryError(errno.EISDIR, "a folder", name)
    code = _ntdll.RtlNtStatusToDosError(ctypes.c_long(status).value)
    return ctypes.WinError(code)


def _attributes(handle: int) -> int:
    info = FILE_ATTRIBUTE_TAG_INFO_T()
    if not _k32.GetFileInformationByHandleEx(handle, FILE_ATTRIBUTE_TAG_INFO, ctypes.byref(info), ctypes.sizeof(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return info.FileAttributes


def _no_link(handle: int, name: str, folder: bool) -> None:
    """Close and refuse a handle that is a reparse point (a junction, a symbolic link) or of the wrong kind."""
    try:
        attrs = _attributes(handle)
    except OSError:
        _k32.CloseHandle(handle)
        raise
    if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
        _k32.CloseHandle(handle)
        raise OSError(errno.ELOOP, "a junction or symbolic link: not followed", name)
    if folder != bool(attrs & FILE_ATTRIBUTE_DIRECTORY):
        _k32.CloseHandle(handle)
        raise (NotADirectoryError(errno.ENOTDIR, "not a folder", name) if folder
               else IsADirectoryError(errno.EISDIR, "a folder", name))


NAME_UNITS_MAX = 255  # NTFS: a name is at most 255 UTF-16 code units


def _single(name: str) -> str:
    if not name or name in (".", "..") or any(c in name for c in '\\/:\0'):
        raise OSError(errno.EINVAL, "one name, never a path", name)
    return name


def _utf16_units(name: str) -> int:
    """A name's length in UTF-16 code units, which a UNICODE_STRING counts (cdexp's review of its port, 2026-12-04:
    len() counts characters, so a name with a character outside the Basic Multilingual Plane, an emoji, reached
    Windows cut short, a different name made or opened with no error). Over NAME_UNITS_MAX: ENAMETOOLONG, never a
    16-bit length that wraps."""
    units = len(name.encode("utf-16-le", "surrogatepass")) // 2
    if units > NAME_UNITS_MAX:
        raise OSError(errno.ENAMETOOLONG, f"a name over {NAME_UNITS_MAX} UTF-16 units", name[:64])
    return units


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL)]


def _nt_create(parent: Dir, name: str, access: int, disposition: int, options: int,
               descriptor: ctypes.c_void_p | None = None) -> int:
    """NtCreateFile of `name` relative to the folder `parent`: a handle, or an OSError. `descriptor`, when given, is
    the security a new file or folder is created with (an existing one keeps its own)."""
    name = _single(name)
    buffer = ctypes.create_unicode_buffer(name)
    units = _utf16_units(name)
    text = UNICODE_STRING(units * 2, (units + 1) * 2, ctypes.cast(buffer, wintypes.LPWSTR))
    attributes = OBJECT_ATTRIBUTES(ctypes.sizeof(OBJECT_ATTRIBUTES), parent.handle, ctypes.pointer(text),
                                   OBJ_CASE_INSENSITIVE, descriptor, None)
    handle = wintypes.HANDLE()
    status_block = IO_STATUS_BLOCK()
    status = _ntdll.NtCreateFile(ctypes.byref(handle), access, ctypes.byref(attributes), ctypes.byref(status_block),
                                 None, FILE_ATTRIBUTE_NORMAL, SHARE, disposition, options, None, 0)
    if status < 0:
        raise _status_error(status, name)
    return handle.value


def open_root(path: str | os.PathLike[str]) -> Dir:
    """The export root (a folder a person configured), opened by its path, never through a link at its last part."""
    handle = _k32.CreateFileW(extended(path), DIR_ACCESS, SHARE, None, OPEN_EXISTING,
                              FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, None)
    if handle in (None, INVALID_HANDLE_VALUE):
        raise ctypes.WinError(ctypes.get_last_error())
    _no_link(handle, os.fspath(path), folder=True)
    return Dir(handle)


def mkdir_at(parent: Dir, name: str) -> None:
    """A new folder `name` in `parent`: FileExistsError if anything of that name (in any case) is there."""
    handle = _nt_create(parent, name, FILE_LIST_DIRECTORY | SYNCHRONIZE, FILE_CREATE,
                        FILE_DIRECTORY_FILE | OPTIONS, _descriptor(folder=True))
    _k32.CloseHandle(handle)


def open_dir_at(parent: Dir, name: str) -> Dir:
    """The folder `name` in `parent`, held; a junction, a link or a file there is refused."""
    handle = _nt_create(parent, name, DIR_ACCESS, FILE_OPEN, FILE_DIRECTORY_FILE | OPTIONS)
    _no_link(handle, name, folder=True)
    return Dir(handle)


def exists_at(parent: Dir, name: str) -> bool:
    """Whether anything named `name` is in `parent` (a link counts, never followed)."""
    try:
        handle = _nt_create(parent, name, FILE_READ_ATTRIBUTES | SYNCHRONIZE, FILE_OPEN, OPTIONS)
    except FileNotFoundError:
        return False
    _k32.CloseHandle(handle)
    return True


def _fd(handle: int, flags: int) -> int:
    try:
        return msvcrt.open_osfhandle(handle, flags | os.O_BINARY)
    except OSError:
        _k32.CloseHandle(handle)
        raise


def create_file_at(parent: Dir, name: str) -> int:
    """A new file `name` in `parent`, open for writing, as a descriptor; never an existing file or a link."""
    handle = _nt_create(parent, name, GENERIC_WRITE | SYNCHRONIZE, FILE_CREATE, FILE_NON_DIRECTORY_FILE | OPTIONS,
                        _descriptor(folder=False))
    return _fd(handle, os.O_WRONLY)


def open_read_at(parent: Dir, name: str) -> int:
    """The file `name` in `parent`, open for reading, as a descriptor; a link there is refused."""
    handle = _nt_create(parent, name, GENERIC_READ | SYNCHRONIZE, FILE_OPEN, FILE_NON_DIRECTORY_FILE | OPTIONS)
    _no_link(handle, name, folder=False)
    return _fd(handle, os.O_RDONLY)


SHARE_WAIT = 2.0  # seconds: how long an append waits for a program that reads the log without sharing it for writing
_ERROR_SHARING_VIOLATION = 32


def _once_shared(opening: Callable[[], int]) -> int:
    """`opening`'s handle, tried again for up to SHARE_WAIT while another program holds the file so that no one may
    write to it (an editor or a scanner reading it): such a read is usually over at once, and a provenance record that
    could not be written ends the log. Any other error, and one that lasts, is raised."""
    deadline = time.monotonic() + SHARE_WAIT
    while True:
        try:
            return opening()
        except OSError as exc:
            if getattr(exc, "winerror", None) != _ERROR_SHARING_VIOLATION or time.monotonic() >= deadline:
                raise
        time.sleep(0.05)


def open_append_at(parent: Dir, name: str) -> int:
    """The file `name` in `parent` (made if missing), open for appending only: with FILE_APPEND_DATA alone, every
    write lands at the end, as O_APPEND's do; a link there is refused. A file made here gets the private list itself,
    as create_file_at's do, not by inheritance from its folder (cdexp's review of its port, 2026-12-04)."""
    handle = _once_shared(lambda: _nt_create(
        parent, name, FILE_APPEND_DATA | FILE_READ_ATTRIBUTES | SYNCHRONIZE, FILE_OPEN_IF,
        FILE_NON_DIRECTORY_FILE | OPTIONS, _descriptor(folder=False)))
    _no_link(handle, name, folder=False)
    return _fd(handle, os.O_WRONLY | os.O_APPEND)


def open_append(path: str | os.PathLike[str]) -> int:
    """A log file by its path (made if missing), for appending only; a link at its last part is refused."""
    made_private = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), _descriptor(folder=False), False)

    def opening() -> int:
        handle = _k32.CreateFileW(extended(path), FILE_APPEND_DATA | FILE_READ_ATTRIBUTES | SYNCHRONIZE, SHARE,
                                  ctypes.byref(made_private),  # a file made here: the private list itself
                                  4,  # OPEN_ALWAYS
                                  FILE_FLAG_OPEN_REPARSE_POINT, None)
        if handle in (None, INVALID_HANDLE_VALUE):
            raise ctypes.WinError(ctypes.get_last_error())
        return handle

    handle = _once_shared(opening)
    _no_link(handle, os.fspath(path), folder=False)
    return _fd(handle, os.O_WRONLY | os.O_APPEND)


def close_dir(folder: Dir) -> None:
    """Close a folder's handle once: a second close is an error, never a CloseHandle of a number Windows may have
    given to something else since (RTX's run of 6e39d83)."""
    if folder.handle is None:
        raise OSError(errno.EBADF, "this folder's handle is already closed")
    handle, folder.handle = folder.handle, None
    _k32.CloseHandle(handle)


def free_space_of_fd(fd: int) -> int | None:
    """Free bytes for this user on the volume of an open file, None if not known."""
    handle = msvcrt.get_osfhandle(fd)
    buffer = ctypes.create_unicode_buffer(32768)
    if not _k32.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0):
        return None
    path = buffer.value
    folder = path.rsplit("\\", 1)[0] + "\\"
    free = ctypes.c_ulonglong()
    if not _k32.GetDiskFreeSpaceExW(folder, ctypes.byref(free), None, None):
        return None
    return free.value


# -- private export roots (security review H2/H3, owner decision 2026-12-04: shared roots are not supported) ----------
# Windows' half of privateroot.check: every component from the drive's root down to the export root, then the existing
# components below it, opened by name without following a reparse point: its owner must be trusted, and no allow ACE
# for an untrusted SID may grant a right that lets that principal replace, rename, add to or re-permission it. Inside the
# root: delete, delete-child, write-DAC, write-owner, add-file, add-subdirectory, write-attributes and
# write-extended-attributes (and the generic rights that hold them); above it, the last four are allowed (they cannot
# replace an existing component). A null DACL, an owner or ACL that cannot be read, an ACE type that is not understood,
# and a volume without persistent ACLs (FAT, exFAT) are refused. Trusted: this user, SYSTEM, Administrators, OWNER
# RIGHTS; above the root also TrustedInstaller.

TRUSTED_SIDS = frozenset({"S-1-5-18", "S-1-5-32-544", "S-1-3-4"})
TRUSTED_ABOVE = frozenset({"S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"})  # TrustedInstaller
_DELETE, _WRITE_DAC, _WRITE_OWNER = 0x10000, 0x40000, 0x80000
_GENERIC_ALL, _GENERIC_WRITE = 0x10000000, 0x40000000
_ADD_FILE, _ADD_SUBDIRECTORY, _DELETE_CHILD = 0x2, 0x4, 0x40
_MAX_ALLOWED = 0x02000000
_WRITE_ATTRIBUTES = 0x100 | 0x10  # FILE_WRITE_ATTRIBUTES, FILE_WRITE_EA (extended attributes)
_INHERIT_ONLY = 0x08
_INHERITS = 0x1 | 0x2  # OBJECT_INHERIT, CONTAINER_INHERIT: passed to what is created inside
_ACCESS_ALLOWED, _ACCESS_DENIED = 0, 1
# CREATOR OWNER stands for whoever creates a child, and no other account can create one in a private root: trusted where
# an inheritable ACE names it. CREATOR GROUP is not (automated review of a3c50e0): it stands for the creator's primary
# group, which can hold other accounts.
_CREATORS = frozenset({"S-1-3-0"})


def _dangerous(mask: int, inside: bool) -> bool:
    """Whether an allow ACE's mask lets its principal replace, rename, add to or re-permission the object."""
    if mask & (_GENERIC_ALL | _MAX_ALLOWED | _DELETE | _WRITE_DAC | _WRITE_OWNER | _DELETE_CHILD):
        return True
    return inside and bool(mask & (_GENERIC_WRITE | _ADD_FILE | _ADD_SUBDIRECTORY | _WRITE_ATTRIBUTES))


def _ace_refused(ace_type: int, flags: int, mask: int, sid: str | None, trusted: frozenset[str], inside: bool) -> bool:
    """Whether one ACE makes the object not private. A deny ACE takes rights away; an inherit-only ACE does not apply
    to the object itself; an allow ACE for a trusted SID is the examiner's own; any other type is not understood."""
    if ace_type == _ACCESS_DENIED:
        return False
    if flags & _INHERIT_ONLY and not (inside and flags & _INHERITS):
        return False  # applies neither to this object nor, above the root, to anything an export makes
    if ace_type != _ACCESS_ALLOWED or sid is None:
        return True
    # Automated security review of 77d41b9: inside the root, an inheritable ACE (inherit-only or not) is passed to every
    # folder and file an export creates there, so it is judged by the rights it would pass on.
    return sid not in (trusted | _CREATORS if flags & _INHERITS else trusted) and _dangerous(mask, inside)


def check_private(root: os.PathLike[str] | str, below: list[str]) -> None:
    """Refuse (privateroot.NotPrivate) unless the export root and its existing components below are private."""
    from pathlib import PureWindowsPath
    from .privateroot import NotPrivate
    root = PureWindowsPath(os.fspath(root))
    if not root.is_absolute():
        raise NotPrivate(f"{root}: not an absolute path")
    # Automated security review of 77d41b9, as privateroot: no "." or ".." component, and nothing below the root that
    # is absolute or carries a drive.
    for rel in below:
        if PureWindowsPath(rel).anchor or PureWindowsPath(rel).drive:
            raise NotPrivate(f"{root}: {rel!r} below it is not a relative path")
    for part in [*root.parts[1:], *(p for rel in below for p in PureWindowsPath(rel).parts)]:
        if part in (".", ".."):
            raise NotPrivate(f"{root}: a '.' or '..' component")
        if part.endswith((" ", ".")):  # as export._parts refuses in the folder an agent names
            raise NotPrivate(f"{root}: {part!r} ends in a space or a dot: rename that folder, or choose another")
    _persistent_acls(root, NotPrivate)
    me = user_sid()
    parts = root.parts
    path = PureWindowsPath(parts[0])
    for part in parts[1:]:
        path = path / part
        _private_component(str(path), inside=path == root, me=me, error=NotPrivate)
    for rel in below:
        path = root
        for part in PureWindowsPath(rel).parts:
            path = path / part
            if _missing(str(path)):
                break
            _private_component(str(path), inside=True, me=me, error=NotPrivate)


def _missing(path: str) -> bool:
    """Whether nothing is at `path`, by Windows' own answer (no such file, folder or name). os.path.lexists answers False
    too where it may not look: such a component is not missing, and _private_component refuses it."""
    _declare_security()
    return _k32.GetFileAttributesW(extended(path)) == 0xFFFFFFFF and ctypes.get_last_error() in (2, 3, 123)


def _persistent_acls(root: Any, error: type) -> None:
    _declare_security()
    volume = ctypes.create_unicode_buffer(300)
    if not _k32.GetVolumePathNameW(str(root), volume, 300):
        raise error(f"{root}: its volume cannot be examined")
    flags = wintypes.DWORD()
    name = ctypes.create_unicode_buffer(64)
    if not _k32.GetVolumeInformationW(volume.value, None, 0, None, None, ctypes.byref(flags), name, 64):
        raise error(f"{root}: its volume cannot be examined")
    if not flags.value & 0x8:  # FILE_PERSISTENT_ACLS
        raise error(f"{root}: on a {name.value or 'volume'} volume without persistent ACLs (NTFS or ReFS only)")


def _private_component(path: str, inside: bool, me: str, error: type) -> None:
    _declare_security()
    attributes = _k32.GetFileAttributesW(extended(path))
    if attributes == 0xFFFFFFFF:
        raise error(f"{path}: cannot be examined")
    if attributes & 0x400:  # FILE_ATTRIBUTE_REPARSE_POINT: a junction, a symbolic link
        raise error(f"{path}: a reparse point (junction or link)")
    if not attributes & 0x10 and not inside:  # FILE_ATTRIBUTE_DIRECTORY
        raise error(f"{path}: not a directory")
    owner, dacl, sd = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    # SE_FILE_OBJECT 1; OWNER_SECURITY_INFORMATION 1 | DACL_SECURITY_INFORMATION 4
    if _advapi32.GetNamedSecurityInfoW(extended(path), 1, 0x1 | 0x4, ctypes.byref(owner), None, ctypes.byref(dacl), None,
                                       ctypes.byref(sd)) != 0:
        raise error(f"{path}: its owner and ACL cannot be read")
    try:
        trusted = TRUSTED_SIDS | {me} | (frozenset() if inside else TRUSTED_ABOVE)
        owner_sid = _sid_text(owner)
        if owner_sid is None or owner_sid not in (TRUSTED_SIDS | {me} | TRUSTED_ABOVE):
            raise error(f"{path}: owned by another account")
        if inside and owner_sid not in (me, "S-1-5-32-544"):
            raise error(f"{path}: not owned by this account")
        if not dacl:
            raise error(f"{path}: has no ACL (a null DACL grants everyone full access)")
        info = (wintypes.DWORD * 3)()  # ACL_SIZE_INFORMATION: AceCount, AclBytesInUse, AclBytesFree
        if not _advapi32.GetAclInformation(dacl, info, ctypes.sizeof(info), 2):  # AclSizeInformation
            raise error(f"{path}: its ACL cannot be read")
        for i in range(info[0]):
            ace = ctypes.c_void_p()
            if not _advapi32.GetAce(dacl, i, ctypes.byref(ace)):
                raise error(f"{path}: an ACE cannot be read")
            head = ctypes.cast(ace, ctypes.POINTER(ctypes.c_ubyte))
            ace_type, flags = head[0], head[1]
            mask = ctypes.cast(ace.value + 4, ctypes.POINTER(wintypes.DWORD))[0]
            sid = _sid_text(ctypes.c_void_p(ace.value + 8)) if ace_type in (_ACCESS_ALLOWED, _ACCESS_DENIED) else None
            if _ace_refused(ace_type, flags, mask, sid, trusted, inside):
                if not _ace_refused(ace_type, flags, mask & ~_WRITE_ATTRIBUTES, sid, trusted, inside):
                    raise error(
                        f"{path}: an ACL entry lets another principal write its attributes or extended attributes. In its "
                        'Advanced Security Settings, take "Write attributes" and "Write extended attributes" from every '
                        "account but yours, SYSTEM and Administrators (for an inherited entry, disable inheritance there "
                        "first)")
                raise error(f"{path}: an ACL entry lets another principal change it")
    finally:
        _k32.LocalFree(sd)


def make_private(path: str, folder: bool) -> bool:
    """privateroot.make_private, for a component _private_component has passed: where an entry of its access list gives any
    account but this one, SYSTEM and Administrators anything, the list is replaced by the private one of what this server makes
    (_descriptor), which inherits nothing. Whether it was."""
    _declare_security()
    dacl, sd = ctypes.c_void_p(), ctypes.c_void_p()
    status = _advapi32.GetNamedSecurityInfoW(extended(path), 1, 0x4, None, None, ctypes.byref(dacl), None, ctypes.byref(sd))
    if status != 0:
        raise ctypes.WinError(status)
    try:
        if dacl and not _gives_others(dacl, TRUSTED_SIDS | _CREATORS | {user_sid()}):
            return False
    finally:
        _k32.LocalFree(sd)
    present, private, defaulted = wintypes.BOOL(), ctypes.c_void_p(), wintypes.BOOL()
    if not _advapi32.GetSecurityDescriptorDacl(_descriptor(folder), ctypes.byref(present), ctypes.byref(private),
                                               ctypes.byref(defaulted)) or not present.value or not private:
        raise ctypes.WinError(ctypes.get_last_error())
    # DACL_SECURITY_INFORMATION 4 | PROTECTED_DACL_SECURITY_INFORMATION 0x80000000
    status = _advapi32.SetNamedSecurityInfoW(extended(path), 1, 0x80000004, None, None, private, None)
    if status != 0:
        raise ctypes.WinError(status)
    return True


def _gives_others(dacl: ctypes.c_void_p, trusted: frozenset[str]) -> bool:
    """Whether an entry of this access list gives anything to an account that is not trusted; one that cannot be read does."""
    info = (wintypes.DWORD * 3)()  # ACL_SIZE_INFORMATION
    if not _advapi32.GetAclInformation(dacl, info, ctypes.sizeof(info), 2):
        return True
    for i in range(info[0]):
        ace = ctypes.c_void_p()
        if not _advapi32.GetAce(dacl, i, ctypes.byref(ace)):
            return True
        kind = ctypes.cast(ace, ctypes.POINTER(ctypes.c_ubyte))[0]
        if kind == _ACCESS_DENIED:
            continue
        if kind != _ACCESS_ALLOWED or _sid_text(ctypes.c_void_p(ace.value + 8)) not in trusted:
            return True
    return False


def _sid_text(sid: ctypes.c_void_p) -> str | None:
    text = wintypes.LPWSTR()
    if not sid or not _advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        return None
    try:
        return text.value
    finally:
        _k32.LocalFree(text)


_security_declared = False


def _declare_security() -> None:
    global _security_declared
    if _security_declared:
        return
    _k32.GetVolumePathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    _k32.GetVolumePathNameW.restype = wintypes.BOOL
    _k32.GetVolumeInformationW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
                                           ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                                           ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
    _k32.GetVolumeInformationW.restype = wintypes.BOOL
    _k32.GetFileAttributesW.argtypes = [wintypes.LPCWSTR]
    _k32.GetFileAttributesW.restype = wintypes.DWORD
    _advapi32.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD,
                                                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                                ctypes.POINTER(ctypes.c_void_p)]
    _advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    _advapi32.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    _advapi32.GetAclInformation.restype = wintypes.BOOL
    _advapi32.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    _advapi32.GetAce.restype = wintypes.BOOL
    _advapi32.GetSecurityDescriptorDacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
                                                    ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
    _advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL
    _advapi32.SetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    _advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
    _k32.LocalFree.argtypes = [ctypes.c_void_p]
    _k32.LocalFree.restype = ctypes.c_void_p
    _security_declared = True
