"""Security review of 2026-12-25, the last findings: job IDs, the hash estimate's indexes, an evtx job's addresses, ready calls
that repeat a long where, the room for the only-zeros note, times before 1970, and the tests' own requests."""
from __future__ import annotations

import urllib.request

import pytest

import conftest
import clouddiskexplorer_mcp.server as srv
from test_1223_clocks import GIB, HASHED, SAID, _gate, _limit, _run
from test_1223_network import ROWS, _network
from test_1223_small import NAMES
from test_round26 import _job


def test_two_servers_of_one_moment_give_different_ids(monkeypatch):
    monkeypatch.setattr(srv.time, "time", lambda: 1798070400.0)
    assert len({srv._first_generation() for _ in range(100)}) == 100
    # Even with the lowest and the highest random part, a server's count stays below the next tenth's until GENERATION_ROOM guis.
    span = 10 ** srv.GENERATION_DIGITS
    for draw in (0, span):
        monkeypatch.setattr(srv.secrets, "randbelow", lambda below, draw=draw: min(draw, below - 1))
        now = srv._first_generation()
        assert now // span == (now + srv.GENERATION_ROOM - 1) // span == int((1798070400.0 - 1767225600) * 10) and now % span >= 1000


def test_a_job_id_has_22_random_digits_and_fits_the_room_kept_for_it(monkeypatch):
    drawn = []
    monkeypatch.setattr(srv.secrets, "randbelow", lambda below: drawn.append(below) or below - 1)
    monkeypatch.setattr(srv.time, "time", lambda: 1767225600 + 30 * 365.25 * 86400)  # 2056
    longest = f"{srv._first_generation() + srv.GENERATION_ROOM}-12345678"
    assert drawn[0] > 9.9 * 10 ** 21 and len(longest) <= len(srv.JOB_ID_LONGEST)
    assert srv._reading_key(longest) == longest and srv._generation_of(longest) == int(longest.partition("-")[0])
    later = longest.partition("-")[0][:-1] + "9-2"
    assert sorted([later, longest], key=srv._job_order)[0] == min((later, longest), key=lambda i: tuple(map(int, i.split("-"))))


def test_a_server_starts_no_more_guis_than_it_has_numbers_for(monkeypatch):
    from clouddiskexplorer_mcp import process
    ran = []
    server = process.CdexpServer(executable="/nowhere/cdexp", watch_parent=False)
    monkeypatch.setattr(srv, "server_process", server)
    monkeypatch.setattr(srv.signal, "signal", lambda *_: None)
    monkeypatch.setattr("sys.argv", ["x"])
    monkeypatch.setattr(srv.mcp, "run", ran.append)
    srv.main()
    assert ran == ["stdio"] and server.last_generation is None  # reserved at the first start
    ends = []
    for _ in range(2):
        with pytest.raises(process.CdexpStartError, match="cannot run"):  # it would start, were there a cdexp
            server._start()
        assert server.last_generation == server.generation + srv.GENERATION_ROOM and server.last_generation not in ends
        assert not ends or server.generation >= ends[-1]  # the block is used up: another one
        ends.append(server.last_generation)
        server.generation = server.last_generation - 1
        with pytest.raises(process.CdexpStartError, match="cannot run"):
            server._start()
        assert server.last_generation == ends[-1]  # one number is left in it
        server.generation += 1


# -- acf_920e6326: a hash estimate is of the indexes it read ----------------------------------------------------------------

def _index(finished, disk="pc", volume="2", status="done"):
    return {"id": "20", "kind": "index", "disk": disk, "volume": volume, "started": 50.0, "finished": finished, "status": status}


@pytest.mark.parametrize("job, stands", [
    (_index(90.0), True), (_index(100.0), False), (_index(150.0), False), (_index(None, status="running"), False),
    (_index(150.0, "old", "1"), False), (_index(150.0, "pc", "1"), True), (_index(150.0, "another"), True),
    ({**_index(150.0), "kind": "analysis"}, True), ("?", True)])
async def test_an_estimate_of_an_index_built_again_is_not_taken(monkeypatch, job, stands):
    options = {**HASHED, "other_disk": "old", "other_volume": "1"}
    run = _run(options={**{k: v for k, v in options.items() if k != "hash"}, "hash_estimate": True})
    _gate(monkeypatch, [run], {"9": ([_limit(None, 1)], SAID)}, jobs=[job, {"id": "9", "started": 100.0}])
    assert ("(job 1-9)" in await srv._diff_hash_refusal("pc", "2", options)) is stands


async def test_a_build_whose_job_was_cleared_counts_and_an_unknown_start_does_not_stand(monkeypatch):
    table = {"9": ([_limit(None, 1)], SAID)}
    _gate(monkeypatch, [_run()], table)
    monkeypatch.setattr(srv, "_index_newest", {("pc", "2"): 99.0})
    assert "(job 1-9)" in await srv._diff_hash_refusal("pc", "2", HASHED)
    monkeypatch.setattr(srv, "_index_newest", {("pc", "2"): 100.0})
    assert "(job 1-9)" not in await srv._diff_hash_refusal("pc", "2", HASHED)
    _gate(monkeypatch, [_run()], table, jobs=[{"id": "9"}])
    monkeypatch.setattr(srv, "_index_newest", {})
    assert "(job 1-9)" not in await srv._diff_hash_refusal("pc", "2", HASHED)
    assert srv._indexes_stand([{"id": "9"}], "9", []) is False


# -- acf_79cd6dc4: a finished job's rows are read for addresses once ---------------------------------------------------------

async def test_the_rows_are_read_once(call, monkeypatch):
    read = _network(monkeypatch, {1: ROWS})
    first = await call("cdexp_network", disk="pc", volume="2")
    n = len(read)
    again = await call("cdexp_network", disk="pc", volume="2")
    assert n and len(read) == n and first["address_events"] == again["address_events"]


async def test_a_read_cut_by_time_goes_on_where_it_stopped(monkeypatch):
    rows, offsets, now = [*ROWS] * 300, [], [0.0]

    async def get(*_segments, params=None):
        offsets.append(params["offset"])
        now[0] += srv.ROW_COUNTS_SECONDS
        return {"total": len(rows), "rows": rows[params["offset"]:params["offset"] + params["limit"]]}, {}

    async def job_in(_job_id):
        return "1"

    async def generation():
        return 1

    for name, fn in (("get", get), ("generation", generation)):
        monkeypatch.setattr(srv.client, name, fn)
    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(srv, "RESULT_MAX", 600)
    found, whole = await srv._address_job_rows("1-1")
    assert not whole and len(found) == 480
    for _ in range(3):
        found, whole = await srv._address_job_rows("1-1")
    assert whole and len(found) == 1200 and offsets == [0, 600, 1200]
    for n in range(2, srv.ADDRESS_JOBS_KEPT + 4):
        await srv._address_job_rows(f"1-{n}")
    assert len(srv._address_rows_seen) == srv.ADDRESS_JOBS_KEPT


# -- acf_a5f12f5d, acf_8ade67b6: a long where is not repeated past the page's budget -------------------------------------------

@pytest.mark.parametrize("size, called, paged", [(1, True, True), (40, False, True), (400, False, False), (1000, False, False)])
async def test_a_page_keeps_its_budget_whatever_its_where(call, monkeypatch, size, called, paged):
    rows = [{"path": f"/p{i}", "names_outside_bin": NAMES, "names": "a"} for i in range(60)]
    _job(monkeypatch, rows, "journal", ["separator-safe-lists"])
    where = {"path": {"not_any": [f"{i:02}-" + "x" * size for i in range(100 if size > 1 else 1)]}}
    page = await call("cdexp_job_results", job_id="1-1", where=where, max_cell_chars=300, limit=40)
    assert srv._sent_bytes(page) <= srv.PAGE_BUDGET and page["rows"] and page["next_offset"]
    assert ("names_outside_bin_call" in page) is called is ("names_outside_bin_call_left_out" not in page)
    assert ("next_page" in page) is paged
    if not paged:
        assert f"offset {page['next_offset']}" in page["next_page_note"]
        assert len(page["rows"]) > 1  # the long where takes no room from the rows


def test_a_long_page_that_goes_on_by_rows_from_names_it():
    asked = {"where": {"path": {"eq": "x" * srv.NEXT_PAGE_MAX}}}
    assert "rows_from 700" in srv._next_page("1-1", asked, None, 700, 0, srv.RESULT_DEFAULT, None)["next_page_note"]


async def test_a_joined_test_is_not_repeated_past_the_budget(call, monkeypatch):
    rows = [{"path": f"/p{i}", "paths": "/a|/b"} for i in range(60)]
    _job(monkeypatch, rows, "launched", ["separator-safe-lists"])
    for words, told in ((1, "where_joined_call"), (900, "where_joined_call_left_out")):
        where = {"paths": {"not_any": ["/b", *(f"{i:02}" + "y" * words for i in range(min(words, 99)))]}}
        for more in ({}, {"count_only": True}, {"distinct": "path"}):
            page = await call("cdexp_job_results", job_id="1-1", where=where, **more)
            assert told in page and srv._sent_bytes(page) <= srv.PAGE_BUDGET


# -- acf_4edf5a97: the only-zeros note has its room before a range is hashed ---------------------------------------------------

@pytest.mark.parametrize("label", range(52, 65))
async def test_no_range_is_hashed_and_then_dropped(monkeypatch, label):
    hashed = []

    async def one(_disk, _volume, start, length, *_a, **_k):
        hashed.append(start)
        return {"offset": start, "length": length, "bytes": length, "md5": "0" * 32, "sha1": "0" * 40, "sha256": "0" * 64,
                "size": 1 << 40, "data_is": "only_zeros", "data_is_note": "x"}

    async def size(*_a, **_k):
        return 1 << 40

    async def none(*_a, **_k):
        return None

    monkeypatch.setattr(srv, "_hash_one", one)
    monkeypatch.setattr(srv, "_range_size", size)
    monkeypatch.setattr(srv, "_image_unread", none)
    monkeypatch.setattr(srv, "_unread_index", none)
    monkeypatch.setattr(srv, "_declared", none)
    monkeypatch.setattr(srv, "RANGES_ROOM", 9000)
    items = [srv.RangeItem(offset=str(1 << 39), length=1 << 29, label="l" * label) for _ in range(100)]
    out = await srv.cdexp_hash_ranges(disk="pc", volume="1", items=items)
    assert 5 < len(out["items"]) == len(hashed) < 100 and out["only_zeros_items"] == list(range(len(hashed)))


# -- acf_421736a8: a time before 1970 is a time ----------------------------------------------------------------------------------

def test_an_entry_with_no_time_comes_after_one_of_before_1970():
    data = {"found": [{"devices": [{"n": 1}, {"n": 2, "installed": -5000000000}, {"n": 3, "installed": 0}, {"n": 4}]}]}
    srv._newest_first(data)
    assert [d["n"] for d in data["found"][0]["devices"]] == [3, 2, 1, 4]


# -- acf_cdeac814: the tests' own requests, which carry the gui's token, go to no proxy ------------------------------------------

async def test_the_tests_own_requests_use_no_proxy(call, monkeypatch):
    await call("cdexp_list_disks")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.setattr(urllib.request, "_opener", None)
    assert isinstance(conftest._gui("GET", "jobs"), list)
