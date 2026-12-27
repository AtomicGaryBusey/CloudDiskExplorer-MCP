"""An image that ends before its own partitions do (a split set without its last parts, a copy cut short) is said not to be whole."""

from __future__ import annotations

import asyncio
import gzip
import json
import struct
import subprocess
import time
import uuid
import zlib

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_1223_counts import _listed

import clouddiskexplorer_mcp.server as srv

MIB = 1 << 20


def _add(cdexp_env, tmp_path, name, here, file="smithcase.{:03}"):
    """The first `here` MiB of a 4 MiB disk whose one partition is its last 3 MiB, in parts of 1 MiB."""
    data = bytearray(4 * MIB)
    data[446:462] = struct.pack("<B3sB3sII", 0, b"\0\2\0", 0x0C, b"\0\0\0", 2048, 3 * 2048)
    data[510:512] = b"\x55\xaa"
    if "{" in file:
        for n in range(here):
            (tmp_path / file.format(n + 1)).write_bytes(data[n * MIB:(n + 1) * MIB])
    else:
        (tmp_path / file).write_bytes(data[:here * MIB])
    subprocess.run([str(CDEXP), "add", name, str(tmp_path / file.format(1))], env=cdexp_env, check=True, capture_output=True)
    return name


async def _flags(call):
    return [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "image_incomplete"]


@pytest.mark.parametrize("here, file", [(1, "smithcase.{:03}"), (2, "smithcase.{:03}"), (4, "smithcase.{:03}"), (2, "smithcase.dd"), (4, "smithcase.dd")])
async def test_an_image_that_ends_before_its_partition(call, cdexp_env, tmp_path, monkeypatch, here, file):
    disk = _add(cdexp_env, tmp_path, f"cut{here}{len(file)}", here, file)
    info = await call("cdexp_disk_info", disk=disk)
    assert info.get("image_incomplete_note") == (srv.IMAGE_ENDS_EARLY_NOTE if here < 4 else None)
    assert await _flags(call) == ([{"flag": "image_incomplete", "disk": disk}] if here < 4 else [])
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    blind = await call("cdexp_disk_info", disk=disk)
    assert "smithcase" not in json.dumps(blind) and blind.get("image_incomplete_note") == info.get("image_incomplete_note")
    job = await call("cdexp_run_analysis", disk=disk, kind="check-disk", wait_seconds=30)
    text = await call("cdexp_job_result_text", job_id=job["job"]["id"], format="txt")
    assert "smithcase" not in json.dumps([job, text, await call("cdexp_job_results", job_id=job["job"]["id"])])


async def test_a_part_missing_in_the_middle_keeps_its_own_note_and_is_flagged(call, cdexp_env, tmp_path):
    disk = _add(cdexp_env, tmp_path, "cutmiddle", 4)
    (tmp_path / "smithcase.002").unlink()
    assert (await call("cdexp_disk_info", disk=disk, refresh=True))["image_incomplete_note"] == srv.IMAGE_INCOMPLETE_NOTE
    assert await _flags(call) == [{"flag": "image_incomplete", "disk": disk}]


async def test_a_disk_seen_whole_later_or_replaced_has_no_flag(call, cdexp_env, tmp_path, monkeypatch):
    disk = _add(cdexp_env, tmp_path, "cutlater", 4)
    srv._images_cut.update({disk: "image_incomplete", "e": "image_incomplete"})
    await call("cdexp_disk_info", disk=disk)
    assert list(srv._images_cut) == ["e"]
    srv._forget_disk_facts("e")
    assert srv._images_cut == {}
    _listed(monkeypatch, [])
    srv._images_cut.update({"e": "image_incomplete", "d": "image_incomplete"})
    out = await call("cdexp_flagged")
    assert [f["disk"] for f in out["flagged"]] == ["d", "e"] and out["notes"] == {"image_incomplete": srv.FLAG_NOTES["image_incomplete"]}


CUT = {"start": 512, "past_end": True}


@pytest.mark.parametrize("entries, early", [
    ([{}, CUT], True), ([CUT], True), (None, False), ("past_end", False), ([None, "x", {**CUT, "past_end": "yes"}, {**CUT, "past_end": False}], False),
    ([{**CUT, "likely_boot_code": True}], False), ([{**CUT, "start": 1024}], False)])  # boot code; a protective entry is no volume
def test_only_cdexps_own_flag_on_a_volume_counts(entries, early):
    volumes = [{"offset": 0, "description": "(runs past the end of the disk)"}, "odd", {"offset": 512}]
    assert srv._ends_early({"partition_table": {"entries": entries}, "volumes": volumes}) is early
    assert not srv._ends_early({"partition_table": entries, "volumes": volumes})
    assert not srv._ends_early({"partition_table": {"entries": entries}, "volumes": None})


def _gpt(size, start):
    """A GPT disk of `size` bytes with one Linux partition from `start` to its last MiB, and both copies of its table."""
    sectors, first, last = size // 512, start // 512, (size - MIB) // 512 - 1
    entry = uuid.UUID("0fc63daf-8483-4772-8e79-3d69d8477de4").bytes_le + bytes([7] * 16) + struct.pack("<QQQ", first, last, 0)
    table = entry.ljust(128, b"\0") + bytes(127 * 128)

    def header(here, other, at):
        head = struct.pack("<8sIIIIQQQQ16sQIII", b"EFI PART", 0x10000, 92, 0, 0, here, other, 34, sectors - 34, bytes([9] * 16), at, 128, 128, zlib.crc32(table))
        return head[:16] + struct.pack("<I", zlib.crc32(head)) + head[20:]

    data = bytearray(size)
    data[446:462] = struct.pack("<B3sB3sII", 0, b"\0\2\0", 0xEE, b"\xff" * 3, 1, 0xFFFFFFFF)
    data[510:512] = b"\x55\xaa"
    data[512:604], data[1024:1024 + len(table)] = header(1, sectors - 1, 2), table
    data[-512:-420], data[-33 * 512:-512] = header(sectors - 1, 1, sectors - 33), table
    return bytes(data)


@pytest.mark.parametrize("kept, damaged, early", [(8, False, False), (4, False, True), (8, True, False)])
async def test_a_gpt_disk(call, cdexp_env, tmp_path, kept, damaged, early):
    """Whole, cut short, and whole with its first table gone: the protective entry, which goes past every disk's end, is then listed."""
    data = bytearray(_gpt(8 * MIB, MIB))
    if damaged:
        data[512:1024] = bytes(512)
    disk = f"gpt{kept}{damaged:d}"
    (tmp_path / "gpt.dd").write_bytes(data[:kept * MIB])
    subprocess.run([str(CDEXP), "add", disk, str(tmp_path / "gpt.dd")], env=cdexp_env, check=True, capture_output=True)
    info = await call("cdexp_disk_info", disk=disk)
    assert [v["offset"] for v in info["volumes"]] == [MIB], info
    assert any(e.get("past_end") for e in info["partition_table"]["entries"]) == (early or damaged)
    assert info.get("image_incomplete_note") == (srv.IMAGE_ENDS_EARLY_NOTE if early else None)


@pytest.mark.parametrize("disk", ["floppy", "ntfs", "android", "ios"])
async def test_whole_disks_with_and_without_a_table_have_no_note(call, disk):
    """A floppy, whose boot code can read as a table, among them."""
    if disk not in [d["name"] for d in (await call("cdexp_list_disks"))["disks"]]:
        pytest.skip(f"no disk {disk} here")
    assert "image_incomplete_note" not in await call("cdexp_disk_info", disk=disk)


DMG = ("no DMG trailer at its end, and no file system in it, though it is named .dmg: cut short, most likely (a copy that stopped). Where "
       "its disk lies was at the end, so the disk cannot be read")


@pytest.mark.parametrize("image, note", [
    (DMG, srv.IMAGE_CUT_SHORT_NOTE), ("raw; cut short, not the whole file: 5 of 9 bytes", srv.IMAGE_CUT_SHORT_NOTE),
    ("raw; its last file is cut short, as the archive says", None), (None, None)])
async def test_cdexps_own_words_for_a_file_cut_short(call, monkeypatch, image, note):
    real = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "d"):
            return {"name": "d", "size": 4096, "image": image, "volumes": []}, {}
        return await real(*segments, **({"params": params} if params else {}))

    monkeypatch.setattr(srv.client, "get", get)
    assert (await call("cdexp_disk_info", disk="d")).get("image_incomplete_note") == note
    assert bool(await _flags(call)) == bool(note)


async def test_a_real_dmg_without_its_end(call, cdexp_env, tmp_path):
    whole = (CDEXP_SRC / "tests" / "fixtures" / "dmg-hfs-zlib.dmg").read_bytes()
    for name, data in (("dmgcut", whole[:60000]), ("dmgwhole", whole)):
        (tmp_path / f"{name}.dmg").write_bytes(data)
        subprocess.run([str(CDEXP), "add", name, str(tmp_path / f"{name}.dmg")], env=cdexp_env, check=True, capture_output=True)
        info = await call("cdexp_disk_info", disk=name)
        if name == "dmgcut" and "DMG trailer" not in str(info["image"]):
            pytest.skip("this cdexp does not say that a DMG is cut short")
        assert info.get("image_incomplete_note") == (srv.IMAGE_CUT_SHORT_NOTE if name == "dmgcut" else None)


@pytest.mark.parametrize("waiting", [None, {"seconds": 3}])
@pytest.mark.parametrize("seen_by", [
    lambda call: call("cdexp_disk_info", disk="d"), lambda call: srv._index_problems("d", "0"), lambda call: srv._journal_look("d", "0")])
async def test_each_reader_of_the_disk_remembers_it(call, monkeypatch, seen_by, waiting):
    real, answers = srv.client.get, [DMG, "raw"]

    async def get(*segments, params=None):
        if segments == ("disks", "d"):
            return {"name": "d", "size": 4096, "image": answers[0], "volumes": [], "source_waiting": waiting}, {}
        return await real(*segments, **({"params": params} if params else {}))

    await call("cdexp_server_info")  # cdexp's features are known
    monkeypatch.setattr(srv.client, "get", get)
    await seen_by(call)
    assert await _flags(call) == [{"flag": "image_incomplete", "disk": "d"}]
    del answers[0]
    srv._journal_looked.clear()
    await seen_by(call)
    assert bool(await _flags(call)) == bool(waiting)  # whole now, or not known


def test_an_odd_answer_says_nothing():
    srv._images_cut["d"] = "image_incomplete"
    assert srv._image_cut("d", None) is None and srv._image_cut("d", {"image": 5, "source_waiting": "x"}) is None and srv._images_cut == {"d": "image_incomplete"}


async def test_an_agent_that_never_asks_for_the_disk_is_told_in_the_flags(call, cdexp_env, tmp_path):
    data = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ufs2.img.gz").read_bytes()))
    lead = bytearray(MIB)
    struct.pack_into("<B3xB3xII", lead, 446, 0, 0x83, 2048, len(data) // 512 + 4096)  # 2 MiB more than is here
    lead[510:512] = b"\x55\xaa"
    (tmp_path / "cut.dd").write_bytes(lead + data)
    subprocess.run([str(CDEXP), "add", "cutunasked", str(tmp_path / "cut.dd")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk="cutunasked", volume="0", wait_seconds=60)
    await call("cdexp_ls", disk="cutunasked", volume="0")
    assert await _flags(call) == [{"flag": "image_incomplete", "disk": "cutunasked"}]


@pytest.mark.parametrize("volumes, cut", [
    ([{"label": "0"}, {"label": "1", "missing_bytes": 512}], True), ([{"missing_bytes": "9007199254740993"}], True),
    ([{"missing_bytes": 0}], False), ([{"missing_bytes": True}], False), ([{"missing_bytes": None}, "odd"], False), ("odd", False), (None, False),
    ([{"description": "(the file system says it is 9 bytes and 1 are here: what lay in the last 8 is missing)"}], False)])  # words, no field
def test_a_file_system_larger_than_its_place(volumes, cut):
    assert srv._image_cut("d", {"image": "raw", "volumes": volumes}) == (srv.IMAGE_MISSING_BYTES_NOTE if cut else None)
    assert srv._images_cut == ({"d": "image_incomplete"} if cut else {})


@pytest.mark.parametrize("fixture", ["ufs2.img.gz", "floppy-1440.img.gz", "ntfs-slack.img.gz"])
@pytest.mark.parametrize("kept", [1.0, 0.75])
async def test_a_real_file_system_with_no_table_cut_short(call, cdexp_env, tmp_path, fixture, kept):
    data = gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / fixture).read_bytes())
    name = f"bare{fixture[:3]}{kept * 100:.0f}"
    (tmp_path / "bare.dd").write_bytes(data[:int(len(data) * kept) // 4096 * 4096])
    subprocess.run([str(CDEXP), "add", name, str(tmp_path / "bare.dd")], env=cdexp_env, check=True, capture_output=True)
    if "volume-missing-bytes" not in await srv._features():
        pytest.skip("this cdexp does not say that a file system is larger than its place")
    info = await call("cdexp_disk_info", disk=name)
    assert info.get("image_incomplete_note") == (srv.IMAGE_MISSING_BYTES_NOTE if kept < 1 else None), info
    assert await _flags(call) == ([{"flag": "image_incomplete", "disk": name}] if kept < 1 else [])


@pytest.mark.parametrize("volumes, kept", [
    ([{"label": "0"}], False), ([], False), ([{"label": "0"}, "odd"], True), ([{"label": 1}], True), (None, True), ("odd", True)])
def test_a_list_that_is_not_whole_takes_the_flag_off_no_disk(volumes, kept):
    srv._image_cut("d", {"image": "raw", "volumes": [{"label": "0", "missing_bytes": 512}]})
    srv._image_cut("d", {"image": "raw", "volumes": volumes})
    assert srv._images_cut == ({"d": "image_incomplete"} if kept else {})


def _cut_table_disk(cdexp_env, tmp_path, name):
    data = gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ufs2.img.gz").read_bytes())
    lead = bytearray(MIB)
    struct.pack_into("<B3xB3xII", lead, 446, 0, 0x83, 2048, len(data) // 512 + 4096)  # 2 MiB more than is here
    lead[510:512] = b"\x55\xaa"
    (tmp_path / "cut.dd").write_bytes(lead + data)
    subprocess.run([str(CDEXP), "add", name, str(tmp_path / "cut.dd")], env=cdexp_env, check=True, capture_output=True)


@pytest.mark.parametrize("tool, name, args", [
    ("cdexp_search_bytes", "cutsearch", {"pattern": "nothing-holds-this"}),
    ("cdexp_search_bytes", "cutsearchv", {"pattern": "nothing-holds-this", "volume": "0"}),
    ("cdexp_search_bytes", "cutcount", {"pattern": "nothing-holds-this", "count_only": True}),
    ("cdexp_read_bytes", "cutreadv", {"offset": 0, "volume": "0"})])
async def test_an_agent_that_only_reads_raw_bytes_is_told_in_the_flags(call, cdexp_env, tmp_path, tool, name, args):
    _cut_table_disk(cdexp_env, tmp_path, name)
    await call(tool, disk=name, **args)
    assert await _flags(call) == [{"flag": "image_incomplete", "disk": name}]


async def _searched_with(call, monkeypatch, answer, times=1, features=None):
    """How often a whole-disk search's end asked cdexp about the disk, which answered so."""
    real, asked = srv.client.get, []

    async def get(*segments, params=None):
        if segments == ("disks", "floppy"):
            asked.append(segments)
            return await answer() if callable(answer) else (answer, {})
        return await real(*segments, **({"params": params} if params else {}))

    await call("cdexp_server_info")
    if features is not None:
        monkeypatch.setattr(srv, "_features", features)
    monkeypatch.setattr(srv.client, "get", get)
    for _ in range(times):
        assert (await call("cdexp_search_bytes", disk="floppy", pattern="nothing-holds-this"))["reached_end"] is True
    return len(asked)


@pytest.mark.parametrize("answer, asked", [
    ({"image": "raw", "volumes": []}, 1), ({"image": DMG, "volumes": None}, 1),  # known: not asked again
    ({"image": "raw", "volumes": [], "source_waiting": {"seconds": 3}}, 2), ({"image": "raw"}, 2), (None, 2)])
async def test_the_disk_is_asked_about_until_it_is_known(call, monkeypatch, answer, asked):
    assert await _searched_with(call, monkeypatch, answer, times=2) == asked


async def test_the_question_never_fails_or_holds_up_a_search(call, monkeypatch):
    async def fails():
        raise RuntimeError("odd")

    async def never():
        await asyncio.sleep(60)

    monkeypatch.setattr(srv, "IMAGE_LOOK_SECONDS", 0.05)
    assert await _searched_with(call, monkeypatch, fails) == 1
    began = time.monotonic()
    assert await _searched_with(call, monkeypatch, never) == 1 and time.monotonic() - began < 20


async def test_an_older_cdexp_is_not_asked(call, monkeypatch):
    async def features():
        return ["raw-read"]

    assert await _searched_with(call, monkeypatch, {"image": DMG, "volumes": []}, features=features) == 0 and srv._images_cut == {}


def test_another_disk_of_the_name_is_asked_about_again():
    srv._image_cut("d", {"image": DMG, "volumes": []})
    assert srv._images_looked == {"d"}
    srv._forget_disk_facts("d")
    assert srv._images_looked == set() and srv._images_cut == {}


@pytest.mark.parametrize("how", ["stalled", "read_error"])
async def test_a_source_that_kept_the_search_waiting_is_not_asked(call, monkeypatch, how):
    real, asked = srv._raw_resumed, []

    async def look(disk):
        asked.append(disk)

    async def cut_off(disk, volume, start, length, deadline, cut):
        async for chunk in real(disk, volume, start, length, deadline, cut):
            yield chunk
            break
        cut["error"] = srv.CdexpApiError(502, "read_failed", "cut off")

    monkeypatch.setattr(srv, "_image_look", look)
    if how == "stalled":
        monkeypatch.setattr(srv._Watch, "stalled", True)
    else:
        monkeypatch.setattr(srv, "_raw_resumed", cut_off)
    out = await call("cdexp_search_bytes", disk="floppy", pattern="nothing-holds-this")
    assert (out["stopped"] == "read_error") == (how == "read_error") and asked == []


async def test_the_question_is_no_part_of_the_searchs_pace(call, monkeypatch):
    monkeypatch.setattr(srv, "PACE_MIN_BYTES", 1)
    monkeypatch.setattr(srv, "PACE_MIN_SECONDS", 0)
    monkeypatch.setattr(srv, "PACE_NONZERO_MIN", 0)
    kept = []

    async def look(disk):
        kept.append(dict(srv._search_pace))

    monkeypatch.setattr(srv, "_image_look", look)
    await call("cdexp_search_bytes", disk="floppy", pattern="nothing-holds-this")
    assert [("floppy", "") in pace for pace in kept] == [True]  # taken before the question


GIB = 1 << 30


@pytest.mark.parametrize("volumes, size, flag", [
    ([{"offset": 0, "size": GIB, "missing_bytes": GIB}], 2 * GIB, "file_system_larger"),  # just within the disk
    ([{"offset": 0, "size": GIB, "missing_bytes": GIB + 1}], 2 * GIB, "image_incomplete"),
    ([{"offset": 1, "size": GIB, "missing_bytes": GIB}], 2 * GIB, "image_incomplete"),
    ([{"offset": 0, "size": GIB, "missing_bytes": 5}, {"offset": GIB, "size": GIB, "missing_bytes": 5}], 2 * GIB, "image_incomplete"),
    ([{"offset": GIB, "size": GIB, "missing_bytes": 5}, {"offset": 0, "size": GIB, "missing_bytes": 5}], 2 * GIB, "image_incomplete"),
    ([{"offset": 0, "size": GIB, "missing_bytes": 5}, {"offset": GIB, "size": GIB}], 2 * GIB, "file_system_larger"),
    ([{"offset": None, "size": GIB, "missing_bytes": 5}], 2 * GIB, "image_incomplete"),  # not known: the stronger word
    ([{"offset": 0, "missing_bytes": 5}], 2 * GIB, "image_incomplete"), ([{"offset": 0, "size": GIB, "missing_bytes": 5}], None, "image_incomplete"),
    ([{"offset": 0, "size": GIB, "missing_bytes": -5}], 2 * GIB, None), ([{"offset": 0, "size": GIB, "missing_bytes": 0}], 2 * GIB, None)])
def test_a_partition_made_smaller_is_no_cut_image(volumes, size, flag):
    note = srv._image_cut("d", {"image": "raw", "size": size, "volumes": [{"label": str(i), **v} for i, v in enumerate(volumes)]})
    assert note == {"file_system_larger": srv.FILE_SYSTEM_LARGER_NOTE, "image_incomplete": srv.IMAGE_MISSING_BYTES_NOTE, None: None}[flag]
    assert srv._images_cut == ({"d": flag} if flag else {})


async def test_a_real_partition_smaller_than_its_file_system(call, cdexp_env, tmp_path):
    data = gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ufs2.img.gz").read_bytes())
    lead = bytearray(MIB)
    struct.pack_into("<B3xB3xII", lead, 446, 0, 0x83, 2048, len(data) * 3 // 4 // 512)
    lead[510:512] = b"\x55\xaa"
    (tmp_path / "small.dd").write_bytes(lead + data + bytes(MIB))
    subprocess.run([str(CDEXP), "add", "smallerpart", str(tmp_path / "small.dd")], env=cdexp_env, check=True, capture_output=True)
    if "volume-missing-bytes" not in (await srv._features() or []):
        pytest.skip("this cdexp does not say that a file system is larger than its place")
    info = await call("cdexp_disk_info", disk="smallerpart")
    assert info["file_system_larger_note"] == srv.FILE_SYSTEM_LARGER_NOTE and "image_incomplete_note" not in info
    flagged = await call("cdexp_flagged")
    assert {"flag": "file_system_larger", "disk": "smallerpart"} in flagged["flagged"] and "file_system_larger" in flagged["notes"]
    assert await _flags(call) == []
