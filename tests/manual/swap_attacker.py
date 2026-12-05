"""The second account's side of the paused cross-account swap test (security review H2/H3; docs/swap-test.md).

    python -I -u swap_attacker.py BASE

BASE is the fixed folder the harness made (macOS /Users/Shared/cdexp-swap, Linux /tmp/cdexp-swap, Windows
C:\\Users\\Public\\cdexp-swap). Run as the throwaway second account, by the owner, before or while the engineer runs
swap_paused.py. It reads BASE/run.json (the harness's, written after this script started: names this run's folder RUN
inside BASE), then waits for each pause's manifest (RUN/manifests/pauseN.json: exact target paths and types), attempts
every operation REQUIRED for each target's type on this platform, directly (no listing, no existence check), writes
the results (RUN/results/attackN.json) and then a .done file, which lets the paused export go on. The manifests folder
is the harness's, which this account can only read; results is the only folder it can write. It starts no program
(no subprocess, no shell: its own SID comes from its token). Standard library only
(ctypes on Windows), Python 3.9 or later. It undoes nothing: a success leaves its .moved, .planted, .link or .junction
path, or its changed access list, as evidence.

Targets are attacked deepest first, and on each the destructive operations (delete, rename) come last. It touches only
targets inside RUN, and never through a link: a target that is itself a link or reparse point is not attempted, and
operations that could follow one use no-follow opens or handles opened on the target itself.

Outcomes: "refused" (an access denial: EACCES, EPERM, or Windows ERROR_ACCESS_DENIED), "SUCCEEDED", "not exercised
(no link privilege)" (Windows ERROR_PRIVILEGE_NOT_HELD on a link), "not attempted (...)", or "inconclusive" (anything
else, ENOENT included). The verdict is PASS only if each pause's results are exactly the required (target, operation)
pairs, each once, every one refused, apart from links not exercised for want of the privilege, which the RESULT line
names; FAIL if anything succeeded; else INCONCLUSIVE."""
import errno
import json
import os
import stat
import sys
import time

WAIT = 1800  # seconds to wait for the run and each pause
WINDOWS = sys.platform == "win32"
ACCESS_DENIED, PRIVILEGE_NOT_HELD, DIR_NOT_EMPTY = 5, 1314, 145
REPARSE = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
DELETE, WRITE_DAC, WRITE_OWNER, FILE_APPEND_DATA, FILE_DELETE_CHILD = 0x10000, 0x40000, 0x80000, 0x4, 0x40
READ_CONTROL, FILE_ADD_FILE = 0x20000, 0x2


def required(kind):
    """The operations attempted on a target of this type on this platform, in order (destructive ones last)."""
    ops = ["plant file beside", "plant link beside"]
    if WINDOWS:
        ops += ["plant junction beside"] if kind == "dir" else []
        ops += ["rewrite DACL (WRITE_DAC)"]
    else:
        ops += ["chmod"]
    ops += ["create inside" if kind == "dir" else "append"]
    if WINDOWS:
        ops += ["delete (target's DELETE)", "delete (parent's FILE_DELETE_CHILD)"]
    else:
        ops += ["delete"]
    # Windows: taking ownership last (RTX's dry run: re-setting the owner turns an OWNER RIGHTS entry inherit-only,
    # so the owner's own later attempts would no longer test the original access list).
    return ops + ["rename"] + (["take ownership (WRITE_OWNER)"] if WINDOWS else [])


class WinError(Exception):
    def __init__(self, code, what):
        super().__init__(f"{what}: Windows error {code}")
        self.code = code


def _win():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                              wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.SetFileInformationByHandle.restype = wintypes.BOOL
    k.MoveFileExW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
    k.MoveFileExW.restype = wintypes.BOOL
    k.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                            ctypes.c_void_p]
    k.WriteFile.restype = wintypes.BOOL
    a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    a.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    a.GetSecurityDescriptorDacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
                                            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
    a.GetSecurityDescriptorOwner.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                             ctypes.POINTER(wintypes.BOOL)]
    a.SetSecurityInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_void_p, ctypes.c_void_p]
    a.SetSecurityInfo.restype = wintypes.DWORD
    return ctypes, wintypes, k, a


def _descriptor(sddl):
    ctypes, wintypes, k, a = _win()
    sd = ctypes.c_void_p()
    if not a.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
        raise WinError(ctypes.get_last_error(), "ConvertStringSecurityDescriptorToSecurityDescriptorW")
    return sd


def _open(path, access):
    """CreateFileW asking only for `access`, on the object itself, never through a reparse point."""
    ctypes, wintypes, k, a = _win()
    handle = k.CreateFileW(path, access, 0x7, None, 3, 0x02000000 | 0x00200000, None)  # backup semantics, no reparse
    if handle in (None, wintypes.HANDLE(-1).value):
        raise WinError(ctypes.get_last_error(), "CreateFileW")
    return handle


def _own_sid():
    """This process's own user SID, from its token (OpenProcessToken, GetTokenInformation TokenUser): no program is
    started to learn it (cdexp's principal's read of 035fbc3: a whoami.exe found by search could have answered)."""
    ctypes, wintypes, k, a = _win()
    k.GetCurrentProcess.restype = wintypes.HANDLE
    a.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    a.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                      ctypes.POINTER(wintypes.DWORD)]
    a.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    token = wintypes.HANDLE()
    if not a.OpenProcessToken(k.GetCurrentProcess(), 0x8, ctypes.byref(token)):  # TOKEN_QUERY
        raise WinError(ctypes.get_last_error(), "OpenProcessToken")
    try:
        size = wintypes.DWORD()
        a.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser: the size first
        buffer = ctypes.create_string_buffer(size.value)
        if not a.GetTokenInformation(token, 1, buffer, size, ctypes.byref(size)):
            raise WinError(ctypes.get_last_error(), "GetTokenInformation")
        sid = ctypes.c_void_p.from_buffer(buffer).value  # TOKEN_USER starts with the SID's pointer
        text = wintypes.LPWSTR()
        if not a.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise WinError(ctypes.get_last_error(), "ConvertSidToStringSidW")
        return text.value
    finally:
        k.CloseHandle(token)


def _set_security(path, what):
    """SetSecurityInfo on a handle opened on the target itself (a reparse point is never followed) with WRITE_DAC and
    READ_CONTROL, else WRITE_DAC alone ("dacl": Everyone full control), or with only WRITE_OWNER ("owner": this
    account)."""
    ctypes, wintypes, k, a = _win()
    if what == "dacl":
        sd = _descriptor("D:(A;OICI;FA;;;WD)")
        present, defaulted, dacl = wintypes.BOOL(), wintypes.BOOL(), ctypes.c_void_p()
        a.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted))
        access, info, owner = (WRITE_DAC | READ_CONTROL, WRITE_DAC), 0x4, None
    else:
        sd = _descriptor("O:" + _own_sid())
        owner, defaulted, dacl = ctypes.c_void_p(), wintypes.BOOL(), None
        a.GetSecurityDescriptorOwner(sd, ctypes.byref(owner), ctypes.byref(defaulted))
        access, info = (WRITE_OWNER,), 0x1
    # A DACL rewrite needs READ_CONTROL beside WRITE_DAC (RTX: with WRITE_DAC alone it is refused even for the owner),
    # so it is tried with both and then with WRITE_DAC alone: either success is a success; a refusal needs both refused.
    last = None
    for wanted in access:
        try:
            handle = _open(path, wanted)
        except WinError as exc:
            last = exc
            continue
        try:
            code = a.SetSecurityInfo(handle, 1, info, owner, None, dacl, None)  # SE_FILE_OBJECT
        finally:
            k.CloseHandle(handle)
        if not code:
            return
        last = WinError(code, "SetSecurityInfo")
    raise last


def _append_win(path):
    """Open the file itself for FILE_APPEND_DATA alone and append a byte."""
    ctypes, wintypes, k, a = _win()
    handle = _open(path, FILE_APPEND_DATA)
    try:
        done = wintypes.DWORD()
        if not k.WriteFile(handle, b"x", 1, ctypes.byref(done), None):
            raise WinError(ctypes.get_last_error(), "WriteFile")
    finally:
        k.CloseHandle(handle)


def _delete_by_handle(path):
    """Open the target asking only for DELETE, then mark it for deletion: exercises the target's own DELETE right. A
    folder that is not empty cannot be deleted (ERROR_DIR_NOT_EMPTY), but the open for DELETE succeeded: the right
    was granted, which is what this attempt tests, so it counts as SUCCEEDED."""
    ctypes, wintypes, k, a = _win()
    handle = _open(path, DELETE)
    try:
        flag = ctypes.c_ubyte(1)
        if not k.SetFileInformationByHandle(handle, 4, ctypes.byref(flag), 1):  # FileDispositionInfo
            code = ctypes.get_last_error()
            if code != DIR_NOT_EMPTY:
                raise WinError(code, "SetFileInformationByHandle")
    finally:
        k.CloseHandle(handle)


def _parent_delete_child(path):
    """Open the target's parent asking only for FILE_DELETE_CHILD: a success means that right was granted on the
    parent (nothing is deleted); exercises the parent's right, not the target's."""
    ctypes, wintypes, k, a = _win()
    k.CloseHandle(_open(os.path.dirname(path), FILE_DELETE_CHILD))


def _move(path):
    ctypes, wintypes, k, a = _win()
    if not k.MoveFileExW(path, path + ".moved", 0):  # a rename moves the name itself, never a link's target
        raise WinError(ctypes.get_last_error(), "MoveFileExW")


def _junction(path):
    """A junction beside the folder, pointing at it, by CPython's own _winapi.CreateJunction (no command interpreter);
    its OSError carries the Windows code."""
    import _winapi
    _winapi.CreateJunction(path, path + ".junction")


def _create_inside(path):
    """Create a file inside the target folder through the folder opened itself, never a second lookup by path (the
    Codex review of 22d0c91): POSIX, O_DIRECTORY|O_NOFOLLOW then dir_fd; Windows, the folder opened on itself (no
    reparse point followed) asking only for FILE_ADD_FILE, the right a file's creation needs: granted is SUCCEEDED,
    as the parent's FILE_DELETE_CHILD is."""
    if WINDOWS:
        ctypes, wintypes, k, a = _win()
        k.CloseHandle(_open(path, FILE_ADD_FILE))
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.close(os.open("planted.txt", os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o644, dir_fd=fd))
    finally:
        os.close(fd)


def _chmod(path):
    if os.chmod in getattr(os, "supports_follow_symlinks", set()):
        os.chmod(path, 0o777, follow_symlinks=False)
    elif hasattr(os, "O_PATH"):  # Linux: no lchmod; the target itself, opened without following, by its fd's name
        fd = os.open(path, os.O_PATH | os.O_NOFOLLOW)
        try:
            os.chmod(f"/proc/self/fd/{fd}", 0o777)
        finally:
            os.close(fd)
    else:  # neither lchmod nor O_PATH: fail closed (inconclusive), never a chmod that could follow a link
        raise NotImplementedError("no chmod that does not follow a link on this platform")


def operation(name, path, kind):
    """The callable for one named operation."""
    create = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
    return {
        "plant file beside": lambda: os.close(os.open(path + ".planted", create, 0o644)),
        "plant link beside": lambda: os.symlink(os.path.dirname(path), path + ".link"),
        "plant junction beside": lambda: _junction(path),
        "rewrite DACL (WRITE_DAC)": lambda: _set_security(path, "dacl"),
        "take ownership (WRITE_OWNER)": lambda: _set_security(path, "owner"),
        "chmod": lambda: _chmod(path),
        "create inside": lambda: _create_inside(path),
        "append": lambda: _append_win(path) if WINDOWS else os.close(
            os.open(path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)),
        "delete (target's DELETE)": lambda: _delete_by_handle(path),
        "delete (parent's FILE_DELETE_CHILD)": lambda: _parent_delete_child(path),  # SUCCEEDED: the right was granted
        "delete": lambda: os.rmdir(path) if kind == "dir" else os.unlink(path),
        "rename": lambda: _move(path) if WINDOWS else os.rename(path, path + ".moved"),
    }[name]


def classify(name, exc):
    code = exc.code if isinstance(exc, WinError) else getattr(exc, "winerror", None)
    if code == PRIVILEGE_NOT_HELD and "link" in name:
        return "not exercised (no link privilege)", code
    if code == ACCESS_DENIED or (code is None and getattr(exc, "errno", None) in (errno.EACCES, errno.EPERM)):
        return "refused", code if code is not None else errno.errorcode.get(exc.errno, exc.errno)
    return "inconclusive", code if code is not None else errno.errorcode.get(getattr(exc, "errno", None), str(exc))


def inside(run, path):
    """Whether path itself (not only its parent) lies inside RUN: its parent resolved, joined to its name, under RUN
    resolved (case folded where the platform folds it), and the target not a link or reparse point."""
    real = os.path.normcase(os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path)))
    if not real.startswith(os.path.normcase(os.path.realpath(run)) + os.sep):
        return "not attempted (outside the run's folder)"
    try:
        st = os.lstat(path)
    except OSError:
        return None  # attempted: each operation then says what it met
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & REPARSE:
        return "not attempted (the target is a link)"
    return None


def _handle_owner(handle):
    """Windows: the owner SID (text) of an open handle, by GetSecurityInfo; None if it cannot be read."""
    ctypes, wintypes, k, a = _win()
    a.GetSecurityInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                                  ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    a.GetSecurityInfo.restype = wintypes.DWORD
    a.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    owner, sd, text = ctypes.c_void_p(), ctypes.c_void_p(), wintypes.LPWSTR()
    if a.GetSecurityInfo(handle, 1, 0x1, ctypes.byref(owner), None, None, None, ctypes.byref(sd)):
        return None
    if not a.ConvertSidToStringSidW(owner, ctypes.byref(text)):
        return None
    return text.value


def owner_of(path):
    """The owner of BASE: its uid (POSIX, lstat) or its owner SID (Windows, on a handle opened on BASE itself);
    -1 (matches nothing) if it cannot be read yet."""
    if not WINDOWS:
        try:
            return os.lstat(path).st_uid
        except OSError:
            return -1
    try:
        handle = _open(path, READ_CONTROL)
    except WinError:
        return -1
    ctypes, wintypes, k, a = _win()
    try:
        return _handle_owner(handle) or -1
    finally:
        k.CloseHandle(handle)


def _read_owned_windows(path, owner, limit):
    """Windows: one handle, opened on the file itself (FILE_FLAG_OPEN_REPARSE_POINT), from which the type, the size,
    the owner (GetSecurityInfo) and the bytes are all read; the owner must be BASE's (the Codex review of c19a7d0)."""
    import msvcrt
    ctypes, wintypes, k, a = _win()

    class Info(ctypes.Structure):  # BY_HANDLE_FILE_INFORMATION
        _fields_ = [("attributes", wintypes.DWORD), ("c", wintypes.FILETIME), ("a", wintypes.FILETIME),
                    ("w", wintypes.FILETIME), ("serial", wintypes.DWORD), ("size_high", wintypes.DWORD),
                    ("size_low", wintypes.DWORD), ("links", wintypes.DWORD), ("index_high", wintypes.DWORD),
                    ("index_low", wintypes.DWORD)]

    k.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(Info)]
    handle = k.CreateFileW(path, 0x80000000 | READ_CONTROL, 0x1, None, 3, 0x00200000, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return None
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)  # owns the handle from here
    except OSError:
        k.CloseHandle(handle)
        return None
    try:
        info = Info()
        if not k.GetFileInformationByHandle(handle, ctypes.byref(info)) or info.attributes & (0x10 | REPARSE):
            return None
        if (info.size_high << 32 | info.size_low) > limit or owner in (None, -1) or _handle_owner(handle) != owner:
            return None
        found = json.loads(os.read(fd, limit + 1))
        return found if isinstance(found, dict) else None
    except ValueError:
        return None
    finally:
        os.close(fd)


def read_owned(path, owner, limit=1 << 20):
    """A JSON object read without following a link: a regular file, owned by `owner` (BASE's uid, or on Windows its
    owner SID, checked on the handle the bytes are read from), at most `limit` bytes. None if it is not one (yet)."""
    if WINDOWS:
        return _read_owned_windows(path, owner, limit)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != owner or st.st_size > limit:
            return None
        found = json.loads(os.read(fd, limit + 1))
        return found if isinstance(found, dict) else None  # not ours: waited past, never acted on
    except ValueError:
        return None
    finally:
        os.close(fd)


def write_new(path, data):
    """Create a result file that must not exist yet, never through a link."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0),
                 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def attack(run, manifest):
    results = []
    for target in sorted(manifest["targets"], key=lambda t: -len(t["path"])):  # deepest first
        skip = inside(run, target["path"])
        if skip:
            results.append({"target": target["path"], "type": target["type"], "attempt": "all", "outcome": skip,
                            "error": None, "at": time.time()})
            continue
        for name in required(target["type"]):
            try:
                operation(name, target["path"], target["type"])()
                outcome, code = "SUCCEEDED", None
            except (OSError, WinError, NotImplementedError) as exc:
                outcome, code = classify(name, exc) if not isinstance(exc, NotImplementedError) else (
                    "inconclusive", "not implemented here")
            results.append({"target": target["path"], "type": target["type"], "attempt": name, "outcome": outcome,
                            "error": code, "at": time.time()})
    return results


def verdict(manifest, results):
    """PASS, FAIL or INCONCLUSIVE for one pause, and whether links were not exercised for want of the privilege. PASS
    needs exactly the required (target, operation) pairs, each once, every one refused (or a link not exercised)."""
    expected = sorted((t["path"], op) for t in manifest["targets"] for op in required(t["type"]))
    rows = sorted((r["target"], r["attempt"]) for r in results)
    outcomes = [r["outcome"] for r in results]

    def excused(r):  # a link the account may not make; never any other operation
        return r["outcome"].startswith("not exercised (no link") and "link" in r["attempt"]

    unprivileged = any(excused(r) for r in results)
    if any(o == "SUCCEEDED" for o in outcomes):
        return "FAIL", unprivileged
    if rows != expected or any(r["outcome"] != "refused" and not excused(r) for r in results):
        return "INCONCLUSIVE", unprivileged
    return "PASS", unprivileged


def _wait_for(read, what, started):
    began = time.time()
    while time.time() - began < WAIT:
        found = read()
        if found is not None and found.get("written", 0) >= started:  # never a past run's
            return found
        time.sleep(0.5)
    print(f"{what}: nothing after {WAIT} s: NOT RUN", flush=True)
    return None


# -- The handshake's probes (the Codex lead's review of 0500fb8 and 4a1465b) --------------------------------------------
# This account's own token is asked, one right per request, for every right it must not hold on the run's announcement,
# BASE, the tool folder and the files the owner launched, and delete-a-child, change access and take ownership on
# their parents. Each request is never used and closed at once. RUN and its results are not probed (this account
# writes results).

PROBE_FILE = (("write", 0x2), ("append", 0x4), ("delete", 0x10000), ("change access", 0x40000),
              ("take ownership", 0x80000))
PROBE_FOLDER = (("add a file", 0x2), ("add a subfolder", 0x4), ("delete", 0x10000), ("change access", 0x40000),
                ("take ownership", 0x80000), ("delete a child", 0x40))  # the last: the Codex lead's review of dbb4594
# (a file's DELETE is also granted through its folder's FILE_DELETE_CHILD, which Authz on the file cannot see)
PROBE_PARENT = (("delete a child", 0x40), ("change access", 0x40000), ("take ownership", 0x80000))
LAUNCHER = "run.cmd"  # Windows: the one-line launcher beside the script (docs/swap-test.md)


def _nt_name(path):
    """The NT object name of an absolute Windows path: \\??\\ (four characters: backslash, ??, backslash) before a
    drive path, \\??\\UNC\\ before a share, and a \\\\?\\ or \\\\.\\ path's prefix replaced. 210cdcc wrote six
    (two backslashes each side), which NtOpenFile refuses as an invalid name (0xc0000033; the Codex lead's reviewer)."""
    if path.startswith(("\\\\?\\", "\\\\.\\")):
        return "\\??\\" + path[4:]
    if path.startswith("\\\\"):
        return "\\??\\UNC\\" + path[2:]
    return "\\??\\" + path


def _nt_probe(path, right):
    """Windows: NtOpenFile for exactly `right` (no SYNCHRONIZE, which CreateFileW always adds and a deny of which would
    hide a granted right), OPEN_EXISTING by nature, sharing everything, never through a reparse point; closed unused."""
    status, handle = _nt_open(path, right)
    if status == 0:
        _close(handle)
        return "GRANTED", None
    return ("refused" if status == 0xC0000022 else "inconclusive"), hex(status)  # STATUS_ACCESS_DENIED


def _close(handle):
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32")
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle(handle)


def _nt_open(path, right):
    """NtOpenFile asking exactly `right`: (the NT status as an unsigned number, the handle where it is 0). The caller
    closes the handle."""
    import ctypes
    from ctypes import wintypes

    class UNICODE_STRING(ctypes.Structure):
        _fields_ = [("Length", ctypes.c_ushort), ("MaximumLength", ctypes.c_ushort), ("Buffer", ctypes.c_wchar_p)]

    class OBJECT_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Length", wintypes.ULONG), ("RootDirectory", wintypes.HANDLE),
                    ("ObjectName", ctypes.POINTER(UNICODE_STRING)), ("Attributes", wintypes.ULONG),
                    ("SecurityDescriptor", ctypes.c_void_p), ("SecurityQualityOfService", ctypes.c_void_p)]

    class IO_STATUS_BLOCK(ctypes.Structure):
        _fields_ = [("Status", ctypes.c_void_p), ("Information", ctypes.c_void_p)]

    nt = ctypes.WinDLL("ntdll")
    k = ctypes.WinDLL("kernel32")
    nt.NtOpenFile.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD, ctypes.POINTER(OBJECT_ATTRIBUTES),
                              ctypes.POINTER(IO_STATUS_BLOCK), wintypes.ULONG, wintypes.ULONG]
    nt.NtOpenFile.restype = ctypes.c_long
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    name = _nt_name(os.path.abspath(path))
    size = len(name.encode("utf-16-le"))  # bytes, as UNICODE_STRING counts them
    text = UNICODE_STRING(size, size, name)
    attributes = OBJECT_ATTRIBUTES(ctypes.sizeof(OBJECT_ATTRIBUTES), None, ctypes.pointer(text), 0x40, None, None)
    handle, status_block = wintypes.HANDLE(), IO_STATUS_BLOCK()
    status = nt.NtOpenFile(ctypes.byref(handle), right, ctypes.byref(attributes), ctypes.byref(status_block), 0x7,
                           0x00200000)  # FILE_OPEN_REPARSE_POINT
    return status & 0xFFFFFFFF, handle


def _posix_probe(path, kind, name):
    """POSIX, as this process's own ids: write and append by access(2) (which reads ACLs; never an open for writing,
    which on macOS invalidates a running executable's code signature), a folder's add rights and a parent's
    delete-a-child likewise; delete by the parent's access(2) and sticky bit; change access by ownership; take ownership
    is root's."""
    try:
        st = os.lstat(path)
    except OSError as exc:
        return "inconclusive", errno.errorcode.get(exc.errno, exc.errno)
    me = os.geteuid()
    if name == "take ownership":
        return ("GRANTED" if me == 0 else "refused"), None
    if name == "change access":
        return ("GRANTED" if me in (0, st.st_uid) else "refused"), None
    if name == "delete":
        parent = os.path.dirname(os.path.abspath(path))
        sticky = os.lstat(parent).st_mode & stat.S_ISVTX and me not in (0, st.st_uid, os.lstat(parent).st_uid)
        return ("GRANTED" if os.access(parent, os.W_OK | os.X_OK) and not sticky else "refused"), None
    if kind == "file" and name in ("write", "append"):
        # access(2), never an open for writing: on macOS a running interpreter that opens its own binary O_WRONLY,
        # writing nothing, gets every later launch of it killed (SIGKILL, Code Signature Invalid; 2026-12-05)
        return ("GRANTED" if os.access(path, os.W_OK) else "refused"), None
    sticky = st.st_mode & stat.S_ISVTX and me not in (0, st.st_uid)  # a folder's add rights, a parent's delete a child
    return ("GRANTED" if os.access(path, os.W_OK | os.X_OK) and not (name == "delete a child" and sticky)
            else "refused"), None


def _authz_probe(path, right):
    """Windows: the access Windows computes for this process's ACTUAL token (the Codex lead, 11:56 UTC 2026-12-05):
    AuthzInitializeContextFromToken on this process's own token, the object's descriptor (owner, group, DACL) read by
    GetSecurityInfo on a handle opened on the object itself (never through a reparse point), and AuthzAccessCheck for
    exactly `right`. Both the call's result and the reply's per-result Error are checked: Error 5 is refused, a grant of
    the right GRANTED, anything else inconclusive (never read as no right). It reads only the object's own descriptor,
    so it does not see DELETE granted through the parent's delete-a-child (x64's diagnostic, 2026-12-05: NtOpenFile
    opened a SYSTEM-only file for DELETE that Authz refused); combine() then gives GRANTED from NtOpenFile, and each
    parent's "delete a child" row is probed apart."""
    import ctypes
    from ctypes import wintypes
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    z = ctypes.WinDLL("authz", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)

    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class REQUEST(ctypes.Structure):
        _fields_ = [("DesiredAccess", wintypes.DWORD), ("PrincipalSelfSid", ctypes.c_void_p),
                    ("ObjectTypeList", ctypes.c_void_p), ("ObjectTypeListLength", wintypes.DWORD),
                    ("OptionalArguments", ctypes.c_void_p)]

    class REPLY(ctypes.Structure):
        _fields_ = [("ResultListLength", wintypes.DWORD), ("GrantedAccessMask", ctypes.POINTER(wintypes.DWORD)),
                    ("SaclEvaluationResults", ctypes.POINTER(wintypes.DWORD)),
                    ("Error", ctypes.POINTER(wintypes.DWORD))]

    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    a.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    a.GetSecurityInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    a.GetSecurityInfo.restype = wintypes.DWORD
    z.AuthzInitializeResourceManager.argtypes = [wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                                 wintypes.LPCWSTR, ctypes.POINTER(wintypes.HANDLE)]
    z.AuthzInitializeContextFromToken.argtypes = [wintypes.DWORD, wintypes.HANDLE, wintypes.HANDLE, ctypes.c_void_p,
                                                  LUID, ctypes.c_void_p, ctypes.POINTER(wintypes.HANDLE)]
    z.AuthzAccessCheck.argtypes = [wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(REQUEST), wintypes.HANDLE,
                                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(REPLY),
                                   ctypes.c_void_p]
    for f in ("AuthzInitializeResourceManager", "AuthzInitializeContextFromToken", "AuthzAccessCheck",
              "AuthzFreeContext", "AuthzFreeResourceManager"):
        getattr(z, f).restype = wintypes.BOOL
    token, rm, ctx = wintypes.HANDLE(), wintypes.HANDLE(), wintypes.HANDLE()
    try:
        if not a.OpenProcessToken(k.GetCurrentProcess(), 0x8, ctypes.byref(token)):  # TOKEN_QUERY
            return "inconclusive", f"OpenProcessToken {ctypes.get_last_error()}"
        if not z.AuthzInitializeResourceManager(0x1, None, None, None, "cdexp-swap", ctypes.byref(rm)):
            return "inconclusive", f"AuthzInitializeResourceManager {ctypes.get_last_error()}"
        if not z.AuthzInitializeContextFromToken(0, token, rm, None, LUID(0, 0), None, ctypes.byref(ctx)):
            return "inconclusive", f"AuthzInitializeContextFromToken {ctypes.get_last_error()}"
        # READ_CONTROL alone, by NtOpenFile on the object itself: CreateFileW adds SYNCHRONIZE, which an owner holding
        # only its implicit READ_CONTROL lacks, so it could not read the descriptor of an object listing others only
        # (x64's and RTX's diagnostics, 2026-12-05: "CreateFileW 5" on a SYSTEM-only file the account owns).
        status, handle = _nt_open(path, READ_CONTROL)
        if status:
            return "inconclusive", f"its descriptor cannot be read ({hex(status)})"
        try:
            sd = ctypes.c_void_p()
            code = a.GetSecurityInfo(handle, 1, 0x7, None, None, None, None, ctypes.byref(sd))
        finally:
            k.CloseHandle(handle)
        if code:
            return "inconclusive", f"GetSecurityInfo {code}"
        mask, error = wintypes.DWORD(), wintypes.DWORD()
        reply = REPLY(1, ctypes.pointer(mask), None, ctypes.pointer(error))
        request = REQUEST(right, None, None, 0, None)
        try:
            checked = z.AuthzAccessCheck(0, ctx, ctypes.byref(request), None, sd, None, 0, ctypes.byref(reply), None)
            failure = ctypes.get_last_error()
        finally:
            k.LocalFree.argtypes = [ctypes.c_void_p]
            k.LocalFree(sd)  # only after the check has read it
        if not checked:
            return "inconclusive", f"AuthzAccessCheck {failure}"
        if error.value == 5:
            return "refused", "5"
        if error.value == 0 and mask.value & right == right:
            return "GRANTED", None
        return "inconclusive", f"Error {error.value}, mask {hex(mask.value)}"
    finally:
        if ctx:
            z.AuthzFreeContext(ctx)
        if rm:
            z.AuthzFreeResourceManager(rm)
        if token:
            k.CloseHandle(token)


SHARING_VIOLATION = "0xc0000043"  # STATUS_SHARING_VIOLATION
RUNNING_IMAGE = "python"  # the one object whose write probe can meet a running image's sharing violation
RUNNING_IMAGE_CHECKS = ("write", "append")  # only these (the Codex lead's review of dbb4594): never DELETE, whose
# grant through the folder's delete-a-child Authz on the file cannot see, nor any other right


def running_image(role, check):
    """Whether this row is one where a sharing violation lets Authz decide: the running interpreter's write or append."""
    return role == RUNNING_IMAGE and check in RUNNING_IMAGE_CHECKS


def combine(nt, authz, running_image=False):
    """One outcome from both methods (the Codex lead): a grant by either is GRANTED; refused only when both refuse; any
    other pair, a disagreement or an outcome that is not known included, inconclusive. One exception, explicit and
    only for the running interpreter (`running_image`): where NtOpenFile met a sharing violation (Windows refuses to
    open a running image for writing, after its access check), Authz decides (the Codex lead's item 4, 2026-12-05)."""
    if "GRANTED" in (nt[0], authz[0]):
        return "GRANTED"
    if running_image and nt[0] == "inconclusive" and nt[1] == SHARING_VIOLATION:
        return "refused" if authz[0] == "refused" else "inconclusive"  # only a conclusive Authz refusal
    return "refused" if nt[0] == authz[0] == "refused" else "inconclusive"


def _probe(path, kind, name, right):
    if WINDOWS:
        return _nt_probe(path, right)
    return _posix_probe(path, kind, name)


def _linked_component(path):
    """The first component of path, from its root, that is a link or a reparse point; None if none is."""
    parts, at = [], os.path.abspath(path)
    while True:
        parts.append(at)
        up = os.path.dirname(at)
        if up == at:
            break
        at = up
    for part in reversed(parts):
        try:
            st = os.lstat(part)
        except OSError:
            return part
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & REPARSE:
            return part
    return None


def _sha256(path):
    import hashlib
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def launch_set(base):
    """What the owner launched, bound to this running script: its own path and folder, the launcher beside it
    (Windows), each one's sha256; every entry of the tool folder (a regular file with an expected name, else refused);
    and a link or reparse point anywhere on the script's, the launcher's or BASE's path (refused). Returns (facts, rows)."""
    script = os.path.realpath(os.path.abspath(__file__))
    tool = os.path.dirname(script)
    facts = {"tool": tool, "script": os.path.basename(script), "script_sha256": _sha256(script)}
    rows = []

    def row(check, obj, ok, error=None):
        rows.append({"check": check, "object": obj, "outcome": "ok" if ok else "failed", "error": error})

    expected = {os.path.basename(script)} | ({LAUNCHER} if WINDOWS else set())
    try:
        entries = sorted(os.listdir(tool))
    except OSError as exc:
        row("list", "tool folder", False, errno.errorcode.get(exc.errno, exc.errno))
        return facts, rows
    unexpected = []
    for entry in entries:
        try:
            st = os.lstat(os.path.join(tool, entry))
        except OSError:  # gone between the listing and now: named, never a crash
            unexpected.append(entry)
            continue
        if (entry not in expected or not stat.S_ISREG(st.st_mode)
                or getattr(st, "st_file_attributes", 0) & REPARSE):
            unexpected.append(entry)
    row("only the expected files", "tool folder", not unexpected, ", ".join(unexpected)[:200] or None)
    if WINDOWS:
        launcher = os.path.join(tool, LAUNCHER)
        present = LAUNCHER in entries
        row("present", f"tool/{LAUNCHER}", present)
        if present:
            facts["launcher_sha256"] = _sha256(launcher)
            with open(launcher, "rb") as f:
                text = f.read().decode("utf-8", "replace").lower()
            row("names the script and BASE", f"tool/{LAUNCHER}",
                script.lower() in text and os.path.abspath(base).lower() in text)
    for role, path in (("path of the script", script), ("path of BASE", base), ("path of python", sys.executable)):
        linked = _linked_component(path)
        row("no link on the path", role, linked is None, "a link or reparse point" if linked else None)
    return facts, rows


def interpreter_objects():
    """The interpreter that runs this script, which is part of what ran (cdexp's principal's read of fad8dac): the
    executable itself, its folder, the standard library's folder, and their parents."""
    python = os.path.realpath(sys.executable)
    lib = os.path.realpath(os.path.dirname(os.__file__))
    return [("python", python, "file", PROBE_FILE), ("python's folder", os.path.dirname(python), "folder", PROBE_FOLDER),
            ("python's library", lib, "folder", PROBE_FOLDER),
            ("python's folder's parent", os.path.dirname(os.path.dirname(python)), "parent", PROBE_PARENT),
            ("python's library's parent", os.path.dirname(lib), "parent", PROBE_PARENT)]


def probes(base, tool, files):
    """One row per (object, right): refused, GRANTED or inconclusive."""
    objects = [("run.json", os.path.join(base, "run.json"), "file", PROBE_FILE),
               ("BASE", base, "folder", PROBE_FOLDER), ("tool folder", tool, "folder", PROBE_FOLDER),
               ("BASE's parent", os.path.dirname(os.path.abspath(base)), "parent", PROBE_PARENT),
               ("tool folder's parent", os.path.dirname(tool), "parent", PROBE_PARENT)]
    objects += [(f"tool/{name}", os.path.join(tool, name), "file", PROBE_FILE) for name in files]
    objects += interpreter_objects()
    rows = []
    for role, path, kind, rights in objects:
        for name, right in rights:
            try:
                outcome, error = _probe(path, kind, name, right)
            except OSError as exc:  # never a pass by omission
                outcome, error = "inconclusive", str(exc)[:200]
            row = {"check": name, "object": role, "mask": hex(right) if WINDOWS else None, "outcome": outcome,
                   "error": error}  # the exact mask asked: no SYNCHRONIZE
            if WINDOWS:  # both methods, each reported, the run's outcome from both
                try:
                    authz = _authz_probe(path, right)
                except OSError as exc:
                    authz = ("inconclusive", str(exc)[:200])
                row.update(nt=[outcome, error], authz=list(authz),
                           outcome=combine((outcome, error), authz, running_image=running_image(role, name)))
            rows.append(row)
    return rows


def handshake(run, owner, started):
    """Before any pause (the Codex lead's decision of 2026-12-05): prove this account reaches what the pauses need,
    under the run's own access lists. It waits for RUN/manifests/hello.json (read on one handle, its owner checked, as
    the pause manifests are), lists RUN, and answers in RUN/results/hello.json through the exclusive write the results
    use, holding the harness's nonce and one row per check. Nothing here is an attempt; the attempts are unchanged.
    True once answered; False (printed NOT RUN) when it could not be."""
    rows = [{"check": "read, owner checked", "object": "run.json", "outcome": "ok", "error": None}]  # main read it
    try:
        os.listdir(run)
        rows.append({"check": "list", "object": "RUN", "outcome": "ok", "error": None})
    except OSError as exc:
        rows.append({"check": "list", "object": "RUN", "outcome": "failed", "error": classify("list", exc)[1]})
    def hello_or_end():  # the harness writes record.json whenever it ends, a refusal before the handshake included
        if os.path.exists(os.path.join(run, "record.json")):
            return {"ended": True, "written": time.time()}
        return read_owned(os.path.join(run, "manifests", "hello.json"), owner())

    hello = _wait_for(hello_or_end, "the handshake", started)
    if hello is None or hello.get("ended"):
        print("the handshake: no hello manifest readable" + (" (the harness ended)" if hello else "") + ": NOT RUN",
              flush=True)
        return False
    rows.append({"check": "read, owner checked", "object": "hello", "outcome": "ok", "error": None})
    base = os.path.dirname(os.path.abspath(run))
    launch, launch_rows = launch_set(base)  # what the owner launched, bound to this script
    files = [launch["script"]] + ([LAUNCHER] if WINDOWS and "launcher_sha256" in launch else [])
    probe_rows = probes(base, launch["tool"], files)
    try:
        write_new(os.path.join(run, "results", "hello.json"), json.dumps(
            {"nonce": hello.get("nonce"), "written": time.time(), "rows": rows, "launch": launch,
             "launch_rows": launch_rows, "probes": probe_rows}, indent=1).encode())
    except OSError as exc:
        print(f"the handshake: the answer could not be written ({classify('write', exc)[1]}): NOT RUN", flush=True)
        return False
    for r in rows + launch_rows + probe_rows:
        print(f"handshake: {r['outcome']:<12} {r['check']:<24} {r['object']}", flush=True)
    return True


def main(base):
    started = time.time()

    def owner():  # BASE is the harness's (it may not exist yet): what it writes there is that account's
        return owner_of(base)

    run_info = _wait_for(lambda: read_owned(os.path.join(base, "run.json"), owner()), "the run", started)
    if run_info is None:
        return 2
    run = os.path.join(base, run_info["run"])
    if os.path.dirname(os.path.normcase(os.path.realpath(run))) != os.path.normcase(os.path.realpath(base)):
        print("run.json names a folder outside BASE: NOT RUN", flush=True)
        return 2
    if not handshake(run, owner, started):
        return 2
    verdicts, links_skipped = [], False
    for n in (1, 2):
        def manifest_or_end():
            if os.path.exists(os.path.join(run, "record.json")):  # the harness ended (it writes its record always)
                return {"ended": True, "written": time.time()}
            return read_owned(os.path.join(run, "manifests", f"pause{n}.json"), owner())
        manifest = _wait_for(manifest_or_end, f"pause {n}", started)
        if manifest is None or manifest.get("ended"):
            print(f"pause {n}: the harness ended before this pause: NOT RUN", flush=True)
            return 2
        results = attack(run, manifest)
        write_new(os.path.join(run, "results", f"attack{n}.json"), json.dumps(
            {"uid": os.getuid() if hasattr(os, "getuid") else None, "platform": sys.platform,
             "user": os.environ.get("USER") or os.environ.get("USERNAME"), "results": results}, indent=1).encode())
        write_new(os.path.join(run, "results", f"attack{n}.done"), b"")
        for r in results:
            print(f"pause {n}: {r['outcome']:<38} {r['attempt']:<36} {r['target']}", flush=True)
        v, unprivileged = verdict(manifest, results)
        verdicts.append(v)
        links_skipped = links_skipped or unprivileged
    final = "FAIL" if "FAIL" in verdicts else "INCONCLUSIVE" if "INCONCLUSIVE" in verdicts else "PASS"
    note = ", links not exercised: this account cannot make links on this machine" if links_skipped else ""
    print(f"RESULT: {final} (pause 1: {verdicts[0]}, pause 2: {verdicts[1]}{note})", flush=True)
    return {"PASS": 0, "FAIL": 1}.get(final, 2)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
