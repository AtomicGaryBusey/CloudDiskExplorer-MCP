from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from conftest import ToolFailed

from clouddiskexplorer_mcp import export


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
    (base / "link").symlink_to(outside, target_is_directory=True)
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
    for name in ("case/one", "case/ONE", "case/one/inner", "case/one/x/y"):
        with pytest.raises(export.ExportError):
            export.folder(base, name)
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
    assert log.read_bytes().isascii() and (log.stat().st_mode & 0o777) == 0o600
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
        assert [r["record"] for r in records] == ["export", "file", "file", "end"]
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


async def test_export_never_reuses_a_folder(call, indexed_ntfs, export_root):
    await _finished(call, await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                                     purpose="first", folder="twice", wait_seconds=30))
    for folder in ("twice", "TWICE", "twice/inner"):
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
             "trailing.", "trailing ", "C:x", "é.bin", "x" * 201)


def test_range_file_names_are_plain_and_never_ours():
    for name in BAD_NAMES:
        with pytest.raises(export.ExportError):
            export.file_name(name)
    assert export.file_name("carved 0001.docx") == "carved 0001.docx"
    assert export.range_file_name("hidden", "", 1048576, 512) == "hidden-disk-1048576-512.bin"
    assert export.range_file_name("..", "at:1048576", 0, 1) == "disk-at-1048576-0-1.bin"


def test_range_file_is_new_and_private(tmp_path):
    existing, link, outside = tmp_path / "e", tmp_path / "l", tmp_path / "outside"
    existing.write_bytes(b"keep")
    link.symlink_to(outside)
    for path in (existing, link):
        with pytest.raises(OSError):
            export.create_file(path)
    assert existing.read_bytes() == b"keep" and not outside.exists()
    import os
    fd = export.create_file(tmp_path / "new")
    os.close(fd)
    assert ((tmp_path / "new").stat().st_mode & 0o777) == 0o600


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
    assert file.read_bytes() == data and (file.stat().st_mode & 0o777) == 0o600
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
                                "sha256": hashlib.sha256(data).hexdigest()} and record["check"]["verified"]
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


async def test_range_export_never_reuses_a_folder(call, export_root):
    await call("cdexp_export_range", disk="hidden", offset="0", length=16, purpose="first", folder="twice")
    for folder in ("twice", "TWICE"):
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
    real = export.rehash
    monkeypatch.setattr(export, "rehash", lambda path: {**real(path), "sha256": "0" * 64})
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
    monkeypatch.setattr(srv, "_absorb", lambda digests, block, fd: (time.sleep(2), real(digests, block, fd)))
    monkeypatch.setattr(srv, "RANGE_BLOCK", 512)
    monkeypatch.setattr(srv, "_raw_chunks", slow_chunks([b"a" * 1024], 0))
    with pytest.raises(ToolFailed, match="1024 bytes were written"):
        await call("cdexp_export_range", disk="hidden", offset="0", length=2048, purpose="slow write", folder="w",
                   max_seconds=1)
    assert (export_root / "w" / "hidden-disk-0-2048.bin").read_bytes() == b"a" * 1024
    assert _records(export_root / "w" / export.LOG_NAME)[-1]["bytes_written"] == 1024
