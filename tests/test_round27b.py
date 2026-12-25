"""Fixes from the second review of 3e74e67: whole-entry cuts named as text a file name can imitate; a capture named
.dmp is one kind pcap's default reads; images opened inside a secret disk keep its placeholder; a partial scan of a
job's rows never replaces a whole one cached meanwhile; check-volume on FAT and UDF takes false options; evtx free's
estimate says where a measured pace came from."""
from __future__ import annotations

import asyncio
import json

import pytest
from conftest import ToolFailed
from test_round26 import _features, _job
from test_round27 import _evtx_free

import clouddiskexplorer_mcp.server as srv

# -- 1: a whole-entry cut is named as text that file names can imitate ------------------------------------------------

# An ext name may hold " | " and cdexp's whole entry shape after it: one entry reads as two.
FORGED = "a.txt (dir block 3, live, sequence 2, committed 2022-02-02 09:00:00) | key"
NAMES = " | ".join([f"{FORGED} (dir block 40, deleted, sequence 9, committed 2018-03-03 00:00:00)",
                    *(f"f{i}.tmp (dir block {50 + i}, deleted, sequence {i}, committed 2021-01-01 00:00:00)"
                      for i in range(6))])


def test_cut_cells_names_the_rows_cut_by_whole_entries():
    rows = [{"created": "2022-02-02 09:00:00", "names": NAMES}, {"names": "short"},
            {"names": "plain | " + "p" * 300}, {"created": "2022-02-02 09:00:00", "names": NAMES}]
    whole: list[int] = []
    shown, cut = srv._cut_cells(rows, 200, whole)
    assert cut == 3 and whole == [0, 3]  # the plain-cut row (no entry shape) is not named
    assert "entries left out" in shown[0]["names"] and shown[2]["names"].endswith(srv.CELL_CUT_MARK)
    assert srv._cut_cells(rows, 200) == (shown, cut)  # without the list, as before


async def test_job_results_say_whole_entry_cuts_can_be_imitated(call, monkeypatch):
    rows = [{"inode": 1, "names": "x"}, {"inode": 2, "created": "2022-02-02 09:00:00", "names": NAMES}]
    _job(monkeypatch, rows, "ext-deleted", [])
    out = await call("cdexp_job_results", job_id="1-1", max_cell_chars=200)
    assert out["entries_cut_rows"] == [1] and out["entries_cut_note"] == srv.ENTRIES_CUT_NOTE
    assert "file names can imitate" in srv.ENTRIES_CUT_NOTE and "without max_cell_chars" in srv.ENTRIES_CUT_NOTE
    # Positions on the page, also under where (which pages the matching rows).
    out = await call("cdexp_job_results", job_id="1-1", max_cell_chars=200, where={"inode": "2"})
    assert out["entries_cut_rows"] == [0]
    for plain in ({"max_cell_chars": 5000}, {}):
        assert "entries_cut_note" not in await call("cdexp_job_results", job_id="1-1", **plain)


# -- 2: kind pcap's default reads .dmp captures -----------------------------------------------------------------------

@pytest.mark.parametrize("path, noted", [("/u/net.dmp", False), ("/u/NET.DMP", False), ("/u/net.bin", True)])
def test_a_capture_named_dmp_needs_no_path_pointer(path, noted):
    assert srv._unnamed_capture([{"path": path, "file_type": "pcap capture"}]) is noted


def test_dmp_alone_still_offers_no_pcap():
    assert "*.dmp" not in srv.PCAP_PATTERNS  # most .dmp files are crash dumps
    assert "pcap" not in srv._wanted_groups([{"path": "/u/MEMORY.DMP"}])[0]
    assert ".dmp" in srv.PCAP_UNNAMED_NOTE


# -- 3: images opened inside a secret disk keep its placeholder -------------------------------------------------------

REF = "op://Vault/item17/url"
HOST = "acct7.blob.core.windows.net"
INNER = f"inner:URL on {HOST} (its path is not shown)#1:/vm/a.vmdk"  # cdexp _describe of an inner disk on one


def _secret_inner(monkeypatch):
    monkeypatch.setitem(srv._secret_disks, "sec", REF)
    disks = [{"name": "sec", "description": f"URL on {HOST} (its path is not shown)", "transient": True},
             {"name": "case", "description": "/cases/x.E01"}]
    deleted: list = []

    async def get(*segments, params=None):
        if segments == ("disks",):
            return json.loads(json.dumps(disks)), {}
        named = next(d for d in disks if d["name"] == segments[1])
        return {**named, "volumes": [{"label": "1", "fs_type": "ntfs"}]}, {}

    async def post(*segments, body=None):
        parent = segments[1]
        name = {"sec": "inner-c1", "inner-c1": "inner-c2", "case": "inner-s1"}[parent]
        description = INNER if parent != "case" else "inner:case#0:/vm.vmdk"
        disks.append({"name": name, "description": description, "transient": True})
        return {"name": name, "description": description, "volumes": [{"label": "1", "fs_type": "ntfs"}]}

    async def request(method, *segments):
        deleted.append(segments)
        return {"removed": segments[-1]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "request", request)
    _features(monkeypatch, ["open-inner", srv.NESTED_FEATURE])
    return disks


async def test_an_image_inside_a_secret_disk_never_shows_its_host(call, monkeypatch):
    _secret_inner(monkeypatch)
    child = await call("cdexp_open_inner", disk="sec", volume="1", path="/vm/a.vmdk")
    grandchild = await call("cdexp_open_inner", disk="inner-c1", volume="1", path="/a.zip")
    placeholder = srv.SECRET_CHILD_SOURCE.format(ref=REF)
    assert child["description"] == grandchild["description"] == placeholder
    listed = await call("cdexp_list_disks")
    info = await call("cdexp_disk_info", disk="inner-c2")
    assert HOST not in json.dumps([child, grandchild, listed, info]) and info["description"] == placeholder
    assert srv._logged_source("inner-c1", INNER) == placeholder  # the export logs too
    # An image on a saved disk is described as before.
    assert (await call("cdexp_open_inner", disk="case", volume="0", path="/vm.vmdk"))["description"] == \
        "inner:case#0:/vm.vmdk"


async def test_a_closed_or_gone_secret_child_is_forgotten(call, monkeypatch):
    _secret_inner(monkeypatch)
    await call("cdexp_open_inner", disk="sec", volume="1", path="/vm/a.vmdk")
    await call("cdexp_open_inner", disk="inner-c1", volume="1", path="/a.zip")
    await call("cdexp_close_inner", disk="inner-c1")
    assert "inner-c1" not in srv._secret_children and srv._source("inner-c1", "d") == "d"
    assert srv._source("inner-c2", INNER) == srv.SECRET_CHILD_SOURCE.format(ref=REF)  # still open: still covered
    # Another cdexp gui: its disks of that name are others.
    monkeypatch.setattr(srv.client.server, "generation", srv.client.server.generation + 1)
    assert srv._source("inner-c2", "d") == "d"


# -- 4: a partial scan never replaces a whole one cached while it ran --------------------------------------------------

def _slow_job(monkeypatch, total: int, delay: float):
    async def get(*segments, params=None):
        await asyncio.sleep(delay)
        at, limit = int(params["offset"]), int(params["limit"])
        return {"rows": [{"path": f"/f{i}"} for i in range(at, min(total, at + min(limit, 100)))], "total": total}, {}

    async def job_in(job_id):
        return "7"

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_job_in", job_in)


async def test_a_slow_partial_scan_keeps_a_whole_one_cached_meanwhile(monkeypatch):
    _slow_job(monkeypatch, 3000, 0.05)
    whole = srv._wanted_groups([{"path": "/x"}])
    scan = asyncio.create_task(srv._job_wanted_of("1-7", None, None, 0.2))
    await asyncio.sleep(0.02)
    srv._keep_wanted((1, "1-7"), whole, None)  # another call read the job whole
    got = await scan
    assert srv._job_wanted[(1, "1-7")] == (whole, None) and got is whole


async def test_a_scan_that_got_further_is_still_kept(monkeypatch):
    _slow_job(monkeypatch, 3000, 0.01)
    srv._keep_wanted((1, "1-7"), srv._wanted_groups([]), 100)
    scan = asyncio.create_task(srv._job_wanted_of("1-7", None, None, 0.2))
    await asyncio.sleep(0.005)
    srv._keep_wanted((1, "1-7"), srv._wanted_groups([]), 150)  # a where call got a little further meanwhile
    await scan
    assert srv._job_wanted[(1, "1-7")][1] > 150


# -- 5: check-volume on FAT and UDF takes false options -----------------------------------------------------------------

@pytest.mark.parametrize("fs_type", ["fat", "udf", "exfat", "xfs"])
async def test_check_volume_on_fat_or_udf_drops_false_options(call, monkeypatch, fs_type):
    sent: list = []

    async def post(*segments, body=None):
        sent.append(body)
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    async def get(*segments, params=None):
        return {"volumes": [{"label": "0", "size": 1 << 20, "fs_type": fs_type}]}, {}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, [srv.CHECK_VOLUME_FS[fs_type][0]])
    await call("cdexp_run_analysis", disk="x", volume="0", kind="check-volume",
               options={"ram_slack": False, "integrity": False})
    assert sent == [{}]
    with pytest.raises(ToolFailed, match="check-volume on FAT, exFAT, UDF or XFS takes no options"):
        await call("cdexp_run_analysis", disk="x", volume="0", kind="check-volume",
                   options={"ram_slack": False, "integrity": True})
    assert sent == [{}]


# -- nit: evtx free's estimate says a measured pace is this disk's ----------------------------------------------------

async def test_evtx_free_says_a_measured_pace_is_this_disks(call, monkeypatch):
    _evtx_free(monkeypatch, 64 << 30)
    monkeypatch.setitem(srv._search_pace, ("pc", "2"), 40_000_000)
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="evtx", options={"free": True})
    text = str(refused.value)
    assert "minutes at the pace measured on this disk (40.00 MB/s)" in text and "MB/s over a network" not in text
    monkeypatch.delitem(srv._search_pace, ("pc", "2"))
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="evtx", options={"free": True})
    assert "minutes at 2.50 MB/s over a network" in str(refused.value)
