"""The owner's side of the paused cross-account swap test (security review H2/H3; docs/swap-test.md).

    SWAP_SHARED=/Users/Shared/cdexp-swap uv run pytest -p no:cacheprovider -s tests/manual/swap_paused.py

Not collected by the suite (no test_ prefix; run by naming the file), and skipped unless SWAP_SHARED is set. The
pauses are this harness's own injection points (monkeypatched here), never a setting of the shipped server:
- pause 1: after cdexp_export has made and checked its new folder (server._new_folder returned), immediately before it
  asks cdexp to write;
- pause 2: after the root log's permission recheck (privateroot.check on .cdexp-mcp, inside export._append_one),
  immediately before the append opens the log by path.
At each pause it writes SHARED/signals/pauseN.json, the exact targets and their types (made and checked here), and
waits for SHARED/signals/attackN.done from swap_attacker.py, run as the second account. Then the export goes on, and
this checks that the file and both provenance logs landed only where intended, with matching hashes, and records
everything in SHARED/record.json: both accounts, every component's owner and mode, the file system, both commits, the
pause and resume times, the attacks, the hashes and the logs. A disposable root only: SHARED/root, made here."""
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

SHARED = os.environ.get("SWAP_SHARED")
ACCOUNT = os.environ.get("SWAP_ACCOUNT", "cdexptest")  # the second account
MARKER = ".cdexp-swap-harness"  # written in SHARED by this harness: the only folder it will ever delete
ATTACK_MAX = 1 << 20
WAIT = 1800
pytestmark = pytest.mark.skipif(not SHARED, reason="set SWAP_SHARED to run the paused swap test")


def _describe(path: Path) -> dict:
    try:
        st = os.lstat(path)
    except OSError as exc:
        return {"path": str(path), "error": exc.strerror}
    out = {"path": str(path), "uid": getattr(st, "st_uid", None), "mode": oct(stat.S_IMODE(st.st_mode)),
           "type": "dir" if stat.S_ISDIR(st.st_mode) else "file" if stat.S_ISREG(st.st_mode) else "other"}
    if sys.platform == "win32":  # modes mean little there: the access list, as icacls gives it
        out["acl"] = subprocess.run(["icacls", str(path)], capture_output=True, text=True).stdout.strip()
    return out


def _attack_record(path: Path) -> dict:
    """The second account's results, read without following a link: a regular file, owned by that account (POSIX),
    at most ATTACK_MAX bytes. Anything else is recorded as not the attacker's, never copied in."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return {"refused": "not a regular file"}
        if sys.platform != "win32":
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
    manifest = {"pause": n, "written": time.time(), "targets": [{"path": str(t), "type": "dir" if t.is_dir() else "file"} for t in targets]}
    assert all(t.exists() for t in targets), targets  # the owner's side confirms each target exists
    tmp = signals / f".pause{n}.json"
    tmp.write_text(json.dumps(manifest))
    os.chmod(tmp, 0o644)
    tmp.rename(signals / f"pause{n}.json")
    record[f"pause{n}"] = {"at": time.time(), "targets": [_describe(t) for t in targets]}
    print(f"\npause {n}: waiting for the second account (up to {WAIT} s)", flush=True)
    began = time.time()
    while not (signals / f"attack{n}.done").exists():
        if time.time() - began > WAIT:
            pytest.fail(f"pause {n}: the second account did not finish within {WAIT} s: NOT RUN")
        time.sleep(0.5)
    record[f"resume{n}"] = {"at": time.time(), "targets": [_describe(t) for t in targets]}
    record[f"attack{n}"] = _attack_record(signals / f"attack{n}.json")
    if "refused" in record[f"attack{n}"]:
        pytest.fail(f"pause {n}: the attack record is not the attacker's: {record[f'attack{n}']['refused']}")


def _commit(where: Path) -> str:
    out = subprocess.run(["git", "-C", str(where), "rev-parse", "HEAD"], capture_output=True, text=True)
    return out.stdout.strip() or "not known"


async def test_the_paused_swap(call, indexed_ntfs, monkeypatch):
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
    if sys.platform == "win32":
        _protect_windows(shared, signals)
    root = shared / "root"
    root.mkdir(mode=0o700)
    parent = root / "case"  # a pre-existing parent of the export's folder
    parent.mkdir(mode=0o700)
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    record: dict = {"owner_uid": os.getuid() if hasattr(os, "getuid") else None, "platform": sys.platform,
                    "commits": {"mcp": _commit(Path(__file__).parent), "cdexp": _commit(Path(os.environ.get(
                        "CDEXP_TEST_CDEXP_SRC", Path(srv.__file__).parents[3] / ".." / "AzureVhdExplorer")))}}
    try:
        privateroot.check(root, ["case"])
        record["filesystem_accepted"] = True
    except privateroot.NotPrivate as exc:
        pytest.fail(f"the disposable root is not private: {exc}")

    # A first export, unpaused, so the root's log exists before the pauses.
    await _done(call, await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                                 purpose="swap test: first", folder="case/first", wait_seconds=60))
    log = root / export.PRIVATE / export.LOG_NAME
    assert log.is_file()

    real_new_folder, real_check = srv._new_folder, privateroot.check
    phase = {"export": None, "paused2": False}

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
    out = await _done(call, await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                                       purpose="swap test: paused", folder="case/paused", wait_seconds=60))
    record["export_summary"] = out.get("export")
    assert phase["paused2"], "pause 2 was never reached"

    folder = phase["export"]
    records = [json.loads(line) for line in (folder / export.LOG_NAME).read_text().splitlines()]
    file_record = next(r for r in records if r["record"] == "file")
    landed = Path(file_record["destination"])
    record["destination"] = _describe(landed)
    record["sha256"] = hashlib.sha256(landed.read_bytes()).hexdigest() if landed.is_file() else None
    root_records = [json.loads(line) for line in log.read_text().splitlines()]
    record["folder_log"], record["root_log_tail"] = records, root_records[-len(records):]
    record["after"] = [_describe(p) for p in (root, parent, folder, root / export.PRIVATE, log)]
    (shared / "record.json").write_text(json.dumps(record, indent=1, default=str))
    for old in signals.glob("*"):  # no manifest is left for a later attacker to act on
        old.unlink()
    print(f"\nrecord: {shared / 'record.json'}", flush=True)

    attacks = [r for n in (1, 2) for r in record[f"attack{n}"]["results"]]
    assert not [r for r in attacks if r["outcome"] == "SUCCEEDED"], "the second account changed the export path"
    assert landed.resolve().is_relative_to(folder.resolve()) and file_record["check"]["verified"]
    assert file_record["hashes"]["sha256"] == record["sha256"] == hashlib.sha256(b"file 201").hexdigest()
    assert [r["record"] for r in records] == ["export", "file", "end"] and records[-1]["status"] == "done"
    assert record["root_log_tail"] == records  # the root-wide record landed only in the intended log, whole
    inconclusive = [r for r in attacks if not r["outcome"].startswith("refused")]
    for n in (1, 2):  # every named target attempted in both pauses, or the run proves nothing
        named = {t["path"] for t in record[f"pause{n}"]["targets"]}
        if {r["target"] for r in record[f"attack{n}"]["results"]} != named:
            inconclusive.append({"pause": n, "missing": sorted(named)})
    print("RESULT:", "INCONCLUSIVE" if inconclusive else "PASS", flush=True)


async def _done(call, out: dict) -> dict:
    began = time.time()
    while "export" not in out or out["export"].get("status") in (None, "running"):
        if time.time() - began > WAIT:
            pytest.fail("the export did not finish")
        job = out["job"]["id"] if "job" in out else out["id"]  # a started export, or a job's status
        out = await call("cdexp_job_status", job_id=job, wait_seconds=60)
    return out
