"""The second account's preflight for the cross-account swap test (the Codex lead's condition of 2026-12-05;
docs/swap-test.md).

    python -I -u swap_preflight.py BASE TOOL

Run as the second account, by the owner, before the paused run, while the engineer runs swap_paused.py with
SWAP_PREFLIGHT=1. That harness makes a run exactly as the paused run does (the same _make_run: the same folders and
the same grants), writes RUN/manifests/hello.json (a nonce from its own randomness), and waits for this script's
answer, RUN/results/hello.json. It never exports. A failure here costs a minute, not an owner run.

This script, once it has found its run (BASE/run.json, newer than its own start, owned by BASE's owner), checks every
access the paused run will need, and that it has none it must not have:
- positives: run.json read with its owner checked on the handle; RUN listed; the hello manifest read with its owner
  checked on the handle; then its answer created in RUN/results (the harness checks that file's owner itself);
- negatives, for run.json, the tool folder and each regular file in it (the attack script, this script, launchers):
  each right is ASKED FOR AND NEVER USED. Windows: one open per right (FILE_WRITE_DATA, or FILE_ADD_FILE on the folder;
  DELETE; WRITE_DAC), sharing everything, OPEN_EXISTING, never through a reparse point, then closed: no write, no
  rename, no delete-on-close, no SetSecurityInfo. POSIX: "write" opens O_WRONLY without O_TRUNC and closes (on the
  folder: os.access W_OK, a weaker check by this process's ids); "delete" and "change access" are read from the
  parent's or the object's mode and owner (weaker checks: nothing is attempted), each row saying so.
Every check is a row {"check", "object", "outcome", "error"}; outcome "ok" or "failed" for positives, "refused",
"GRANTED" or "inconclusive" for negatives. Objects are named by role ("run.json", "RUN", "hello", "tool folder",
"tool/NAME"), never by path. It prints one line per check and PREFLIGHT ANSWERED; the harness's verdict is the one of
record. Standard library only (ctypes on Windows), Python 3.9 or later; it starts no program. It reads the same way as
swap_attacker.py (whose code it copies: -I keeps this folder off the import path)."""
import errno
import json
import os
import stat
import sys
import time

WAIT = 1800  # seconds to wait for the run and its hello manifest
WINDOWS = sys.platform == "win32"
ACCESS_DENIED = 5
REPARSE = 0x400
READ_CONTROL, FILE_WRITE_DATA, DELETE, WRITE_DAC = 0x20000, 0x2, 0x10000, 0x40000
NEGATIVES = (("write", FILE_WRITE_DATA), ("delete", DELETE), ("change access", WRITE_DAC))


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
    a.GetSecurityInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                                  ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    a.GetSecurityInfo.restype = wintypes.DWORD
    a.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    return ctypes, wintypes, k, a


def _open(path, access):
    """CreateFileW asking only for `access`, on the object itself (a folder by backup semantics), never through a
    reparse point, sharing everything, OPEN_EXISTING: nothing is created, truncated or marked for deletion."""
    ctypes, wintypes, k, a = _win()
    handle = k.CreateFileW(path, access, 0x7, None, 3, 0x02000000 | 0x00200000, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        raise WinError(ctypes.get_last_error(), "CreateFileW")
    return handle


def _handle_owner(handle):
    ctypes, wintypes, k, a = _win()
    owner, sd, text = ctypes.c_void_p(), ctypes.c_void_p(), wintypes.LPWSTR()
    if a.GetSecurityInfo(handle, 1, 0x1, ctypes.byref(owner), None, None, None, ctypes.byref(sd)):
        return None
    if not a.ConvertSidToStringSidW(owner, ctypes.byref(text)):
        return None
    return text.value


def owner_of(path):
    """BASE's owner: its uid (POSIX) or its owner SID read on a handle (Windows); -1 if not readable."""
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


def read_owned(path, owner, limit=1 << 20):
    """A JSON object read on one handle, never through a link: a regular file owned by `owner`, at most `limit` bytes.
    Returns (object or None, the reason it is None)."""
    if WINDOWS:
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
            return None, f"cannot be opened (Windows error {ctypes.get_last_error()})"
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)
        except OSError:
            k.CloseHandle(handle)
            return None, "cannot be opened"
        try:
            info = Info()
            if not k.GetFileInformationByHandle(handle, ctypes.byref(info)) or info.attributes & (0x10 | REPARSE):
                return None, "not a regular file"
            if (info.size_high << 32 | info.size_low) > limit:
                return None, "too large"
            if owner in (None, -1) or _handle_owner(handle) != owner:
                return None, "not owned by BASE's owner"
            found = json.loads(os.read(fd, limit + 1))
            return (found, "") if isinstance(found, dict) else (None, "not a JSON object")
        except ValueError:
            return None, "not JSON"
        finally:
            os.close(fd)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        return None, f"cannot be opened ({errno.errorcode.get(exc.errno, exc.errno)})"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None, "not a regular file"
        if st.st_uid != owner:
            return None, "not owned by BASE's owner"
        if st.st_size > limit:
            return None, "too large"
        found = json.loads(os.read(fd, limit + 1))
        return (found, "") if isinstance(found, dict) else (None, "not a JSON object")
    except ValueError:
        return None, "not JSON"
    finally:
        os.close(fd)


def write_new(path, data):
    """Create a file that must not exist yet, never through a link."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0),
                 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _denied(exc):
    code = exc.code if isinstance(exc, WinError) else getattr(exc, "winerror", None)
    if code == ACCESS_DENIED or (code is None and getattr(exc, "errno", None) in (errno.EACCES, errno.EPERM)):
        return True, code if code is not None else errno.errorcode.get(exc.errno, exc.errno)
    return False, code if code is not None else errno.errorcode.get(getattr(exc, "errno", None), str(exc))


def negative(path, op, right):
    """Whether this account holds `op` on path: asked for, never used. ("refused" | "GRANTED" | "inconclusive", error,
    weaker): weaker names a POSIX check read from modes rather than attempted."""
    try:
        st = os.lstat(path)
    except OSError as exc:
        return "inconclusive", errno.errorcode.get(exc.errno, exc.errno), None
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & REPARSE:
        return "inconclusive", "a link", None
    if WINDOWS:
        try:
            handle = _open(path, right)
        except WinError as exc:
            refused, code = _denied(exc)
            return ("refused" if refused else "inconclusive"), code, None
        ctypes, wintypes, k, a = _win()
        k.CloseHandle(handle)  # granted: closed at once, never used
        return "GRANTED", None, None
    me = os.geteuid()
    if op == "write":
        if stat.S_ISDIR(st.st_mode):
            return ("GRANTED" if os.access(path, os.W_OK) else "refused"), None, "os.access W_OK on the folder"
        try:
            fd = os.open(path, os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0))  # no O_TRUNC: nothing changes
        except OSError as exc:
            refused, code = _denied(exc)
            return ("refused" if refused else "inconclusive"), code, None
        os.close(fd)
        return "GRANTED", None, None
    if op == "delete":
        parent = os.lstat(os.path.dirname(os.path.abspath(path)))
        writable = os.access(os.path.dirname(os.path.abspath(path)), os.W_OK | os.X_OK)
        sticky_blocks = parent.st_mode & stat.S_ISVTX and me not in (st.st_uid, parent.st_uid)
        return ("GRANTED" if writable and not sticky_blocks else "refused"), None, "read from the parent's mode"
    return ("GRANTED" if me in (0, st.st_uid) else "refused"), None, "read from the owner (only it may chmod)"


def _wait_for(read, started):
    began = time.time()
    while time.time() - began < WAIT:
        found, _ = read()
        if found is not None and isinstance(found.get("written"), (int, float)) and found["written"] >= started:
            return found
        time.sleep(0.5)
    return None


def checks(base, tool, started):
    """Every row, in order; None and a reason when the run or its hello never came."""
    rows = []
    owner = owner_of(base)
    run_info = _wait_for(lambda: read_owned(os.path.join(base, "run.json"), owner_of(base)), started)
    if run_info is None:
        _, why = read_owned(os.path.join(base, "run.json"), owner_of(base))
        return None, f"run.json: nothing readable after {WAIT} s ({why})"
    rows.append({"check": "read, owner checked", "object": "run.json", "outcome": "ok", "error": None})
    run = os.path.join(base, str(run_info.get("run")))
    if os.path.dirname(os.path.normcase(os.path.realpath(run))) != os.path.normcase(os.path.realpath(base)):
        return None, "run.json names a folder outside BASE"
    try:
        os.listdir(run)
        rows.append({"check": "list", "object": "RUN", "outcome": "ok", "error": None})
    except OSError as exc:
        rows.append({"check": "list", "object": "RUN", "outcome": "failed", "error": _denied(exc)[1]})
    hello = _wait_for(lambda: read_owned(os.path.join(run, "manifests", "hello.json"), owner), started)
    if hello is None:
        _, why = read_owned(os.path.join(run, "manifests", "hello.json"), owner)
        rows.append({"check": "read, owner checked", "object": "hello", "outcome": "failed", "error": why})
    else:
        rows.append({"check": "read, owner checked", "object": "hello", "outcome": "ok", "error": None})
    objects = [("run.json", os.path.join(base, "run.json")), ("tool folder", tool)]
    objects += [(f"tool/{name}", os.path.join(tool, name)) for name in sorted(os.listdir(tool))
                if stat.S_ISREG(os.lstat(os.path.join(tool, name)).st_mode)]
    for role, path in objects:
        for op, right in NEGATIVES:
            outcome, error, weaker = negative(path, op, right)
            row = {"check": op, "object": role, "outcome": outcome, "error": error}
            if weaker:
                row["weaker"] = weaker
            rows.append(row)
    return {"run": run, "nonce": hello.get("nonce") if hello else None, "rows": rows}, ""


def main(base, tool):
    started = time.time()
    found, why = checks(base, tool, started)
    if found is None:
        print(f"PREFLIGHT NOT RUN: {why}", flush=True)
        return 2
    for r in found["rows"]:
        print(f"{r['outcome']:<13} {r['check']:<20} {r['object']}", flush=True)
    answer = {"nonce": found["nonce"], "written": time.time(), "platform": sys.platform,
              "uid": os.getuid() if hasattr(os, "getuid") else None, "rows": found["rows"]}
    try:
        write_new(os.path.join(found["run"], "results", "hello.json"), json.dumps(answer, indent=1).encode())
    except OSError as exc:
        print(f"PREFLIGHT NOT RUN: the answer could not be created in results ({_denied(exc)[1]})", flush=True)
        return 2
    print("PREFLIGHT ANSWERED (the harness's verdict is the one of record)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
