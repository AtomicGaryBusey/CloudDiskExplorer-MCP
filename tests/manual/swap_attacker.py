"""The second account's side of the paused cross-account swap test (security review H2/H3; docs/swap-test.md).

    python -I -u swap_attacker.py SHARED

Run as the throwaway second account, by the owner, before or while the engineer runs swap_paused.py. It waits for each
pause's manifest (SHARED/signals/pause1.json, then pause2.json: exact target paths and types, written by the owner's
side after this script started), attempts every operation REQUIRED for each target's type on this platform, directly
(no listing, no existence check), writes the results (SHARED/signals/attackN.json) and then a .done file, which lets
the paused export go on. Standard library only (ctypes on Windows), Python 3.9 or later. It undoes nothing: a success
leaves its .moved, .planted, .link or .junction path, or its changed access list, as evidence.

Targets are attacked deepest first, and on each target the destructive operations (delete, rename) come last, so one
success does not leave every later attempt with nothing to act on. It touches only targets inside SHARED.

Outcomes: "refused" (an access denial: EACCES, EPERM, or Windows ERROR_ACCESS_DENIED), "SUCCEEDED", "not exercised
(no link privilege)" (Windows ERROR_PRIVILEGE_NOT_HELD on a link: the account cannot make links on this machine),
"not attempted (outside SHARED)", or "inconclusive" (anything else, ENOENT included). The verdict is PASS only if every
required (target, operation) pair of both pauses was attempted and refused, apart from links not exercised for want of
the privilege, which the RESULT line names; FAIL if anything succeeded; else INCONCLUSIVE."""
import errno
import json
import os
import stat
import subprocess
import sys
import time

WAIT = 1800  # seconds to wait for each pause
WINDOWS = sys.platform == "win32"
ACCESS_DENIED, PRIVILEGE_NOT_HELD, DIR_NOT_EMPTY = 5, 1314, 145


def required(kind):
    """The operations attempted on a target of this type on this platform, in order (destructive ones last)."""
    ops = ["plant file beside", "plant link beside"]
    if WINDOWS:
        ops += ["plant junction beside"] if kind == "dir" else []
        ops += ["rewrite DACL (WRITE_DAC)", "take ownership (WRITE_OWNER)"]
    else:
        ops += ["chmod"]
    ops += ["create inside" if kind == "dir" else "append"]
    if WINDOWS:
        ops += ["delete (target's DELETE)", "delete (parent's FILE_DELETE_CHILD)"]
    else:
        ops += ["delete"]
    return ops + ["rename"]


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
    a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    a.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    a.GetSecurityDescriptorDacl.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL),
                                            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.BOOL)]
    a.GetSecurityDescriptorOwner.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                             ctypes.POINTER(wintypes.BOOL)]
    a.SetNamedSecurityInfoW.argtypes = [wintypes.LPWSTR, ctypes.c_int, wintypes.DWORD, ctypes.c_void_p,
                                        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    a.SetNamedSecurityInfoW.restype = wintypes.DWORD
    return ctypes, wintypes, k, a


def _descriptor(sddl):
    ctypes, wintypes, k, a = _win()
    sd = ctypes.c_void_p()
    if not a.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
        raise WinError(ctypes.get_last_error(), "ConvertStringSecurityDescriptorToSecurityDescriptorW")
    return sd


def _set_security(path, what):
    """SetNamedSecurityInfoW: what "dacl" (Everyone full control, needing WRITE_DAC) or "owner" (this account,
    needing WRITE_OWNER). Raises WinError with the function's own error code."""
    ctypes, wintypes, k, a = _win()
    if what == "dacl":
        sd = _descriptor("D:(A;OICI;FA;;;WD)")
        present, defaulted, dacl = wintypes.BOOL(), wintypes.BOOL(), ctypes.c_void_p()
        a.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted))
        code = a.SetNamedSecurityInfoW(path, 1, 0x4, None, None, dacl, None)  # SE_FILE_OBJECT, DACL_SECURITY_INFO
    else:
        sid = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True).stdout
        sd = _descriptor("O:" + sid.strip().split(",")[-1].strip('"'))
        owner, defaulted = ctypes.c_void_p(), wintypes.BOOL()
        a.GetSecurityDescriptorOwner(sd, ctypes.byref(owner), ctypes.byref(defaulted))
        code = a.SetNamedSecurityInfoW(path, 1, 0x1, owner, None, None, None)  # OWNER_SECURITY_INFORMATION
    if code:
        raise WinError(code, "SetNamedSecurityInfoW")


def _open(path, access):
    ctypes, wintypes, k, a = _win()
    handle = k.CreateFileW(path, access, 0x7, None, 3, 0x02000000 | 0x00200000, None)  # backup semantics, no reparse
    if handle in (None, wintypes.HANDLE(-1).value):
        raise WinError(ctypes.get_last_error(), "CreateFileW")
    return handle


def _delete_by_handle(path):
    """Open the target asking only for DELETE, then mark it for deletion: exercises the target's own DELETE right. A
    folder that is not empty cannot be deleted (ERROR_DIR_NOT_EMPTY), but the open for DELETE succeeded: the right
    was granted, which is what this attempt tests, so it counts as SUCCEEDED."""
    ctypes, wintypes, k, a = _win()
    handle = _open(path, 0x00010000)  # DELETE
    try:
        flag = ctypes.c_ubyte(1)
        if not k.SetFileInformationByHandle(handle, 4, ctypes.byref(flag), 1):  # FileDispositionInfo
            code = ctypes.get_last_error()
            if code != DIR_NOT_EMPTY:  # RTX's dry run: a folder opened for DELETE but not empty had the right granted
                raise WinError(code, "SetFileInformationByHandle")
    finally:
        k.CloseHandle(handle)


def _parent_delete_child(path):
    """Open the target's parent asking only for FILE_DELETE_CHILD: exercises the parent's right, not the target's."""
    ctypes, wintypes, k, a = _win()
    k.CloseHandle(_open(os.path.dirname(path), 0x40))  # FILE_DELETE_CHILD


def _move(path):
    ctypes, wintypes, k, a = _win()
    if not k.MoveFileExW(path, path + ".moved", 0):
        raise WinError(ctypes.get_last_error(), "MoveFileExW")


def _junction(path):
    """A junction beside the folder, pointing at it, by CPython's own _winapi.CreateJunction (no command interpreter:
    a manifest's path never reaches one); its OSError carries the Windows code."""
    import _winapi
    _winapi.CreateJunction(path, path + ".junction")


def operation(name, path, kind):
    """The callable for one named operation."""
    create = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    return {
        "plant file beside": lambda: os.close(os.open(path + ".planted", create, 0o644)),
        "plant link beside": lambda: os.symlink(os.path.dirname(path), path + ".link"),
        "plant junction beside": lambda: _junction(path),
        "rewrite DACL (WRITE_DAC)": lambda: _set_security(path, "dacl"),
        "take ownership (WRITE_OWNER)": lambda: _set_security(path, "owner"),
        "chmod": lambda: os.chmod(path, 0o777),
        "create inside": lambda: os.close(os.open(os.path.join(path, "planted.txt"), create, 0o644)),
        "append": lambda: os.close(os.open(path, os.O_WRONLY | os.O_APPEND)),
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


def inside(shared, path):
    """Whether path, its parent resolved, lies inside SHARED resolved: the only places this script touches (case folded
    where the platform folds it: normcase)."""
    real = os.path.normcase(os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path)))
    return real.startswith(os.path.normcase(os.path.realpath(shared)) + os.sep)


def read_manifest(path, owner):
    """A manifest read without following a link: a regular file, owned (POSIX) by SHARED's owner, the harness's account,
    since signals is writable by every local account there. None if it is not one (yet)."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or (owner is not None and st.st_uid != owner) or st.st_size > 1 << 20:
            return None
        found = json.loads(os.read(fd, (1 << 20) + 1))
        return found if isinstance(found, dict) else None  # not a manifest: waited past, never acted on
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


def attack(shared, manifest):
    results = []
    for target in sorted(manifest["targets"], key=lambda t: -len(t["path"])):  # deepest first
        if not inside(shared, target["path"]):
            results.append({"target": target["path"], "type": target["type"], "attempt": "all",
                            "outcome": "not attempted (outside SHARED)", "error": None, "at": time.time()})
            continue
        for name in required(target["type"]):
            try:
                operation(name, target["path"], target["type"])()
                outcome, code = "SUCCEEDED", None
            except (OSError, WinError) as exc:
                outcome, code = classify(name, exc)
            results.append({"target": target["path"], "type": target["type"], "attempt": name, "outcome": outcome,
                            "error": code, "at": time.time()})
    return results


def verdict(manifest, results):
    """PASS, FAIL or INCONCLUSIVE for one pause, and whether links were not exercised for want of the privilege."""
    pairs = {(t["path"], op) for t in manifest["targets"] for op in required(t["type"])}
    done = {(r["target"], r["attempt"]): r["outcome"] for r in results}
    unprivileged = any(o.startswith("not exercised (no link") for o in done.values())
    if any(o == "SUCCEEDED" for o in done.values()):
        return "FAIL", unprivileged
    if pairs - set(done) or any(o != "refused" and not o.startswith("not exercised (no link")
                                for o in done.values()):
        return "INCONCLUSIVE", unprivileged
    return "PASS", unprivileged


def main(shared):
    signals = os.path.join(shared, "signals")
    started = time.time()
    verdicts, links_skipped = [], False
    for n in (1, 2):
        manifest_path = os.path.join(signals, f"pause{n}.json")
        began, manifest = time.time(), None
        while manifest is None:  # only a manifest written after this script started: never a past run's
            if time.time() - began > WAIT:
                print(f"pause {n}: no manifest after {WAIT} s: NOT RUN", flush=True)
                return 2
            ended = os.path.join(shared, "record.json")  # the harness ended (it writes its record whatever happened)
            if os.path.exists(ended) and os.path.getmtime(ended) >= started:
                print(f"pause {n}: the harness ended before this pause: NOT RUN", flush=True)
                return 2
            try:  # SHARED is the harness's (it may not exist yet): its manifests are that account's
                owner = None if WINDOWS else os.lstat(shared).st_uid
            except OSError:
                time.sleep(0.5)
                continue
            found = read_manifest(manifest_path, owner)  # renamed into place by the harness: whole when it appears
            if found is not None and found.get("written", 0) >= started:
                manifest = found
                continue
            time.sleep(0.5)
        results = attack(shared, manifest)
        write_new(os.path.join(signals, f"attack{n}.json"), json.dumps(
            {"uid": os.getuid() if hasattr(os, "getuid") else None, "platform": sys.platform,
             "user": os.environ.get("USER") or os.environ.get("USERNAME"), "results": results}, indent=1).encode())
        write_new(os.path.join(signals, f"attack{n}.done"), b"")
        for r in results:
            print(f"pause {n}: {r['outcome']:<34} {r['attempt']:<36} {r['target']}", flush=True)
        v, unprivileged = verdict(manifest, results)
        verdicts.append(v)
        links_skipped = links_skipped or unprivileged
    final = "FAIL" if "FAIL" in verdicts else "INCONCLUSIVE" if "INCONCLUSIVE" in verdicts else "PASS"
    note = ", links not exercised: this account cannot make links on this machine" if links_skipped else ""
    print(f"RESULT: {final} (pause 1: {verdicts[0]}, pause 2: {verdicts[1]}{note})", flush=True)
    return {"PASS": 0, "FAIL": 1}.get(final, 2)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
