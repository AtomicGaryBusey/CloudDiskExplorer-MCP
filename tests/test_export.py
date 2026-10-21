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
