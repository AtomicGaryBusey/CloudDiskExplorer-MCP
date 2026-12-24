"""Backlog items 87, 88 and 89 (cdexp 4c06bef6).

87. xfs-slack-recovery: XFS slack rows carry carved and xfs_recovery (inode, inode_low32, offset_in_directory), so
    d289cae's count (rows with no carved) missed them; they are counted by xfs_recovery, and the note says no inode only
    where there is none. slack-name-404: a 404 for such a path (ext and XFS) has slack_name true and inode: a fixed note
    in _describe, with a pointer to @N built from the integer alone; find's under_note and the /etc doubt read it as no
    absence. The packages and capture checks keep it as an absence (they ask for a live file).
88. fat-active-copy and exfat-no-bitmap: the hashed diff's whole-volume excludes take nothing off where cdexp reads a
    FAT that is not the current one (FAT32 mirroring off with another FAT active; exFAT TexFAT), or, with deleted, an
    exFAT volume with no allocation bitmap. Deleted exFAT rows read with no free check (and an older index's "clusters
    in use again" on such a volume) are counted on ls, find and stat.
89. The rest of 4c06bef6 a client reads: descriptions."""
from __future__ import annotations

import re

import gzip
import lzma
import shutil
import struct
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, FIXTURES, ToolFailed
from test_batchA import OPTIONS
from test_items8183 import REAL_ONE_NAME, _gate, _shared
from test_items8586 import _xfs_ls, _xfs_slack
from test_round26 import _features
from test_round28 import _real_features

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

REAL_FAT_DOUBT = srv._fat_copy_doubt


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_ls_indexed", "_tool_flags", "_results_read", "_exfat_bitmap"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


def _recovered(rows: list[dict], inodes: list) -> list[dict]:
    """XFS slack rows as cdexp 4c06bef6's API gives them: carved and xfs_recovery added."""
    return [{**r, "carved": "a deleted name left in a free region of this folder's own directory blocks, ...",
             "xfs_recovery": {"inode": inode, "inode_low32": 12345, "offset_in_directory": 96}}
            for r, inode in zip(rows, inodes)]


# -- 87: cdexp's side, read from its source --------------------------------------------------------------------------

def test_cdexp_declares_both_features_and_gives_the_fields():
    assert {"xfs-slack-recovery", "slack-name-404", "slack-name-404-hive", "exfat-no-bitmap",
            "fat-active-copy"} <= set(_real_features())
    state = (CDEXP_SRC / "cdexp" / "gui" / "state.py").read_text(encoding="utf-8")
    # the keys xfs_recovery is built from (cdexp b28f61cd added live_namesake after them: compared as a set)
    keys = re.search(r'found\["xfs_recovery"\] = \{k: extra\.get\(k\) for k in \(([^)]*)\)', state)
    assert keys and {"inode", "inode_low32", "offset_in_directory"} <= set(re.findall(r'"([a-z0-9_]+)"', keys[1]))
    server = (CDEXP_SRC / "cdexp" / "gui" / "server.py").read_text(encoding="utf-8")
    assert "slack_name=True" in server
    index = (CDEXP_SRC / "cdexp" / "index.py").read_text(encoding="utf-8")
    assert f'READ_UNCHECKED = ("{srv.EXFAT_UNCHECKED_MARK}' in index
    assert f'"{srv.EXFAT_IN_USE}"' in index


# -- 87: XFS slack rows with xfs_recovery ----------------------------------------------------------------------------

async def test_rows_with_xfs_recovery_are_counted_and_ask_nothing(call, monkeypatch):
    # The failing case before this change: d289cae counted only rows with no carved, and 4c06bef6's rows carry it, so
    # the page said nothing of them.
    asked = _xfs_ls(monkeypatch, indexed=2, slack=_recovered(_xfs_slack(3), [655505, 655506, 655507]))
    srv._journal_looked.add(("lab", "1"))  # its journal asked about before, as once for every volume
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert out["xfs_slack_rows"] == 3 and out["xfs_slack_note"] == srv.XFS_SLACK_RECOVERY_NOTE
    assert "xfs_slack_without_inode" not in out
    assert ("disks", "lab") not in asked  # xfs_recovery is XFS's own field: the file system is not asked
    assert "no inode number" not in srv.XFS_SLACK_RECOVERY_NOTE


async def test_a_row_with_no_inode_left_is_counted_apart(call, monkeypatch):
    _xfs_ls(monkeypatch, indexed=0, slack=_recovered(_xfs_slack(3), [655505, None, "0"]))
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert out["xfs_slack_rows"] == 3 and out["xfs_slack_without_inode"] == 2
    assert out["xfs_slack_without_inode_note"] == srv.XFS_NO_INODE_NOTE


async def test_a_row_with_xfs_recovery_and_no_carved_is_counted_once(call, monkeypatch):
    rows = [{**r, "xfs_recovery": {"inode": 5}} for r in _xfs_slack(2)]
    _xfs_ls(monkeypatch, indexed=0, slack=rows)
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert out["xfs_slack_rows"] == 2 and out["xfs_slack_note"] == srv.XFS_SLACK_RECOVERY_NOTE


async def test_metadata_of_another_shape_is_not_kept(monkeypatch):
    async def get(*segments, params=None):
        return {"fields": None}, {}

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    assert await srv._no_bitmap("x", "0") is False and srv._exfat_bitmap == {}


async def test_an_older_cdexps_rows_keep_the_older_note(call, monkeypatch):
    _xfs_ls(monkeypatch, indexed=1, slack=_xfs_slack(2))
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert out["xfs_slack_rows"] == 2 and out["xfs_slack_note"] == srv.XFS_SLACK_NOTE


async def test_ext_rows_are_still_not_counted(call, monkeypatch):
    rows = [{**r, "carved": "...", "ext_recovery": {"inode": 12}} for r in _xfs_slack(2)]
    _xfs_ls(monkeypatch, indexed=1, slack=rows, fs_type="ext")
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert "xfs_slack_rows" not in out


@pytest.mark.parametrize("value, number", [(7, 7), ("9007199254740993", 9007199254740993), (0, None), (True, None),
                                           (None, None), (-3, None), ("7x", None), (2.0, None)])
def test_an_inode_is_read_strictly(value, number):
    assert srv._inode_given(value) == number


async def test_xfs_recovery_is_a_field_and_in_the_summary(call, monkeypatch):
    _xfs_ls(monkeypatch, indexed=0, slack=_recovered(_xfs_slack(1), [655505]))
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf", fields=["xfs_recovery"])
    assert out["entries"][0]["xfs_recovery"]["inode"] == 655505
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert out["entries"][0]["xfs_recovery"]["inode"] == 655505  # the summary keeps it, as ext_recovery


# -- 87: a 404 for a slack name's path ------------------------------------------------------------------------------

def _slack(inode=..., flag=True):
    extra = {"slack_name": flag, **({} if inode is ... else {"inode": inode})}
    return CdexpApiError(404, "not_found", "not found: /leaf/gone.txt (a deleted name ...)", extra)


@pytest.mark.parametrize("error, words", [
    (_slack(655505), srv.SLACK_404_NOTE + srv.SLACK_404_INODE.format(inode=655505)),
    (_slack(None), srv.SLACK_404_NOTE + srv.SLACK_404_NO_INODE),
    (_slack(), srv.SLACK_404_NOTE),
    (_slack(True), srv.SLACK_404_NOTE),
    (_slack("12; rm"), srv.SLACK_404_NOTE),
    (_slack(655505, flag="true"), None),
    (CdexpApiError(400, "bad_request", "x", {"slack_name": True, "inode": 5}), None),
])
def test_the_404_note_reads_cdexps_flag_and_the_integer_only(error, words):
    text = srv._describe(error)
    if words is None:
        assert srv.SLACK_404_NOTE not in text
    else:
        assert text.endswith("; " + words)
        assert "rm" not in text.replace("not found", "")


PATH_TOOLS = [("cdexp_stat", {"path": "/leaf/gone.txt"}), ("cdexp_read_file", {"path": "/leaf/gone.txt"}),
              ("cdexp_open_inner", {"path": "/leaf/gone.txt"}),
              ("cdexp_registry", {"hive": "/leaf/gone.txt"})]  # cdexp ff679557, slack-name-404-hive


def _not_found(monkeypatch, error):
    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["open-inner", "registry", "slack-name-404", "slack-name-404-hive"]}, {}
        if segments == ("disks",):
            return [{"name": "d", "description": "/images/d.dd"}], {}
        raise error

    async def post(*segments, body=None):
        raise error

    async def feats():
        return ["open-inner", "registry", "slack-name-404", "slack-name-404-hive"]

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_features", feats)


@pytest.mark.parametrize("tool, args", PATH_TOOLS)
async def test_every_path_tool_passes_the_note_on(call, monkeypatch, tool, args):
    _not_found(monkeypatch, _slack(655505))
    with pytest.raises(ToolFailed) as failed:
        await call(tool, disk="d", volume="1", **args)
    assert srv.SLACK_404_NOTE in str(failed.value) and "@655505" in str(failed.value)


async def test_batch_items_carry_the_note(call, monkeypatch):
    _not_found(monkeypatch, _slack(None))
    out = await call("cdexp_read_files", disk="d", volume="1", paths=["/leaf/gone.txt"])
    assert srv.SLACK_404_NOTE in out["items"][0]["error"]
    out = await call("cdexp_hash_files", disk="d", volume="1", paths=["/leaf/gone.txt"])
    assert srv.SLACK_404_NOTE in str(out)


async def test_find_under_a_slack_folder_claims_no_absence(call, monkeypatch):
    # Before: "there is no such folder on this volume", of a folder whose name its parent's blocks still hold.
    async def get(*segments, params=None):
        if segments[-1] == "find":
            return [], {}
        if segments[-1] == "entry":
            raise _slack(4242)
        if segments == ("info",):
            return {"features": ["find-filters"]}, {}
        if segments == ("disks", "web"):
            return {"volumes": [{"label": "2", "fs_type": "ext"}]}, {}
        if segments == ("jobs",):
            return [], {}
        raise AssertionError(segments)

    async def server_side(disk, volume):
        return True

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_find_filters_server_side", server_side)
    out = await call("cdexp_find", disk="web", volume="2", under="/home/gone")
    assert out["under_note"] == srv.UNDER_SLACK_NOTE


async def test_a_deleted_etc_is_said(monkeypatch):
    # Before: a 404 that was not unread gave no etc_note, so accounts' none found read as the volume's.
    async def fs_type(disk, volume):
        return "ext"

    async def get(*segments, params=None):
        raise _slack(12)

    monkeypatch.setattr(srv, "_fs_type", fs_type)
    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._etc_doubt("web", "2") == {"etc_note": srv.ETC_SLACK_NOTE}


async def test_the_packages_check_keeps_a_slack_name_as_no_live_file(monkeypatch):
    # Decided: the check asks for a live dpkg or rpm file, and a slack name is a deleted one: still False, cached.
    async def fs_type(disk, volume):
        return "ext4"

    async def generation():
        return 1

    async def get(*segments, params=None):
        raise _slack(12)

    monkeypatch.setattr(srv, "_fs_type", fs_type)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    assert await srv._volume_check("pc", "1", "linux-packages") is False
    assert len(srv._has_cache) == 1


async def test_the_capture_check_keeps_a_slack_name_as_no_live_capture(monkeypatch):
    async def post(*segments, body=None):
        raise _slack(12)

    monkeypatch.setattr(srv.client, "post", post)
    assert await srv._captures_among("pc", "1", ["/u/a.pcap"]) == []


# -- 88: the hashed diff's gate on FAT and exFAT ----------------------------------------------------------------------

def _meta(monkeypatch, fs, fields=None, error=None, listings=None):
    """The real gate (one name a file, no shared extents) on a FAT or exFAT side, with the volume's metadata."""
    monkeypatch.setattr(srv, "_fat_copy_doubt", REAL_FAT_DOUBT)
    _gate(monkeypatch, listings or {("a", "/VMs"): ([_shared("/VMs/a.vmdk", 100, 5, [])], False)}, fs)
    inner = srv.client.get
    asked = []

    async def get(*segments, params=None):
        if segments[-1] == "metadata":
            asked.append(segments)
            if error is not None:
                raise error
            return {"fs_type": fs, "fields": fields, "notes": []}, {}
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    return asked


@pytest.mark.parametrize("fs, fields, deleted, doubt", [
    ("fat", {"fat_mirroring": False, "active_fat": 1}, False, True),  # FAT 2 current, FAT 1 read: stale
    ("fat", {"fat_mirroring": False, "active_fat": 1}, True, True),
    ("fat", {"fat_mirroring": False, "active_fat": 0}, True, False),  # mirroring off, FAT 1 kept current
    ("fat", {"fat_mirroring": True, "active_fat": None}, True, False),
    ("fat", {"active_fat": 2}, True, False),  # not exactly false: as before
    ("fat", {"fat_mirroring": False, "active_fat": True}, True, False),
    ("fat", {}, True, False),  # FAT12/16, or a cdexp before 4c06bef6
    ("exfat", {"active_fat": 1, "allocation_bitmap": True}, False, True),  # TexFAT: the second FAT is the active one
    ("exfat", {"active_fat": 0, "allocation_bitmap": False}, True, True),  # no bitmap: a deleted file read unchecked
    ("exfat", {"active_fat": 0, "allocation_bitmap": False}, False, False),  # live chains do not use the bitmap
    ("exfat", {"active_fat": 0, "allocation_bitmap": None}, True, False),
    ("exfat", {"active_fat": True, "allocation_bitmap": True}, True, False),
    ("exfat", {"active_fat": 0, "allocation_bitmap": True}, True, False),
])
async def test_a_stale_fat_or_no_bitmap_takes_nothing_off(monkeypatch, fs, fields, deleted, doubt):
    # The failing case before this change: 100 bytes taken off whatever the metadata said.
    _meta(monkeypatch, fs, fields)
    doubts: list = []
    off = await srv._excluded_bytes("a", "1", ["/VMs/*"], deleted=deleted, fat_doubt=doubts)
    assert off == (0 if doubt else 100) and doubts == ([True] if doubt else [])


@pytest.mark.parametrize("fs", ["ntfs", "ext", None])
async def test_other_file_systems_ask_no_metadata(monkeypatch, fs):
    asked = _meta(monkeypatch, fs, {"fat_mirroring": False, "active_fat": 1})
    assert await REAL_FAT_DOUBT("a", "1", True) is False and asked == []


@pytest.mark.parametrize("meta_error", [CdexpApiError(409, "not_indexed", "x"), RuntimeError("no answer")])
async def test_metadata_that_cannot_be_read_keeps_todays_estimate(monkeypatch, meta_error):
    _meta(monkeypatch, "exfat", error=meta_error)
    assert await srv._excluded_bytes("a", "1", ["/VMs/*"], deleted=True) == 100


@pytest.mark.parametrize("fields", [None, ["x"]])
async def test_metadata_with_no_fields_keeps_todays_estimate(monkeypatch, fields):
    _meta(monkeypatch, "exfat", fields)
    assert await srv._excluded_bytes("a", "1", ["/VMs/*"], deleted=True) == 100


async def test_a_logical_or_folder_side_is_unchanged(monkeypatch):
    # cdexp's own totals are sums of the entries' logical sizes, matched file by file: no chain read in them.
    asked = _meta(monkeypatch, "exfat", {"active_fat": 1, "allocation_bitmap": False})
    assert await srv._excluded_bytes("a", "1", ["/VMs/*"], logical=True, deleted=True) == 100
    assert asked == []


@pytest.mark.parametrize("sides, words", [(("a",), "side A"), (("b",), "side B"), (("a", "b"), "sides A and B"),
                                          ((), None)])
async def test_the_refusal_says_why_nothing_was_taken_off(monkeypatch, sides, words):
    _meta(monkeypatch, "fat", {"fat_mirroring": False, "active_fat": 1})

    async def doubt(disk, volume, deleted):
        return disk in sides

    async def root(disk, volume, given=None):
        return "/"

    monkeypatch.setattr(srv, "_fat_copy_doubt", doubt)
    monkeypatch.setattr(srv, "_tm_root", root)
    refused = await srv._diff_hash_refusal("a", "1", {**OPTIONS, "hash": True, "exclude": ["/VMs/*"]})
    assert refused.startswith("not started")
    if words is None:
        assert "FAT" not in refused
    else:
        assert srv.FAT_COPY_SENTENCE.format(sides=words) in refused


def test_the_items_86_rule_is_kept_where_a_bitmap_was_read():
    # d289cae pinned that FAT and exFAT read a deleted entry only from free clusters; exFAT with no bitmap is now the
    # known exception, read with no free check (its label says so: counted below), and the gate takes nothing off.
    assert REAL_ONE_NAME is not None and "exfat" in srv.ONE_NAME_FS


# -- 88: deleted exFAT rows read with no free check ------------------------------------------------------------------

def _exfat_rows(*contents, kind="file"):
    return [{"path": f"/trash/f{i}", "name": f"f{i}", "kind": kind, "deleted": True, "ref": 100 + i,
             "exfat_recovery": {"cluster": 9, "contents": c}} for i, c in enumerate(contents)]


def _ls_rows(monkeypatch, rows, bitmap=False, meta_error=None):
    asked = []

    async def get(*segments, params=None):
        if segments[-1] == "ls":
            return rows, {"X-Cdexp-Truncated": "0"}
        if segments[-1] == "metadata":
            asked.append(segments)
            if meta_error is not None:
                raise meta_error
            return {"fs_type": "exfat", "fields": {"allocation_bitmap": bitmap, "active_fat": 0}, "notes": []}, {}
        if segments[-1] == "entry":
            return rows[0], {}
        if segments == ("disks", "x"):
            return {"volumes": [{"label": "0", "fs_type": "exfat"}]}, {}
        raise AssertionError(segments)

    async def generation():
        return 1

    async def next_calls(*args, **kwargs):
        return {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_next_calls", next_calls)
    _features(monkeypatch, ["find-filters"])
    return asked


async def test_rows_read_with_no_free_check_are_counted(call, monkeypatch):
    unchecked = srv.EXFAT_UNCHECKED_MARK + ": the volume has no allocation bitmap cdexp could read, ..."
    asked = _ls_rows(monkeypatch, _exfat_rows(unchecked, "contiguous and free", unchecked))
    out = await call("cdexp_ls", disk="x", volume="0", path="/trash")
    assert out["exfat_unchecked_rows"] == 2 and out["exfat_unchecked_note"] == srv.EXFAT_UNCHECKED_NOTE
    assert "exfat_relabel_rows" not in out and asked == []  # no "clusters in use again" row: nothing asked


@pytest.mark.parametrize("bitmap, kind, said", [(False, "file", True), (True, "file", False), (None, "file", False),
                                                (False, "dir", False)])
async def test_an_older_label_on_a_volume_with_no_bitmap_is_counted(call, monkeypatch, bitmap, kind, said):
    asked = _ls_rows(monkeypatch, _exfat_rows("clusters in use again", "clusters in use again", kind=kind), bitmap)
    out = await call("cdexp_ls", disk="x", volume="0", path="/trash")
    assert (out.get("exfat_relabel_rows") == 2) is said
    assert (out.get("exfat_relabel_note") == srv.EXFAT_RELABEL_NOTE) is said
    assert len(asked) == (0 if kind == "dir" else 1)


async def test_the_bitmap_answer_is_kept_and_an_error_is_not(call, monkeypatch):
    asked = _ls_rows(monkeypatch, _exfat_rows("clusters in use again"))
    for _ in range(2):
        out = await call("cdexp_ls", disk="x", volume="0", path="/trash")
        assert out["exfat_relabel_rows"] == 1
    assert len(asked) == 1
    srv._exfat_bitmap.clear()
    asked = _ls_rows(monkeypatch, _exfat_rows("clusters in use again"), meta_error=RuntimeError("no"))
    for _ in range(2):
        out = await call("cdexp_ls", disk="x", volume="0", path="/trash")
        assert "exfat_relabel_rows" not in out
    assert len(asked) == 2 and srv._exfat_bitmap == {}


async def test_a_live_row_is_never_counted(call, monkeypatch):
    rows = _exfat_rows(srv.EXFAT_UNCHECKED_MARK + ": ...")
    rows[0]["deleted"] = False
    _ls_rows(monkeypatch, rows)
    out = await call("cdexp_ls", disk="x", volume="0", path="/trash")
    assert "exfat_unchecked_rows" not in out


async def test_find_says_it_of_the_page_it_shows(call, monkeypatch):
    unchecked = srv.EXFAT_UNCHECKED_MARK + ": ..."
    rows = _exfat_rows(unchecked, unchecked, unchecked)
    _ls_rows(monkeypatch, rows)

    async def select(*args, **kwargs):
        return rows, False, True

    monkeypatch.setattr(srv, "_select", select)
    out = await call("cdexp_find", disk="x", volume="0", pattern="*", offset=1, limit=1)
    assert out["exfat_unchecked_rows"] == 1 and out["exfat_unchecked_note"] == srv.EXFAT_UNCHECKED_NOTE


async def test_stat_says_it_too(call, monkeypatch):
    _ls_rows(monkeypatch, _exfat_rows(srv.EXFAT_UNCHECKED_MARK + ": ..."))
    out = await call("cdexp_stat", disk="x", volume="0", path="/trash/f0")
    assert out["exfat_unchecked_rows"] == 1 and out["entry"]["path"] == "/trash/f0"


# -- 87 and 88 against cdexp itself ----------------------------------------------------------------------------------

@pytest.fixture
def added(cdexp_env):
    """Saves images as disks for one test, and removes them after it (other tests list the session's disks)."""
    names: list[str] = []

    def add(name, image):
        subprocess.run([str(CDEXP), "add", name, str(image)], env=cdexp_env, check=True, capture_output=True)
        names.append(name)

    yield add
    for name in names:
        subprocess.run([str(CDEXP), "remove", name], env=cdexp_env, check=True, capture_output=True)


def _no_bitmap(src: bytes) -> bytes:
    """cdexp's own way (tests/test_exfat.py): the allocation bitmap's directory entry (0x81) marked not in use."""
    data = bytearray(src)
    (heap,), (root,) = struct.unpack_from("<I", data, 88), struct.unpack_from("<I", data, 96)
    sector, cluster = 1 << data[108], 1 << (data[108] + data[109])
    at = heap * sector + (root - 2) * cluster
    first = next(i for i in range(0, cluster, 32) if data[at + i] == 0x81)
    data[at + first] = 0x01
    return bytes(data)


async def test_exfat_with_no_bitmap_through_cdexp(call, added, tmp_path, monkeypatch):
    image = tmp_path / "nobitmap.img"
    image.write_bytes(_no_bitmap(gzip.decompress((FIXTURES / "exfat.img.gz").read_bytes())))
    added("nobitmap", image)
    info = await call("cdexp_volume_info", disk="nobitmap", volume="0")
    assert info["fields"]["allocation_bitmap"] is False
    await call("cdexp_index_volume", disk="nobitmap", volume="0", rebuild=True, wait_seconds=60)
    out = await call("cdexp_ls", disk="nobitmap", volume="0", path="/trash", deleted="only")
    assert out["exfat_unchecked_rows"] >= 1
    stat = await call("cdexp_stat", disk="nobitmap", volume="0", path="/trash/deleted.bin")
    assert stat["exfat_unchecked_rows"] == 1
    monkeypatch.setattr(srv, "_fat_copy_doubt", REAL_FAT_DOUBT)
    assert await srv._fat_copy_doubt("nobitmap", "0", True) is True
    assert await srv._fat_copy_doubt("nobitmap", "0", False) is False
    assert await srv._fat_copy_doubt("exfat", "0", True) is False  # the same image with its bitmap


async def test_the_disks_added_here_are_gone_after(call):
    names = {d.get("name") for d in (await call("cdexp_list_disks"))["disks"]}
    assert not names & {"nobitmap", "xfsslack"}


async def test_xfs_slack_rows_and_their_404_through_cdexp(call, added, tmp_path):
    source = FIXTURES / "xfs-deleted.img.xz"
    if not source.is_file():
        pytest.skip("cdexp's XFS fixture is not here")
    image = tmp_path / "xfs.img"
    with lzma.open(source) as src, open(image, "wb") as dst:
        shutil.copyfileobj(src, dst)
    added("xfsslack", image)
    await call("cdexp_index_volume", disk="xfsslack", volume="0", rebuild=True, wait_seconds=120)
    out = await call("cdexp_ls", disk="xfsslack", volume="0", path="/leaf", deleted="only", limit=50)
    gone = {e["path"]: e for e in out["entries"]}
    assert out["xfs_slack_rows"] == len(gone) >= 1 and out["xfs_slack_note"] == srv.XFS_SLACK_RECOVERY_NOTE
    path = "/leaf/leaf-entry-number-17.txt"
    inode = gone[path]["xfs_recovery"]["inode"]
    assert isinstance(inode, int) and inode > 0 and gone[path]["ref"] is None
    # Where the note says that the inode's times are: apart from the name with slack-inode-fields (cdexp f92685b1)
    apart = "slack-inode-fields" in (await srv._features() or [])
    dated = [e for e in gone.values() if (e["xfs_recovery"].get("inode_fields") if apart else e).get("modified" if apart else "mtime")]
    assert dated and "inode_fields" in srv.XFS_SLACK_RECOVERY_NOTE
    assert not apart or not any(e.get("mtime") for e in gone.values())
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_stat", disk="xfsslack", volume="0", path=path)
    assert srv.SLACK_404_NOTE + srv.SLACK_404_INODE.format(inode=inode) in str(failed.value)
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_stat", disk="xfsslack", volume="0", path="/leaf/never-there.txt")
    assert srv.SLACK_404_NOTE not in str(failed.value)


# -- 89: descriptions ------------------------------------------------------------------------------------------------

def test_the_descriptions_name_the_new_fields():
    assert "allocation_bitmap" in srv.cdexp_volume_info.__doc__ and "fat_mirroring" in srv.cdexp_volume_info.__doc__
    assert "xfs_recovery" in srv.cdexp_ls.__doc__


def test_the_notes_are_fixed_words():
    for note in (srv.XFS_SLACK_RECOVERY_NOTE, srv.XFS_NO_INODE_NOTE, srv.SLACK_404_NOTE, srv.SLACK_404_NO_INODE,
                 srv.UNDER_SLACK_NOTE, srv.ETC_SLACK_NOTE, srv.EXFAT_UNCHECKED_NOTE, srv.EXFAT_RELABEL_NOTE,
                 srv.FAT_COPY_SENTENCE.replace("{sides}", ""), srv.SLACK_404_INODE.replace("{inode}", "")):
        assert "{" not in note and "}" not in note
