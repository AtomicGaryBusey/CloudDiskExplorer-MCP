"""cdexp_flagged says how many volumes of a disk cdexp recognised and could not read: a number, never their description."""

from __future__ import annotations

import gzip
import struct
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_1223_counts import _listed

import clouddiskexplorer_mcp.server as srv

FLAG = "volumes_not_read"
WHY = "type=0xa5 EVIDENCE (not readable yet: UFS/FFS, recognised by its superblock but not read: division)"
CONTAINER = "EVIDENCE (APFS container, its volumes not listed: no checkpoint)"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_flag_checked", "_flag_failed"):
        monkeypatch.setattr(srv, name, {})
    for name in ("_journal_behind", "_journal_unknown"):
        monkeypatch.setattr(srv, name, set())


def _volume(label="0", description=WHY, fs_type=None):
    return {"label": label, "description": description, "fs_type": fs_type}


async def test_flagged_counts_them_by_disk_and_gives_no_text(call, monkeypatch):
    _listed(monkeypatch, [])
    srv._problems_listed("e", [_volume()])
    srv._problems_listed("d", [_volume(), _volume("1", "NTFS", "ntfs"), _volume("2", CONTAINER)])
    out = await call("cdexp_flagged")
    assert out["flagged"] == [{"flag": FLAG, "disk": "d", "count": 2}, {"flag": FLAG, "disk": "e", "count": 1}]
    assert out["notes"] == {FLAG: srv.FLAG_NOTES[FLAG]} and "EVIDENCE" not in str(out)


@pytest.mark.parametrize("volume, unread", [
    (_volume(), True), (_volume(description=CONTAINER), True), (_volume(description="ZFS pool, not readable yet: x"), True),
    (_volume(fs_type="ufs"), False),  # opened all the same
    (_volume(description="type=0x82 (Linux swap)"), False), (_volume(description="Bitlocker-encrypted, locked: unlock it here"), False),
    (_volume(description=None), False), (_volume(description=[WHY]), False), (_volume("0@replayed"), False),
    ({"description": WHY}, False), ("odd", False)])
def test_what_counts(volume, unread):
    srv._problems_listed("d", [volume])
    assert bool(srv._volumes_unread) == unread


def test_one_read_later_has_no_flag():
    srv._problems_listed("d", [_volume(), _volume("1")])
    srv._problems_listed("d", None)
    srv._problems_listed("d", [_volume(fs_type="ufs"), _volume("1")])
    assert list(srv._volumes_unread) == [("d", "1")]


def test_another_disk_of_that_name_does_not_keep_them():
    srv._volumes_unread.update({("d", "0"): True, ("e", "0"): True})
    srv._forget_disk_facts("d")
    assert list(srv._volumes_unread) == [("e", "0")]


@pytest.fixture
def damaged(cdexp_env, tmp_path):
    """Two partitions: a UFS volume whose superblocks, both, cannot be right, and a whole one."""
    whole = gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ufs2.img.gz").read_bytes())
    bad = bytearray(whole)
    for at in 8192, 16384:
        bad[at + 16:at + 20] = b"\xff" * 4  # where the inodes are
    data, places = bytearray(2048 * 512), []
    for one in bad, whole:
        places.append((len(data) // 512, len(one) // 512))
        data += bytes(one) + bytes(-len(one) % (2048 * 512))
    for n, place in enumerate(places):
        struct.pack_into("<B3xB3xII", data, 446 + 16 * n, 0, 0x83, *place)
    data[510:512] = b"\x55\xaa"
    path = tmp_path / "two.img"
    path.write_bytes(data)
    subprocess.run([str(CDEXP), "add", "ufsdamaged", str(path)], env=cdexp_env, check=True, capture_output=True)
    return "ufsdamaged"


@pytest.mark.parametrize("seen_by", ["cdexp_disk_info", "cdexp_index_volume", "cdexp_ls"])
async def test_a_volume_that_cannot_be_read_is_flagged(call, damaged, seen_by):
    volumes = (await call("cdexp_disk_info", disk=damaged))["volumes"]
    unread = [v["label"] for v in volumes if v["fs_type"] is None]
    if len(unread) != 1:
        pytest.skip("this cdexp opens the volume by numbers that cannot be right")
    whole = next(v["label"] for v in volumes if v["fs_type"] == "ufs")
    if seen_by != "cdexp_disk_info":  # an agent that goes straight to the whole volume
        srv._volumes_unread.clear()
        srv._journal_looked.clear()
        await call("cdexp_index_volume", disk=damaged, volume=whole, wait_seconds=60)
        if seen_by == "cdexp_ls":
            srv._volumes_unread.clear()
            srv._journal_looked.clear()
            await call("cdexp_ls", disk=damaged, volume=whole, path="/")
    flags = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == FLAG]
    assert flags == [{"flag": FLAG, "disk": damaged, "count": 1}]


PROBLEM = {**_volume(), "problems": ["damaged"], "problem_count": 1}


def _seen():
    return [(f["flag"], f.get("volume"), f.get("count")) for f in srv._journal_flags()]


BOTH = [("volume_problems", "0", 1), (FLAG, None, 1)]


@pytest.mark.parametrize("later, kept", [
    ([], False), ([_volume("1", "NTFS", "ntfs")], False),  # a whole list, without it
    (None, True), ({}, True), ("0", True), (["odd"], True), ([{"description": WHY}], True), ([_volume(3)], True)])  # no list, or a malformed one
def test_a_volume_that_a_later_list_does_not_have_keeps_no_flag(later, kept):
    srv._problems_listed("d", [PROBLEM])
    srv._problems_listed("e", [PROBLEM])
    srv._problems_listed("d", later)
    assert [k for k in srv._volume_problems if k[0] == "d"] == [k for k in srv._volumes_unread if k[0] == "d"] == ([("d", "0")] if kept else [])
    assert ("e", "0") in srv._volume_problems and ("e", "0") in srv._volumes_unread


def test_a_list_given_while_the_source_does_not_answer_takes_none_off():
    srv._problems_listed("d", [PROBLEM])
    srv._problems_listed("d", [], waiting={"seconds": 3})
    assert _seen() == BOTH
    srv._problems_listed("d", [])
    assert _seen() == []


async def test_flags_go_with_the_volume_in_the_disks_own_answer(call, monkeypatch):
    _listed(monkeypatch, [])
    real, lists = srv.client.get, [[PROBLEM], []]

    async def get(*segments, params=None):
        if segments == ("disks", "d"):
            return {"name": "d", "size": 4096, "volumes": lists.pop(0)}, {}
        return await real(*segments, **({"params": params} if params else {}))

    monkeypatch.setattr(srv.client, "get", get)
    for flags in (["volume_problems", FLAG], []):
        await call("cdexp_disk_info", disk="d")
        assert [f["flag"] for f in (await call("cdexp_flagged"))["flagged"]] == flags


@pytest.mark.parametrize("seen_by", [
    lambda call: call("cdexp_disk_info", disk="d"), lambda call: srv._index_problems("d", "0"), lambda call: srv._journal_look("d", "0")])
@pytest.mark.parametrize("waiting", [None, {"seconds": 3}])
async def test_each_reader_of_the_list_says_whether_the_source_answered(call, monkeypatch, seen_by, waiting):
    real = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "d"):
            return {"name": "d", "size": 4096, "volumes": [], "source_waiting": waiting}, {}
        return await real(*segments, **({"params": params} if params else {}))

    await call("cdexp_server_info")  # cdexp's features are known
    monkeypatch.setattr(srv.client, "get", get)
    srv._problems_listed("d", [PROBLEM])
    await seen_by(call)
    assert _seen() == (BOTH if waiting else [])


HEALTHY = {"label": "0", "problems": [], "fs_type": "ntfs", "description": "NTFS"}


@pytest.mark.parametrize("volumes, waiting", [
    ([HEALTHY], {"seconds": 3}), ([HEALTHY, "odd"], None), (["odd", HEALTHY], None), ([HEALTHY, {"label": 1}], None), ([HEALTHY, {}], None)])
def test_an_answer_that_is_not_whole_takes_nothing_off_the_same_volume(volumes, waiting):
    """Codex's review of c3b322c0: only the first clearing was guarded, not the rows after it."""
    srv._problems_listed("d", [PROBLEM])
    before = dict(srv._volume_problems), dict(srv._volumes_unread)
    srv._problems_listed("d", volumes, waiting)
    assert (srv._volume_problems, srv._volumes_unread) == before and _seen() == BOTH
    srv._problems_listed("d", [HEALTHY])  # a whole one does
    assert _seen() == []


@pytest.mark.parametrize("waiting, count", [({"seconds": 3}, 5), (None, 2)])
def test_what_an_answer_that_is_not_whole_says_is_added(waiting, count):
    srv._problems_listed("d", [{"label": "0", "problem_count": 5}])
    srv._problems_listed("d", [{"label": "0", "problem_count": 2}, {"label": "1", "problem_count": 3}], waiting)
    assert srv._volume_problems == {("d", "0"): count, ("d", "1"): 3}


def test_a_restarted_cdexps_disk_keeps_none():
    srv._problems_listed("d", [PROBLEM])
    assert _seen() == BOTH
    srv._forget_disk_facts("d")  # what a new generation's first answer for another disk of that name calls
    assert _seen() == []
