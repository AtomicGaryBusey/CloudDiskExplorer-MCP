from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest
from conftest import ToolFailed

from clouddiskexplorer_mcp import export

# Windows (overnight item e): files take the export root's inherited ACL, so st_mode always reads 0o666 there; the
# mode is checked on POSIX only (RTX's run of 6e39d83).
WINDOWS = sys.platform == "win32"


def _private(path: Path) -> bool:
    return WINDOWS or (path.stat().st_mode & 0o777) == 0o600


def _symlink(link: Path, target: Path, directory: bool = False) -> None:
    """A symbolic link, or a skip where Windows refuses one (WinError 1314: Developer Mode off, not elevated), as
    cdexp's own tests skip it. The unprivileged case there, a junction, is tested in test_winfs.py."""
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("symbolic links need Developer Mode or an administrator on Windows (junctions: test_winfs)")
        raise


def _records(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text().splitlines()]


@pytest.fixture
def export_root(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "exports"
    root.mkdir()
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    return root.resolve()


# -- no cdexp needed -----------------------------------------------------------------------------

def test_folder_stays_inside_the_root(tmp_path):
    base = tmp_path.resolve()
    outside = tmp_path.parent / "outside-the-root"
    _symlink(base / "link", outside, directory=True)
    for name in ("../x", "/etc", "a/../../b", "a/./b", "", "a//b", "link/x", "link", "bad\x1bname", ".cdexp-mcp",
                 "x/.hidden", "C:", "a/C:x", "a:b"):
        with pytest.raises(export.ExportError):
            export.folder(base, name)
    assert not outside.exists() and not (base / ".cdexp-mcp").exists()
    assert export.folder(base, "case42/usb") == base / "case42" / "usb"
    assert (base / "case42" / "usb" / export.LOG_NAME).is_file()  # created before cdexp writes anything there
    assert export.folder(base, "case42/usb-2") == base / "case42" / "usb-2"  # a parent may be shared


def test_each_export_gets_a_new_folder_never_inside_another(tmp_path):
    base = tmp_path.resolve()
    export.folder(base, "case/one")
    folds = _folds_case(base)  # "ONE" is the same folder only where the filesystem folds case (not ext4)
    for name in ("case/one", *(("case/ONE",) if folds else ()), "case/one/inner", "case/one/x/y"):
        with pytest.raises(export.ExportError):
            export.folder(base, name)
    if not folds:
        assert export.folder(base, "case/ONE") == base / "case" / "ONE"  # a new folder of its own there
    assert not (base / "case" / "one" / "inner").exists()
    (base / "plain").mkdir()
    (base / "plain" / export.MANIFEST_NAME).write_text("")  # a folder holding a manifest is an export's
    with pytest.raises(export.ExportError, match="earlier export"):
        export.folder(base, "plain/new")


def test_default_folder_name_is_safe():
    assert export.default_name("web 01", "1:apfs0@snap", "20261021T120000Z") == "web-01_1-apfs0-snap_20261021T120000Z"
    assert export.default_name("..", "/", "t") == "-_-_t"


HEADER = ",".join(export.MANIFEST_NEEDS) + "\r\n"


def _row(path: str) -> str:
    return ",".join([""] * 2 + [path] + [""] * (len(export.MANIFEST_NEEDS) - 3)) + "\r\n"


def test_manifest_gives_each_row_once_and_waits_for_a_whole_row(tmp_path):
    path = tmp_path / "m.csv"
    manifest = export.Manifest(path)
    assert manifest.new_rows() == []  # not written yet
    path.write_text(HEADER[:-3], newline="")  # the header, half written
    assert manifest.new_rows() == []
    with path.open("a", newline="") as f:
        f.write(HEADER[-3:] + _row("/a"))
    assert [r["path"] for r in manifest.new_rows()] == ["/a"]
    with path.open("a", newline="") as f:
        f.write(_row("/new") + _row('"/odd\nname"') + '"","","/half\nwr')  # a name with a newline, still being written
    assert [r["path"] for r in manifest.new_rows()] == ["/new", "/odd\nname"]
    with path.open("a", newline="") as f:
        f.write('itten"' + "," * (len(export.MANIFEST_NEEDS) - 3) + "\r\n")
    assert [r["path"] for r in manifest.new_rows()] == ["/half\nwritten"]
    assert manifest.new_rows() == []


def test_a_manifest_that_is_not_cdexps_is_refused(tmp_path):
    path = tmp_path / "m.csv"
    path.write_text("output,path\r\n/etc/hosts,x\r\n", newline="")
    with pytest.raises(ValueError, match="not cdexp's"):
        export.Manifest(path).new_rows()


def test_verify_detects_a_changed_file(tmp_path):
    out = tmp_path / "f"
    out.write_bytes(b"file 201")
    row = {"output": str(out), "size": "8", "md5": hashlib.md5(b"file 201").hexdigest(),
           "sha1": hashlib.sha1(b"file 201").hexdigest(), "sha256": hashlib.sha256(b"file 201").hexdigest()}
    inside = tmp_path.resolve()
    assert export.verify(row, inside) == {"verified": True}
    out.write_bytes(b"file 202")
    assert export.verify(row, inside)["verified"] is False
    assert export.verify({**row, "output": str(tmp_path / "gone")}, inside)["verified"] is False
    # A file outside the export's folder is never read, whatever the manifest says.
    elsewhere = export.verify({**row, "output": "/etc/hosts"}, inside)
    assert elsewhere["verified"] is False and "outside" in elsewhere["error"] and "found" not in elsewhere


def test_log_is_ascii_and_private(tmp_path):
    log = tmp_path / "log.jsonl"
    export.append([log], [{"name": "\x1b[31mred‮"}])
    assert log.read_bytes().isascii() and _private(log)
    assert _records(log) == [{"name": "\x1b[31mred‮"}]


# -- against a real cdexp gui --------------------------------------------------------------------

async def test_export_is_off_until_a_person_sets_the_root(call, indexed_ntfs, monkeypatch):
    monkeypatch.delenv(export.ROOT_ENV, raising=False)
    with pytest.raises(ToolFailed, match="export is off.*CDEXP_MCP_EXPORT_ROOT"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"], purpose="test")


async def test_export_refuses_folders_outside_the_root(call, indexed_ntfs, export_root):
    for folder in ("../escape", "/tmp/x", "a/../../b"):
        with pytest.raises(ToolFailed, match="folder"):
            await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                       purpose="test", folder=folder)
    assert not (export_root.parent / "escape").exists()


async def test_export_writes_files_and_their_provenance(call, indexed_ntfs, export_root, expected):
    deleted = f"/big/{expected['deleted'][0]}"
    out = await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt", deleted],
                     purpose="copy two files for the provenance test", folder="case1", wait_seconds=30)
    if "export" not in out:
        out = await call("cdexp_job_status", job_id=out["job"]["id"], wait_seconds=30)
    summary = out["export"]
    assert summary["status"] == "done" and summary["files"] == 2 and summary["verified"] == 2, summary
    folder = export_root / "case1"
    for log in (folder / export.LOG_NAME, export_root / export.PRIVATE / export.LOG_NAME):
        records = _records(log)
        asked = ["export_request"] if log.parent.name == export.PRIVATE else []  # the root's log: before cdexp is asked
        assert [r["record"] for r in records] == [*asked, "export", "file", "file", "end"]
    start, *files, end = _records(folder / export.LOG_NAME)
    assert start["purpose"] == "copy two files for the provenance test" and start["cdexp_version"]
    assert start["requested"]["paths"] == ["/big/renamed-201.txt", deleted] and start["volume"]["label"] == "0"
    by_path = {f["source"]["path"]: f for f in files}
    live = by_path["/big/renamed-201.txt"]
    assert live["file_name"] == "renamed-201.txt" and live["source"]["disk"] == "ntfs"
    assert Path(live["destination"]).read_bytes() == b"file 201"
    assert Path(live["destination"]).is_relative_to(folder)
    assert live["hashes"]["sha256"] == hashlib.sha256(b"file 201").hexdigest() and live["check"]["verified"]
    assert live["metadata"]["path"] == "/big/renamed-201.txt" and "mtime" in live["metadata"]
    assert by_path[deleted]["source"]["deleted"] is True and by_path[deleted]["metadata"]["deleted"] is True
    assert end["status"] == "done" and end["files"] == 2 and end["verified"] == 2
    assert (folder / export.MANIFEST_NAME).is_file()


async def _finished(call, out) -> dict:
    return out if "export" in out else await call("cdexp_job_status", job_id=out["job"]["id"], wait_seconds=30)


async def test_a_blind_examination_still_logs_the_real_source(call, indexed_ntfs, export_root, monkeypatch):
    # Review 16: since 67a2639 the export logs recorded the placeholder under CDEXP_MCP_HIDE_SOURCES. The logs are the
    # examiner's and never reach the agent, so they keep cdexp's (scrubbed) description of where the disk came from.
    import clouddiskexplorer_mcp.server as srv
    real = {d["name"]: d["description"] for d in (await call("cdexp_list_disks"))["disks"]}
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    assert {d["description"] for d in (await call("cdexp_list_disks"))["disks"]} == {srv.HIDDEN_SOURCE}
    await _finished(call, await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                                     purpose="blind", folder="blind", wait_seconds=30))
    await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="blind range", folder="blindr")
    for folder, disk in (("blind", indexed_ntfs), ("blindr", "hidden")):
        start, record, *_ = _records(export_root / folder / export.LOG_NAME)
        assert start["disk_source"] == real[disk] != srv.HIDDEN_SOURCE and start["image"]["description"] == real[disk]
        assert record["source"].get("disk_source", real[disk]) == real[disk]
    assert srv.HIDDEN_SOURCE not in (export_root / export.PRIVATE / export.LOG_NAME).read_text()


async def test_export_never_reuses_a_folder(call, indexed_ntfs, export_root):
    await _finished(call, await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                                     purpose="first", folder="twice", wait_seconds=30))
    # "TWICE" is the same folder only where the filesystem folds case (APFS and NTFS by default; not ext4).
    for folder in ("twice", *(("TWICE",) if _folds_case(export_root.parent) else ()), "twice/inner"):
        with pytest.raises(ToolFailed, match="new folder|earlier export"):
            await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                       purpose="again", folder=folder)
    # Defaults never collide, even within one second.
    a, b = [await _finished(call, await call("cdexp_export", disk=indexed_ntfs, volume="0",
                                              paths=["/big/renamed-201.txt"], purpose="default", wait_seconds=30))
            for _ in range(2)]
    assert a["export"]["status"] == b["export"]["status"] == "done"
    assert a["export"]["exported"][0]["destination"] != b["export"]["exported"][0]["destination"]


async def test_concurrent_exports_into_one_folder_cannot_both_start(call, indexed_ntfs, export_root):
    import asyncio
    results = await asyncio.gather(*[call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                                          purpose="race", folder="race") for _ in range(4)], return_exceptions=True)
    started = [r for r in results if not isinstance(r, Exception)]
    assert len(started) == 1, results
    out = await _finished(call, started[0])
    files = [r for r in _records(export_root / "race" / export.LOG_NAME) if r["record"] == "file"]
    assert len(files) == 1 and out["export"]["files"] == 1


async def test_evidence_named_like_our_files_never_takes_their_place(call, export_root):
    await call("cdexp_index_volume", disk="hostile", volume="0", wait_seconds=30)
    out = await _finished(call, await call("cdexp_export", disk="hostile", volume="0", paths=["/"],
                                           purpose="hostile names", folder="h", wait_seconds=30))
    folder = export_root / "h"
    records = _records(folder / export.LOG_NAME)
    assert records[0]["record"] == "export" and records[-1]["record"] == "end"
    assert all(r.get("job") != "forged" for r in records)
    files = [r for r in records if r["record"] == "file"]
    assert len(files) == 6 and all(f["check"]["verified"] for f in files) and out["export"]["status"] == "done"
    by_source = {f["source"]["path"]: f for f in files}
    for name in ("/cdexp-mcp-provenance.jsonl", "/b/cdexp-mcp-provenance.jsonl", "/cdexp-manifest.csv"):
        dest = Path(by_source[name]["destination"])
        assert dest.read_text().startswith(('{"record": "end", "job": "forged"}', "output,path"))
        assert dest != folder / export.LOG_NAME and dest != folder / export.MANIFEST_NAME
    # The folder now holds evidence named like a manifest one level down: no export may go in there.
    with pytest.raises(ToolFailed, match="earlier export"):
        await call("cdexp_export", disk="hostile", volume="0", paths=["/f.txt"], purpose="nested", folder="h/b/new")


async def test_fat_rows_find_their_exact_entry(call, export_root):
    # On FAT the manifest's ref is the directory entry's offset, which @N looks up exactly (deleted entries too).
    label = (await call("cdexp_disk_info", disk="fat"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="fat", volume=label, wait_seconds=30)
    out = await call("cdexp_export", disk="fat", volume=label, paths=["/README.TXT"], purpose="FAT provenance",
                     folder="fat", wait_seconds=30)
    if "export" not in out:
        await call("cdexp_job_status", job_id=out["job"]["id"], wait_seconds=30)
    file, = [r for r in _records(export_root / "fat" / export.LOG_NAME) if r["record"] == "file"]
    assert file["source"]["ref"] == str(file["metadata"]["ref"]) and file["metadata"]["path"] == "/README.TXT"
    assert "metadata_caution" not in file and file["check"]["verified"]


# -- range export ------------------------------------------------------------------------------

BAD_NAMES = ("../x", "a/b", "a\\b", ".hidden", "cdexp-mcp-provenance.jsonl", "CDEXP-MANIFEST.CSV", "x\x1by",
             "trailing.", "trailing ", "C:x", "é.bin",
             # cdexp 14dd905b's seal names (Codex's verdict on 2a269b9: a reserved name creates no folder)
             "cdexp-manifest.csv.seal.json", "CDEXP-MANIFEST.CSV.SEAL-20261212T0000Z.JSON")


def test_range_file_names_are_plain_and_never_ours():
    for name in BAD_NAMES:
        with pytest.raises(export.ExportError):
            export.file_name(name)
    assert export.file_name("carved 0001.docx") == "carved 0001.docx"
    # The tool's own argument stops at 200 characters before file_name runs: the limit is file_name's too.
    assert export.file_name("x" * 200) == "x" * 200
    with pytest.raises(export.ExportError, match="at most 200"):
        export.file_name("x" * 201)
    assert export.range_file_name("hidden", "", 1048576, 512) == "hidden-disk-1048576-512.bin"
    assert export.range_file_name("..", "at:1048576", 0, 1) == "disk-at-1048576-0-1.bin"


def test_range_file_is_new_and_private(tmp_path):
    existing, link, outside = tmp_path / "e", tmp_path / "l", tmp_path / "outside"
    existing.write_bytes(b"keep")
    _symlink(link, outside)
    for path in (existing, link):
        with pytest.raises(OSError):
            export.create_file(path)
    assert existing.read_bytes() == b"keep" and not outside.exists()
    import os
    fd = export.create_file(tmp_path / "new")
    os.close(fd)
    assert _private(tmp_path / "new")


async def _raw(offset: int, length: int, volume: str = "") -> bytes:
    import clouddiskexplorer_mcp.server as srv
    return b"".join([c async for c in srv._raw_chunks("hidden", volume, offset, length)])


async def test_range_export_is_off_until_a_person_sets_the_root(call, monkeypatch):
    monkeypatch.delenv(export.ROOT_ENV, raising=False)
    with pytest.raises(ToolFailed, match="export is off.*CDEXP_MCP_EXPORT_ROOT"):
        await call("cdexp_export_range", disk="hidden", offset="0", length=512, purpose="test")


async def test_range_export_writes_the_range_and_its_provenance(call, export_root):
    out = await call("cdexp_export_range", disk="hidden", offset="0x100000", length=1474560, folder="carve/one",
                     name="floppy.img", purpose="the FAT image found at 1 MiB, carved whole")
    folder, file = export_root / "carve" / "one", export_root / "carve" / "one" / "floppy.img"
    data = await _raw(1 << 20, 1474560)
    assert file.read_bytes() == data and _private(file)
    assert out["status"] == "done" and out["file"] == str(file) and out["check"] == {"verified": True}
    assert out["sha256"] == hashlib.sha256(data).hexdigest() and "short" not in out
    for log in (folder / export.LOG_NAME, export_root / export.PRIVATE / export.LOG_NAME):
        assert [r["record"] for r in _records(log)] == ["export", "file", "end"]
    start, record, end = _records(folder / export.LOG_NAME)
    assert start["purpose"] == "the FAT image found at 1 MiB, carved whole" and start["cdexp_version"]
    assert start["requested"] == {"disk": "hidden", "volume": None, "offset": 1 << 20, "length": 1474560}
    assert start["examiner"]["account"] and start["mcp_server"].startswith("clouddiskexplorer-mcp ")
    assert start["disk_source"] and start["image"]
    assert record["source"] == {"disk": "hidden", "disk_source": start["disk_source"], "volume": None,
                                "offset": 1 << 20, "length": 1474560, "size": (1 << 20) + 1474560}
    assert record["destination"] == str(file) and record["bytes"] == len(data)
    assert record["hashes"] == {"md5": hashlib.md5(data).hexdigest(), "sha1": hashlib.sha1(data).hexdigest(),
                                "sha256": hashlib.sha256(data).hexdigest(),
                                "sha384": hashlib.sha384(data).hexdigest()} and record["check"]["verified"]
    assert out["sha384"] == hashlib.sha384(data).hexdigest()  # beside cdexp 0a147220's manifest column
    assert end["status"] == "done" and end["error"] is None and end["bytes_written"] == len(data)


async def test_range_export_in_a_volume_past_its_end_with_defaults(call, export_root):
    size = 1474560
    out = await call("cdexp_export_range", disk="hidden", volume="at:1048576", offset=str(size - 100), length=1000,
                     purpose="the last 100 bytes of the volume")
    file = Path(out["file"])
    assert file.name == f"hidden-at-1048576-{size - 100}-1000.bin" and file.parent.parent == export_root
    assert file.parent.name.startswith("hidden_at-1048576_")
    assert file.read_bytes() == await _raw(size - 100, 1000, "at:1048576") and out["bytes"] == 100
    assert "100 of the 1000 bytes" in out["short"]
    assert "100 of the 1000 bytes" in _records(file.parent / export.LOG_NAME)[1]["short"]


async def test_range_export_refuses_bad_names_before_making_anything(call, export_root):
    for name in BAD_NAMES:
        with pytest.raises(ToolFailed, match="name"):
            await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="test", name=name,
                       folder="named")
    with pytest.raises(ToolFailed, match="past its end"):
        await call("cdexp_export_range", disk="hidden", offset=str(10 << 20), length=16, purpose="test")
    assert list(export_root.iterdir()) == [] and not (export_root.parent / "x").exists()


def _folds_case(where: Path) -> bool:
    probe = where / "case-probe"
    probe.mkdir()
    try:
        return (where / "CASE-PROBE").exists()
    finally:
        probe.rmdir()


async def test_range_export_never_reuses_a_folder(call, export_root):
    await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="first", folder="twice")
    # "TWICE" is the same folder only where the filesystem folds case (APFS and NTFS by default; not ext4).
    for folder in ("twice", "TWICE") if _folds_case(export_root.parent) else ("twice",):
        with pytest.raises(ToolFailed, match="new folder"):
            await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="again", folder=folder)
    with pytest.raises(ToolFailed, match="earlier export"):
        await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="again", folder="twice/in")
    with pytest.raises(ToolFailed, match="folder"):
        await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="out", folder="../escape")
    assert not (export_root.parent / "escape").exists()
    # Two default folders in one second stay apart.
    a, b = [await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="default")
            for _ in range(2)]
    assert a["folder"] != b["folder"]


async def test_a_failed_range_export_is_logged_and_its_partial_file_kept(call, export_root, monkeypatch):
    import clouddiskexplorer_mcp.server as srv
    from test_tools import slow_chunks
    monkeypatch.setattr(srv, "RANGE_BLOCK", 512)
    monkeypatch.setattr(srv, "_raw_chunks", slow_chunks([b"a" * 1024, b"b" * 1024], 3))
    with pytest.raises(ToolFailed, match=r"max_seconds.*1024 bytes were written to .*left in place, incomplete"):
        await call("cdexp_export_range", disk="hidden", offset="0", length=2048, purpose="slow", folder="slow",
                   max_seconds=1)
    folder = export_root / "slow"
    assert (folder / "hidden-disk-0-2048.bin").read_bytes() == b"a" * 1024
    for log in (folder / export.LOG_NAME, export_root / export.PRIVATE / export.LOG_NAME):
        records = _records(log)
        assert [r["record"] for r in records] == ["export", "end"]
        assert records[1]["status"] == "failed" and "max_seconds" in records[1]["error"]
        assert records[1]["bytes_written"] == 1024 and records[1]["destination"].endswith("hidden-disk-0-2048.bin")


async def test_a_range_export_whose_file_changed_is_not_verified(call, export_root, monkeypatch):
    real = export.rehash_at
    monkeypatch.setattr(export, "rehash_at", lambda *args: {**real(*args), "sha256": "0" * 64})
    out = await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="check", folder="changed")
    assert out["status"] == "not_verified" and out["check"]["verified"] is False
    start, record, end = _records(export_root / "changed" / export.LOG_NAME)
    assert record["check"]["found"]["sha256"] == "0" * 64 and end["status"] == "not_verified"


async def test_a_write_under_way_finishes_before_the_file_is_closed(call, export_root, monkeypatch):
    # The time runs out while a worker thread is writing: the file is closed only once that write is done, so it
    # never lands in a closed (or reused) descriptor, and the log counts it.
    import time
    import clouddiskexplorer_mcp.server as srv
    from test_tools import slow_chunks
    real = srv._absorb
    # x64's Azure VM under a full suite (2026-12-21): 1 s had run out before the first chunk came; 3 s leaves room for
    # the folder and the first read, and the write (5 s) still outlasts it
    monkeypatch.setattr(srv, "_absorb", lambda *args: (time.sleep(5), real(*args)))
    monkeypatch.setattr(srv, "RANGE_BLOCK", 512)
    monkeypatch.setattr(srv, "_raw_chunks", slow_chunks([b"a" * 1024], 0))
    with pytest.raises(ToolFailed, match="1024 bytes were written"):
        await call("cdexp_export_range", disk="hidden", offset="0", length=2048, purpose="slow write", folder="w",
                   max_seconds=3)
    assert (export_root / "w" / "hidden-disk-0-2048.bin").read_bytes() == b"a" * 1024
    assert _records(export_root / "w" / export.LOG_NAME)[-1]["bytes_written"] == 1024


# -- range export: full disks, failed writes, cancellation (the review of 2026-10-21) ---------------

def test_every_log_gets_the_record_even_when_one_fails(tmp_path):
    broken, good = tmp_path / "a-folder", tmp_path / "good.jsonl"
    broken.mkdir()  # opening a folder for writing fails
    with pytest.raises(export.AppendError, match="a-folder") as raised:
        export.append([broken, good], [{"record": "end"}])
    assert [log for log, _ in raised.value.failed] == [broken]
    assert _records(good) == [{"record": "end"}]


def test_a_cut_record_is_ended_never_continued(tmp_path, monkeypatch):
    # A short write (a full disk) is not continued, which could put another export's line inside it: the cut line
    # is ended, so it fails to parse and the next record is whole.
    import os
    log, real, cut = tmp_path / "log.jsonl", os.write, []

    def short(fd, data):
        if not cut:
            cut.append(1)
            return real(fd, bytes(data[:10]))
        return real(fd, data)
    monkeypatch.setattr(os, "write", short)
    with pytest.raises(OSError, match="cut after 10 of"):
        export.append([log], [{"record": "file", "name": "x" * 40}])
    monkeypatch.setattr(os, "write", real)
    export.append([log], [{"record": "end"}])
    first, second = log.read_text().splitlines()
    assert len(first) == 10 and json.loads(second) == {"record": "end"}
    with pytest.raises(json.JSONDecodeError):
        json.loads(first)


def _statvfs(free_for_paths: int, free_for_files: int):
    """A stand-in for os.statvfs: this much free for a path (the root, before anything is made), and for an open
    file (each block written)."""
    import os
    import types

    def statvfs(where):
        return types.SimpleNamespace(f_bavail=free_for_files if isinstance(where, int) else free_for_paths,
                                     f_frsize=1)
    return statvfs


def _free(monkeypatch, free_for_paths: int, free_for_files: int) -> None:
    """The free space export.free_space sees: os.statvfs on POSIX; on Windows shutil.disk_usage for a path and the
    file handle's own query (winfs) for an open file."""
    import os
    import types
    if WINDOWS:
        monkeypatch.setattr(export.shutil, "disk_usage", lambda where: types.SimpleNamespace(free=free_for_paths))
        monkeypatch.setattr(export._win, "free_space_of_fd", lambda fd: free_for_files)
    else:
        monkeypatch.setattr(os, "statvfs", _statvfs(free_for_paths, free_for_files))


async def test_a_range_that_would_fill_the_disk_is_refused_before_anything_is_made(call, export_root, monkeypatch):
    _free(monkeypatch, export.FREE_RESERVE + 15, 1 << 40)
    with pytest.raises(ToolFailed, match="16 bytes do not fit.*kept free"):
        await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="full", folder="full")
    assert list(export_root.iterdir()) == []
    _free(monkeypatch, export.FREE_RESERVE + 16, 1 << 40)
    out = await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="just fits", folder="fits")
    assert out["status"] == "done"


async def test_a_disk_filling_while_the_range_is_written_stops_it(call, export_root, monkeypatch):
    _free(monkeypatch, 1 << 40, export.FREE_RESERVE + 100)
    with pytest.raises(ToolFailed, match=r"ENOSPC: only \d+ bytes are free .* kept free, while exporting the range; "
                                         r"0 bytes were written"):
        await call("cdexp_export_range", disk="hidden", offset="0", length=4096, purpose="filling", folder="filling")
    end = _records(export_root / "filling" / export.LOG_NAME)[-1]
    assert end["status"] == "failed" and "ENOSPC" in end["error"] and end["bytes_written"] == 0
    assert (export_root / "filling" / "hidden-disk-0-4096.bin").stat().st_size == 0


async def test_a_write_failing_part_way_counts_what_landed(call, export_root, monkeypatch):
    import errno
    import os
    import clouddiskexplorer_mcp.server as srv
    from test_tools import slow_chunks
    monkeypatch.setattr(srv, "RANGE_BLOCK", 1024)
    monkeypatch.setattr(srv, "_raw_chunks", slow_chunks([b"a" * 1024, b"b" * 1024], 0))
    real, calls = os.write, []

    def write(fd, data):
        if bytes(data[:1]) == b"b":
            calls.append(len(data))
            if len(calls) == 1:
                return real(fd, bytes(data[:300]))
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(fd, data)
    monkeypatch.setattr(os, "write", write)
    with pytest.raises(ToolFailed, match="ENOSPC: No space left on device, while exporting the range; 1324 bytes "
                                         "were written"):
        await call("cdexp_export_range", disk="hidden", offset="0", length=2048, purpose="part", folder="part")
    assert (export_root / "part" / "hidden-disk-0-2048.bin").read_bytes() == b"a" * 1024 + b"b" * 300
    for log in (export_root / "part" / export.LOG_NAME, export_root / export.PRIVATE / export.LOG_NAME):
        end = _records(log)[-1]
        assert end["record"] == "end" and end["status"] == "failed" and end["bytes_written"] == 1324


# -- runs: one file in several pieces (udf-history's data_runs) ----------------------------------

FLOPPY = "at:1048576"


async def test_range_export_of_runs_writes_them_joined_and_logs_each_run(call, export_root, monkeypatch):
    import clouddiskexplorer_mcp.server as srv
    monkeypatch.setattr(srv, "RANGE_BLOCK", 1000)
    data = await _raw(9216, 3000, FLOPPY) + await _raw(0, 512, FLOPPY)
    out = await call("cdexp_export_range", disk="hidden", volume=FLOPPY, runs="9216+3000;0x0+512",
                     purpose="a_gift_from_you.gif, two runs", folder="gift")
    file = export_root / "gift" / "hidden-at-1048576-runs-9216-3512.bin"
    assert out["file"] == str(file) and file.read_bytes() == data and out["status"] == "done"
    runs = [{"offset": 9216, "length": 3000}, {"offset": 0, "length": 512}]
    assert out["runs"] == runs and out["length"] == 3512 and "offset" not in out and "short" not in out
    assert out["sha256"] == hashlib.sha256(data).hexdigest() and out["check"] == {"verified": True}
    for log in (export_root / "gift" / export.LOG_NAME, export_root / export.PRIVATE / export.LOG_NAME):
        start, record, end = _records(log)
        assert start["requested"] == {"disk": "hidden", "volume": FLOPPY, "runs": runs, "length": 3512}
        assert record["source"] == {"disk": "hidden", "disk_source": start["disk_source"], "volume": FLOPPY,
                                    "runs": runs, "length": 3512, "size": 1474560}
        assert record["bytes"] == 3512 and record["hashes"]["sha256"] == out["sha256"]
        assert "overlapping_runs" not in start and "overlapping_runs" not in record
        assert end["status"] == "done" and end["bytes_written"] == 3512
    shared = await call("cdexp_export_range", disk="hidden", volume=FLOPPY, runs="0+512;256+512",
                        purpose="overlapping", folder="overlap")
    assert "runs[0] and runs[1] share bytes" in shared["overlapping_runs"]
    start, record, _ = _records(export_root / "overlap" / export.LOG_NAME)
    assert start["overlapping_runs"] == record["overlapping_runs"] == shared["overlapping_runs"]


def test_range_file_names_for_runs():
    assert export.range_file_name("hidden", FLOPPY, 9216, 3512, runs=True) == "hidden-at-1048576-runs-9216-3512.bin"
    longest = export.range_file_name("d" * 200, "v" * 200, (1 << 64) - 1, 1 << 36, runs=True)
    assert len(longest) <= 200 and export.file_name(longest) == longest


async def test_range_export_refuses_bad_runs_before_making_anything(call, export_root):
    from test_tools import BAD_RUNS
    for runs, why in BAD_RUNS.items():
        with pytest.raises(ToolFailed, match=why):
            await call("cdexp_export_range", disk="hidden", volume=FLOPPY, runs=runs, purpose="bad", folder="bad")
    with pytest.raises(ToolFailed, match="not both"):
        await call("cdexp_export_range", disk="hidden", volume=FLOPPY, runs="0+1", offset="0", purpose="both")
    with pytest.raises(ToolFailed, match="give offset and length"):
        await call("cdexp_export_range", disk="hidden", volume=FLOPPY, purpose="neither")
    with pytest.raises(ToolFailed, match=r"runs\[1\] .* past the end of volume at:1048576"):
        await call("cdexp_export_range", disk="hidden", volume=FLOPPY, runs="0+512;1474000+561", purpose="past")
    assert list(export_root.iterdir()) == []


async def test_free_space_for_runs_counts_them_all(call, export_root, monkeypatch):
    # Each run fits alone; the two together do not.
    _free(monkeypatch, export.FREE_RESERVE + 1023, 1 << 40)
    with pytest.raises(ToolFailed, match="1024 bytes do not fit"):
        await call("cdexp_export_range", disk="hidden", volume=FLOPPY, runs="0+512;1024+512", purpose="full")
    assert list(export_root.iterdir()) == []


async def test_a_run_ending_short_fails_the_export_in_its_end_record(call, export_root, monkeypatch):
    import clouddiskexplorer_mcp.server as srv

    def uneven(disk, volume, offset, length):
        async def chunks():
            yield b"r" * (length - 1 if offset == 0 else length + 1)
        return chunks()
    monkeypatch.setattr(srv, "_raw_chunks", uneven)
    with pytest.raises(ToolFailed, match=r"runs\[0\] \(0\+100\) gave 99 of its 100 bytes.*left in place, incomplete"):
        await call("cdexp_export_range", disk="hidden", volume=FLOPPY, runs="0+100;512+100", purpose="short",
                   folder="short")
    for log in (export_root / "short" / export.LOG_NAME, export_root / export.PRIVATE / export.LOG_NAME):
        records = _records(log)
        assert [r["record"] for r in records] == ["export", "end"]
        assert records[-1]["status"] == "failed" and "runs[0] (0+100) gave 99" in records[-1]["error"]
        assert records[-1]["bytes_written"] == (export_root / "short" / records[0]["file_name"]).stat().st_size


def _no_end_record(monkeypatch):
    import errno
    real = export.append

    def append(logs, records):
        if records and records[0]["record"] == "end":
            raise export.AppendError([(logs[0], OSError(errno.ENOSPC, "No space left on device"))])
        return real(logs, records)
    monkeypatch.setattr(export, "append", append)


async def test_a_missing_end_record_is_never_claimed(call, export_root, monkeypatch):
    import clouddiskexplorer_mcp.server as srv
    from mcp.server.mcpserver.exceptions import ToolError
    from test_tools import slow_chunks

    async def failing(disk, volume, offset, length):
        raise ToolError("the read failed")
        yield b""
    _no_end_record(monkeypatch)
    monkeypatch.setattr(srv, "_raw_chunks", failing)
    with pytest.raises(ToolFailed, match="end record could not be written to every log .*ENOSPC") as raised:
        await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="no end", folder="noend")
    assert "end record says so" not in str(raised.value)
    monkeypatch.setattr(srv, "_raw_chunks", slow_chunks([bytes(16)], 0))
    out = await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="no end", folder="noend2")
    assert out["status"] == "done" and "ENOSPC" in out["provenance_error"]


async def _cancel_when(task, ready) -> None:
    import asyncio
    for _ in range(300):
        if ready():
            break
        await asyncio.sleep(0.02)
    else:
        raise AssertionError("the export never got there")
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def _range_task(folder: str, length: int = 2048):
    import asyncio
    import clouddiskexplorer_mcp.server as srv
    return asyncio.ensure_future(srv.cdexp_export_range(disk="hidden", offset="0", length=length, purpose="cancel",
                                                        folder=folder))


async def test_a_cancelled_range_export_records_interrupted(call, export_root, monkeypatch):
    import clouddiskexplorer_mcp.server as srv
    from test_tools import slow_chunks
    monkeypatch.setattr(srv, "RANGE_BLOCK", 512)
    monkeypatch.setattr(srv, "_raw_chunks", slow_chunks([b"a" * 1024, b"b" * 1024], 30))
    file = export_root / "cancel" / "hidden-disk-0-2048.bin"
    await _cancel_when(_range_task("cancel"), lambda: file.exists() and file.stat().st_size == 1024)
    for log in (export_root / "cancel" / export.LOG_NAME, export_root / export.PRIVATE / export.LOG_NAME):
        records = _records(log)
        assert [r["record"] for r in records] == ["export", "end"]
        assert records[1]["status"] == "interrupted" and records[1]["bytes_written"] == 1024
        assert records[1]["destination"] == str(file)


async def test_a_file_made_as_the_export_is_cancelled_is_named_and_closed(call, export_root, monkeypatch):
    import os
    import threading
    import time
    real, entered, made = export.create_file_at, threading.Event(), []

    def slow_create(dir_fd, name):
        if name == export.LOG_NAME:  # the folder's log, made with the folder
            return real(dir_fd, name)
        entered.set()
        time.sleep(1)
        made.append(real(dir_fd, name))
        return made[0]
    monkeypatch.setattr(export, "create_file_at", slow_create)
    await _cancel_when(_range_task("made"), entered.is_set)
    file = export_root / "made" / "hidden-disk-0-2048.bin"
    end = _records(export_root / "made" / export.LOG_NAME)[-1]
    assert file.exists() and end["status"] == "interrupted" and end["destination"] == str(file)
    try:  # closed: the descriptor is gone, or now another file's
        assert os.fstat(made[0]).st_ino != file.stat().st_ino
    except OSError:
        pass


async def test_the_file_is_not_closed_under_its_flush(call, export_root, monkeypatch):
    import os
    import threading
    import time
    real, real_close, real_create = os.fsync, os.close, export.create_file_at
    entered, made, closed, seen = threading.Event(), [], [], []

    def create(folder, name):
        fd = real_create(folder, name)
        if name.endswith(".bin"):  # the range's file: the folder's log is made by this too
            made.append(fd)
        return fd

    def slow_fsync(fd):
        if fd in made and not entered.is_set():
            entered.set()
            time.sleep(1)
            seen.append(fd not in closed)  # by os.close, not fstat: Windows' write handle cannot be asked
        return real(fd)

    def close(fd):
        if entered.is_set() and not seen:  # while the flush is under way no other file can have its number
            closed.append(fd)
        real_close(fd)
    monkeypatch.setattr(export, "create_file_at", create)
    monkeypatch.setattr(os, "fsync", slow_fsync)
    monkeypatch.setattr(os, "close", close)
    await _cancel_when(_range_task("flush", 16), entered.is_set)
    assert seen == [True]
    assert _records(export_root / "flush" / export.LOG_NAME)[-1]["status"] == "interrupted"


async def test_max_seconds_bounds_the_rehash(call, export_root, monkeypatch):
    import time
    real = export.rehash_at
    monkeypatch.setattr(export, "rehash_at", lambda *args: (time.sleep(1.2), real(*args))[1])
    out = await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="slow rehash",
                     folder="rehash", max_seconds=1)
    assert out["status"] == "not_verified" and "did not finish within max_seconds" in out["check"]["error"]
    assert out["bytes"] == 16 and out["sha256"]


async def test_a_folder_swapped_for_a_link_does_not_redirect_the_export(call, export_root, monkeypatch):
    # The folder is replaced by a link to elsewhere after it is made: the file and the folder's log are written
    # through its descriptor, so they land in the folder made, never through the link.
    real = export.open_folder
    outside = export_root.parent / "elsewhere"
    outside.mkdir()

    def swapped(base, name):
        target, fd = real(base, name)
        if WINDOWS:  # held without FILE_SHARE_DELETE: Windows refuses the swap itself (stronger than POSIX)
            with pytest.raises(PermissionError):
                target.rename(target.with_name("moved"))
            return target, fd
        target.rename(target.with_name("moved"))
        target.symlink_to(outside, target_is_directory=True)
        return target, fd
    monkeypatch.setattr(export, "open_folder", swapped)
    if not WINDOWS:
        # Security review H2/H3: the made folder is checked as soon as it is made, so the swap is seen there and
        # the export is refused before anything is written (before, it went on through the folder's descriptor).
        with pytest.raises(ToolFailed, match="swap: a symbolic link"):
            await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="swap", folder="swap")
        assert list(outside.iterdir()) == []  # nothing through the link
        assert not (export_root / "moved" / "hidden-disk-0-16.bin").exists()  # and no file exported
        return
    out = await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="swap", folder="swap")
    assert out["status"] == "done" and list(outside.iterdir()) == []
    moved = export_root / "swap"
    assert (moved / "hidden-disk-0-16.bin").stat().st_size == 16
    assert [r["record"] for r in _records(moved / export.LOG_NAME)] == ["export", "file", "end"]


def test_folder_never_passes_through_a_link_even_one_inside_the_root(tmp_path):
    base = tmp_path.resolve()
    (base / "real").mkdir()
    _symlink(base / "link", base / "real", directory=True)  # resolves inside: only the walk refuses it
    with pytest.raises(export.ExportError, match="symbolic link"):
        export.folder(base, "link/x")
    assert list((base / "real").iterdir()) == []
