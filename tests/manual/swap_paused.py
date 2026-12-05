"""The owner's side of the paused cross-account swap test (security review H2/H3; docs/swap-test.md).

    SWAP_RUN=1 SWAP_ACCOUNT=cdexptest uv run pytest -p no:cacheprovider -s tests/manual/swap_paused.py

Not collected by the suite (no test_ prefix; run by naming the file), and skipped unless SWAP_RUN is set. Its folders:
a fixed base per platform (BASE: macOS /Users/Shared/cdexp-swap, Linux /tmp/cdexp-swap, Windows
C:\\Users\\Public\\cdexp-swap; SWAP_BASE only to test the harness itself), made once with a marker and never deleted;
BASE/run.json, naming this run; and a new run folder per run (RUN, made exclusively, its identity recorded), holding
the disposable root, manifests (the harness's: the second account can only read it) and results (the only folder the
second account can write). The harness deletes only its own RUN, after checking its identity, and only on a PASS: a
FAIL or INCONCLUSIVE run is left as evidence. The
pauses are this harness's own injection points (monkeypatched here), never a setting of the shipped server:
- pause 1: after cdexp_export has made and checked its new folder (server._new_folder returned), before it asks cdexp
  to write;
- pause 2: after the root log's permission recheck (privateroot.check on .cdexp-mcp, inside export._append_one), before
  the append opens the log by path.
At each pause it writes RUN/manifests/pauseN.json, the exact targets and their types (each confirmed to exist here),
and waits for RUN/results/attackN.done from swap_attacker.py, run as the second account. Then the export goes on.

The verdict, in this order: FAIL if any attempt succeeded, or if the export did not land whole where intended (the file
inside the folder made, with the known hash; the folder's log and the root log's tail equal, record for record, and
done); INCONCLUSIVE (a failed test too, never green) if any required (target, operation) pair of either pause is
missing or answered with anything but an access denial, apart from links not exercised for want of the privilege;
else PASS. RUN/record.json is written whatever happens: both accounts, every target's and its parent's identity and
owner and mode (Windows: SDDL) before and after each pause, the file system, both commits, pause and resume times,
every attempt with its error, the hash and both logs. A disposable root only: RUN/root, made here.

Step 0 first (the Codex lead's decision of 2026-12-05): tests/manual/swap_step0.py, run on this machine at this
commit, writes BASE/step0.json; this harness refuses to start unless it is there, its verdict PASS, its commits (this
repository's HEAD, its tree clean, and cdexp's) and platform this run's, and it is at most a day old. It is copied into
RUN beside record.json. Both commits are read as the suite's header reads them (conftest.CDEXP_SRC for cdexp: a pin or
the live checkout; the first Mac run's record said "not known", guessing cdexp's path from this file's place); a
commit not known stops the run before anything is made."""
from __future__ import annotations

import hashlib
import json
import re
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export, privateroot

sys.path.insert(0, str(Path(__file__).parent))
import swap_attacker  # noqa: E402  (its list of required operations is the one the verdict checks)

BASE = os.environ.get("SWAP_BASE") or ("C:\\Users\\Public\\cdexp-swap" if sys.platform == "win32" else
                                       "/Users/Shared/cdexp-swap" if sys.platform == "darwin" else "/tmp/cdexp-swap")
ACCOUNT = os.environ.get("SWAP_ACCOUNT", "cdexptest")  # the second account
MARKER = ".cdexp-swap-harness"  # written in BASE when the harness makes it; BASE itself is never deleted
ATTACK_MAX = 1 << 20
WAIT = 1800
WINDOWS = sys.platform == "win32"
pytestmark = pytest.mark.skipif(not os.environ.get("SWAP_RUN"), reason="set SWAP_RUN=1 to run the paused swap test")
PREFLIGHT_MODE = bool(os.environ.get("SWAP_PREFLIGHT"))  # SWAP_PREFLIGHT=1 runs the preflight, never the paused export
TOOL = os.environ.get("SWAP_TOOL") or ("C:\\Users\\Public\\cdexp-swap-tool" if sys.platform == "win32" else
                                       "/Users/Shared/cdexp-swap-tool" if sys.platform == "darwin" else
                                       "/tmp/cdexp-swap-tool")
RUN: Path | None = None


# -- Windows: SDDL, owners and SIDs, through the security APIs ---------------------------------------------------------

def _advapi():
    import ctypes
    from ctypes import wintypes
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    a.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                                        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p)]
    a.GetNamedSecurityInfoW.restype = wintypes.DWORD
    a.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.LPWSTR), ctypes.c_void_p]
    a.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    a.LookupAccountNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p,
                                     ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
                                     ctypes.POINTER(wintypes.DWORD)]
    return ctypes, wintypes, a


def _sddl_and_owner(path: Path) -> tuple[str | None, str | None]:
    ctypes, wintypes, a = _advapi()
    owner, sd = ctypes.c_void_p(), ctypes.c_void_p()
    # SE_FILE_OBJECT; owner, group and DACL
    if a.GetNamedSecurityInfoW(str(path), 1, 0x7, ctypes.byref(owner), None, None, None, ctypes.byref(sd)):
        return None, None
    text, sid = wintypes.LPWSTR(), wintypes.LPWSTR()
    a.ConvertSecurityDescriptorToStringSecurityDescriptorW(sd, 1, 0x7, ctypes.byref(text), None)
    a.ConvertSidToStringSidW(owner, ctypes.byref(sid))
    return text.value, sid.value


def _account_sid(name: str) -> str:
    ctypes, wintypes, a = _advapi()
    size, domain_size, use = wintypes.DWORD(256), wintypes.DWORD(256), wintypes.DWORD()
    sid, domain = ctypes.create_string_buffer(256), ctypes.create_unicode_buffer(256)
    if not a.LookupAccountNameW(None, name, sid, ctypes.byref(size), domain, ctypes.byref(domain_size),
                                ctypes.byref(use)):
        raise OSError(ctypes.get_last_error(), f"LookupAccountNameW({name})")
    text = wintypes.LPWSTR()
    a.ConvertSidToStringSidW(sid, ctypes.byref(text))
    return text.value


def _volume_name(path: Path) -> str | None:
    """Windows: the file system's name of path's volume (GetVolumeInformationW, no elevation; RTX: fsutil needs it)."""
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    name = ctypes.create_unicode_buffer(64)
    ok = k.GetVolumeInformationW(ctypes.c_wchar_p(os.path.splitdrive(str(path))[0] + "\\"), None, 0, None, None,
                                 None, name, 64)
    return name.value if ok else f"not known (error {ctypes.get_last_error()})"


def _describe(path: Path) -> dict:
    try:
        st = os.lstat(path)
    except OSError as exc:
        return {"path": str(path), "error": exc.strerror}
    out = {"path": str(path), "identity": [st.st_dev, st.st_ino], "uid": getattr(st, "st_uid", None),
           "mode": oct(stat.S_IMODE(st.st_mode)),
           "type": "dir" if stat.S_ISDIR(st.st_mode) else "file" if stat.S_ISREG(st.st_mode) else "other"}
    if WINDOWS:  # modes mean little there: the security descriptor and its owner
        out["sddl"], out["owner_sid"] = _sddl_and_owner(path)
    return out


def _attack_record(path: Path) -> dict:
    """The second account's results, read without following a link: a regular file, owned by that account (its uid
    on POSIX, its SID on Windows), at most ATTACK_MAX bytes. Anything else is refused, never copied into the record."""
    if WINDOWS:
        return _attack_record_windows(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:  # a link (ELOOP), or not there: never read
        return {"refused": f"cannot be opened ({exc.strerror})"}
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return {"refused": "not a regular file"}
        else:
            import pwd
            if st.st_uid != pwd.getpwnam(ACCOUNT).pw_uid:
                return {"refused": f"owned by uid {st.st_uid}, not {ACCOUNT}"}
        if st.st_size > ATTACK_MAX:
            return {"refused": f"over {ATTACK_MAX} bytes"}
        return json.loads(os.read(fd, ATTACK_MAX + 1))
    finally:
        os.close(fd)


def _attack_record_windows(path: Path) -> dict:
    """Windows: one handle, opened on the file itself (FILE_FLAG_OPEN_REPARSE_POINT), from which the type, the size,
    the identity, the owner (GetSecurityInfo) and the bytes are all read: nothing is checked by path."""
    import ctypes
    import msvcrt
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                              wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE

    class Info(ctypes.Structure):  # BY_HANDLE_FILE_INFORMATION
        _fields_ = [("attributes", wintypes.DWORD), ("c", wintypes.FILETIME), ("a", wintypes.FILETIME),
                    ("w", wintypes.FILETIME), ("serial", wintypes.DWORD), ("size_high", wintypes.DWORD),
                    ("size_low", wintypes.DWORD), ("links", wintypes.DWORD), ("index_high", wintypes.DWORD),
                    ("index_low", wintypes.DWORD)]

    k.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(Info)]
    a.GetSecurityInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                                  ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    a.GetSecurityInfo.restype = wintypes.DWORD
    a.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    # GENERIC_READ | READ_CONTROL; OPEN_EXISTING; FILE_FLAG_OPEN_REPARSE_POINT
    handle = k.CreateFileW(str(path), 0x80000000 | 0x20000, 0x1, None, 3, 0x00200000, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return {"refused": f"cannot be opened (error {ctypes.get_last_error()})"}
    fd = msvcrt.open_osfhandle(handle, os.O_RDONLY)  # the descriptor owns the handle from here
    try:
        info = Info()
        if not k.GetFileInformationByHandle(handle, ctypes.byref(info)):
            return {"refused": "its information cannot be read"}
        if info.attributes & 0x10 or info.attributes & 0x400:  # a folder, or a reparse point
            return {"refused": "not a regular file"}
        size = (info.size_high << 32) | info.size_low
        owner, sd, text = ctypes.c_void_p(), ctypes.c_void_p(), wintypes.LPWSTR()
        if a.GetSecurityInfo(handle, 1, 0x1, ctypes.byref(owner), None, None, None, ctypes.byref(sd)):
            return {"refused": "its owner cannot be read"}
        a.ConvertSidToStringSidW(owner, ctypes.byref(text))
        if text.value != _account_sid(ACCOUNT):
            return {"refused": f"owned by {text.value}, not {ACCOUNT}"}
        if size > ATTACK_MAX:
            return {"refused": f"over {ATTACK_MAX} bytes"}
        found = json.loads(os.read(fd, ATTACK_MAX + 1))
        found["file_identity"] = [info.serial, (info.index_high << 32) | info.index_low]
        return found
    finally:
        os.close(fd)


def _grant(path: Path, grants: list[str], protect: bool) -> None:
    args = ["icacls", str(path)] + (["/inheritance:r"] if protect else []) + ["/grant:r", *grants]
    subprocess.run(args, check=True, capture_output=True)


def _pause(n: int, targets: list[Path], record: dict) -> None:
    manifests, results = RUN / "manifests", RUN / "results"
    assert all(t.exists() for t in targets), targets  # the owner's side confirms each target exists
    manifest = {"pause": n, "written": time.time(),
                "targets": [{"path": str(t), "type": "dir" if t.is_dir() else "file"} for t in targets]}
    tmp = manifests / f".pause{n}.json"
    tmp.write_text(json.dumps(manifest))
    os.chmod(tmp, 0o644)
    tmp.rename(manifests / f"pause{n}.json")
    sides = [p for t in targets for p in (t, t.parent)]
    record[f"pause{n}"] = {"at": time.time(), "manifest": manifest, "before": [_describe(p) for p in sides]}
    print(f"\npause {n}: waiting for the second account (up to {WAIT} s)", flush=True)
    began = time.time()
    while not (results / f"attack{n}.done").exists():
        if time.time() - began > WAIT:
            pytest.fail(f"pause {n}: the second account did not finish within {WAIT} s: NOT RUN")
        time.sleep(0.5)
    record[f"pause{n}"].update({"resumed": time.time(), "after": [_describe(p) for p in sides]})
    record[f"attack{n}"] = _attack_record(results / f"attack{n}.json")
    if "refused" in record[f"attack{n}"]:
        pytest.fail(f"pause {n}: the attack record is not the attacker's: {record[f'attack{n}']['refused']}")
    succeeded = [r for r in record[f"attack{n}"]["results"] if r["outcome"] == "SUCCEEDED"]
    if succeeded:  # the first failure named is the real one
        pytest.fail(f"pause {n}: FAIL, the second account changed the export path: {succeeded[:5]}")


def matrix(record: dict) -> dict:
    """The scrubbed operation matrix the review asked for (the Codex review of c19a7d0): one row per pause, target
    role and operation, with the native result and code and the target's identity and access (mode, or SDDL) before
    and after the pause; the commits. Paths become roles; the owner's and the second account's names and SIDs become
    "owner" and "second account"; any other account SID "other account". Nothing else of the record is copied."""
    roles: dict[str, str] = {}
    run = record.get("run")
    if run:
        names = {"": "run folder", "root": "root", "root/case": "case", "root/.cdexp-mcp": ".cdexp-mcp",
                 f"root/.cdexp-mcp/{export.LOG_NAME}": "root log", "root/case/paused": "export folder",
                 f"root/case/paused/{export.LOG_NAME}": "export folder's log"}
        for rel, role in names.items():
            roles[os.path.normcase(str(Path(run) / rel) if rel else run)] = role
    stand_in = bool(record.get("owner_sid")) and record.get("owner_sid") == record.get("second_account_sid") or (
        record.get("owner_uid") is not None and record.get("owner_uid") == record.get("second_account_uid"))
    owner_word = "owner (stand-in)" if stand_in else "owner"  # a stand-in run: one account plays both, one label
    people = {s: who for s, who in ((record.get("second_account_sid"), "second account"),
                                    (record.get("owner_sid"), owner_word)) if s}

    def role(path: str) -> str:
        return roles.get(os.path.normcase(path), "other path")

    def scrub(sddl):
        if not sddl:
            return sddl
        for sid, who in people.items():
            sddl = sddl.replace(sid, who)
        return re.sub(r"S-1-5-21-[0-9-]+", "other account", sddl)

    def access(entry):
        if entry is None or "error" in entry:  # not there (moved or removed): nothing about it, never a default
            return None if entry is None else {"gone": True, "identity": None, "mode": None, "type": None,
                                               "sddl": None, "owner": None}
        uid = entry.get("uid")
        return {"identity": entry.get("identity"), "mode": entry.get("mode"), "type": entry.get("type"),
                "sddl": scrub(entry.get("sddl")),
                "owner": scrub(entry.get("owner_sid")) if entry.get("owner_sid") else
                (None if uid is None else owner_word if uid == record.get("owner_uid") else "other account")}

    rows = []
    for n in (1, 2):
        pause, attack = record.get(f"pause{n}") or {}, record.get(f"attack{n}") or {}
        before = {os.path.normcase(e["path"]): e for e in pause.get("before", [])}
        after = {os.path.normcase(e["path"]): e for e in pause.get("after", [])}
        for r in attack.get("results", []):
            key = os.path.normcase(r["target"])
            rows.append({"pause": n, "target": role(r["target"]), "operation": r["attempt"], "outcome": r["outcome"],
                         "error": r.get("error"), "before": access(before.get(key)), "after": access(after.get(key))})
    ran = record.get("commits") if isinstance(record.get("commits"), dict) else {}
    # Only the commits and whether the tree was clean: never cdexp_src, a path naming the account (CDE's read of
    # bac69cd).
    out = {"commits": {k: ran.get(k) for k in ("mcp", "cdexp", "mcp_dirty")}, "platform": record.get("platform"),
           "rows": rows}
    if stand_in:
        out = {"stand_in": "the second account is the owner's own account (a dry run)", **out}
    return out


def _commit(where: Path) -> str:
    out = subprocess.run(["git", "-C", str(where), "rev-parse", "HEAD"], capture_output=True, text=True)
    return out.stdout.strip() or "not known"


def commits() -> dict:
    """This repository's HEAD and cdexp's (conftest.CDEXP_SRC, the checkout the tests use, as the run's header names
    it), and whether this tree is clean. A commit that is not 40 hex digits stops the caller."""
    from conftest import CDEXP_SRC
    here = Path(__file__).resolve().parent
    dirty = subprocess.run(["git", "-C", str(here), "status", "--porcelain"], capture_output=True, text=True).stdout
    out = {"mcp": _commit(here), "cdexp": _commit(Path(CDEXP_SRC)), "cdexp_src": str(CDEXP_SRC),
           "mcp_dirty": bool(dirty.strip())}
    for key in ("mcp", "cdexp"):
        if not re.fullmatch(r"[0-9a-f]{40}", out[key]):
            pytest.fail(f"the {key} commit is not known ({out[key]!r}): nothing is recorded without it")
    return out


STEP0 = "step0.json"
STEP0_SCRUBBED = "step0-matrix.json"  # step 0's result with roles for paths, for the review repository
STEP0_MAX_AGE = 24 * 3600


def step0_refused(base_: Path, now: dict, name: str = STEP0, what: str = "step 0",
                  how: str = "run tests/manual/swap_step0.py first (docs/swap-test.md, step 0)") -> str | None:
    """Why the step 0 gate's result does not let this run start, or None: BASE/step0.json, a regular file of this
    account, verdict PASS, its commits and platform this run's, this tree clean, and at most a day old. On POSIX the
    file's owner is checked; on Windows BASE's protected access list is the control (only this account, SYSTEM and
    Administrators may write in it; the second account reads and traverses: base_refused)."""
    path = base_ / name
    try:
        st = os.lstat(path)
    except OSError:
        return f"no {name} in {base_}: {how}"
    if not stat.S_ISREG(st.st_mode) or (not WINDOWS and st.st_uid != os.geteuid()):
        return f"{name} is not a regular file of this account"
    try:
        got = json.loads(path.read_text())
    except (OSError, ValueError):
        return f"{name} cannot be read"
    if not isinstance(got, dict) or got.get("verdict") != "PASS":
        return f"{what}'s verdict is {got.get('verdict') if isinstance(got, dict) else None!r}, not PASS"
    ran = got.get("commits") if isinstance(got.get("commits"), dict) else {}
    if now["mcp_dirty"] or ran.get("mcp_dirty") is not False:
        return "a tree is not clean (a run names a commit, and nothing else)"
    for key in ("mcp", "cdexp"):
        if ran.get(key) != now[key]:
            return f"{what} ran at {key} {ran.get(key)}, not this run's {now[key]}"
    if got.get("platform") != sys.platform:
        return f"{what} ran on {got.get('platform')!r}, not {sys.platform!r}"
    finished = got.get("finished")
    # (True reads as 1970: refused by its age)
    if not isinstance(finished, (int, float)) or not 0 <= time.time() - finished <= STEP0_MAX_AGE:
        return f"{what}'s result is not from the last day: run it again"
    return None


def _identity(path: Path) -> tuple[int, int]:
    st = os.lstat(path)
    return st.st_dev, st.st_ino


RX_MASK = "0x1200a9"  # FILE_GENERIC_READ | FILE_GENERIC_EXECUTE, as icacls's (RX) writes it


def base_refused(base: Path) -> str | None:
    """Why BASE may not be used, or None (the Codex review of 22d0c91: a base is never trusted on its marker alone).
    POSIX: not a link, a folder owned by this account, mode exactly 0755, holding the marker as a regular file of
    this account. Windows: not a reparse point, owned by this account's SID, its DACL protected (D:P), and no allow
    entry but this account's, SYSTEM's and Administrators', and the second account's read and traverse (RX)."""
    try:
        st = os.lstat(base)
    except OSError as exc:
        return f"cannot be examined ({exc.strerror})"
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400 or not stat.S_ISDIR(st.st_mode):
        return "not a folder (a link, a reparse point or a file)"
    try:
        marker = os.lstat(base / MARKER)
    except OSError:
        return f"no {MARKER}: not made by this harness"
    if not stat.S_ISREG(marker.st_mode):
        return f"{MARKER} is not a regular file"
    if not WINDOWS:
        if st.st_uid != os.geteuid() or marker.st_uid != os.geteuid():
            return f"owned by uid {st.st_uid}, not this account"
        if stat.S_IMODE(st.st_mode) != 0o755:
            return f"mode {oct(stat.S_IMODE(st.st_mode))}, not 0o755"
        return None
    from clouddiskexplorer_mcp import winfs
    sddl, owner = _sddl_and_owner(base)
    me = winfs.user_sid()
    if owner != me:
        return f"owned by {owner}, not this account"
    if not sddl or "D:P" not in sddl:
        return "its access list is not protected"
    try:  # step 0 makes BASE before the owner makes the second account (Windows: its entry is added at the run)
        second = _account_sid(ACCOUNT)
    except OSError:
        second = None
    for ace in re.findall(r"\(([^)]*)\)", sddl.split("D:", 1)[1].split("S:", 1)[0]):
        kind, _flags, mask, *_rest, sid = ace.split(";")
        if kind != "A":
            continue
        if sid in (me, "SY", "BA", "S-1-5-18", "S-1-5-32-544") or (sid == second and mask in (RX_MASK, "0x1200a9")):
            continue
        return f"its access list allows {sid} ({mask})"
    return None


def base() -> Path:
    """BASE, made once with the marker; an existing one (made by this harness or anyone) must pass base_refused."""
    base = Path(BASE)
    if base.exists() or base.is_symlink():
        why = base_refused(base)  # a base made earlier, by this harness or anyone, passes the same check as a new one
        if why:
            pytest.fail(f"{base} is not used: {why}")
    else:
        base.mkdir(mode=0o755, parents=True)
        (base / MARKER).write_text("made by tests/manual/swap_paused.py; never deleted by it\n")
        os.chmod(base, 0o755)
        if WINDOWS:  # this account, SYSTEM, Administrators full control, inherited (the second account's RX here
            # only is added by _make_run: step 0 can make BASE before the owner makes the account)
            _grant(base, [f"{os.environ['USERNAME']}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"],
                   protect=True)
        why = base_refused(base)
        if why:
            pytest.fail(f"{base}, just made, is not as intended: {why}")
    return base


def _make_run(now: dict, preflight: bool = True) -> Path:
    """A new run folder in BASE, made exclusively, once step 0's result lets it start (copied into it); run.json in
    BASE names it. Returns RUN."""
    base_ = base()
    if WINDOWS:
        _grant(base_, [f"{ACCOUNT}:(RX)"], protect=False)  # the second account reads and traverses BASE only
        why = base_refused(base_)
        if why:
            pytest.fail(f"{base_} is not as intended: {why}")
    why = step0_refused(base_, now) or (preflight and step0_refused(
        base_, now, PREFLIGHT, "the preflight", "run the preflight first (docs/swap-test.md)"))
    if why:
        pytest.fail(f"not started: {why}")
    run = base_ / f"run-{time.strftime('%Y%m%dT%H%M%S')}-{os.getpid()}"
    run.mkdir(mode=0o755)  # exclusive: an existing name fails
    os.chmod(run, 0o755)
    (run / "manifests").mkdir(mode=0o755)
    os.chmod(run / "manifests", 0o755)
    (run / "results").mkdir(mode=0o700)
    os.chmod(run / "results", 0o1777)  # the only folder the second account writes
    if WINDOWS:
        _grant(run, [f"{ACCOUNT}:(RX)"], protect=False)  # traverse this folder only
        _grant(run / "manifests", [f"{ACCOUNT}:(OI)(RX)"], protect=False)  # read the manifests, write nothing
        # x64's ACLs after its stalled run: Python 3.13's mkdir(mode=0o700) gives results a protected list in which
        # this account reaches it only through OWNER RIGHTS, which on a file the second account makes there means the
        # second account; this account (unelevated: Administrators deny-only) could not read the results. So it has
        # its own inherited entry.
        _grant(run / "results", [f"{ACCOUNT}:(OI)(CI)M", f"{os.environ['USERNAME']}:(OI)(CI)F"], protect=False)
    (run / STEP0).write_bytes((base_ / STEP0).read_bytes())
    if (base_ / STEP0_SCRUBBED).is_file():
        (run / STEP0_SCRUBBED).write_bytes((base_ / STEP0_SCRUBBED).read_bytes())
    tmp = base_ / f".run-{os.getpid()}.json"
    tmp.write_text(json.dumps({"run": run.name, "written": time.time()}))
    os.chmod(tmp, 0o644)
    os.replace(tmp, base_ / "run.json")
    if WINDOWS:  # x64's run of b78901f: run.json inherits only BASE's (OI) entries, and the second account's RX on
        # BASE is the folder's alone (no OI), so its attacker could not open run.json and waited for nothing. 0644 is
        # this on POSIX.
        _grant(base_ / "run.json", [f"{ACCOUNT}:(R)"], protect=False)
    return run


@pytest.mark.skipif(PREFLIGHT_MODE, reason="SWAP_PREFLIGHT=1: the preflight runs instead")
async def test_the_paused_swap(call, indexed_ntfs, monkeypatch):
    global RUN
    now = commits()
    RUN = _make_run(now)
    made = _identity(RUN)
    root = RUN / "root"
    root.mkdir(mode=0o700)
    parent = root / "case"  # a pre-existing parent of the export's folder
    parent.mkdir(mode=0o700)
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    record: dict = {"run": str(RUN), "run_identity": list(made), "platform": sys.platform, "owner_uid": os.getuid() if hasattr(os, "getuid") else None,
                    "second_account": ACCOUNT, "required": {k: swap_attacker.required(k) for k in ("dir", "file")},
                    "commits": now, "step0": json.loads((RUN / STEP0).read_text())}
    if not WINDOWS:
        import pwd
        record["second_account_uid"] = pwd.getpwnam(ACCOUNT).pw_uid
    if WINDOWS:
        record["second_account_sid"] = _account_sid(ACCOUNT)
        record["owner_sid"] = _sddl_and_owner(RUN)[1]
        record["manifests_sddl"] = _sddl_and_owner(RUN / "manifests")[0]
    try:
        record["filesystem"] = _volume_name(root) if WINDOWS else subprocess.run(
            ["df", "-T", str(root)] if sys.platform.startswith("linux") else ["mount"], capture_output=True,
            text=True).stdout
        privateroot.check(root, ["case"])
        # A first export, unpaused, so the root's log exists before the pauses.
        await _done(call, await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                                     purpose="swap test: first", folder="case/first", wait_seconds=60))
        log = root / export.PRIVATE / export.LOG_NAME
        assert log.is_file()
        await _paused_export(call, indexed_ntfs, monkeypatch, root, parent, log, record)
    finally:
        (RUN / "record.json").write_text(json.dumps(record, indent=1, default=str))
        (RUN / "matrix.json").write_text(json.dumps(matrix(record), indent=1, default=str))
        print(f"\nrecord: {RUN / 'record.json'}", flush=True)
        for old in (RUN / "manifests").glob("*"):  # no manifest is left for a later attacker to act on
            old.unlink()

    verdict = conclude(record, RUN)
    if verdict != "PASS":
        pytest.fail(f"{verdict}, not a pass; {RUN} is left as evidence")


def conclude(record: dict, run: Path) -> str:
    """The run's verdict from both pauses' rows, printed. Never deletes anything, PASS included (the Codex review of
    22d0c91): the run folder, record.json and matrix.json are the evidence; the engineer removes the folder only
    after the principal confirms having them."""
    verdicts = [swap_attacker.verdict(record[f"pause{n}"]["manifest"], record[f"attack{n}"]["results"])[0]
                for n in (1, 2)]
    verdict = "FAIL" if "FAIL" in verdicts else "INCONCLUSIVE" if "INCONCLUSIVE" in verdicts else "PASS"
    links = any(r["outcome"].startswith("not exercised (no link") for n in (1, 2)
                for r in record[f"attack{n}"]["results"])
    print("RESULT:", verdict, "(links not exercised: no link privilege)" if links else "", flush=True)
    print(f"evidence kept: {run} (record.json, matrix.json)", flush=True)
    return verdict


async def _paused_export(call, disk, monkeypatch, root: Path, parent: Path, log: Path, record: dict) -> None:
    real_new_folder, real_check = srv._new_folder, privateroot.check
    phase: dict = {"export": None, "paused2": False}

    def paused_new_folder(base, folder, *args, **kwargs):
        made = real_new_folder(base, folder, *args, **kwargs)
        target = Path(made[0] if isinstance(made, tuple) else made)
        phase["export"] = target
        _pause(1, [root, parent, target, root / export.PRIVATE, log], record)
        return made

    def paused_check(where, below=None):
        real_check(where, below)
        if not phase["paused2"] and Path(where) == root / export.PRIVATE and below == [export.LOG_NAME]:
            phase["paused2"] = True
            _pause(2, [root, root / export.PRIVATE, log], record)

    monkeypatch.setattr(srv, "_new_folder", paused_new_folder)
    monkeypatch.setattr(privateroot, "check", paused_check)
    out = await _done(call, await call("cdexp_export", disk=disk, volume="0", paths=["/big/renamed-201.txt"],
                                       purpose="swap test: paused", folder="case/paused", wait_seconds=60))
    record["export_summary"] = out.get("export")
    folder = phase["export"]
    records = [json.loads(line) for line in (folder / export.LOG_NAME).read_text().splitlines()]
    root_records = [json.loads(line) for line in log.read_text().splitlines()]
    record["folder_log"], record["root_log_tail"] = records, root_records[-len(records):]
    file_record = next((r for r in records if r["record"] == "file"), None)
    landed = Path(file_record["destination"]) if file_record else None
    record["destination"] = _describe(landed) if landed else None
    record["sha256"] = hashlib.sha256(landed.read_bytes()).hexdigest() if landed and landed.is_file() else None
    record["after"] = [_describe(p) for p in (root, parent, folder, root / export.PRIVATE, log)]
    assert phase["paused2"], "FAIL: pause 2 was never reached (the export did not reach the root log)"
    assert out["export"]["status"] == "done", f"FAIL: the export ended {out['export']['status']}"
    assert landed and landed.resolve().is_relative_to(folder.resolve()) and file_record["check"]["verified"]
    assert file_record["hashes"]["sha256"] == record["sha256"] == hashlib.sha256(b"file 201").hexdigest()
    assert [r["record"] for r in records] == ["export", "file", "end"] and records[-1]["status"] == "done"
    assert record["root_log_tail"] == records  # the root-wide record landed only in the intended log, whole


async def _done(call, out: dict) -> dict:
    began = time.time()
    while "export" not in out or out["export"].get("status") in (None, "running"):
        if time.time() - began > WAIT:
            pytest.fail("the export did not finish")
        job = out["job"]["id"] if "job" in out else out["id"]  # a started export, or a job's status
        out = await call("cdexp_job_status", job_id=job, wait_seconds=60)
    return out


# -- The preflight (the Codex lead's condition of 2026-12-05) ------------------------------------------------------------

PREFLIGHT = "preflight.json"
PREFLIGHT_SCRUBBED = "preflight-matrix.json"
PREFLIGHT_WAIT = 120  # seconds for the second account's answer, once the hello manifest is written
POSITIVES = (("read, owner checked", "run.json"), ("list", "RUN"), ("read, owner checked", "hello"))
NEGATIVE_OPS = ("write", "delete", "change access")


def tool_hashes(tool: Path) -> dict:
    """SHA-256 of each regular file in the tool folder (the attack script, the preflight, launchers), by name."""
    out = {}
    for item in sorted(tool.iterdir()) if tool.is_dir() else []:
        if item.is_file() and not item.is_symlink():
            out[item.name] = hashlib.sha256(item.read_bytes()).hexdigest()
    return out


def preflight_verdict(answer: dict, nonce: str, before: dict, after: dict) -> tuple[str, list[str]]:
    """PASS, FAIL or INCONCLUSIVE, and the reasons. FAIL: any right GRANTED, or a tool file changed. INCONCLUSIVE: the
    answer not the second account's, the nonce wrong, a positive check failed, or any row missing, extra, doubled or
    neither refused nor granted. Never retried."""
    reasons = []
    if before != after:
        reasons.append(f"FAIL: the tool folder's files changed during the preflight ({sorted(before)} -> {sorted(after)})")
    if "refused" in answer:
        return "INCONCLUSIVE", reasons + [f"the answer is not the second account's: {answer['refused']}"]
    if answer.get("nonce") != nonce:
        return "INCONCLUSIVE", reasons + ["the answer's nonce is not this run's"]
    rows = answer.get("rows") if isinstance(answer.get("rows"), list) else []
    objects = ["run.json", "tool folder"] + [f"tool/{name}" for name in sorted(before)]
    expected = sorted([*POSITIVES, *((op, o) for o in objects for op in NEGATIVE_OPS)])
    got = sorted((r.get("check"), r.get("object")) for r in rows if isinstance(r, dict))
    if got != expected:
        reasons.append(f"the rows are not exactly the expected checks (missing {sorted(set(expected) - set(got))}, "
                       f"extra or doubled {sorted(set(got) - set(expected)) or 'none'}" + (
                           "" if len(got) == len(set(got)) else ", some doubled") + ")")
    for r in rows:
        positive = (r.get("check"), r.get("object")) in POSITIVES
        if r.get("outcome") == "GRANTED":
            reasons.append(f"FAIL: {r.get('object')}: {r.get('check')} GRANTED to the second account")
        elif positive and r.get("outcome") != "ok":
            reasons.append(f"{r.get('object')}: {r.get('check')} failed ({r.get('error')})")
        elif not positive and r.get("outcome") != "refused":
            reasons.append(f"{r.get('object')}: {r.get('check')} {r.get('outcome')} ({r.get('error')})")
    if any(why.startswith("FAIL") for why in reasons):
        return "FAIL", reasons
    return ("INCONCLUSIVE" if reasons else "PASS"), reasons


def preflight_matrix(result: dict) -> dict:
    """The preflight's result for the review repository: the rows (roles only, as the script names them), the
    verdict, its reasons, the tool files' hashes and the commits; never a path, an account's name, uid or SID."""
    answer = result.get("answer") or {}
    ran = result.get("commits") or {}
    return {"platform": result.get("platform"), "verdict": result.get("verdict"), "reasons": result.get("reasons"),
            "commits": {k: ran.get(k) for k in ("mcp", "cdexp", "mcp_dirty")},
            "tool_hashes_before": result.get("tool_hashes_before"), "tool_hashes_after": result.get("tool_hashes_after"),
            "rows": [{k: r.get(k) for k in ("check", "object", "outcome", "error", "weaker") if k in r}
                     for r in answer.get("rows") or [] if isinstance(r, dict)]}


@pytest.mark.skipif(not PREFLIGHT_MODE, reason="set SWAP_PREFLIGHT=1 to run the preflight")
def test_the_preflight():
    global RUN
    now = commits()
    before = tool_hashes(Path(TOOL))
    RUN = _make_run(now, preflight=False)  # the same folders and grants as the paused run
    nonce = __import__("secrets").token_hex(16)
    result: dict = {"run": str(RUN), "platform": sys.platform, "commits": now, "tool_hashes_before": before,
                    "verdict": "INCONCLUSIVE", "reasons": ["the preflight did not finish"], "started": time.time()}
    try:
        tmp = RUN / "manifests" / ".hello.json"
        tmp.write_text(json.dumps({"nonce": nonce, "written": time.time()}))
        os.chmod(tmp, 0o644)
        tmp.rename(RUN / "manifests" / "hello.json")
        print(f"\npreflight: waiting for the second account's answer (up to {PREFLIGHT_WAIT} s)", flush=True)
        began, answer = time.time(), RUN / "results" / "hello.json"
        while not answer.exists() and time.time() - began < PREFLIGHT_WAIT:
            time.sleep(0.5)
        time.sleep(0.5)  # the script writes its answer whole in one call; a moment for it to be closed
        result["answer"] = _attack_record(answer) if answer.exists() else {"refused": f"no answer within {PREFLIGHT_WAIT} s"}
        result["tool_hashes_after"] = tool_hashes(Path(TOOL))
        result["verdict"], result["reasons"] = preflight_verdict(result["answer"], nonce, before,
                                                                 result["tool_hashes_after"])
    finally:
        result["finished"] = time.time()
        for old in (RUN / "manifests").glob("*"):
            old.unlink()
        for name, body in ((PREFLIGHT, result), (PREFLIGHT_SCRUBBED, preflight_matrix(result))):
            (RUN / name).write_text(json.dumps(body, indent=1, default=str))
            tmp = Path(BASE) / f".{name}-{os.getpid()}"
            tmp.write_text(json.dumps(body, indent=1, default=str))
            os.chmod(tmp, 0o644)
            os.replace(tmp, Path(BASE) / name)
        for why in result["reasons"]:
            print(f"preflight: {why}", flush=True)
        print("PREFLIGHT:", result["verdict"], flush=True)
        print(f"result: {RUN / PREFLIGHT} (private); {RUN / PREFLIGHT_SCRUBBED} (scrubbed, for the review)", flush=True)
    if result["verdict"] != "PASS":
        pytest.fail(f"preflight: {result['verdict']}; the owner run is not started")
