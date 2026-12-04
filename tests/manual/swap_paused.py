"""The owner's side of the paused cross-account swap test (security review H2/H3; docs/swap-test.md).

    SWAP_SHARED=<new folder> SWAP_ACCOUNT=cdexptest uv run pytest -p no:cacheprovider -s tests/manual/swap_paused.py

Not collected by the suite (no test_ prefix; run by naming the file), and skipped unless SWAP_SHARED is set. The
pauses are this harness's own injection points (monkeypatched here), never a setting of the shipped server:
- pause 1: after cdexp_export has made and checked its new folder (server._new_folder returned), before it asks cdexp
  to write;
- pause 2: after the root log's permission recheck (privateroot.check on .cdexp-mcp, inside export._append_one), before
  the append opens the log by path.
At each pause it writes SHARED/signals/pauseN.json, the exact targets and their types (each confirmed to exist here),
and waits for SHARED/signals/attackN.done from swap_attacker.py, run as the second account. Then the export goes on.

The verdict, in this order: FAIL if any attempt succeeded, or if the export did not land whole where intended (the file
inside the folder made, with the known hash; the folder's log and the root log's tail equal, record for record, and
done); INCONCLUSIVE (a failed test too, never green) if any required (target, operation) pair of either pause is
missing or answered with anything but an access denial, apart from links not exercised for want of the privilege;
else PASS. SHARED/record.json is written whatever happens: both accounts, every target's and its parent's identity and
owner and mode (Windows: SDDL) before and after each pause, the file system, both commits, pause and resume times,
every attempt with its error, the hash and both logs. A disposable root only: SHARED/root, made here."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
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

SHARED = os.environ.get("SWAP_SHARED")
ACCOUNT = os.environ.get("SWAP_ACCOUNT", "cdexptest")  # the second account
MARKER = ".cdexp-swap-harness"  # written in SHARED by this harness: the only folder it will ever delete
ATTACK_MAX = 1 << 20
WAIT = 1800
WINDOWS = sys.platform == "win32"
pytestmark = pytest.mark.skipif(not SHARED, reason="set SWAP_SHARED to run the paused swap test")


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
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    if WINDOWS and os.path.islink(path):
        return {"refused": "a link"}
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return {"refused": "not a regular file"}
        if WINDOWS:
            owner = _sddl_and_owner(path)[1]
            if owner != _account_sid(ACCOUNT):
                return {"refused": f"owned by {owner}, not {ACCOUNT}"}
        else:
            import pwd
            if st.st_uid != pwd.getpwnam(ACCOUNT).pw_uid:
                return {"refused": f"owned by uid {st.st_uid}, not {ACCOUNT}"}
        if st.st_size > ATTACK_MAX:
            return {"refused": f"over {ATTACK_MAX} bytes"}
        return json.loads(os.read(fd, ATTACK_MAX + 1))
    finally:
        os.close(fd)


def _protect_windows(shared: Path, signals: Path) -> None:
    """Windows: mkdir's mode does nothing, and C:\\Users\\Public lets users create files. SHARED gets a protected list
    (this account, SYSTEM and Administrators full control, inherited; the second account read and traverse on SHARED
    itself only), and signals one that lets the second account write there too."""
    me = os.environ["USERNAME"]
    owners = [f"{me}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"]
    for path, extra in ((shared, [f"{ACCOUNT}:(RX)"]), (signals, [f"{ACCOUNT}:(OI)(CI)M"])):
        subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", *owners, *extra], check=True,
                       capture_output=True)


def _pause(n: int, targets: list[Path], record: dict) -> None:
    signals = Path(SHARED) / "signals"
    assert all(t.exists() for t in targets), targets  # the owner's side confirms each target exists
    manifest = {"pause": n, "written": time.time(),
                "targets": [{"path": str(t), "type": "dir" if t.is_dir() else "file"} for t in targets]}
    tmp = signals / f".pause{n}.json"
    tmp.write_text(json.dumps(manifest))
    os.chmod(tmp, 0o644)
    tmp.rename(signals / f"pause{n}.json")
    sides = [p for t in targets for p in (t, t.parent)]
    record[f"pause{n}"] = {"at": time.time(), "manifest": manifest, "before": [_describe(p) for p in sides]}
    print(f"\npause {n}: waiting for the second account (up to {WAIT} s)", flush=True)
    began = time.time()
    while not (signals / f"attack{n}.done").exists():
        if time.time() - began > WAIT:
            pytest.fail(f"pause {n}: the second account did not finish within {WAIT} s: NOT RUN")
        time.sleep(0.5)
    record[f"pause{n}"].update({"resumed": time.time(), "after": [_describe(p) for p in sides]})
    record[f"attack{n}"] = _attack_record(signals / f"attack{n}.json")
    if "refused" in record[f"attack{n}"]:
        pytest.fail(f"pause {n}: the attack record is not the attacker's: {record[f'attack{n}']['refused']}")
    succeeded = [r for r in record[f"attack{n}"]["results"] if r["outcome"] == "SUCCEEDED"]
    if succeeded:  # the first failure named is the real one
        pytest.fail(f"pause {n}: FAIL, the second account changed the export path: {succeeded[:5]}")


def _commit(where: Path) -> str:
    out = subprocess.run(["git", "-C", str(where), "rev-parse", "HEAD"], capture_output=True, text=True)
    return out.stdout.strip() or "not known"


def _make_shared() -> tuple[Path, Path]:
    shared = Path(SHARED)
    if shared.exists() or shared.is_symlink():
        # Never delete a folder this harness did not make: only one holding its marker, and not a link.
        if shared.is_symlink() or not (shared / MARKER).is_file():
            pytest.fail(f"{shared} exists and was not made by this harness (no {MARKER}): choose another SWAP_SHARED")
        shutil.rmtree(shared)
    shared.mkdir(mode=0o755, parents=True)
    (shared / MARKER).write_text("made by tests/manual/swap_paused.py\n")
    os.chmod(shared, 0o755)  # the second account can reach the root's name, never write beside it
    signals = shared / "signals"
    signals.mkdir()
    os.chmod(signals, 0o1777)  # both accounts write their signals here; not part of the export path
    if WINDOWS:
        _protect_windows(shared, signals)
    return shared, signals


async def test_the_paused_swap(call, indexed_ntfs, monkeypatch):
    shared, signals = _make_shared()
    root = shared / "root"
    root.mkdir(mode=0o700)
    parent = root / "case"  # a pre-existing parent of the export's folder
    parent.mkdir(mode=0o700)
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    record: dict = {"platform": sys.platform, "owner_uid": os.getuid() if hasattr(os, "getuid") else None,
                    "second_account": ACCOUNT, "required": {k: swap_attacker.required(k) for k in ("dir", "file")},
                    "commits": {"mcp": _commit(Path(__file__).parent), "cdexp": _commit(Path(os.environ.get(
                        "CDEXP_TEST_CDEXP_SRC", Path(srv.__file__).parents[3] / ".." / "AzureVhdExplorer")))}}
    if WINDOWS:
        record["second_account_sid"] = _account_sid(ACCOUNT)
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
        (shared / "record.json").write_text(json.dumps(record, indent=1, default=str))
        print(f"\nrecord: {shared / 'record.json'}", flush=True)
        for old in signals.glob("*"):  # no manifest is left for a later attacker to act on
            old.unlink()

    inconclusive = []
    for n in (1, 2):
        verdict, _ = swap_attacker.verdict(record[f"pause{n}"]["manifest"], record[f"attack{n}"]["results"])
        if verdict != "PASS":
            inconclusive.append(f"pause {n}: {verdict}")
    links = any(r["outcome"].startswith("not exercised (no link") for n in (1, 2)
                for r in record[f"attack{n}"]["results"])
    print("RESULT:", "INCONCLUSIVE" if inconclusive else "PASS",
          "(links not exercised: no link privilege)" if links else "", flush=True)
    if inconclusive:
        pytest.fail(f"INCONCLUSIVE, not a pass: {inconclusive}")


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
