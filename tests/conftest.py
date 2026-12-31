"""A real `cdexp gui` over cdexp's own test images, with its config and cache in a temporary folder.

The user's saved disks, keys and caches are never touched: CDEXP_CONFIG and CDEXP_CACHE point cdexp
elsewhere, as cdexp's own GUI sweep (tests/gui/sweep.py) does.
"""

from __future__ import annotations

import gzip
import http.server
import io
import json
import re
import os
import plistlib
import shutil
import tempfile
import struct
import subprocess
import sys
import tarfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import quote

import pytest
from mcp import Client

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.process import CdexpServer

# The tests' own web servers let 128 connections wait, not Python's 5: on a busy Mac the next one was reset, and a test of
# cdexp's that counts requests failed by one (its session's finding, 2026-12-26; its commit 37b35958).
http.server.ThreadingHTTPServer.request_queue_size = 128

# Which cdexp the tests run against (backlog item 61). By default cdexp's live working tree and its editable venv, as
# CLAUDE.md's Upstream section says. CDEXP_TEST_CDEXP_SRC names another checkout instead (a git worktree at a pushed
# commit, so a half-made edit in the live tree cannot fail a run): its source is what the tests read (fixtures,
# hivewriter.py, the ast and text checks of cdexp's code), and its cdexp is CDEXP_MCP_CDEXP, else SRC/.venv/bin/cdexp.
# CDEXP_TEST_CDEXP_PYTHON is the Python that runs cdexp's own test helpers (default: the one beside cdexp).
_PIN_SRC = os.environ.get("CDEXP_TEST_CDEXP_SRC") or None
CDEXP = Path(os.environ.get("CDEXP_MCP_CDEXP")
             or (Path(_PIN_SRC) / ".venv" / "bin" / "cdexp" if _PIN_SRC else "~/AzureVhdExplorer/.venv/bin/cdexp")
             ).expanduser()
CDEXP_SRC = Path(_PIN_SRC).expanduser() if _PIN_SRC else CDEXP.parents[2]
CDEXP_PYTHON = Path(os.environ.get("CDEXP_TEST_CDEXP_PYTHON")
                    or CDEXP.parent / ("python.exe" if sys.platform == "win32" else "python")).expanduser()
FIXTURES = Path(os.environ.get("CDEXP_FIXTURES", CDEXP_SRC / "tests" / "fixtures")).expanduser()



def cdexp_ops_files() -> list[Path]:
    """cdexp's ops.py and, from cdexp 09433c7a, the cdexp/analyses/ modules its run_* functions moved to (ops
    re-exports every name): the files a test reading cdexp's analysis code by text or ast reads."""
    ops = CDEXP_SRC / "cdexp" / "ops.py"
    return [ops, *sorted((CDEXP_SRC / "cdexp" / "analyses").glob("*.py"))]


def cdexp_ops_text() -> str:
    return "\n".join(f.read_text(encoding="utf-8") for f in cdexp_ops_files())


def cdexp_ops_tree():
    """One module holding every statement of cdexp_ops_files(), for ast.walk (each file parsed apart: a
    `from __future__` line is only legal at its own file's top)."""
    import ast
    return ast.Module(body=[n for f in cdexp_ops_files() for n in ast.parse(f.read_text(encoding="utf-8")).body],
                      type_ignores=[])

if not CDEXP.is_file() or not FIXTURES.is_dir():
    pytest.skip(f"needs cdexp ({CDEXP}) and its test fixtures ({FIXTURES}); set CDEXP_MCP_CDEXP and "
                "CDEXP_FIXTURES", allow_module_level=True)


def _imported_from(python: Path) -> Path | None:
    """Where `python -I` imports cdexp from (the folder holding the cdexp package), or None."""
    try:
        out = subprocess.run([str(python), "-I", "-c", "import cdexp, os; print(os.path.dirname(cdexp.__file__))"],
                             capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return Path(out.stdout.strip()).resolve().parent if out.returncode == 0 and out.stdout.strip() else None


def _pin_mismatch(src: Path, imported: Path | None) -> str | None:
    """Why a pinned run would not test the pin: its Python imports cdexp from elsewhere (or not at all)."""
    if imported is None:
        return f"CDEXP_TEST_CDEXP_SRC is set, but {CDEXP_PYTHON} cannot import cdexp"
    if imported != src.resolve():
        return f"CDEXP_TEST_CDEXP_SRC is {src}, but {CDEXP_PYTHON} imports cdexp from {imported}"
    return None


if _PIN_SRC:
    # A pin that silently ran the live tree would prove nothing: refuse the whole run instead.
    _why = _pin_mismatch(CDEXP_SRC, _imported_from(CDEXP_PYTHON))
    if _why:
        pytest.exit(_why)  # raised while conftest loads: pytest ends with exit code 4 (a usage error)


def _zip(members: dict[str, tuple[bytes, int]]) -> bytes:
    """A ZIP of {name: (data, compression)}, every member dated 2012-06-06 19:04:50 (local, as ZIP has it)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, (data, compression) in members.items():
            info = zipfile.ZipInfo(name, (2012, 6, 6, 19, 4, 50))
            info.compress_type = compression
            archive.writestr(info, data)
    return out.getvalue()


# The disguised disk's /photos/album.zip, for zipscan: one member stored, one deflated.
ZIP_BYTES = _zip({"readme.txt": (b"an album of holiday photos\n", zipfile.ZIP_STORED),
                  "list.txt": (b"beach.jpg\n" * 40, zipfile.ZIP_DEFLATED)})

HIVE_SCRIPT = """
import sys
sys.path.insert(0, sys.argv[2])
import hivewriter as hw
root = hw.Key("CMI-CreateHive{2A7FB991-7BBE-4F9D-B91E-7CB51D4737F5}")
root.key("Select").value("Current", hw.REG_DWORD, 1).value("Default", hw.REG_DWORD, 1)
controlset = root.key("ControlSet001")
tz = controlset.key("Control").key("TimeZoneInformation", 127374096027494704)
# Subkeys with values, as an Uninstall key's programs are: for cdexp_registry's subkey_values.
programs = controlset.key("Programs")
alpha = programs.key("Alpha").value("DisplayName", hw.REG_SZ, "Alpha Tool").value("DisplayVersion", hw.REG_SZ, "1.2")
alpha.value("InstallDate", hw.REG_DWORD, 1092955707).value("Publisher", hw.REG_SZ, "Alpha Inc")
programs.key("Beta").value("displayname", hw.REG_SZ, "Beta Tool").value("Flags", hw.REG_DWORD, 0xFFFFFFC4)
programs.key("Empty")
# Java's preferences write an upper-case letter as "/" and the letter: a key name holding "/", for segments.
prefs = controlset.key("Prefs")
prefs.key("/I/P/Scan").value("Last", hw.REG_SZ, "scan-1")
prefs.key("Plain").value("Last", hw.REG_SZ, "plain-1")
for name, (kind, data) in {"Bias": (hw.REG_DWORD, 360), "StandardName": (hw.REG_SZ, "Central Standard Time"),
        "StandardBias": (hw.REG_DWORD, 0), "DaylightName": (hw.REG_SZ, "Central Daylight Time"),
        "DaylightBias": (hw.REG_DWORD, -60), "ActiveTimeBias": (hw.REG_DWORD, 300),
        "StandardStart": (hw.REG_BINARY, bytes.fromhex("00000a00050002000000000000000000"))}.items():
    tz.value(name, kind, data)
open(sys.argv[1], "wb").write(hw.hive(root))
"""


def _hive_archive(dest: Path) -> Path | None:
    """A tar holding /Windows/System32/config/SYSTEM, a hive with the Hacking Case laptop's time zone values,
    written by cdexp's own test helper with cdexp's Python (this project never imports cdexp)."""
    helper = FIXTURES.parent / "hivewriter.py"
    if not helper.is_file():
        return None
    config = dest / "tree" / "Windows" / "System32" / "config"
    config.mkdir(parents=True)
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", HIVE_SCRIPT, str(config / "SYSTEM"), str(helper.parent)],
                   check=True, capture_output=True)
    archive = dest / "winreg.tar"
    with tarfile.open(archive, "w") as tar:
        tar.add(dest / "tree" / "Windows", arcname="Windows")
    return archive


WINSYS_SCRIPT = """
import sys
sys.path.insert(0, sys.argv[2])
import test_winsys as tw
system, software = tw._system_and_software()
for name, data in {"SAM": tw._sam(), "SYSTEM": system, "SOFTWARE": software}.items():
    open(sys.argv[1] + "/" + name, "wb").write(data)
"""


def _winsys_archive(dest: Path) -> Path | None:
    """A tar holding a SAM, SYSTEM and SOFTWARE hive built by cdexp's own tests/test_winsys.py (the Hacking
    Case's accounts; a Windows 10 laptop's adapters and remembered network), with cdexp's Python."""
    if not (FIXTURES.parent / "test_winsys.py").is_file():
        return None
    config = dest / "winsys" / "Windows" / "System32" / "config"
    config.mkdir(parents=True)
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", WINSYS_SCRIPT, str(config), str(FIXTURES.parent)],
                   check=True, capture_output=True)
    logs = dest / "winsys" / "Windows" / "System32" / "winevt" / "Logs"
    logs.mkdir(parents=True)
    if (FIXTURES / "evtx-dissect-testlogx.evtx").is_file():  # cdexp's own EVTX fixture, for the evtx analysis
        shutil.copy(FIXTURES / "evtx-dissect-testlogx.evtx", logs / "Test.evtx")
    archive = dest / "winsys.tar"
    with tarfile.open(archive, "w") as tar:
        tar.add(dest / "winsys" / "Windows", arcname="Windows")
    return archive


ARTIFACTS_SCRIPT = """
import os, sys
sys.path.insert(0, sys.argv[2])
import hivewriter as hw, test_browsers as tb, test_execution as te, test_exif as tx, test_linux as tl
import test_shortcuts as ts
out = sys.argv[1]
recent = "Users/x/AppData/Roaming/Microsoft/Windows/Recent"
files = {
    recent + "/secret.docx.lnk": ts.make_lnk(),
    recent + "/AutomaticDestinations/5d696d521de238c3.automaticDestinations-ms":
        ts.make_cfb({"1": ts.make_lnk(), "DestList": ts.destlist(3, [(1, "C:\\\\a.txt", ts.FT_CREATED)])}),
    "Users/x/NTUSER.DAT": ts._bag_hive(),
    "Users/borch/NTUSER.DAT": te._ntuser(),
    "Windows/Prefetch/NC.EXE-1A2B3C4D.pf": te._scca(17),
    "Windows/System32/config/SYSTEM": te._system(te._win10_cache(["C:\\\\tools\\\\nc.exe"])),
    "Windows/AppCompat/Programs/Amcache.hve": te._amcache(),
    "DCIM/IMG_0001.JPG": tx.PHOTO,
    "etc/passwd": b"root:x:0:0:root:/root:/bin/bash\\nalice:x:1000:1000::/home/alice:/bin/bash\\n",
    "var/log/wtmp": tl._utmp(7, "alice", "pts/0", "203.0.113.9", sec=1_600_000_000, addr=bytes([203, 0, 113, 9])),
}
for name, data in files.items():
    os.makedirs(os.path.dirname(os.path.join(out, name)), exist_ok=True)
    open(os.path.join(out, name), "wb").write(data)
chrome = os.path.join(out, "Users/alice/AppData/Local/Google/Chrome/User Data/Default")
os.makedirs(chrome)
tb.make_chrome(os.path.join(chrome, "History"))
"""


def _artifacts_archive(dest: Path) -> Path | None:
    """A tar of Windows and Linux artifacts built by cdexp's own tests (test_shortcuts, test_execution, test_exif,
    test_browsers, test_linux), with cdexp's Python: a shortcut, a jump list, shellbags, UserAssist, Shimcache,
    Amcache, a prefetch file, a photo with GPS, Chrome history and a wtmp record."""
    needed = ("test_shortcuts.py", "test_execution.py", "test_exif.py", "test_browsers.py", "test_linux.py",
              "hivewriter.py")
    if not all((FIXTURES.parent / name).is_file() for name in needed):
        return None
    tree = dest / "artifacts"
    tree.mkdir()
    subprocess.run([str(CDEXP_PYTHON), "-I", "-c", ARTIFACTS_SCRIPT, str(tree), str(FIXTURES.parent)],
                   check=True, capture_output=True)
    archive = dest / "artifacts.tar"
    with tarfile.open(archive, "w") as tar:
        for top in sorted(tree.iterdir()):
            tar.add(top, arcname=top.name)
    return archive


def _gunzip(name: str, dest: Path) -> Path:
    out = dest / name.removesuffix(".gz")
    with gzip.open(FIXTURES / name) as src, out.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    return out



def _archive(path: Path, members: dict) -> Path:
    """A tar of {name: (bytes, mtime)} files and {name: (str, mtime)} symbolic links to str."""
    with tarfile.open(path, "w") as tar:
        for name, (data, mtime) in members.items():
            info = tarfile.TarInfo(name)
            info.mtime = mtime
            if isinstance(data, str):
                info.type, info.linkname = tarfile.SYMTYPE, data
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return path


def cdexp_wrapper(folder: Path, script: str) -> str:
    """A command in folder that runs script (it ends in cli.main()) with cdexp's own Python, for a cdexp changed in one
    place: a #! script, or on Windows a .cmd, since CreateProcess runs no #! script."""
    if sys.platform == "win32":
        (folder / "wrapped.py").write_text(script, encoding="utf-8")
        wrapper = folder / "cdexp.cmd"
        run = f'"{CDEXP_PYTHON}" -I "{folder / "wrapped.py"}"'.replace("%", "%%")
        wrapper.write_text(f"@{run} %*\n", encoding="utf-8")
    else:
        wrapper = folder / "cdexp"
        wrapper.write_text(f"#!{CDEXP_PYTHON.absolute()} -I\n{script}", encoding="utf-8")
        wrapper.chmod(0o700)
    return str(wrapper)


@pytest.fixture(scope="session", autouse=True)
def _job_numbers_folder(tmp_path_factory):
    """The servers that the tests start reserve their job numbers here, not in this account's own record."""
    os.environ["CDEXP_MCP_STATE_DIR"] = str(tmp_path_factory.mktemp("job-numbers"))


@pytest.fixture(scope="session")
def cdexp_env(tmp_path_factory) -> dict[str, str]:
    work = tmp_path_factory.mktemp("cdexp")
    env = {**os.environ, "CDEXP_CONFIG": str(work / "config"), "CDEXP_CACHE": str(work / "cache")}
    ntfs = _gunzip("ntfs-slack.img.gz", work)
    # "chain" and "http" are saved names that are also source prefixes cdexp understands: the check on
    # check-times `also` once let "chain:/unsaved/file:0" through on the strength of them.
    images = {"ntfs": ntfs, "floppy": _gunzip("floppy-1440.img.gz", work), "chain": ntfs, "http": ntfs,
              "meta": _gunzip("ntfs-meta.img.gz", work), "exfat": _gunzip("exfat.img.gz", work)}
    hive = _hive_archive(work)
    if hive:
        images["winreg"] = hive
    winsys = _winsys_archive(work)
    if winsys:
        images["winsys"] = winsys
    artifacts = _artifacts_archive(work)
    if artifacts:
        images["artifacts"] = artifacts
    if (FIXTURES / "linux-ext4.img.gz").is_file():  # ext4 with /etc/passwd and group: accounts and ext owner
        images["linux"] = _gunzip("linux-ext4.img.gz", work)
    if (FIXTURES / "timecheck.vhd.gz").is_file():  # NTFS with a change journal (the ntfs fixture has none)
        images["timecheck"] = _gunzip("timecheck.vhd.gz", work)
    # A case folder holding a disk image as a file, for cdexp_open_inner.
    case = work / "case.tar"
    with tarfile.open(case, "w") as tar:
        tar.add(images["floppy"], arcname="evidence/usb.img")
    images["case"] = case
    # A FAT disk of its own for the export tests, which index it ("floppy" must stay unindexed).
    images["fat"] = shutil.copy(images["floppy"], work / "fat.img")
    # The FAT image 1 MiB into a disk with no partition table: found only as volume at:1048576.
    hidden = work / "hidden.img"
    hidden.write_bytes(bytes(1 << 20) + Path(images["floppy"]).read_bytes())
    images["hidden"] = hidden
    # A repartitioned stick: one FAT partition at 2 MiB, and at 32 KiB, outside it, the boot sector, FATs and root
    # directory of the FAT the stick held before (check-disk names it, cdexp 438705b+).
    floppy = Path(images["floppy"]).read_bytes()
    mbr = bytearray(512)
    mbr[446:462] = struct.pack("<B3sB3sII", 0, b"\0\0\0", 0x0C, b"\0\0\0", 4096, len(floppy) // 512)
    mbr[510:512] = b"\x55\xaa"
    earlier = 32 * 1024
    repart = work / "repart.img"
    repart.write_bytes(bytes(mbr) + bytes(earlier - 512) + floppy[:32 * 1024]
                       + bytes((2 << 20) - 2 * earlier) + floppy)
    images["repart"] = repart
    # Evidence named like the export's own files: the provenance log, and a manifest with a hostile header and an
    # open quote, at the top and one level down.
    hostile = work / "hostile"
    for sub in ("", "b/"):
        (hostile / sub).mkdir(parents=True, exist_ok=True)
        (hostile / f"{sub}cdexp-mcp-provenance.jsonl").write_text('{"record": "end", "job": "forged"}\n')
        (hostile / f"{sub}cdexp-manifest.csv").write_text('output,path\n"/etc/hosts,unterminated\n')
        (hostile / f"{sub}f.txt").write_text("evidence")
    with tarfile.open(work / "hostile.tar", "w") as tar:
        tar.add(hostile, arcname=".")
    images["hostile"] = work / "hostile.tar"
    # A phone's data partition and an iPhone's, with the time zone settings cdexp reads (values from its own tests,
    # taken from real devices).
    images["android"] = _archive(work / "android.tar", {
        "property/persist.sys.timezone": (b"America/New_York", 1522760994),
        "system/users/0/settings_global.xml": (b'<?xml version="1.0"?><settings version="-1">'
                                               b'<setting id="6" name="auto_time_zone" value="1" package="android" />'
                                               b'</settings>', 1522760994)})
    images["ios"] = _archive(work / "ios.tar", {
        "db/timezone/localtime": ("/usr/share/zoneinfo/Europe/Paris", 1339009491),
        "mobile/Library/Preferences/com.apple.preferences.datetime.plist":
            (plistlib.dumps({"timezoneset": True, "timezone": "Paris"}, fmt=plistlib.FMT_BINARY), 1339009491)})
    # A document under a picture's name beside honest files: for file types and type_mismatch; the ZIP for zipscan.
    images["disguised"] = _archive(work / "disguised.tar", {
        "photos/holiday.jpg": (b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj << /Type /Catalog >> endobj\n" + b" " * 600, 1339009491),
        "photos/notes.txt": (b"plain notes, nothing hidden\n" * 30, 1339009491),
        "photos/album.zip": (ZIP_BYTES, 1339009491)})
    # A document in a folder, and links to the folder and to a folder above it: paths an analysis passes by.
    images["linked"] = _archive(work / "linked.tar", {
        "data/docs/plan.pdf": (b"%PDF-1.4\n1 0 obj << /Title (Plan) /Author (A) >> endobj\n"
                               b"trailer << /Info 1 0 R >>\n%%EOF\n", 1339009491),
        "docs": ("data/docs", 1339009491), "short": ("data", 1339009491)})
    for name, image in images.items():
        subprocess.run([str(CDEXP), "add", name, str(image)], env=env, check=True, capture_output=True)
    _shared["disks"] = frozenset(images)
    return env


_shared: dict = {}  # the session's cdexp disks and gui, once a test has asked for them


def _gui(method: str, *segments: str):
    """One request to the session's cdexp gui, outside any test's client."""
    base, token, _ = _shared["server"].connection()
    request = urllib.request.Request(f"{base}/api/{'/'.join(quote(s, safe='') for s in segments)}", method=method,
                                     headers={"X-Cdexp-Token": token})
    # No proxy of this machine's settings: the request carries the gui's token (security review, acf_cdeac814).
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=60) as response:
        return json.load(response)


@pytest.fixture(scope="module", autouse=True)
def _shared_cdexp_as_found():
    """The disks a file's tests saved or opened, and its finished jobs, are taken out of the session's cdexp when the
    file is done: other files' tests list the disks, and mock disks and jobs under names of their own. Through the gui: it goes on answering for a disk that `cdexp remove` took out of the config."""
    yield
    if "server" not in _shared:
        return
    for name in [d["name"] for d in _gui("GET", "disks") if d["name"] not in _shared["disks"]]:
        try:
            _gui("DELETE", "disks", name)
        except urllib.error.HTTPError as exc:
            if exc.code != 404:  # an image opened from one just removed is closed with it
                raise
    _gui("DELETE", "jobs")
    # A test that stops the gui makes the next start its second: "1-9" in a later file's mocks is then an older gui's job.
    _shared["server"].generation = 1


@pytest.fixture(scope="session")
def expected() -> dict:
    return json.loads((FIXTURES / "ntfs-slack.json").read_text())



def posix_shell_only() -> None:
    """Skip a test that runs a POSIX shell script (the eval harness, a stub) where there is no `sh` on PATH. A probe, not a
    platform test: Windows with Git's sh runs them. A script written for one needs newline="\n", or its #! line ends
    in a carriage return there."""
    if not shutil.which("sh"):
        pytest.skip("runs a POSIX shell script: no sh on PATH")

@pytest.fixture(scope="session")
def expected_meta() -> dict:
    return json.loads((FIXTURES / "ntfs-meta.json").read_text())


class _OwnedBySession:
    """Stands in for the process the MCP server's lifespan stops on disconnect: every tool call connects
    its own client (pytest-asyncio tears an async fixture down in another task, which anyio refuses), and
    all of them share the one cdexp gui the session fixture below owns."""

    def stop(self) -> None:
        pass


# The server's own memory: its private containers that are empty when it is imported. Left out: the tasks and the counts
# of calls under way, which a task or call that outlives its test takes itself out of.
MEMORY = sorted(name for name, value in vars(srv).items()
                if name.startswith("_") and not name.startswith("__") and type(value) in (dict, list, set) and not value
                and name not in {"_exports", "_carves", "_index_followers", "_in_flight", "_reading"})


@pytest.fixture(autouse=True)
def _per_test_memory(monkeypatch):
    """What the server remembers per job or volume (round 26: burn_note whole once per job; the volume checks behind
    next_calls) starts empty in each test, since tests reuse job IDs and mocked volumes."""
    srv.client.ask_info_again()  # its held GET info: a mocked request's answer is not the next test's
    # Every such container of the server's, those named below and those added since: which file ran first decided some
    # tests while _runs, _job_options and others were kept (a mocked job "1-9" and a real one).
    for name in MEMORY:
        monkeypatch.setattr(srv, name, type(getattr(srv, name))())
    monkeypatch.setattr(srv, "_saved_sources", None)
    monkeypatch.setattr(srv, "_sources_unread", "", raising=False)
    monkeypatch.setattr(srv, "_burn_noted", {})
    monkeypatch.setattr(srv, "_has_cache", {})
    monkeypatch.setattr(srv, "_job_wanted", {})
    monkeypatch.setattr(srv, "_inner_children", {})
    monkeypatch.setattr(srv, "_secret_children", {})
    # Decided once per cdexp process: a test that mocks features must not decide it for the tests after it.
    monkeypatch.setattr(srv, "_server_filters", {})
    monkeypatch.setattr(srv, "_parent_names", set())
    monkeypatch.setattr(srv, "_burn_seen", {})
    monkeypatch.setattr(srv, "_probed_pace", {})
    monkeypatch.setattr(srv, "_lnk_pace", {})  # backlog items 27 and 33: paces kept from finished jobs
    monkeypatch.setattr(srv, "_journal_pace", {})  # round r1218, item 9
    monkeypatch.setattr(srv, "_journal_behind", set())
    monkeypatch.setattr(srv, "_journal_unsure", set())
    monkeypatch.setattr(srv, "_volume_problems", {})
    monkeypatch.setattr(srv, "_volumes_unread", {})
    monkeypatch.setattr(srv, "_list_unread", {})
    monkeypatch.setattr(srv, "_names_lost", {})
    monkeypatch.setattr(srv, "_images_cut", {})
    monkeypatch.setattr(srv, "_images_looked", set())
    monkeypatch.setattr(srv, "_journal_looked", set())
    monkeypatch.setattr(srv, "_replayed_views", {})
    monkeypatch.setattr(srv, "_nonzero_pace", {})
    monkeypatch.setattr(srv, "_mft_pace", {})
    monkeypatch.setattr(srv, "_paces_seen", set())
    monkeypatch.setattr(srv, "_raw_messages", {})
    monkeypatch.setattr(srv, "_lnk_wide_default", [])  # cdexp f837fded seen (round r1203 asks)  # the raw message _time_left parses (backlog item 72)
    monkeypatch.setattr(srv, "_phases", {})  # backlog item 71: the stretches of progress followed per job  # round r1113, item 1: paces kept from a results page
    # Round 36: which jobs' rows were read or given in rows_here, and the row counts behind the new flags.
    monkeypatch.setattr(srv, "_results_read", {})
    monkeypatch.setattr(srv, "_where_empty", {})  # round r1218, item 12
    monkeypatch.setattr(srv, "_typed_given", {})  # round r1224, item 4
    monkeypatch.setattr(srv, "_rows_here_given", {})
    monkeypatch.setattr(srv, "_rows_here_picked", {})
    monkeypatch.setattr(srv, "_drive_later_cache", {})
    monkeypatch.setattr(srv, "_row_counts_cache", {})
    monkeypatch.setattr(srv, "_tool_flags", {})  # round 37: the flags of cdexp_accounts and cdexp_match_hashes
    monkeypatch.setattr(srv, "_offers", {})  # round 38: next_calls offered, for cdexp_flagged's offered_not_run
    monkeypatch.setattr(srv, "_job_offers", {})
    monkeypatch.setattr(srv, "_closed_jobs", set())  # hunt 4, item 6
    monkeypatch.setattr(srv, "_flag_failed", {})  # review of c035a91 (D3): jobs whose flag check failed
    # Round r1104: the offsets a where's pages gave, the summary notes given, and the files behind per-file offers.
    monkeypatch.setattr(srv, "_where_matched", {})
    monkeypatch.setattr(srv, "_plain_pages", {})  # round r1110, item 1
    monkeypatch.setattr(srv, "_prefetch_stopped", {})  # round r1110, item 2
    monkeypatch.setattr(srv, "_jobs_started", {})  # RTX, 2026-12-23: the jobs a cdexp gui that exits takes with it
    monkeypatch.setattr(srv, "_index_jobs", {})  # what each index job's messages said
    monkeypatch.setattr(srv, "_prefetch_cleared", set())
    monkeypatch.setattr(srv, "_read_as_next", {})
    monkeypatch.setattr(srv, "_features_seen", None)
    monkeypatch.setattr(srv, "_index_newest", {})
    monkeypatch.setattr(srv, "_disk_seen", {})  # hunt 3, item 5: which image each name stood for
    monkeypatch.setattr(srv, "_incomplete", {})
    monkeypatch.setattr(srv, "_sides_cache", {})
    monkeypatch.setattr(srv, "_notes_given", {})
    monkeypatch.setattr(srv, "_offer_files", {})
    monkeypatch.setattr(srv, "_listed_deleted", {})  # round r1224, item 2
    monkeypatch.setattr(srv, "_typed_documents", {})
    monkeypatch.setattr(srv, "_entry_pages", {})
    monkeypatch.setattr(srv, "_offer_exact", set())

    # Round 31: a search refusal with no pace measured reads the range's first bytes to estimate one. The older tests'
    # in-memory disks read at memory speed, so they keep the estimate they were written for; test_round31 probes.
    async def no_probe(*_args):
        return None

    monkeypatch.setattr(srv, "_probe_pace", no_probe)
    # Complete-lists runs (2026-11-04), item 4: search_files' refusal reads the first files likewise; test_lists1 probes.
    monkeypatch.setattr(srv, "_probe_files", no_probe)
    monkeypatch.setattr(srv, "_files_probed", {})
    monkeypatch.setattr(srv, "_ranges", {})  # backlog item 24: evtx ranges kept per volume
    monkeypatch.setattr(srv, "_ranges_jobs", set())
    monkeypatch.setattr(srv, "_probe_failed", {})  # review of 5c4129e: a probe that gave nothing, kept a while
    # cdexp adoptions (2026-11-13): job overlaps, job spans and the disks seen waiting, kept per job or disk.
    monkeypatch.setattr(srv, "_job_overlaps", {})
    monkeypatch.setattr(srv, "_job_spans", {})
    monkeypatch.setattr(srv, "_waiting_last", {})
    # Backlog item 56: the calls that parsed, the reads each job overlapped and this server's ranges jobs still running.
    monkeypatch.setattr(srv, "_job_read_overlaps", {})
    monkeypatch.setattr(srv, "_job_notes_given", {})  # round r1212, item 1b
    monkeypatch.setattr(srv, "_grep_costly", {})  # round r1215, item 5
    monkeypatch.setattr(srv, "_jumps_given", {})  # round r1215, item 1
    monkeypatch.setattr(srv, "_unpaired_seen", {})  # round r1217, item 7
    monkeypatch.setattr(srv, "_flagged_seen", {})  # round r1218, item 1
    monkeypatch.setattr(srv, "_route_parses", [])
    monkeypatch.setattr(srv, "_ranges_running", set())
    monkeypatch.setattr(srv, "_layouts_read", {})  # backlog item 61 (b): the disks whose layout cdexp keeps
    monkeypatch.setattr(srv, "_exfat_bitmap", {})  # backlog item 88: exFAT volumes' allocation_bitmap, per generation
    # Backlog items 48 and 60: the ranges jobs' start locks (bound to a test's event loop), and the volumes whose index
    # was last built beside a job.
    monkeypatch.setattr(srv, "_ranges_starting", {})
    monkeypatch.setattr(srv, "_index_beside_seen", {})

    # Backlog item 48: a hashed diff's whole-volume excludes take nothing off where files can share extents, which
    # the gate learns from the volume's file system. The older tests' volumes share none; test_lows reads it.
    async def no_shared(*_args):
        return False

    monkeypatch.setattr(srv, "_shares_extents", no_shared)

    # Backlog item 81: a whole-volume side takes a file off where every name of it is excluded, which outside FAT and
    # exFAT needs find's shared or ext's link count. The older tests' files have one name each; test_items8183 reads it.
    async def one_name(*_args):
        return True

    monkeypatch.setattr(srv, "_one_name", one_name)

    # Backlog item 88: a FAT or exFAT whole-volume side reads the volume's metadata for a stale FAT or no bitmap. The
    # older tests' volumes have neither; test_items8789 reads it.
    async def no_fat_doubt(*_args):
        return False

    monkeypatch.setattr(srv, "_fat_copy_doubt", no_fat_doubt)

    # Backlog item 52: on a cdexp without parse-thread-safe, analyses that ran beside another job are cautioned and a
    # second one is refused. The older tests' mocked features predate the feature, so they keep the behaviour they were
    # written for; test_adopt1113 restores the real check.
    async def parse_safe():
        return False

    monkeypatch.setattr(srv, "_parse_unsafe", parse_safe)


    # Backlog item 10: a hashed diff's excludes are sized only on a side cdexp will not root in a Time Machine backup
    # folder, which the gate learns from the volume's root listing. The older tests' sides have none; test_tm_roots
    # lists them.
    async def no_tm_root(disk, volume, given=None):
        # backlog item 36: the folder each side is compared from ("/" the whole volume), a root given read as cdexp
        # reads it, as the real one does without diff-root-route
        return srv._cdexp_root(given) if isinstance(given, str) and given else "/"

    monkeypatch.setattr(srv, "_tm_root", no_tm_root)
    yield
    # The tests share one event loop, so the follower of a mocked export or carve went on past its test, and a later
    # test that clears the jobs was refused for it (2026-12-24, by which files shared a process).
    for followers in (srv._exports, srv._carves):
        for task in followers.values():
            task.cancel()
        followers.clear()


@pytest.fixture(scope="session")
def cdexp_server(cdexp_env):
    server = CdexpServer(executable=str(CDEXP), env=cdexp_env)
    srv.server_process = _OwnedBySession()
    srv.client.server = server
    _shared["server"] = server
    yield server
    del _shared["server"]
    server.stop()


class ToolFailed(Exception):
    pass


def cost_token(text: str) -> str:
    """The confirm_cost_token a refusal gives (round 24: only it confirms a slow run)."""
    found = re.search(r"confirm_cost_token: (cost-[0-9a-f]{12})", text)
    assert found, text
    return found[1]


async def confirmed(call, tool: str, **kwargs):
    """A call confirmed as an agent would: refused with a token, then called again with it (or started at once)."""
    try:
        return await call(tool, **kwargs)
    except ToolFailed as exc:
        return await call(tool, **kwargs, confirm_cost=cost_token(str(exc)))


@pytest.fixture(scope="session")
def seen_tokens() -> set[str]:
    """Every session token the cdexp gui had while a test called a tool (it changes when cdexp restarts)."""
    return set()


@pytest.fixture(scope="session")
def outputs() -> list[str]:
    """Every tool result's text, for the check that the session token never appears in one."""
    return []


@pytest.fixture(scope="session")
def texts() -> list[str]:
    """Each tool result's text content alone, as the model reads it."""
    return []


@pytest.fixture
def call(cdexp_server, outputs, seen_tokens, texts):
    async def call(name: str, /, **arguments):  # positional-only: cdexp_search_files has an argument `name`
        if name == "cdexp_index_volume":  # the tests share one cdexp: another file's test of an unindexed volume then fails, by order
            assert arguments.get("disk") != "floppy", "'floppy' stays unindexed for the whole run: use 'fat'"
        async with Client(srv.mcp) as client:
            result = await client.call_tool(name, arguments)
        if cdexp_server.running:
            seen_tokens.add(cdexp_server.connection()[1])
        text = "\n".join(getattr(c, "text", "") for c in result.content)
        texts.append(text)
        outputs.append(text + json.dumps(result.structured_content, default=str))
        # Every result and error, of every file, whatever the order: cdexp gui's token opens its whole API.
        assert not any(token in outputs[-1] for token in seen_tokens), f"{name}: cdexp gui's token is in the result"
        if result.is_error:
            raise ToolFailed(text)
        return result.structured_content

    return call


async def _indexed(call, disk: str) -> str:
    started = await call("cdexp_index_volume", disk=disk, volume="0")
    if started.get("job"):
        job = await call("cdexp_job_status", job_id=started["job"]["id"], wait_seconds=60)
        assert job["status"] == "done", job
    return disk


@pytest.fixture
async def indexed_ntfs(call):
    return await _indexed(call, "ntfs")


@pytest.fixture
async def indexed_meta(call):
    return await _indexed(call, "meta")


def pytest_report_header(config):
    """Both repositories' commits, in the run's own output (security review V1: every gate names them)."""
    def commit(where: Path) -> str:
        try:
            out = subprocess.run(["git", "-C", str(where), "rev-parse", "HEAD"], capture_output=True, text=True,
                                 timeout=10)
            dirty = subprocess.run(["git", "-C", str(where), "status", "--porcelain"], capture_output=True, text=True,
                                   timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return "not known"
        return (out.stdout.strip() or "not known") + (" (dirty)" if dirty else "")

    return [f"clouddiskexplorer-mcp commit: {commit(Path(__file__).parent)}",
            f"cdexp commit: {commit(CDEXP_SRC)} ({CDEXP_SRC})"]


@pytest.fixture(autouse=True, scope="session")
def _private_umask():
    """The suite makes its export roots and folders as a person would on macOS (umask 022): under Ubuntu's default
    0002 they came out group-writable, and the private-root check refused every export (ZGX's tier-2 run of
    mcp-stable-20261204b, 40 failures). Tests of the refusal itself set their own modes."""
    old = os.umask(0o022)
    yield
    os.umask(old)
