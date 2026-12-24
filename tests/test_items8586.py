"""Backlog items 85 and 86.

85. cdexp 759d82d (feature xfs-slack-names): on XFS, ls of a live folder kept in blocks ends with the deleted names left
    in its directory blocks' free regions, paged and counted as ext's. cdexp's API row has no carved and no inode
    number (its entry_json gives them on ext only), ref and size are null, and the path is in no index. ls counts such
    rows (xfs_slack_rows, a fixed note), and find's deleted "only" on XFS points at xfs-deleted and at ls.
86. With the diff's deleted, an excluded live file's bytes taken off the volume while a deleted entry the diff hashes
    reads the same clusters. Measured: no such case. On FAT and exFAT cdexp reads a deleted entry's clusters only while
    every one of them is free (so never a live file's, excluded or not); everywhere else the gate already takes nothing
    off with deleted where deleted entries are indexed (items 78 and 81)."""
from __future__ import annotations

import sys

import os

import struct
import subprocess
from urllib.parse import quote

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_items8183 import SHARED, _gate, _shared
from test_round26 import _features
from test_round28 import _real_features
from test_unread_slack import CRAFTED, SLACK_UNREAD, unread

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_ls_indexed", "_tool_flags", "_results_read"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


XFS_COUNT = ("{n} deleted name(s) from this folder's directory blocks' slack, after its {m} indexed entries; each names "
             "an inode (xfs-deleted reads its old blocks)")
XFS_CAP = "more deleted names than 4096: the rest are not listed"
FEATURES = ["ext-deleted-entries", srv.LS_SLACK_PAGED, srv.LS_SLACK_COUNTS, srv.UNREAD_FLAG, "xfs-slack-names",
            "xfs-deleted", "find-filters"]


def _xfs_slack(n: int, start: int = 0) -> list[dict]:
    """XFS slack rows as cdexp 759d82d's API gives them (checked on its xfs-deleted fixture): deleted, ref and size null,
    times the free inode's, and no carved or inode."""
    return [{"path": f"/leaf/gone-{i}.txt", "name": f"gone-{i}.txt", "kind": "file", "size": None, "ref": None,
             "deleted": True, "mtime": "2026-10-31T23:50:15.222239004Z"} for i in range(start, start + n)]


def _xfs_ls(monkeypatch, indexed: int, slack: list[dict], fs_type="xfs", note=None, unread_flag="0", features=None,
            fs_fails=False):
    """cdexp 759d82d's ls on a block folder: its indexed entries, then the slack rows, paged within limit, with the
    headers on a page reaching past the indexed entries."""
    live = [{"path": f"/leaf/f{i}", "name": f"f{i}", "kind": "file", "ref": 100 + i, "size": 1, "deleted": False}
            for i in range(indexed)]
    every = live + slack
    asked: list = []

    async def get(*segments, params=None):
        asked.append(segments)
        if segments[-1] == "ls":
            at, limit = params["offset"], params["limit"]
            page = every[at:at + limit]
            headers = {"X-Cdexp-Truncated": "1" if at + len(page) < len(every) else "0", "X-Cdexp-Unread": unread_flag}
            if at + limit > indexed:
                headers.update({"X-Cdexp-Indexed": str(indexed), "X-Cdexp-Slack-Names": str(len(slack)),
                                "X-Cdexp-Slack-State": "read"})
                said = note if note is not None else XFS_COUNT.format(n=len(slack), m=indexed) if slack else None
                if said:
                    headers["X-Cdexp-Note"] = quote(said)
            return page, headers
        if segments == ("disks", "lab"):
            if fs_fails:
                raise RuntimeError("no answer")
            return {"volumes": [{"label": "1", "fs_type": fs_type}]}, {}
        raise AssertionError(segments)

    async def next_calls(*args, **kwargs):
        return {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_next_calls", next_calls)
    _features(monkeypatch, FEATURES if features is None else features)
    return asked


# -- 85: XFS slack rows on ls ------------------------------------------------------------------------------------------

def test_cdexp_declares_the_feature():
    assert srv.XFS_SLACK_FEATURE == "xfs-slack-names" and "xfs-slack-names" in _real_features(burns=True)


async def test_xfs_slack_rows_are_counted_with_a_fixed_note(call, monkeypatch):
    # Before this change an XFS page of slack rows said nothing of them: ref and size null, no carved, no inode, and a
    # path cdexp_stat answers not found for (checked on cdexp 759d82d's fixture).
    _xfs_ls(monkeypatch, indexed=3, slack=_xfs_slack(2))
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf", limit=10)
    assert out["xfs_slack_rows"] == 2 and out["xfs_slack_note"] == srv.XFS_SLACK_NOTE
    # paged and counted as ext's, by cdexp's headers: nothing here keys them on ext
    assert out["total"] == 5 and out["slack_state"] == "read" and out["next_offset"] is None
    assert out["note"] == XFS_COUNT.format(n=2, m=3) and "not_read" not in out
    assert [e["path"] for e in out["entries"][-2:]] == ["/leaf/gone-0.txt", "/leaf/gone-1.txt"]


async def test_xfs_slack_rows_page_as_cdexp_gives_them(call, monkeypatch):
    _xfs_ls(monkeypatch, indexed=3, slack=_xfs_slack(5))
    seen, offset, counts = [], 0, []
    while offset is not None:
        out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf", limit=3, offset=offset)
        seen += [e["path"] for e in out["entries"]]
        counts.append(out.get("xfs_slack_rows"))
        offset = out["next_offset"]
    assert seen == [f"/leaf/f{i}" for i in range(3)] + [f"/leaf/gone-{i}.txt" for i in range(5)]
    assert counts == [None, 3, 2]  # each page counts its own rows only


@pytest.mark.parametrize("fs_type", ["ext", "ntfs", None])
async def test_other_file_systems_get_no_xfs_note(call, monkeypatch, fs_type):
    _xfs_ls(monkeypatch, indexed=1, slack=_xfs_slack(2), fs_type=fs_type)
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert "xfs_slack_rows" not in out and "xfs_slack_note" not in out


async def test_a_deleted_row_with_a_ref_is_not_counted(call, monkeypatch):
    rows = _xfs_slack(3)
    rows[1]["ref"] = 4242
    _xfs_ls(monkeypatch, indexed=0, slack=rows)
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert out["xfs_slack_rows"] == 2


async def test_ext_slack_rows_carry_carved_and_ask_nothing_more(call, monkeypatch):
    rows = [{**r, "carved": "a deleted name left in this folder's own directory blocks ...",
             "ext_recovery": {"inode": 12}} for r in _xfs_slack(2)]
    asked = _xfs_ls(monkeypatch, indexed=1, slack=rows, fs_type="ext")
    srv._journal_looked.add(("lab", "1"))  # its journal asked about before, as once for every volume
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert "xfs_slack_rows" not in out
    assert ("disks", "lab") not in asked  # the file system is asked only for rows that could be XFS's


async def test_live_rows_ask_nothing(call, monkeypatch):
    asked = _xfs_ls(monkeypatch, indexed=4, slack=[])
    srv._journal_looked.add(("lab", "1"))
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert "xfs_slack_rows" not in out and ("disks", "lab") not in asked


async def test_a_file_system_not_known_never_fails_the_listing(call, monkeypatch):
    _xfs_ls(monkeypatch, indexed=1, slack=_xfs_slack(2), fs_fails=True)
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert len(out["entries"]) == 3 and "xfs_slack_rows" not in out


async def test_deleted_only_counts_the_rows_the_page_shows(call, monkeypatch):
    # Found on the way: with deleted "only" the scan holds every deleted row, and the counts read its first rows, not the
    # page's. An ext row giving a shared inode number on the first row, the page from offset 1: before, counted 1.
    ext = [{"path": f"/leaf/e{i}", "name": f"e{i}", "kind": "file", "ref": None, "deleted": True, "carved": "...",
            "ext_recovery": {"inode": 7, "inode_names": 2 if i == 0 else 1}} for i in range(3)]
    _xfs_ls(monkeypatch, indexed=1, slack=ext, fs_type="ext")
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf", deleted="only", offset=1, limit=2)
    assert [e["path"] for e in out["entries"]] == ["/leaf/e1", "/leaf/e2"]
    assert "shared_inode_rows" not in out
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf", deleted="only", offset=0, limit=1)
    assert out["shared_inode_rows"] == 1
    xfs = _xfs_slack(4)
    _xfs_ls(monkeypatch, indexed=2, slack=xfs)
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf", deleted="only", offset=3, limit=5)
    assert out["xfs_slack_rows"] == 1 and out["total"] == 4


# -- 85: the unread note's forms on XFS --------------------------------------------------------------------------------

XFS_TAILS = ["; " + XFS_CAP, f"; {SLACK_UNREAD}: boom", f"; {SLACK_UNREAD}: x; {XFS_CAP}"]


def test_cdexp_sends_the_unread_flag_on_every_ls_answer():
    # Why SLACK_NOTE_FORM takes no XFS form: the XFS notes come only from a cdexp that also sends X-Cdexp-Unread on
    # every ls answer, which _not_read reads before any note.
    source = (CDEXP_SRC / "cdexp" / "gui" / "server.py").read_text(encoding="utf-8")
    assert 'told["X-Cdexp-Unread"] = "1" if unread else "0"' in source
    assert "(xfs-deleted reads its old blocks)" in source


@pytest.mark.parametrize("folder", CRAFTED)
@pytest.mark.parametrize("tail", XFS_TAILS)
@pytest.mark.parametrize("features", [FEATURES, []])
async def test_no_folder_name_hides_an_unread_xfs_folder(monkeypatch, folder, tail, features):
    _features(monkeypatch, features)
    assert await srv._not_read("1", quote(unread(folder) + tail)) is True
    assert await srv._not_read("1", quote(unread("this directory", why=folder) + tail)) is True


@pytest.mark.parametrize("folder", CRAFTED[:7])
async def test_an_unread_xfs_folder_with_a_crafted_name_is_not_read_on_ls(call, monkeypatch, folder):
    _xfs_ls(monkeypatch, indexed=1, slack=_xfs_slack(2), note=unread(folder) + "; " + XFS_CAP, unread_flag="1")
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert out["not_read"] is True and out["xfs_slack_rows"] == 2


# -- 85: find's deleted "only" on XFS ----------------------------------------------------------------------------------

@pytest.mark.parametrize("features, expected", [
    (["xfs-deleted", "xfs-slack-names", "find-filters"], "xfs+ls"),
    (["xfs-deleted", "find-filters"], "xfs"),
    (["find-filters"], "plain"),
])
async def test_find_deleted_only_on_xfs_points_at_xfs_deleted(call, indexed_ntfs, monkeypatch, features, expected):
    # Before this change: NO_DELETED_NOTE (search the raw bytes) whatever cdexp offered on XFS
    async def fs(disk, volume):
        return "xfs"

    monkeypatch.setattr(srv, "_fs_type", fs)
    _features(monkeypatch, features)
    out = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such-name*", deleted="only")
    assert out["deleted_note"] == {"xfs+ls": srv.NO_DELETED_XFS_NOTE + srv.NO_DELETED_XFS_LS,
                                   "xfs": srv.NO_DELETED_XFS_NOTE, "plain": srv.NO_DELETED_NOTE}[expected]
    assert "xfs-deleted" in srv.NO_DELETED_XFS_NOTE and "cdexp_ls" in srv.NO_DELETED_XFS_LS


def test_the_ls_description_names_xfs():
    assert "On XFS (cdexp 759d82d+)" in srv.cdexp_ls.__doc__ and "xfs_slack_rows" in srv.cdexp_ls.__doc__


# -- 86: deleted entries and excluded files ----------------------------------------------------------------------------

def _fat12(path, slots):
    """A 1.44 MB FAT12 image: X.BIN live on clusters 2 and 3, and the given deleted 8.3 entries (name, first cluster,
    size) after it, cluster 5 holding E's."""
    img = bytearray(2880 * 512)
    struct.pack_into("<3s8sHBHBHHBHHHII", img, 0, b"\xEB\x3C\x90", b"MSDOS5.0", 512, 1, 1, 2, 224, 2880, 0xF0, 9, 18,
                     2, 0, 0)
    img[38], img[54:62], img[510:512] = 0x29, b"FAT12   ", b"\x55\xAA"
    fat = bytearray(9 * 512)
    fat[0:6] = bytes([0xF0, 0xFF, 0xFF, 0x03, 0xF0, 0xFF])  # entries 0, 1, then 2 -> 3, 3 -> end
    for copy in range(2):
        img[512 + copy * len(fat):512 + (copy + 1) * len(fat)] = fat
    root = 19 * 512
    entries = [(b"X       BIN", 2, 1024)] + slots
    for i, (name, cluster, size) in enumerate(entries):
        e = bytearray(32)
        e[0:11], e[11] = name, 0x20
        struct.pack_into("<HHHI", e, 22, 0x6000, 0x5921, cluster, size)  # time, date, first cluster, size
        if i:
            e[0] = 0xE5
        img[root + 32 * i:root + 32 * (i + 1)] = e
    data = 33 * 512
    img[data:data + 1024] = b"X" * 1024
    img[data + 3 * 512:data + 4 * 512] = b"E" * 512
    path.write_bytes(img)
    return root


def test_fat_never_reads_a_deleted_entrys_clusters_that_a_live_file_holds(tmp_path):
    # The measurement for item 86: a deleted entry naming an excluded live file's clusters is not read by cdexp (its
    # contents are "clusters in use again"), so a diff with deleted hashes nothing of them there; one on free clusters
    # is read. cdexp's own FAT reader, run on a crafted image.
    image = tmp_path / "fat.img"
    root = _fat12(image, [(b"DGONE   BIN", 2, 1024), (b"EGONE   BIN", 5, 512)])
    env = {"CDEXP_CONFIG": str(tmp_path / "config"), "CDEXP_CACHE": str(tmp_path / "cache"), "PATH": "/usr/bin:/bin"}
    if sys.platform == "win32":  # Python needs these to start there, and cdexp's Path.home() needs USERPROFILE
        env.update({k: os.environ[k] for k in ("SYSTEMROOT", "USERPROFILE") if k in os.environ})
    over = subprocess.run([str(CDEXP), "cat", str(image), f"@{root + 32}"], env=env, capture_output=True)
    free = subprocess.run([str(CDEXP), "cat", str(image), f"@{root + 64}"], env=env, capture_output=True)
    live = subprocess.run([str(CDEXP), "cat", str(image), f"@{root}"], env=env, capture_output=True)
    assert over.stdout == b"" and b"clusters in use again" in over.stderr
    assert free.stdout == b"E" * 512 and live.stdout == b"X" * 1024


@pytest.mark.parametrize("fs", ["fat", "exfat"])
async def test_with_deleted_fat_and_exfat_still_take_excluded_files_off(monkeypatch, fs):
    rows = [_shared("/VMs/a.vmdk", 100, 5, [])]
    _gate(monkeypatch, {("a", "/VMs"): (rows, False)}, fs)
    assert await srv._excluded_bytes("a", "1", ["/VMs/*"], deleted=True) == 100


@pytest.mark.parametrize("fs", ["ntfs", "udf", "refs", None])
async def test_with_deleted_where_deleted_entries_are_read_anywhere_nothing_is_taken_off(monkeypatch, fs):
    # NTFS reads a deleted record's runs wherever they point: an excluded live file's clusters too. Items 78 and 81's
    # rules already take nothing off there with deleted, which is item 86's guard; without deleted, shared takes it off.
    rows = [_shared("/VMs/a.vmdk", 100, 5, [])]
    _gate(monkeypatch, {("a", "/VMs"): (rows, False)}, fs, features=SHARED)
    assert await srv._excluded_bytes("a", "1", ["/VMs/*"], deleted=True) == 0
    assert await srv._excluded_bytes("a", "1", ["/VMs/*"], deleted=False) == 100


async def test_a_live_row_with_no_ref_is_not_counted(call, monkeypatch):
    rows = _xfs_slack(2)
    rows[0]["deleted"] = False
    _xfs_ls(monkeypatch, indexed=0, slack=rows)
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf")
    assert out["xfs_slack_rows"] == 1


async def test_only_the_rows_a_page_fits_are_counted(call, monkeypatch):
    rows = [{**r, "path": "/leaf/" + "n" * 900 + str(i), "name": "n" * 900 + str(i)} for i, r in
            enumerate(_xfs_slack(120))]
    _xfs_ls(monkeypatch, indexed=0, slack=rows)
    out = await call("cdexp_ls", disk="lab", volume="1", path="/leaf", limit=120)
    assert out.get("stopped") == "page_budget" and out["xfs_slack_rows"] == len(out["entries"]) < 120
