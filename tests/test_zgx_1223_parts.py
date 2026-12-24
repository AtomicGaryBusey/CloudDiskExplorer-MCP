"""The names of an image's own files (a split set's parts, a VMDK's extents, a VHD Set's current file) under
CDEXP_MCP_HIDE_SOURCES."""

import gzip
import json
import os
import re
import subprocess
import sys
import tarfile

import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import CDEXP, FIXTURES, ToolFailed

HIDDEN, PARTS = srv.HIDDEN_SOURCE, srv.PARTS_HIDDEN
KIB = 1024


@pytest.fixture
def blind(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")


def _save(cdexp_env, name: str, source) -> str:
    subprocess.run([str(CDEXP), "add", name, str(source)], env=cdexp_env, check=True, capture_output=True)
    return name


# -- the texts -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("source, text, shown", [
    # another part of the set, with the folder before it; a stem of any length, the segment kept
    ("/cases/quokka/zq7.001", "[Errno 13] Permission denied: '/cases/quokka/zq7.002'",
     f"[Errno 13] Permission denied: '{HIDDEN}.002'"),
    ("/cases/quokka/zq7.001", "zq7.001, zq7.0012 and zq7.003", f"{HIDDEN}, {HIDDEN}.0012 and {HIDDEN}.003"),
    ("/cases/quokka/zq7.E01", "zq7.E02 is segment 3 of its set, not 2", f"{HIDDEN}.E02 is segment 3 of its set, not 2"),
    ("/cases/quokka/zq7.part1.rar", "zq7.part1.rar zq7.part2.rar", f"{HIDDEN} {HIDDEN}2.rar"),
    ("/cases/quokka/zq7.rar", "/cases/quokka/zq7.r00", f"{HIDDEN}.r00"),
    ("/cases/quokka/zq7.dmg", "zq7.002.dmgpart", f"{HIDDEN}.002.dmgpart"),
    ("C:\\cases\\quokka\\zq7.001", "'C:\\\\cases\\\\quokka\\\\zq7.002'", f"'{HIDDEN}.002'"),
    # not the set's: another name, a longer word, no segment
    ("/cases/quokka/zq7.001", "zq7.txt xzq7.002 zq7.002x zq7", "zq7.txt xzq7.002 zq7.002x zq7"),
    ("https://10.0.0.123/a/disk.vhd", "from 10.0.0.124", "from 10.0.0.124"),
    # another file of the source's folder where an error quotes its path; not the folder in other text
    ("/cases/quokka/zq7.001", "[Errno 5] Input/output error: '/cases/quokka/other.vmdk'",
     f"[Errno 5] Input/output error: '{HIDDEN}'"),
    ("/cases/quokka/zq7.001", "/cases/quokka/other.vmdk", "/cases/quokka/other.vmdk"),
    ("/zq7.001", "'/other.vmdk'", "'/other.vmdk'"),
    # a source of several files, the volume read named after the last
    ("vg:/p/firstpv.img+/p/secondpv.img#vg0/root", "secondpv.img: no physical volume",
     f"{HIDDEN}: no physical volume"),
    ("raw:/p/onefile.vhd", "/p/onefile.vhd: cut short", f"{HIDDEN}: cut short"),
])
async def test_a_sets_files_have_the_sources_placeholder(monkeypatch, blind, source, text, shown):
    monkeypatch.setattr(srv, "_saved_sources", {"d": source})
    assert srv._scrub(text) == shown


async def test_a_disks_own_name_stays_as_it_is_saved(monkeypatch, blind):
    monkeypatch.setattr(srv, "_saved_sources", {"zebra": "/cases/zebra.001", "smith.001": "/m/other.001"})
    assert srv._scrub("disk 'zebra': zebra.002; disk 'smith.001'") == f"disk 'zebra': {HIDDEN}.002; disk 'smith.001'"
    assert srv._cell_scrubber()("zebra zebra.002") == f"zebra {HIDDEN}"
    monkeypatch.setattr(srv, "_saved_sources", {"second.002": "/cases/second.001"})
    assert srv._scrub("second.002 second.003") == f"second.002 {HIDDEN}.003"


async def test_a_path_of_the_evidence_in_a_folder_of_the_same_name_stays(monkeypatch, blind):
    monkeypatch.setattr(srv, "_saved_sources", {"d": "/home/alice/disk.001"})
    assert srv._cell_scrubber()("cat '/home/alice/notes.txt'") == "cat '/home/alice/notes.txt'"


@pytest.mark.parametrize("text, shown", [
    ("INCOMPLETE: part a.003 is missing and a.004 is here, so only the 2 parts before it are read",
     f"INCOMPLETE: a part is missing and a later one is here {PARTS}, so only the 2 parts before it are read"),
    ("split into 3 parts (a.001 ...)", f"split into 3 parts {PARTS}"),
    ("the extent 'a-s002.vmdk': No such file or directory", f"the extent {PARTS}: No such file or directory"),
    ("the sparse extent \"a's.vmdk\" holds 1 bytes, not 2", f"the sparse extent {PARTS} holds 1 bytes, not 2"),
    ("RDM extents ('a-rdm.vmdk') are not read", f"RDM extents {PARTS} are not read"),
    ("VHD Set: its current file a b_1.avhdx: not a VHDX", f"VHD Set: its current file {PARTS}: not a VHDX"),
    ("Hyper-V VHD Set, current file a b_1.avhdx, 2 snapshots; VHDX, dynamic",
     f"Hyper-V VHD Set, current file {PARTS}, 2 snapshots; VHDX, dynamic"),
    ("the extents of the file are read", "the extents of the file are read"),
])
async def test_the_files_an_image_names_have_the_parts_placeholder(monkeypatch, blind, text, shown):
    monkeypatch.setattr(srv, "_saved_sources", {})
    assert srv._scrub(text) == shown == srv._blind_image(text)
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV)
    assert srv._scrub(text) == text


async def test_a_part_cut_by_a_result_texts_window_is_hidden_on_both_sides(monkeypatch, blind):
    monkeypatch.setattr(srv, "_saved_sources", {"d": "/cases/quokka/zq7.001"})
    shown, margin = srv._window_scrubber()
    text = b"not read: /cases/quokka/zq7.0000000002 end"
    for cut in range(len(text)):
        before, after = text[:cut], text[cut:]
        both = shown(b"", before, after) + b"|" + shown(before, after, b"")
        assert b"zq7" not in both and b"quokka" not in both, both
    assert margin >= len("/cases/quokka/zq7.0000000002")


# -- a real cdexp ------------------------------------------------------------------------------------------------------

async def _all(call, tool: str, **arguments) -> str:
    """Every character a tool answered, an error's included."""
    try:
        return json.dumps(await call(tool, **arguments), ensure_ascii=False)
    except ToolFailed as exc:
        return str(exc)


@pytest.fixture
def incomplete(cdexp_env, tmp_path):
    """A FAT disk split in five, the fourth part not there: a short stem, in a folder with a name of its own."""
    folder = tmp_path / "quokka-heronsson"
    folder.mkdir()
    data = gzip.decompress((FIXTURES / "floppy-1440.img.gz").read_bytes())
    for part in (1, 2, 3, 5):
        end = part * 300 * KIB if part < 5 else len(data)
        (folder / f"zq7.00{part}").write_bytes(data[(part - 1) * 300 * KIB:end])
    return folder


NAMED = re.compile(r"zq7\.|quokka|heronsson")


async def test_every_answer_on_an_incomplete_set_leaves_its_files_out(call, cdexp_env, incomplete, blind):
    disk = _save(cdexp_env, "gap", incomplete / "zq7.001")
    on = {"disk": disk, "volume": "0"}
    said = [await _all(call, "cdexp_disk_info", disk=disk)]
    assert "so only the 3 parts before it are read" in said[0] and PARTS in said[0]
    said.append(await _all(call, "cdexp_index_volume", **on, wait_seconds=60))
    for tool in ("cdexp_volume_info", "cdexp_triage", "cdexp_timezone", "cdexp_ls"):
        said.append(await _all(call, tool, **on, **({"path": "/"} if tool == "cdexp_ls" else {})))
    said.append(await _all(call, "cdexp_read_bytes", disk=disk, offset=900 * KIB, length=512))  # past its end
    for kind, volume in (("check-disk", None), ("check-image", None), ("check-volume", "0")):
        started = await call("cdexp_run_analysis", disk=disk, kind=kind, wait_seconds=60,
                             **({"volume": volume} if volume else {}))
        job = started["job"]["id"]
        said += [json.dumps(started), await _all(call, "cdexp_job_status", job_id=job),
                 await _all(call, "cdexp_job_results", job_id=job)]
        said += [await _all(call, "cdexp_job_result_text", job_id=job, format=f) for f in ("txt", "json", "csv")]
    said += [await _all(call, t) for t in ("cdexp_list_disks", "cdexp_list_jobs", "cdexp_flagged")]
    assert [s for s in said if NAMED.search(s)] == []


@pytest.mark.skipif(sys.platform == "win32" or not hasattr(os, "geteuid") or os.geteuid() == 0,
                    reason="a file its owner cannot read: not on Windows, nor for root")
async def test_a_part_that_cannot_be_read_is_told_by_its_number(call, cdexp_env, incomplete, blind):
    disk = _save(cdexp_env, "shut", incomplete / "zq7.001")
    (incomplete / "zq7.002").chmod(0)
    try:
        for tool in ("cdexp_disk_info", "cdexp_volume_info", "cdexp_triage"):
            said = await _all(call, tool, disk=disk, **({} if tool == "cdexp_disk_info" else {"volume": "0"}))
            assert f"Permission denied: '{HIDDEN}.002'" in said and not NAMED.search(said), said
    finally:
        (incomplete / "zq7.002").chmod(0o600)


async def test_a_vmdk_with_an_extent_missing_is_told_without_its_name(call, cdexp_env, tmp_path, blind):
    with tarfile.open(FIXTURES / "vmdk-sets.tar.gz") as sets:  # its descriptor names split-s001.vmdk to -s003
        (tmp_path / "taken.vmdk").write_bytes(sets.extractfile("./split.vmdk").read())
        (tmp_path / "split-s001.vmdk").write_bytes(sets.extractfile("./split-s001.vmdk").read())
    disk = _save(cdexp_env, "extents", tmp_path / "taken.vmdk")
    said = await _all(call, "cdexp_disk_info", disk=disk)
    why = "The system cannot find the file" if os.name == "nt" else "No such file"  # the system's own words
    assert f"the extent {PARTS}: {why}" in said and "split-s" not in said


async def test_a_vhd_sets_current_file_is_told_without_its_name(call, cdexp_env, tmp_path, blind, monkeypatch):
    with tarfile.open(FIXTURES / "vhds-win11.tar.xz") as sets:
        sets.extractall(tmp_path, filter="data")
    disk = _save(cdexp_env, "vhdset", next(tmp_path.rglob("*.vhds")))
    image = (await call("cdexp_disk_info", disk=disk))["image"]
    assert image.startswith(f"Hyper-V VHD Set, current file {PARTS}, ") and ".avhdx" not in image
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV)
    assert ".avhdx, " in (await call("cdexp_disk_info", disk=disk))["image"]
