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
from ctypes import wintypes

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


def _single(name: str) -> str:
    if not name or name in (".", "..") or any(c in name for c in '\\/:\0'):
        raise OSError(errno.EINVAL, "one name, never a path", name)
    return name


def _nt_create(parent: Dir, name: str, access: int, disposition: int, options: int,
               descriptor: ctypes.c_void_p | None = None) -> int:
    """NtCreateFile of `name` relative to the folder `parent`: a handle, or an OSError. `descriptor`, when given, is
    the security a new file or folder is created with (an existing one keeps its own)."""
    name = _single(name)
    buffer = ctypes.create_unicode_buffer(name)
    text = UNICODE_STRING(len(name) * 2, (len(name) + 1) * 2, ctypes.cast(buffer, wintypes.LPWSTR))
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
    handle = _k32.CreateFileW(os.fspath(path), DIR_ACCESS, SHARE, None, OPEN_EXISTING,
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


def open_append_at(parent: Dir, name: str) -> int:
    """The file `name` in `parent` (made if missing), open for appending only: with FILE_APPEND_DATA alone, every
    write lands at the end, as O_APPEND's do; a link there is refused."""
    handle = _nt_create(parent, name, FILE_APPEND_DATA | FILE_READ_ATTRIBUTES | SYNCHRONIZE, FILE_OPEN_IF,
                        FILE_NON_DIRECTORY_FILE | OPTIONS)
    _no_link(handle, name, folder=False)
    return _fd(handle, os.O_WRONLY | os.O_APPEND)


def open_append(path: str | os.PathLike[str]) -> int:
    """A log file by its path (made if missing), for appending only; a link at its last part is refused."""
    handle = _k32.CreateFileW(os.fspath(path), FILE_APPEND_DATA | FILE_READ_ATTRIBUTES | SYNCHRONIZE, SHARE, None,
                              4,  # OPEN_ALWAYS
                              FILE_FLAG_OPEN_REPARSE_POINT, None)
    if handle in (None, INVALID_HANDLE_VALUE):
        raise ctypes.WinError(ctypes.get_last_error())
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
