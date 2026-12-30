"""What a damaged event log lost is said first and flagged, not only in the notes (2026-12-30; cdexp de0861cd)."""

from __future__ import annotations

import io
import subprocess
import tarfile

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_round26 import _done, _job
from test_round28 import _generation

import clouddiskexplorer_mcp.server as srv

LOG = "/Windows/System32/winevt/Logs/Security.evtx: "
COUNTS = "its header counts records 1 to 99, and 3 of them are not read: 7, 8, 9"
MANY = "its header counts records 1 to 99, and 12 of them are not read: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 and 2 more"
GAP = "no whole record in bytes 512 to 700 of it, inside its records: what was there is lost"
GAPS = "no whole record in bytes 512 to 700, bytes 900 to 1000 and 4 more of it, inside its records: what was there is lost"
ZEROS = "all zeros, though the file header counts it; its records are lost"
ENDS = "the file header counts 9 chunk(s), but the file ends at byte 70000, in or before chunk 1: it is cut short"
PART = "only 464 of 65536 bytes (the file is cut short); its records are read as far as they go"
NO_HEADER = "no chunk header (ElfChnk) and no whole record; not read"


def _in(chunk, text, log=LOG):
    return f"{log}chunk {chunk} (offset {4096 + 65536 * chunk}): {text}"


@pytest.mark.parametrize("notes, lost", [
    ([_in(0, COUNTS)], {"chunks": 1, "records": 3}),
    ([_in(0, GAP), _in(0, COUNTS)], {"chunks": 1, "records": 3}),  # one chunk, said twice
    ([_in(0, GAP)], {"chunks": 1}),
    ([_in(0, GAPS), _in(1, MANY), _in(1, COUNTS, "/other.evtx: ")], {"chunks": 3, "records": 15}),
    ([_in(3, ZEROS), _in(4, NO_HEADER), _in(5, COUNTS)], {"chunks": 3, "whole_chunks": 2, "records": 3}),
    ([LOG + ENDS], {"logs_cut_short": 1}),
    ([LOG + ENDS, _in(1, PART), "/other.evtx: " + ENDS, _in(1, PART, "/third.evtx: ")], {"logs_cut_short": 3}),
    ([_in(1, PART), _in(0, COUNTS)], {"logs_cut_short": 1, "chunks": 1, "records": 3}),
    ([ENDS], {"logs_cut_short": 1}),
    ([_in(0, COUNTS, "")], {"chunks": 1, "records": 3}),
    ([_in(0, COUNTS, "/a: b/x.evtx: ")], {"chunks": 1, "records": 3}),
])
def test_what_was_lost_is_counted(notes, lost):
    assert srv._events_lost({"notes": ["another note", *notes, 5]}) == lost


@pytest.mark.parametrize("notes", [
    ["(free space): the chunk carved at volume byte 4096: " + COUNTS],  # not whole any more, as free space is
    [_in(0, COUNTS) + ".evtx: not read: gone"],  # a file whose name quotes the note
    [LOG + ENDS + ".evtx: not read: gone"], ["/x: only 464 of 65536 bytes"],
    ["/" + COUNTS], ["its header counts 3 snapshots"], [_in(0, "a record could not be decoded (X)")], [], None, COUNTS, [None], 5,
])
def test_nothing_is_said_for_what_is_no_such_note(notes):
    assert srv._events_lost({"notes": notes}) == {} and srv._events_lost(None) == {}


async def test_it_leads_a_finished_job_and_its_first_page_and_is_flagged(call, monkeypatch):
    notes = [_in(0, COUNTS), _in(1, "a record could not be decoded (X); 1 not decoded")]
    _job(monkeypatch, [{"provider": "x"}], "evtx", ["evtx"], summary={"notes": notes})
    _generation(monkeypatch)
    out = await srv._finished(_done("evtx"))
    assert list(out)[:3] == ["event_records_lost", "event_records_lost_note", "chunks_not_decoded"]
    flags = srv._flags_of(out, {"notes": notes})
    assert {"flag": "event_records_lost", "chunks": 1, "records": 3} in flags and {"flag": "chunks_not_decoded", "count": 1} in flags
    assert srv.FLAG_NOTES["event_records_lost"] == srv.EVTX_LOST_NOTE == out["event_records_lost_note"]
    assert (await call("cdexp_job_results", job_id="1-1"))["event_records_lost"] == {"chunks": 1, "records": 3}
    assert "event_records_lost" not in await call("cdexp_job_results", job_id="1-1", offset=1)


@pytest.mark.parametrize("damaged", ["", "record", "cut"])
async def test_a_real_log_that_is_not_whole(call, cdexp_env, tmp_path, damaged):
    fixture = CDEXP_SRC / "tests" / "fixtures" / "evtx-windows.evtx"
    if not fixture.is_file():
        pytest.skip("this cdexp has no evtx-windows")
    data = bytearray(fixture.read_bytes())
    if damaged == "cut":
        del data[-1000:]
    if damaged == "record":
        second = data.index(b"**\0\0", data.index(b"**\0\0", 4096 + 512) + 4)
        data[second] ^= 0xFF  # the record's signature
    disk = f"evtx-lost-{damaged or 'whole'}"
    with tarfile.open(tmp_path / f"{disk}.tar", "w") as tar:
        info = tarfile.TarInfo("Windows/System32/winevt/Logs/Test.evtx")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(bytes(data)))
    subprocess.run([str(CDEXP), "add", disk, str(tmp_path / f"{disk}.tar")], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk=disk))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk=disk, volume=volume, wait_seconds=60)
    ran = await call("cdexp_run_analysis", disk=disk, volume=volume, kind="evtx", wait_seconds=60)
    assert ran["job"]["status"] == "done"
    page = await call("cdexp_job_results", job_id=ran["job"]["id"])
    if damaged:
        assert page["event_records_lost"] == ({"logs_cut_short": 1} if damaged == "cut" else {"chunks": 1, "records": 1})
    else:
        assert "event_records_lost" not in page
