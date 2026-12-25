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


async def test_a_volume_whose_mft_is_lost(call, cdexp_env, tmp_path):
    """cdexp's own NTFS image, with record 0 of $MFT and its copy in $MFTMirr overwritten with zeros."""
    if KIND not in (await srv._features() or []):
        pytest.skip("this cdexp has no mft-search")
    data = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "ntfs-traps.img.gz").read_bytes()))
    sector, per_cluster = struct.unpack_from("<HB", data, 11)
    for at in struct.unpack_from("<QQ", data, 48):  # the clusters of $MFT and of $MFTMirr
        place = at * sector * per_cluster
        assert data[place:place + 4] == b"FILE"
        data[place:place + 1024] = bytes(1024)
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
