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
import swap_rights  # noqa: E402  (the second account's effective rights, computed as the owner)

BASE = os.environ.get("SWAP_BASE") or ("C:\\Users\\Public\\cdexp-swap" if sys.platform == "win32" else
                                       "/Users/Shared/cdexp-swap" if sys.platform == "darwin" else "/tmp/cdexp-swap")
ACCOUNT = os.environ.get("SWAP_ACCOUNT", "cdexptest")  # the second account
MARKER = ".cdexp-swap-harness"  # written in BASE when the harness makes it; BASE itself is never deleted
ATTACK_MAX = 1 << 20
WAIT = 1800
WINDOWS = sys.platform == "win32"
pytestmark = pytest.mark.skipif(not os.environ.get("SWAP_RUN"), reason="set SWAP_RUN=1 to run the paused swap test")
TOOL = os.environ.get("SWAP_TOOL") or ("C:\\Users\\Public\\cdexp-swap-tool" if sys.platform == "win32" else
                                       "/Users/Shared/cdexp-swap-tool" if sys.platform == "darwin" else
                                       "/tmp/cdexp-swap-tool")
REHEARSAL = "rehearsal.json"  # the gate's positive control with the real second account (SWAP_REHEARSE=1)
REHEARSAL_SCRUBBED = "rehearsal-matrix.json"  # its result with roles for paths, for the review repository
REHEARSAL_MODE = bool(os.environ.get("SWAP_REHEARSE"))
HANDSHAKE_WAIT = 60  # one deadline for the second account's answer to the hello manifest
HANDSHAKE_ROWS = (("read, owner checked", "run.json"), ("list", "RUN"), ("read, owner checked", "hello"))
ANSWER_REFUSED = "the answer is not the second account's"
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


# x64's Azure VM (Windows 11 25H2, build 26200, 2026-12-21): `icacls F /inheritance:r` under a parent whose protected
# DACL lacks the auto-inherited flag (Python 3.13's mkdir(mode=0o700) makes such parents) turns the inherited entries
# into explicit ones instead of removing them (OWNER RIGHTS full control stayed); build 26300 removes them. So a
# protected list is checked after icacls, and every allow or deny entry for a SID not kept is removed by SID.
SDDL_ALIASES = {"OW": "S-1-3-4", "SY": "S-1-5-18", "BA": "S-1-5-32-544", "BU": "S-1-5-32-545", "AU": "S-1-5-11",
                "WD": "S-1-1-0", "CO": "S-1-3-0", "CG": "S-1-3-1", "IU": "S-1-5-4", "PS": "S-1-5-10",
                "LS": "S-1-5-19", "NS": "S-1-5-20"}
# every entry that grants or denies: allow and deny, callback (conditional) and object forms, so one icacls cannot
# remove is still counted, and the "none left" check fails closed (x64's read of a777ba0)
_ACE_SID = re.compile(r"\((?:A|D|XA|XD|OA|OD|ZA);[^;]*;[^;]*;[^;]*;[^;]*;([^;)]+)")


def _dacl_sids(sddl: str) -> set[str]:
    """The SIDs of a DACL's allow and deny entries, aliases spelled out; an alias not known is kept as it is."""
    dacl = sddl.split("D:", 1)[1] if "D:" in sddl else ""
    return {SDDL_ALIASES.get(m.group(1), m.group(1)) for m in _ACE_SID.finditer(dacl.split("S:", 1)[0])}


def _drop_others(path: Path, keep: set[str]) -> None:
    """Remove every entry of path's DACL whose SID is not in keep, then hold that none is left."""
    sddl, _ = _sddl_and_owner(path)
    if sddl is None:
        raise AssertionError(f"{path}: its access list could not be read")
    for sid in sorted(_dacl_sids(sddl) - keep):
        target = f"*{sid}" if sid.startswith("S-1-") else sid
        subprocess.run(["icacls", str(path), "/remove:g", target, "/remove:d", target], check=True,
                       capture_output=True)
    sddl, _ = _sddl_and_owner(path)
    left = _dacl_sids(sddl or "") - keep
    if left:
        raise AssertionError(f"{path}: entries left after icacls /inheritance:r: {sorted(left)}")


def _grant(path: Path, grants: list[str], protect: bool, *, replace: bool) -> None:
    """icacls: each grant /grant:r (replace: the account's explicit entries become exactly this) or /grant (add to
    them). Every caller says which (x64's rehearsal at b168499: the plant's /grant:r took away _make_run's read)."""
    args = ["icacls", str(path)] + (["/inheritance:r"] if protect else []) + ["/grant:r" if replace else "/grant",
                                                                             *grants]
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
    rights = record.get("effective_rights") or {}
    hand = record.get("handshake") or {}
    # Only the commits and whether the tree was clean: never cdexp_src, a path naming the account (CDE's read of
    # bac69cd).
    refused = record.get("handshake_refused")
    out = {"commits": {k: ran.get(k) for k in ("mcp", "cdexp", "mcp_dirty")}, "platform": record.get("platform"),
           # the second account's effective rights as computed for its SID and the listed groups (Windows) or its
           # uid and groups (POSIX): roles and rights only, never the groups' SIDs or a path
           "effective_rights": [{k: r.get(k) for k in ("object", "kind", "right", "granted")}
                                for r in rights.get("rows") or []],
           # the handshake's rows and every authenticated probe row, codes only (x64's two-pause run at de69c63: its
           # matrix had not carried the 56 probes the rehearsal's did)
           "handshake": {"rows": [dict({k: r.get(k) for k in ("check", "object", "outcome")},
                                       error=_code_only(r.get("error")))
                                  for r in hand.get("rows") or [] if isinstance(r, dict)],
                         "refused": _no_path(ANSWER_REFUSED if refused.startswith(ANSWER_REFUSED) else refused)
                         if refused else None,
                         "verdict": record.get("handshake_verdict"),
                         "probes": [_scrubbed_row(r) for r in hand["probes"] if isinstance(r, dict)]
                         if isinstance(hand.get("probes"), list) else None},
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
    parent_sddl, _ = _sddl_and_owner(base.parent)
    return parent_refused(parent_sddl, me)


# Rights that let another account remove, rename or re-own what a folder holds, through the folder: delete a child,
# delete it, change its list or owner; MAXIMUM_ALLOWED and any generic right count as all of them.
PARENT_FORBIDDEN = 0x40 | 0x10000 | 0x40000 | 0x80000 | 0x02000000 | 0xF0000000
_SDDL_RIGHTS = {"FA": 0x1F01FF, "FR": 0x120089, "FW": 0x120116, "FX": 0x1200A0, "GA": 0x10000000, "GX": 0x20000000,
                "GW": 0x40000000, "GR": 0x80000000, "SD": 0x10000, "RC": 0x20000, "WD": 0x40000, "WO": 0x80000,
                "CC": 0x1, "DC": 0x2, "LC": 0x4, "SW": 0x8, "RP": 0x10, "WP": 0x20, "DT": 0x40, "LO": 0x80, "CR": 0x100,
                "MA": 0x02000000}


def _sddl_mask(text: str) -> int | None:
    """An ACE's rights as SDDL writes them (hex, or two-letter codes); None if not understood."""
    if text.lower().startswith("0x"):
        try:
            return int(text, 16)
        except ValueError:
            return None
    if len(text) % 2 or not text:
        return None
    mask = 0
    for i in range(0, len(text), 2):
        if text[i:i + 2] not in _SDDL_RIGHTS:
            return None
        mask |= _SDDL_RIGHTS[text[i:i + 2]]
    return mask


def parent_refused(sddl: str | None, me: str) -> str | None:
    """Why BASE's parent is not a safe place for it (Windows), or None: an allow entry that applies to the parent
    itself (not inherit-only) granting anyone but this account, SYSTEM, Administrators or OWNER RIGHTS delete a child,
    delete, change access or take ownership (MAXIMUM_ALLOWED or any generic right counts as all). Add-file and
    add-subfolder are allowed: they cannot touch an existing BASE (C:\\Users\\Public grants them to INTERACTIVE). An
    unreadable list, or an entry not understood, is refused."""
    if not sddl or "D:" not in sddl:
        return "its parent's access list cannot be read"
    owner = re.match(r"O:([^:]*?)(?:G:|D:)", sddl)
    trusted = (me, "SY", "BA", "S-1-5-18", "S-1-5-32-544", "S-1-3-4")
    owner_trusted = bool(owner) and owner.group(1) in trusted[:-1]  # OWNER RIGHTS is the owner: trusted only if it is
    for ace in re.findall(r"\(([^)]*)\)", sddl.split("D:", 1)[1].split("S:", 1)[0]):
        parts = ace.split(";")
        if len(parts) < 6:
            return f"its parent's access list has an entry not understood ({ace})"
        kind, flags, rights, sid = parts[0], parts[1], parts[2], parts[5]
        if kind != "A" or "IO" in flags:
            continue  # a deny, or inherit-only (applies to children, not the parent)
        mask = _sddl_mask(rights)
        if mask is None:
            return f"its parent's access list has rights not understood ({rights})"
        if (sid in trusted[:-1] or (sid in ("OW", "S-1-3-4") and owner_trusted)) or not mask & PARENT_FORBIDDEN:
            continue
        return f"its parent's access list lets {sid} remove or re-own what it holds ({rights})"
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
                   protect=True, replace=True)
            from clouddiskexplorer_mcp import winfs
            _drop_others(base, {winfs.user_sid(), "S-1-5-18", "S-1-5-32-544"})
        why = base_refused(base)
        if why:
            pytest.fail(f"{base}, just made, is not as intended: {why}")
    return base


RUN_JSON_READ = 0x120089 | 0x100000  # FILE_GENERIC_READ (SYNCHRONIZE in it): all another account may hold on run.json


def run_json_refused(run_json: Path) -> str | None:
    """Why an existing BASE/run.json is not safe to start from, or None (the Codex lead's review of 210cdcc: a killed
    rehearsal can leave its planted right). POSIX: no write for group or others. Windows: no allow entry for anyone but
    this account, SYSTEM or Administrators granting more than read; an access list that cannot be read is refused."""
    if not run_json.exists() and not run_json.is_symlink():
        return None
    if run_json.is_symlink() or not run_json.is_file():
        return "it is not a regular file"
    if not WINDOWS:
        return "others can write it" if run_json.stat().st_mode & 0o022 else None
    sddl, _ = _sddl_and_owner(run_json)
    if not sddl or "D:" not in sddl:
        return "its access list cannot be read"
    trusted = (_account_sid(os.environ["USERNAME"]), "SY", "BA", "S-1-5-18", "S-1-5-32-544")
    for ace in re.findall(r"\(([^)]*)\)", sddl.split("D:", 1)[1].split("S:", 1)[0]):
        parts = ace.split(";")
        if len(parts) < 6:
            return f"its access list has an entry not understood ({ace})"
        if parts[0] != "A" or "IO" in parts[1] or parts[5] in trusted:
            continue
        mask = _sddl_mask(parts[2])
        if mask is None or mask & ~RUN_JSON_READ:
            return f"its access list grants {parts[5]} more than read ({parts[2]})"
    return None


def _make_run(now: dict, rehearsal: bool = True) -> Path:
    """A new run folder in BASE, made exclusively, once step 0's result lets it start (copied into it); run.json in
    BASE names it. Returns RUN."""
    base_ = base()
    why = run_json_refused(base_ / "run.json")
    if why:
        pytest.fail(f"not started: {base_ / 'run.json'} is left from an earlier run (a rehearsal killed?): {why}; "
                    "check it and remove it first (docs/swap-test.md)")
    if WINDOWS:
        _grant(base_, [f"{ACCOUNT}:(RX)"], protect=False, replace=True)  # the second account reads and traverses BASE only
        why = base_refused(base_)
        if why:
            pytest.fail(f"{base_} is not as intended: {why}")
    why = step0_refused(base_, now) or (rehearsal and step0_refused(
        base_, now, REHEARSAL, "the rehearsal", "run the rehearsal first (SWAP_REHEARSE=1, docs/swap-test.md)"))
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
        _grant(run, [f"{ACCOUNT}:(RX)"], protect=False, replace=True)  # traverse this folder only
        _grant(run / "manifests", [f"{ACCOUNT}:(OI)(RX)"], protect=False, replace=True)  # read the manifests, write nothing
        # x64's ACLs after its stalled run: Python 3.13's mkdir(mode=0o700) gives results a protected list in which
        # this account reaches it only through OWNER RIGHTS, which on a file the second account makes there means the
        # second account; this account (unelevated: Administrators deny-only) could not read the results. So it has
        # its own inherited entry.
        _grant(run / "results", [f"{ACCOUNT}:(OI)(CI)M", f"{os.environ['USERNAME']}:(OI)(CI)F"],
               protect=False, replace=True)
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
        _grant(base_ / "run.json", [f"{ACCOUNT}:(R)"], protect=False, replace=True)
    return run


@pytest.mark.skipif(REHEARSAL_MODE, reason="SWAP_REHEARSE=1: the rehearsal runs instead")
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
    try:
        _accounts(record)  # inside the try: an unknown account is NOT RUN with a record, never a bare traceback
        _rights_and_handshake(record)  # before any export (the Codex lead's decision of 2026-12-05)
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
        _remove_announcement(RUN)

    verdict = conclude(record, RUN)
    if verdict != "PASS":
        pytest.fail(f"{verdict}, not a pass; {RUN} is left as evidence")


def _remove_announcement(run: Path) -> None:
    """BASE/run.json, once its run has ended, removed where it names that run (x64's two-pause run at de69c63: only the
    rehearsal removed it; a real run's had stayed, read-only for the second account). BASE ends as it began; one that
    names another run, or is not a regular file, is left alone."""
    announced = Path(BASE) / "run.json"
    try:
        if announced.is_symlink() or not announced.is_file():
            return
        if json.loads(announced.read_text()).get("run") == run.name:
            announced.unlink()
    except (OSError, ValueError, AttributeError):
        pass  # left as found: a later run's own check (run_json_refused) still reads it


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


# -- Before any export: the second account's effective rights, and the handshake -----------------------------------------


def _accounts(record: dict) -> None:
    """The second account's uid (POSIX) or SID, and this account's and the manifests' (Windows), into the record; an
    account that cannot be looked up is NOT RUN, named in one line."""
    try:
        if not WINDOWS:
            import pwd
            record["second_account_uid"] = pwd.getpwnam(ACCOUNT).pw_uid
        else:
            record["second_account_sid"] = _account_sid(ACCOUNT)
            record["owner_sid"] = _sddl_and_owner(RUN)[1]
            record["manifests_sddl"] = _sddl_and_owner(RUN / "manifests")[0]
    except (OSError, KeyError) as exc:
        record["account_refused"] = f"the second account {ACCOUNT!r} could not be looked up ({exc!r})"
        pytest.fail(f"NOT RUN: {record['account_refused']}")


def expected_script_sha256() -> str | None:
    """The attack script's canonical bytes at this commit (git show, never the checkout: autocrlf), hashed."""
    here = Path(__file__).resolve().parent
    out = subprocess.run(["git", "-C", str(here), "show", "HEAD:tests/manual/swap_attacker.py"], capture_output=True)
    return hashlib.sha256(out.stdout).hexdigest() if out.returncode == 0 and out.stdout else None


def expected_probes(files: list[str]) -> list[tuple[str, str]]:
    """Every (right, object) the attacker's probes must answer, from its own tables."""
    return sorted(expected_masks(files))


def expected_masks(files: list[str]) -> dict[tuple[str, str], int]:
    """Each (right, object) the attacker's probes must answer, with the mask its table asks."""
    objects = [("run.json", swap_attacker.PROBE_FILE), ("BASE", swap_attacker.PROBE_FOLDER),
               ("tool folder", swap_attacker.PROBE_FOLDER), ("BASE's parent", swap_attacker.PROBE_PARENT),
               ("tool folder's parent", swap_attacker.PROBE_PARENT)]
    objects += [(f"tool/{name}", swap_attacker.PROBE_FILE) for name in files]
    objects += [("python", swap_attacker.PROBE_FILE), ("python's folder", swap_attacker.PROBE_FOLDER),
                ("python's library", swap_attacker.PROBE_FOLDER), ("python's folder's parent", swap_attacker.PROBE_PARENT),
                ("python's library's parent", swap_attacker.PROBE_PARENT)]
    return {(name, role): right for role, rights in objects for name, right in rights}


OUTCOMES = ("GRANTED", "refused", "inconclusive")
_NT_CODE = re.compile(r"0x[0-9a-f]{1,8}")


def probe_row_refused(row, mask: int | None) -> str | None:
    """Why one probe row is not as the attacker writes it, or None (the Codex lead's review of 210cdcc: the answer's
    owner proves the account, not which process wrote each field). Windows: exactly its fields, the mask its table asks,
    each method's outcome and code well formed (NtOpenFile: none for a grant, 0xc0000022 for a refusal, another NT
    status otherwise; Authz: none for a grant, 5 for a refusal, a reason otherwise), error NtOpenFile's code, and the
    outcome what combine() gives from both, recomputed here. POSIX: its fields, no mask, a known outcome."""
    if not isinstance(row, dict):
        return "a row that is not an object"
    if not WINDOWS:
        if set(row) != {"check", "object", "mask", "outcome", "error"} or row["mask"] is not None:
            return "its fields are not a POSIX row's"
        if row["outcome"] not in OUTCOMES or not (row["error"] is None or isinstance(row["error"], str)):
            return "its outcome or error is not well formed"
        return None
    if set(row) != {"check", "object", "mask", "outcome", "error", "nt", "authz"}:
        return "its fields are not a Windows row's (nt and authz both)"
    if mask is None or row["mask"] != hex(mask):
        return "its mask is not the one its table asks"
    nt, authz = row["nt"], row["authz"]
    if not (isinstance(nt, list) and len(nt) == 2 and isinstance(authz, list) and len(authz) == 2):
        return "a method's result is not [outcome, code]"
    if nt[0] not in OUTCOMES or authz[0] not in OUTCOMES:
        return "a method's outcome is not known"
    nt_ok = {"GRANTED": nt[1] is None, "refused": nt[1] == "0xc0000022",
             "inconclusive": isinstance(nt[1], str) and bool(_NT_CODE.fullmatch(nt[1])) and nt[1] != "0xc0000022"}
    authz_ok = {"GRANTED": authz[1] is None, "refused": authz[1] == "5",
                "inconclusive": isinstance(authz[1], str) and 0 < len(authz[1]) <= 200}
    if not nt_ok[nt[0]] or not authz_ok[authz[0]]:
        return "a method's code does not fit its outcome"
    if row["error"] != nt[1]:
        return "its error is not NtOpenFile's code"
    if row["outcome"] != swap_attacker.combine(tuple(nt), tuple(authz),
                                               running_image=swap_attacker.running_image(row["object"], row["check"])):
        return "its outcome is not what both methods give"
    return None


def expected_launch() -> list[tuple[str, str]]:
    rows = [("only the expected files", "tool folder"), ("no link on the path", "path of the script"),
            ("no link on the path", "path of BASE"), ("no link on the path", "path of python")]
    if WINDOWS:
        rows += [("present", f"tool/{swap_attacker.LAUNCHER}"),
                 ("names the script and BASE", f"tool/{swap_attacker.LAUNCHER}")]
    return sorted(rows)


def answer_refused(answer: dict, nonce: str, script_sha256: str | None, tool: str) -> str | None:
    """Why the answer is not authenticated and whole, or None: everything but the probes' outcomes. It must be the
    second account's (read on one handle, its owner checked: answer["refused"] otherwise), carry this run's nonce, hold
    exactly HANDSHAKE_ROWS each ok, bind to the launched set (the tool folder is SWAP_TOOL, the script's bytes the
    commit's, exactly the expected launch rows, each ok), and hold exactly the expected probe rows, each well formed
    (probe_row_refused). The Codex lead's review of 0ae55ad: a grant had been returned before any of this was checked."""
    if "refused" in answer:
        return f"{ANSWER_REFUSED}: {answer['refused']}"
    if answer.get("nonce") != nonce:
        return "the answer's nonce is not this run's"
    rows = answer.get("rows") if isinstance(answer.get("rows"), list) else []
    got = [(r.get("check"), r.get("object")) for r in rows if isinstance(r, dict)]
    if sorted(got) != sorted(HANDSHAKE_ROWS) or len(got) != len(rows):
        return f"the answer's rows are not exactly the handshake's checks ({got})"
    failed = [r for r in rows if r.get("outcome") != "ok"]
    if failed:
        return f"{failed[0].get('object')}: {failed[0].get('check')} failed ({failed[0].get('error')})"
    launch = answer.get("launch") if isinstance(answer.get("launch"), dict) else {}
    if os.path.normcase(os.path.realpath(str(launch.get("tool")))) != os.path.normcase(os.path.realpath(tool)):
        return "the launched script is not in SWAP_TOOL"
    if not script_sha256 or launch.get("script_sha256") != script_sha256:
        return "the launched script's bytes are not this commit's"
    launch_rows = answer.get("launch_rows") if isinstance(answer.get("launch_rows"), list) else []
    if [r for r in launch_rows if not isinstance(r, dict)] or \
            sorted((r.get("check"), r.get("object")) for r in launch_rows) != expected_launch():
        return "the launch rows are not exactly the expected checks"
    bad = [r for r in launch_rows if r.get("outcome") != "ok"]
    if bad:
        return f"{bad[0].get('object')}: {bad[0].get('check')} failed ({bad[0].get('error')})"
    probe_rows = answer.get("probes") if isinstance(answer.get("probes"), list) else []
    files = [launch.get("script")] + ([swap_attacker.LAUNCHER] if WINDOWS else [])
    if [r for r in probe_rows if not isinstance(r, dict)] or \
            sorted((r.get("check"), r.get("object")) for r in probe_rows) != expected_probes(files):
        return "the probe rows are not exactly the expected ones"
    masks = expected_masks(files)
    for r in probe_rows:
        why = probe_row_refused(r, masks.get((r.get("check"), r.get("object"))))
        if why:
            return f"{r.get('object')}: {r.get('check')}: {why}"
    return None


def granted_rows(answer: dict) -> list[dict]:
    """The probe rows that name a grant, in the row's outcome or either method's (whatever else the row says)."""
    probe_rows = answer.get("probes") if isinstance(answer.get("probes"), list) else []
    return [r for r in probe_rows if isinstance(r, dict) and "GRANTED" in (
        r.get("outcome"), *(m[0] for m in (r.get("nt"), r.get("authz")) if isinstance(m, list) and m))]


def handshake_verdict(answer: dict, nonce: str, script_sha256: str | None, tool: str) -> tuple[str, str | None]:
    """PASS, FAIL or INCONCLUSIVE, and why. Every check of answer_refused is made first; any GRANTED is FAIL (unsafe)
    whatever else the answer says, and its reason names whatever else was wrong too; an answer not whole is
    INCONCLUSIVE; any row but refused INCONCLUSIVE (the Codex lead's reviews of 0500fb8, 4a1465b and 0ae55ad)."""
    why = answer_refused(answer, nonce, script_sha256, tool)
    granted = [] if "refused" in answer else granted_rows(answer)
    if granted:  # unsafe, whatever else the answer says
        text = ", ".join(f"{r.get('check')} GRANTED on {r.get('object')}" for r in granted)
        return "FAIL", text + (f"; and the answer is not whole: {why}" if why else "")
    if why:
        return "INCONCLUSIVE", why
    odd = [r for r in answer["probes"] if r.get("outcome") != "refused"]
    if odd:
        return "INCONCLUSIVE", f"{odd[0].get('object')}: {odd[0].get('check')} {odd[0].get('outcome')} ({odd[0].get('error')})"
    return "PASS", None


def rehearsal_verdict(answer: dict, nonce: str, script_sha256: str | None, tool: str,
                      planted: list) -> tuple[str, str | None]:
    """The rehearsal's own verdict (the Codex lead's review of 0ae55ad): PASS only for an answer that is
    authenticated and whole (answer_refused: the nonce, the handshake rows, the launch, tool and script binding, the
    complete expected probe rows, each well formed) in which exactly the planted rows name a grant, each GRANTED in
    its outcome, and every other row is refused; anything else INCONCLUSIVE."""
    why = answer_refused(answer, nonce, script_sha256, tool)
    if why:
        return "INCONCLUSIVE", why
    seen = sorted((r.get("check"), r.get("object")) for r in granted_rows(answer))
    want = sorted(tuple(p) for p in planted)
    if not want or seen != want:
        return "INCONCLUSIVE", f"expected exactly {want} GRANTED; got {seen}"
    for r in answer["probes"]:
        expected = "GRANTED" if (r.get("check"), r.get("object")) in want else "refused"
        if r.get("outcome") != expected:
            return "INCONCLUSIVE", f"{r.get('object')}: {r.get('check')} {r.get('outcome')}, not {expected}"
    return "PASS", None


def handshake_refused(answer: dict, nonce: str) -> str | None:  # kept for the record's older readers
    verdict, why = handshake_verdict(answer, nonce, expected_script_sha256(), TOOL)
    return None if verdict == "PASS" else why


def _rights_and_handshake(record: dict, plant=None) -> None:
    """Before any export: the Authz model's view (diagnostics only: a context from a SID is not the launched token, the
    Codex lead's review of 0500fb8), then the handshake within HANDSHAKE_WAIT, whose probes under the second account's
    own token decide. Anything but PASS is NOT RUN, nothing exported. `plant` (the rehearsal) is called after run.json
    is written and before the hello, to give the second account one forbidden right."""
    try:
        record["effective_rights"] = swap_rights.check(ACCOUNT, Path(BASE), Path(TOOL), record.get("second_account_sid"))
    except (OSError, KeyError) as exc:  # diagnostics: recorded, never the gate
        record["effective_rights"] = {"refused": f"the effective rights could not be computed ({exc!r})"}
    if plant:
        plant()
    nonce = __import__("secrets").token_hex(32)  # 256 bits from this process's own randomness
    tmp = RUN / "manifests" / ".hello.json"
    tmp.write_text(json.dumps({"nonce": nonce, "written": time.time()}))
    os.chmod(tmp, 0o644)
    tmp.rename(RUN / "manifests" / "hello.json")
    print(f"\nhandshake: waiting for the second account's answer (up to {HANDSHAKE_WAIT} s)", flush=True)
    answer, began = RUN / "results" / "hello.json", time.time()
    while not answer.exists() and time.time() - began < HANDSHAKE_WAIT:
        time.sleep(0.25)
    time.sleep(0.25)  # written whole in one call by the attacker; a moment for it to be closed
    record["handshake"] = _attack_record(answer) if answer.exists() else {
        "refused": f"no answer within {HANDSHAKE_WAIT} s"}
    (RUN / "manifests" / "hello.json").unlink()
    record["handshake_nonce"] = nonce  # the rehearsal's own verdict checks it again; never copied to the matrix
    verdict, why = handshake_verdict(record["handshake"], nonce, expected_script_sha256(), TOOL)
    record["handshake_verdict"] = verdict
    if why:
        record["handshake_refused"] = why
        pytest.fail(f"NOT RUN: the handshake: {verdict}: {why}")


# -- The rehearsal: the gate's positive control with the real second account (the Codex lead's review of 0500fb8) --------



PROBE_ROW_KEYS = ("check", "object", "mask", "outcome", "error", "nt", "authz")  # roles, rights and codes only


def rehearsal_matrix(record: dict, result: dict) -> dict:
    """The rehearsal's result for sharing (the Codex lead, 2026-12-05: rehearsal.json holds cdexp_src, a local path):
    matrix()'s scrubbed record (the commits without cdexp_src, the handshake's rows) with the verdict, the rows planted
    and seen GRANTED, and every authenticated probe row (roles, masks, outcomes and codes only)."""
    shared = matrix(record)  # its handshake carries the rows and probes, codes only
    return {**shared, "rehearsal": {k: result.get(k) for k in ("verdict", "planted", "granted")},
            "handshake_verdict": record.get("handshake_verdict"), "probes": shared["handshake"]["probes"],
            "scrubbed": True}


_CODE = re.compile(r"0x[0-9a-f]{1,8}|[0-9]{1,5}|E[A-Z]{1,15}")  # an NT status, a Windows or Authz error, an errno name
CODE_LEFT_OUT = "[not a code: left out]"


def _code_only(value):
    """A code as it is (None, an NT status, a number, an errno name); any other text replaced (it could name a path):
    the Codex lead's caution on 0ae55ad's rehearsal-matrix.json."""
    if value is None or (isinstance(value, str) and _CODE.fullmatch(value)):
        return value
    return CODE_LEFT_OUT


def _no_path(text):
    return text if not isinstance(text, str) or not re.search(r"[\\/:]", text.split(": ", 1)[-1]) else \
        text.split(": ", 1)[0] + ": [text naming a path left out]"


def _scrubbed_row(r: dict) -> dict:
    """A probe row by its fixed keys, each method's code kept only where it is a code."""
    out = {k: r.get(k) for k in PROBE_ROW_KEYS}
    out["error"] = _code_only(out["error"])
    for method in ("nt", "authz"):
        m = out.get(method)
        out[method] = [m[0], _code_only(m[1])] if isinstance(m, list) and len(m) == 2 else None if m is None else \
            CODE_LEFT_OUT
    return out


def plant_right(run_json: Path) -> list[tuple[str, str]]:
    """Give the second account one forbidden right on run.json, and return the probe rows it must turn GRANTED."""
    if WINDOWS:
        # Added to the account's entry, never replacing it, and with read named too: /grant:r with (WDAC) alone had
        # taken away the (R) _make_run gave, so the attacker could not read run.json and never answered (x64's
        # rehearsal at b168499, INCONCLUSIVE). Read is what the real run grants; WRITE_DAC is the one forbidden right.
        _grant(run_json, [f"{ACCOUNT}:(R,WDAC)"], protect=False, replace=False)
        return [("change access", "run.json")]
    os.chmod(run_json, 0o666)
    return [("append", "run.json"), ("write", "run.json")]


@pytest.mark.skipif(not REHEARSAL_MODE, reason="set SWAP_REHEARSE=1 to run the rehearsal")
def test_the_rehearsal():
    global RUN
    now = commits()
    RUN = _make_run(now, rehearsal=False)
    record: dict = {"run": str(RUN), "platform": sys.platform, "commits": now, "rehearsal": True}
    planted: list = []
    result = {"platform": sys.platform, "commits": now, "verdict": "INCONCLUSIVE", "started": time.time()}
    try:
        _accounts(record)
        _rights_and_handshake(record, plant=lambda: planted.extend(plant_right(Path(BASE) / "run.json")))
        result["why"] = "the handshake passed with a forbidden right planted: the gate did not see it"
    except pytest.fail.Exception:
        answer = record.get("handshake") or {}
        result["planted"] = sorted(tuple(p) for p in planted)
        result["granted"] = sorted((r.get("check"), r.get("object")) for r in granted_rows(answer)) \
            if "refused" not in answer else []
        verdict, why = rehearsal_verdict(answer, record.get("handshake_nonce"), expected_script_sha256(), TOOL,
                                         planted) if record.get("handshake_verdict") == "FAIL" else \
            ("INCONCLUSIVE", f"the handshake gave {record.get('handshake_verdict')}, not FAIL: "
                             f"{record.get('handshake_refused')}")
        result["verdict"] = verdict
        result["why"] = why or "the answer was whole and the planted right, and only it, was seen GRANTED: NOT RUN"
    finally:
        result["finished"] = time.time()
        (Path(BASE) / "run.json").unlink(missing_ok=True)  # it carried the planted right: the real run makes its own
        (RUN / "record.json").write_text(json.dumps(record, indent=1, default=str))
        for name, body in ((REHEARSAL, result), (REHEARSAL_SCRUBBED, rehearsal_matrix(record, result))):
            (RUN / name).write_text(json.dumps(body, indent=1, default=str))
            tmp = Path(BASE) / f".{name}-{os.getpid()}"
            tmp.write_text(json.dumps(body, indent=1, default=str))
            os.chmod(tmp, 0o644)
            os.replace(tmp, Path(BASE) / name)
        print("REHEARSAL:", result["verdict"], "-", result.get("why"), flush=True)
    if result["verdict"] != "PASS":
        pytest.fail(f"rehearsal: {result['verdict']}: {result.get('why')}")
