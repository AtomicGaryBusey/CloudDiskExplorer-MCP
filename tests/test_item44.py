"""Backlog (2026-11-12), items 44 and 45: paces and partial reads.

44 (cdexp fc58473): with nonzero-bytes-read a nonzero-map pace is its summary's bytes_read over its time; with
outage-waited-seconds a job whose reads waited keeps its pace from its whole time (the slow side) where the wait is at
most WAITED_SHARE_MAX of it, never from its time less the wait (which errs fast).
45: cdexp_read_file and cdexp_read_files still cut give the bytes before the cut, marked partial; cdexp_hash_files,
cdexp_file_types' path items and the capture check read on from a cut, and fail (never a partial hash or type) when still
cut or when the end is not known; cdexp_server_info says so where download-range-to-eof is not declared."""
from __future__ import annotations

import hashlib

import pytest
from test_batchC import _lnk_job, _map_job, _map_summary
from test_item42 import EOF_FEATURES, LONGER, OLD_FEATURES, SIZE, _file, _read_file
from test_r1110b import GIB
from test_r1110c import LNK_ROWS
from test_round26 import _done, _job
from test_round28 import _generation

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_lnk_pace", "_nonzero_pace", "_prefetch_pace"):
        monkeypatch.setattr(srv, name, {})


# -- 44: _pace_spoiled --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("job, summary, known, spoiled", [
    ({}, {}, False, False),
    ({}, {}, True, False),  # declared, absent: no read waited
    ({"read_failures": 1}, {}, True, True),
    ({}, {"read_failures": 1, "outage_waited_seconds": 0.1}, True, True),
    ({"reads_recovered": 1}, {}, False, True),  # waits of unknown length
    ({}, {"reads_recovered": 1}, False, True),
    ({"reads_recovered": 1, "outage_waited_seconds": 25}, {}, True, False),  # the share's bound is inclusive
    ({"reads_recovered": 1, "outage_waited_seconds": 25.1}, {}, True, True),
    ({"reads_recovered": 1}, {"outage_waited_seconds": 10}, True, False),  # the summary's where the job has none
    ({"outage_waited_seconds": 10}, {"outage_waited_seconds": 90}, True, False),  # the job's first
    ({"outage_waited_seconds": 90}, {"outage_waited_seconds": 10}, True, True),
    ({"outage_waited_seconds": True}, {}, True, True),
    ({"outage_waited_seconds": "1"}, {}, True, True),
    ({"outage_waited_seconds": None}, {}, True, True),
    ({"outage_waited_seconds": -0.1}, {}, True, True),
    ({"outage_waited_seconds": 0}, {}, True, False),
    ({"outage_waited_seconds": float("nan")}, {}, True, True),
    ({"outage_waited_seconds": 10}, {}, False, False),  # without the feature the field is not read
])
def test_a_jobs_waits_spoil_its_pace_only_past_a_quarter_of_its_time(job, summary, known, spoiled):
    assert srv._pace_spoiled(job, summary, 100.0, known) is spoiled


def test_a_wait_longer_than_the_job_is_not_a_measure():
    assert srv._pace_spoiled({"outage_waited_seconds": 101}, {}, 100.0, True)  # past the share, so no own check
    assert srv.WAITED_SHARE_MAX == 0.25


def test_a_kept_pace_is_the_whole_time_never_the_time_less_the_wait():
    srv._job_options["1-1"] = {}
    srv._keep_lnk_pace(_lnk_job(reads_recovered=1, outage_waited_seconds=5.0), 3, {"files": 10}, True)
    assert srv._lnk_pace == {("pc", "1"): (2.0, 120.0)}  # 20 s over 10 files, not 15 s
    srv._keep_lnk_pace(_lnk_job(started=121.0, finished=141.0, reads_recovered=1), 3, {"files": 10}, False)
    assert srv._lnk_pace[("pc", "1")][1] == 120.0  # no feature: discarded as before


@pytest.mark.parametrize("waited, kept", [(75.0, True), (75.1, False)])
def test_prefetch_keeps_a_short_waits_pace_from_its_whole_time(waited, kept):
    srv._job_options["1-5"] = {}
    job = {"id": "1-5", "disk": "pc", "started": 100.0, "finished": 400.0, "reads_recovered": 2,
           "outage_waited_seconds": waited}
    srv._keep_prefetch_pace(job, 100, {"files": 100}, True)
    assert srv._prefetch_pace == ({"pc": (3.0, 400.0)} if kept else {})
    srv._keep_prefetch_pace(job, 100, {"files": 100})
    assert ("pc" in srv._prefetch_pace) is kept  # unchanged without the feature: no new pace


def test_a_maps_wait_is_judged_by_its_whole_time():
    srv._keep_nonzero_pace(_map_job(outage_waited_seconds=25.0), _map_summary(reads_recovered=1), False, True)
    assert srv._nonzero_pace[("pc", "1")][0] == 2 * GIB / 100
    srv._nonzero_pace.clear()
    srv._keep_nonzero_pace(_map_job(outage_waited_seconds=25.0), _map_summary(reads_recovered=1), False, False)
    assert srv._nonzero_pace == {}
    srv._keep_nonzero_pace(_map_job(outage_waited_seconds=25.5), _map_summary(), False, True)
    assert srv._nonzero_pace == {}


# -- 44: nonzero-map's bytes_read ---------------------------------------------------------------------------------------

def test_a_maps_pace_is_its_bytes_read_where_declared():
    srv._keep_nonzero_pace(_map_job(), _map_summary(bytes_read=3 * GIB), True)
    # review of the 2026-11-12 backlog work: the share is of what was read (it had stayed the span's, 0.5)
    assert srv._nonzero_pace[("pc", "1")] == (3 * GIB / 100, pytest.approx(1 / 3), 100.0)
    srv._nonzero_pace.clear()
    srv._keep_nonzero_pace(_map_job(), _map_summary(bytes_read=3 * GIB))  # not declared: the span
    assert srv._nonzero_pace[("pc", "1")][0] == 2 * GIB / 100


@pytest.mark.parametrize("value", [True, False, -1, "3221225472", 3.0 * GIB, None])
def test_a_bytes_read_that_is_not_a_count_leaves_the_span(value):
    srv._keep_nonzero_pace(_map_job(), _map_summary(bytes_read=value), True)
    assert srv._nonzero_pace[("pc", "1")][0] == 2 * GIB / 100


def test_bytes_read_of_zero_is_a_count():
    srv._keep_nonzero_pace(_map_job(), _map_summary(bytes_read=0), True)
    assert srv._nonzero_pace == {}  # under PACE_MIN_BYTES: no pace


def test_the_bytes_minimum_is_on_what_was_read():
    small = _map_summary(scanned_to=srv.PACE_MIN_BYTES - 1, bytes_read=srv.PACE_MIN_BYTES)
    srv._keep_nonzero_pace(_map_job(), small, True)
    assert srv._nonzero_pace[("pc", "1")][0] == srv.PACE_MIN_BYTES / 100
    srv._nonzero_pace.clear()
    srv._keep_nonzero_pace(_map_job(), _map_summary(bytes_read=srv.PACE_MIN_BYTES - 1), True)
    assert srv._nonzero_pace == {}


# -- 44: _finished asks cdexp's features ---------------------------------------------------------------------------------

@pytest.mark.parametrize("features, pace", [
    (["nonzero-map", "nonzero-bytes-read", "outage-waited-seconds"], 4 * GIB / 100),
    (["nonzero-map", "outage-waited-seconds"], 2 * GIB / 100),
    (["nonzero-map", "nonzero-bytes-read"], None),
])
async def test_a_finished_map_reads_both_features(monkeypatch, features, pace):
    rows = [{"offset": 0, "length": 4096, "end": 4096, "disk_offset": 1 << 20}]
    summary = _map_summary(bytes_read=4 * GIB, reads_recovered=1, outage_waited_seconds=1.0)
    _job(monkeypatch, rows, "nonzero-map", features, place=("pc", "1"), summary=summary)
    _generation(monkeypatch)
    await srv._finished({**_done("nonzero-map", volume="1"), "started": 0.0, "finished": 100.0})
    assert srv._nonzero_pace.get(("pc", "1"), (None,))[0] == pace


@pytest.mark.parametrize("features, kept", [(["lnk", "outage-waited-seconds"], True), (["lnk"], False)])
async def test_a_finished_lnk_job_reads_the_wait_feature(monkeypatch, features, kept):
    _job(monkeypatch, LNK_ROWS, "lnk", features, place=("pc", "1"),
         summary={"files": 10, "reads_recovered": 1, "outage_waited_seconds": 2.0})
    _generation(monkeypatch)
    srv._job_options["1-1"] = {}
    await srv._finished({**_done("lnk", volume="1"), "started": 100.0, "finished": 120.0})
    assert (("pc", "1") in srv._lnk_pace) is kept


@pytest.mark.parametrize("features, kept", [(["prefetch", "outage-waited-seconds"], True), (["prefetch"], False)])
async def test_a_finished_prefetch_job_reads_the_wait_feature(monkeypatch, features, kept):
    rows = [{"executable": f"A{i}.EXE"} for i in range(10)]
    _job(monkeypatch, rows, "prefetch", features, place=("pc", "1"),
         summary={"files": 10, "reads_recovered": 1, "outage_waited_seconds": 2.0})
    _generation(monkeypatch)
    srv._job_options["1-1"] = {}
    await srv._finished({**_done("prefetch", volume="1"), "started": 100.0, "finished": 120.0})
    assert ("pc" in srv._prefetch_pace) is kept


# -- 45: read_file and read_files still cut -----------------------------------------------------------------------------

async def test_a_partial_read_says_what_and_where(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [3, 0, 0])
    out = await _read_file()
    assert out["partial_note"] == srv.PARTIAL_READ_NOTE and "[read_failed]" in out["read_error_message"]
    assert out["read_retries"] >= 1 and "truncated_note" not in out


async def test_a_ranged_partial_read_cuts_at_the_files_offset(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [2, 0, 0])
    out = await _read_file(offset=50, max_bytes=300)
    assert out["partial"] is True and out["bytes"] == 32 and out["cut_at"] == 82
    assert out["data"] == LONGER[50:82].decode()


async def test_a_cut_before_the_window_is_still_an_error(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [3], features=())  # no read on: 48 bytes, all before offset 60
    with pytest.raises(srv.ToolError, match=r"\[read_failed\]"):
        await _read_file(offset=60)


async def test_a_read_whose_end_is_not_known_is_not_partial(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [3], features=OLD_FEATURES)
    out = await _read_file()
    assert "partial" not in out and out["truncated"] is None and out["bytes"] == SIZE


async def test_a_read_cut_after_its_window_is_whole(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [3, 0, 0])
    out = await _read_file(max_bytes=20)  # the window and its extra byte came before the cut
    assert "partial" not in out and out["truncated"] is True


async def test_read_files_partial_item_carries_the_short_note(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [3, 0, 0])
    out = await srv.cdexp_read_files(disk="d", volume="0", paths=["/f"], max_bytes_each=4096, encoding="latin-1")
    [item] = out["items"]
    assert item["partial_note"] == srv.PARTIAL_READ_SHORT and item["read_error"] == "read_failed"
    assert item["truncated"] is None and item["data"] == LONGER[:48].decode()


async def test_read_files_cut_that_cannot_be_read_on_is_partial_too(monkeypatch):
    asked = _file(monkeypatch, LONGER, SIZE, 16, [3], features=())
    out = await srv.cdexp_read_files(disk="d", volume="0", paths=["/f"], max_bytes_each=4096)
    [item] = out["items"]
    assert item["partial"] is True and item["bytes"] == 48 and asked == [(None, None)]


def test_a_cut_with_no_code_says_unknown():
    out = srv._partial_read({"error": srv.CdexpApiError(0, "", "cut")}, 5, b"ab", "n")
    assert out["read_error"] == "unknown" and out["cut_at"] == 7
    assert srv._partial_read({}, 0, b"ab", "n") == {}


# -- 45: hash_files ------------------------------------------------------------------------------------------------------

async def _hash(**kw):
    return await srv.cdexp_hash_files(**{"disk": "d", "volume": "0", "paths": ["/f"], "max_bytes": 1 << 20,
                                         "crc32": False, **kw})


async def test_hash_files_reads_on_from_a_cut_to_the_whole_files_hash(monkeypatch):
    asked = _file(monkeypatch, LONGER, len(LONGER), 16, [3])
    [item] = (await _hash())["items"]
    assert item["sha256"] == hashlib.sha256(LONGER).hexdigest() and item["bytes"] == len(LONGER)
    assert item["read_retries"] == 1 and asked == [(None, None), (48, None)]


@pytest.mark.parametrize("script, features", [
    ([3, 0, 0], EOF_FEATURES),  # still cut
    ([3], OLD_FEATURES),  # read on, but the range's end is not known
    ([3], ()),  # cannot be read on
])
async def test_hash_files_never_hashes_part_of_a_file(monkeypatch, script, features):
    _file(monkeypatch, LONGER, SIZE, 16, script, features=features)
    [item] = (await _hash())["items"]
    assert "sha256" not in item and "[read_failed]" in item["error"]


async def test_hash_files_whole_has_no_retries(monkeypatch):
    _file(monkeypatch, LONGER, SIZE, 16, [])
    [item] = (await _hash())["items"]
    assert item["sha256"] == hashlib.sha256(LONGER).hexdigest() and "read_retries" not in item


async def test_hash_files_reads_on_within_its_time(monkeypatch):
    seen = {}
    real = srv._download_resumed

    def spy(disk, volume, body, ticket, deadline, cut, resumable, **kw):
        seen["left"] = deadline - srv.time.monotonic()
        return real(disk, volume, body, ticket, deadline, cut, resumable, **kw)

    _file(monkeypatch, LONGER, SIZE, 16, [])
    monkeypatch.setattr(srv, "_download_resumed", spy)
    await _hash(max_seconds=900)  # backlog item 46: the call's max_seconds, not a fixed time a file
    assert 895 < seen["left"] <= 900 and srv.HASH_SECONDS == 3600


# -- 45: file types and the capture check ----------------------------------------------------------------------------------

PCAP = bytes.fromhex("d4c3b2a1020004000000000000000000ffff000001000000") + b"\0" * 40


async def _types(**kw):
    return await srv.cdexp_file_types(**{"disk": "d", "volume": "0", "items": [srv.TypeItem(path="/f")], **kw})


async def test_a_type_read_cut_is_read_on(monkeypatch):
    _file(monkeypatch, PCAP, len(PCAP), 8, [2])
    [item] = (await _types())["items"]
    assert item["type"] == "pcap" and item["read_retries"] == 1


@pytest.mark.parametrize("script, features", [([2, 0, 0], EOF_FEATURES), ([2], OLD_FEATURES), ([2], ())])
async def test_a_type_read_still_cut_is_an_error(monkeypatch, script, features):
    _file(monkeypatch, PCAP, len(PCAP), 8, script, features=features)
    [item] = (await _types())["items"]
    assert "type" not in item and "[read_failed]" in item["error"]


async def test_a_capture_head_cut_is_read_on(monkeypatch):
    _file(monkeypatch, PCAP, len(PCAP), 4, [2])
    assert await srv._captures_among("d", "0", ["/f"]) == ["/f"]


@pytest.mark.parametrize("script, features", [([2, 0, 0], EOF_FEATURES), ([2], ())])
async def test_a_capture_head_still_cut_is_unknown(monkeypatch, script, features):
    _file(monkeypatch, PCAP, len(PCAP), 4, script, features=features)
    assert await srv._captures_among("d", "0", ["/f"]) is None


async def test_a_capture_check_reads_on_within_its_time(monkeypatch):
    seen = {}
    real = srv._download_resumed

    def spy(disk, volume, body, ticket, deadline, cut, resumable, **kw):
        seen["left"] = deadline - srv.time.monotonic()
        return real(disk, volume, body, ticket, deadline, cut, resumable, **kw)

    _file(monkeypatch, PCAP, len(PCAP), 4, [])
    monkeypatch.setattr(srv, "_download_resumed", spy)
    await srv._captures_among("d", "0", ["/f"])
    assert srv.CHECK_SECONDS - 5 < seen["left"] <= srv.CHECK_SECONDS == 30  # backlog item 48: the whole check's


# -- 45: cdexp_server_info -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("features, noted", [
    (["download-range", "download-range-to-eof"], False),
    (["download-range"], True),
    (None, True),
    ("download-range-to-eof", True),  # not a list
])
async def test_server_info_says_reads_on_end_in_error_without_the_feature(monkeypatch, features, noted):
    async def get(*segments, params=None):
        return {"version": "1", "find_limit": 5000, "ls_limit": 5000,
                **({"features": features} if features is not None else {})}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await srv.cdexp_server_info()
    assert (out.get("reads_on_note") == srv.SERVER_READS_ON_NOTE) is noted
