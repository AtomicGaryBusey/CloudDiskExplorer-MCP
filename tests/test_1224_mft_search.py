"""cdexp d47f30c2 (mft-search): the NTFS file records found anywhere on a volume, for one whose $MFT is lost."""

from __future__ import annotations

import gzip
import struct
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed, cost_token
from test_nonzero1112 import GIB, LOCAL, REMOTE, _cdexp

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

KIND = "mft-search"
NAMED = ("whole disk; an NTFS boot sector, but no volume opens by it: no record 0. `cdexp mft-search` looks for its records "
         "all over the volume")


def test_the_kind_takes_no_option_and_says_what_a_record_does_not_show():
    assert srv.ANALYSIS_OPTIONS[KIND] == frozenset() and srv.NEWER_KINDS[KIND] == "d47f30c2"
    assert srv.RESULT_FORMATS[KIND] == ["csv", "json"]
    for words in ("needs no index", "at:OFFSET", "reads the whole volume", "not that the file is there now",
                  "likely, not proved", "may be another file's", "Nothing is exported", "hole+LENGTH"):
        assert words in " ".join(srv.ANALYSIS_HELP[KIND].split()), words
    assert KIND in srv.AT_INDEX_FIRST


async def test_it_is_refused_without_its_feature(call, monkeypatch):
    _, posts = _cdexp(monkeypatch, LOCAL)
    with pytest.raises(ToolFailed, match=KIND):
        await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND)
    assert not posts


# -- the cost gate -----------------------------------------------------------------------------------------------------

async def test_a_large_volume_over_a_network_is_refused_until_confirmed(call, monkeypatch):
    _, posts = _cdexp(monkeypatch, REMOTE, 8 * GIB, features=(KIND,))
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND)
    said = str(refused.value)
    assert srv.MFT_SEARCH_REFUSED.format(left=8 * GIB, gib=8.0, when="57 minutes",
                                         pace="at 2.50 MB/s, a typical pace over a network") in said
    assert "nonzero-map" not in said and not posts
    await call("cdexp_run_analysis", disk="pc", volume="1", kind=KIND, confirm_cost=cost_token(said))
    assert [segments[-2:] for segments, _ in posts] == [("analysis", KIND)]


@pytest.mark.parametrize("description, size", [(LOCAL, 64 * GIB), (REMOTE, srv.COST_LARGE)])
async def test_a_local_or_a_small_volume_is_searched(monkeypatch, description, size):
    _cdexp(monkeypatch, description, size, features=(KIND,))
    assert await srv._too_costly("pc", "1", KIND, {}) is None


async def test_a_size_not_known_is_refused_in_its_own_words(monkeypatch):
    async def waits(disk):
        return waiting

    async def slow(*args):
        raise srv.PreStreamTimeout("slow")

    _cdexp(monkeypatch, REMOTE, volumes=[], features=(KIND,), bytes_size=CdexpApiError(404, "no_volume", "none"))
    monkeypatch.setattr(srv, "_source_waits", waits)
    waiting = True
    assert await srv._too_costly("pc", "at:4096", KIND, {}) == srv.COST_WAITING[KIND]
    assert srv.COST_WAITING[KIND].startswith("not started: mft-search")
    waiting = False
    monkeypatch.setattr(srv, "_range_size", slow)
    said = await srv._too_costly("pc", "at:4096", KIND, {})
    assert said == srv.MFT_SEARCH_SIZE_SLOW.format(seconds=srv.RANGE_SIZE_ESTIMATE_SECONDS)


# -- its rows and its offer ----------------------------------------------------------------------------------------------

def test_a_path_of_an_old_record_offers_no_analysis_of_this_volume():
    row = {"path": "/ProgramData/Microsoft/Search/Data/Applications/Windows/Windows.edb"}
    assert srv._wanted_groups([row], "timeline")[0][0]  # a file of the volume does
    assert srv._wanted_groups([row], KIND) == [([], set(), None, {})]


def test_a_path_and_runs_bring_what_qualifies_them():
    assert srv.COLUMNS_WITH[KIND]["path"] == ("path_whole", "path_note")
    assert "note" in srv.COLUMNS_WITH[KIND]["runs"] and "size" in srv.COLUMNS_WITH[KIND]["runs"]
    assert "likely, not proved" in srv.COLUMNS_ADDED_NOTES[KIND]


def test_the_disk_names_the_search_only_where_a_volume_does_not_open():
    lost = {"label": "0", "fs_type": None, "description": NAMED}
    out = srv._mft_search_calls("pc", [lost, {**lost, "label": "1", "fs_type": "ntfs"}, {"label": "2", "description": "x"},
                                       {**lost, "label": None}, "x"])
    assert [c["arguments"] for c in out["mft_search_calls"]] == [{"disk": "pc", "volume": "0", "kind": KIND}]
    assert out["mft_search_note"] == srv.MFT_SEARCH_NOTE
    assert srv._mft_search_calls("pc", None) == {} == srv._mft_search_calls("pc", [{**lost, "fs_type": "ntfs"}])
    many = srv._mft_search_calls("pc", [{**lost, "label": str(n)} for n in range(30)])
    assert len(many["mft_search_calls"]) == srv.MFT_SEARCH_CALLS


def _lost() -> bytearray:
    """cdexp's own NTFS image, with record 0 of $MFT and its copy in $MFTMirr overwritten with zeros."""
    data = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ntfs-traps.img.gz").read_bytes()))
    sector, per_cluster = struct.unpack_from("<HB", data, 11)
    for at in struct.unpack_from("<QQ", data, 48):  # the clusters of $MFT and of $MFTMirr
        place = at * sector * per_cluster
        assert data[place:place + 4] == b"FILE"
        data[place:place + 1024] = bytes(1024)
    return data


async def test_a_volume_whose_mft_is_lost(call, cdexp_env, tmp_path):
    """cdexp's own NTFS image, with record 0 of $MFT and its copy in $MFTMirr overwritten with zeros."""
    if KIND not in (await srv._features() or []):
        pytest.skip("this cdexp has no mft-search")
    data = _lost()
    image = tmp_path / "lost.img"
    image.write_bytes(data)
    subprocess.run([str(CDEXP), "add", "lostmft", str(image)], env=cdexp_env, check=True, capture_output=True)
    info = await call("cdexp_disk_info", disk="lostmft")
    offered = info["mft_search_calls"][0]
    job = await call(offered["tool"], **offered["arguments"], wait_seconds=60)
    assert job["job"]["status"] == "done"
    page = await call("cdexp_job_results", job_id=job["job"]["id"], columns=["path"], limit=500)
    assert page["summary"]["records"] == page["total"] > 50
    assert {"path", "path_whole", "path_note"} <= set(page["rows"][0])
    assert "next_calls" not in page
    whole = [r["path"] for r in page["rows"] if r["path_whole"]]
    assert whole and all(p.startswith("/") for p in whole)


# -- its job as cdexp_search_bytes' recovered (2026-12-25) ----------------------------------------------------------------

RUNNING = {"path": "/a", "kind": "file", "size": "9000", "data": "in runs", "state": "not in use", "path_whole": False}


def test_a_hole_moves_the_place_in_the_file_and_has_none_on_the_volume():
    row = srv._mft_recovered({**RUNNING, "runs": "4096+4096;hole+8192;65536+512"})
    assert (row["data_runs"], row["data_map"]) == ("4096+4096;65536+512", "0@4096+4096;12288@65536+512")
    assert srv._data_map(row) == [(0, 4096, 4096), (12288, 65536, 512)]


@pytest.mark.parametrize("note", ["compressed: the runs hold compressed units", "x; these runs are of the data from cluster 16 of the file on"])
def test_where_the_place_in_the_file_is_not_told_there_is_no_map(note):
    row = srv._mft_recovered({**RUNNING, "runs": "4096+4096", "note": note})
    assert row["data_map"] is None and row["data_runs"] == "4096+4096"
    sparse = srv._mft_recovered({**RUNNING, "runs": "4096+4096", "note": "sparse; encrypted (EFS): the runs hold ciphertext"})
    assert sparse["data_map"] == "0@4096+4096"


@pytest.mark.parametrize("runs", [None, "", "hole+4096", "4096", "x+5", "4096+", "4096+y", "4096+512;", "-1+5", 7, "\u0661+5", "5+\u0661",
                                  "5+" + "9" * 5000, "9" * 5000 + "+5", "hole+" + "9" * 5000, "5+" + "9" * 21])
def test_runs_that_give_no_place_or_are_not_well_formed_place_nothing(runs):
    row = srv._mft_recovered({**RUNNING, "runs": runs, "data_offset": 1})
    assert row["data_runs"] is None and row["data_map"] is None and srv._row_extents(row) is None


@pytest.mark.parametrize("given, path", [({"path": "/d/a"}, "/d/a"), ({"path": None, "name": "a"}, "a"), ({"path": None}, "(no name)")])
def test_a_name_with_no_folder_is_not_shown_as_one_in_the_root(given, path):
    assert srv._recovered_path(srv._mft_recovered({"runs": "0+1", **given})) == path


async def test_matches_are_placed_in_the_records_files(monkeypatch):
    rows = [{**RUNNING, "runs": "4096+4096;hole+8192;65536+512"},
            {**RUNNING, "path": "/packed", "runs": "131072+4096", "note": "compressed: the runs hold compressed units", "path_whole": True},
            {**RUNNING, "path": "/small", "data": "in the record", "runs": None}]

    async def get(*segments, params=None):
        return {"total": 3, "rows": rows}, {}

    monkeypatch.setattr(srv.client, "get", get)
    matches = [{"offset": 65540}, {"offset": 131080}, {"offset": 262144}]
    out = await srv._recovered_in({"id": "1-1", "number": "1", "analysis": KIND, "volume": "0", "base": None}, matches, 10 ** 6)
    assert [m["recovered"] for m in matches] == [
        [{"row": 0, "path": "/a", "kind": "file", "offset_in_file": 12292, "state": "not in use", "path_whole": False,
          "past_size": True}],
        [{"row": 1, "path": "/packed", "kind": "file", "offset_in_file": None, "state": "not in use", "path_whole": True}], []]
    assert out["rows_without_runs"] == 1 and out["rows_without_runs_note"] == srv.MFT_NO_RUNS_NOTE
    assert out["assumption"] == srv.RECOVERED_ASSUMPTIONS[KIND] and out["offset_in_file_note"] == srv.RECOVERED_OFFSET_NOTE
    assert "runs" in rows[0] and "data_map" not in rows[0]  # cdexp's own rows are left as they are


async def test_a_match_in_a_record_names_its_file_first(monkeypatch):
    mft = {**RUNNING, "path": "/$MFT", "runs": "4096+8192", "offset": 4096, "record_size": 1024, "path_whole": True}
    small = {**RUNNING, "path": "/small.txt", "data": "in the record", "runs": None, "offset": "5120", "record_size": 1024}
    odd = [{**small, "path": "/odd", "offset": at, "record_size": size} for at, size in ((None, 1024), (5120, None), ("x", 1024), (5120, 0), (0, None))]

    async def get(*segments, params=None):
        return {"total": 7, "rows": [mft, *odd, small]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    matches = [{"offset": at} for at in (5, 5119, 5120, 6143, 6144)]
    out = await srv._recovered_in({"id": "1-1", "number": "1", "analysis": KIND, "volume": "0", "base": None}, matches, 10 ** 6)
    record = {"row": 6, "path": "/small.txt", "kind": "file", "in_record": True, "record_offset": 5120, "data": "in the record",
              "state": "not in use", "path_whole": False}
    assert matches[2]["recovered"][0] == record == matches[3]["recovered"][0]
    assert [[r["path"] for r in m["recovered"]] for m in matches] == [
        [], ["/$MFT", "/$MFT"], ["/small.txt", "/$MFT"], ["/small.txt", "/$MFT"], ["/$MFT"]]
    assert matches[2]["recovered"][1]["offset_in_file"] == 1024 and "offset_in_file" not in record
    assert "in_record" in out["assumption"] and "in_record" in out["rows_without_runs_note"]


async def test_another_kinds_row_has_no_record(monkeypatch):
    async def get(*segments, params=None):
        return {"total": 1, "rows": [{"path": "/a", "kind": "file", "offset": 0, "record_size": 1024}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    matches = [{"offset": 5}]
    await srv._recovered_in({"id": "1-1", "number": "1", "analysis": "udf-history", "volume": "0", "base": None}, matches, 10 ** 6)
    assert matches[0]["recovered"] == []


def test_its_records_are_not_counted_as_what_was_recovered():
    assert KIND in srv.RECOVERED_ASSUMPTIONS and KIND not in srv.NOT_RECOVERED_KINDS


async def test_a_search_of_a_volume_whose_mft_is_lost_names_the_file(call, cdexp_env, tmp_path):
    if KIND not in (await srv._features() or []):
        pytest.skip("this cdexp has no mft-search")
    data = _lost()
    image = tmp_path / "lostr.img"
    image.write_bytes(data)
    subprocess.run([str(CDEXP), "add", "lostrec", str(image)], env=cdexp_env, check=True, capture_output=True)
    where = {"disk": "lostrec", "volume": "0"}
    job = (await call("cdexp_run_analysis", **where, kind=KIND, wait_seconds=60))["job"]
    page = await call("cdexp_job_results", job_id=job["id"], columns=["path", "runs", "kind", "data"], limit=500)
    whole = bytes(data)
    row, start, at = next((r, start, at) for r in page["rows"] if r["kind"] == "file" and r["runs"] and r["runs"][0].isdigit()
                          and "compressed" not in str(r["note"]) for start in [int(r["runs"].split("+")[0])]
                          for at in range(start + 40, start + 4000, 8) if whole.find(whole[at:at + 16]) == at and whole.find(whole[at:at + 16], at + 1) < 0)
    found = await call("cdexp_search_bytes", **where, pattern=whole[at:at + 16].hex(), hex=True, recovered=job["id"])
    match = next(m for m in found["matches"] if m["offset"] == at)
    named = next(r for r in match["recovered"] if r["path"] == (row["path"] or row["name"]))
    assert named["offset_in_file"] == at - start and "state" in named and found["recovered"]["analysis"] == KIND
    hinted = await call("cdexp_search_bytes", **where, pattern=whole[at:at + 16].hex(), hex=True)
    assert hinted["recovered_job"] == job["id"]
    small = next(r for r in (await call("cdexp_job_results", job_id=job["id"], limit=500, columns=["path", "data", "offset", "kind"],
                                        where={"data": "in the record", "path": {"exists": True}, "kind": "file"}))["rows"])
    name = small["path"].rsplit("/", 1)[-1]
    found = await call("cdexp_search_bytes", **where, pattern=name, encodings=["utf-16le"], start=int(small["offset"]), recovered=job["id"])
    first = found["matches"][0]["recovered"][0]
    assert first["in_record"] and first["path"] == small["path"] and first["record_offset"] == int(small["offset"])
