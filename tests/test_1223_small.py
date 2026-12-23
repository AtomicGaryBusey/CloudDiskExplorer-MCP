"""Backlog of 2026-12-23: small findings (diff help, find by_folder, secret inner disks, nonzero-map paging,
check-archive's encrypted members, search_bytes page room, names_outside_bin)."""
from __future__ import annotations

import json

import pytest
from conftest import ToolFailed
from test_round26 import _done, _job

import clouddiskexplorer_mcp.server as srv


def test_diff_help_says_rows_hold_volume_paths():
    words = srv.ANALYSIS_HELP["diff"]
    assert "before a row's path" not in words and "rows' paths, under and exclude are relative" not in words
    assert "A row's path is its whole path on its volume, that folder included" in words
    assert "under and exclude are relative to the side's folder" in words
    assert "the row's path less the folder" in words


async def test_by_folder_counts_the_entries_with_no_size(call, indexed_ntfs, monkeypatch):
    """A cleared size had been added as 0 bytes, with no word: the folder's total read as complete."""
    rows = [{"path": "/a/x", "size": 10}, {"path": "/a/y", "size": None}, {"path": "/a/z"},
            {"path": "/a/w", "size": "9007199254740993"}, {"path": "/b/x", "size": 0}]

    async def select(*args, **kwargs):
        return [dict(r) for r in rows], False, True

    monkeypatch.setattr(srv, "_select", select)
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", by_folder=True)
    assert out["by_folder"]["/a"] == {"entries": 4, "bytes": "9007199254741003", "unsized": 2} or \
        out["by_folder"]["/a"] == {"entries": 4, "bytes": 9007199254741003, "unsized": 2}
    assert out["by_folder"]["/b"] == {"entries": 1, "bytes": 0}
    assert out["by_folder_note"].endswith(srv.FIND_UNSIZED_NOTE)
    rows[:] = rows[-1:]
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", by_folder=True)
    assert "unsized" not in out["by_folder_note"]


MAP_ID = "1-1"


@pytest.fixture
def mapped(monkeypatch):
    """A finished nonzero-map (1-1) of 45 runs and a recovery job (1-2) that places nothing, over a fake cdexp."""
    for name in ("_not_recovered_kept", "_not_recovered_lists", "_not_recovered_shown"):
        monkeypatch.setattr(srv, name, {})
    runs = [{"offset": 4096 * i, "length": 100 + i % 7, "first_bytes_type": "PNG image", "live_bytes": 0}
            for i in range(45)]
    state = {"runs": runs, "jobs": [("1-2", "d", "0", "udf-history", None, "done")]}

    async def known():
        return state["jobs"]

    async def rows(job_id, deadline):
        return state["runs"] if job_id in (MAP_ID, "1-9") else []

    async def typed(disk, volume, page):
        for run in page:
            run["begins_with"] = "typed"

    async def declared(feature):
        return False

    monkeypatch.setattr(srv, "_runs_known", known)
    monkeypatch.setattr(srv, "_rows_whole", rows)
    monkeypatch.setattr(srv, "_type_pieces", typed)
    async def unplaced(*args):
        return False

    monkeypatch.setattr(srv, "_declared", declared)
    monkeypatch.setattr(srv, "_live_unplaced", unplaced)
    return state


JOB = {"id": MAP_ID, "disk": "d", "volume": "0"}


async def test_not_recovered_pages_give_every_run_once(mapped):
    first = await srv._not_recovered(JOB, {})
    assert first["not_recovered"]["next_runs_offset"] == 20
    assert first["next_runs_call"] == {"tool": "cdexp_job_results", "arguments": {"job_id": MAP_ID, "runs_offset": 20}}
    seen = list(first["not_recovered"]["runs"])
    offset = 20
    for _ in range(2):
        page = await srv._not_recovered_page(JOB, {}, offset)
        found = page["not_recovered"]
        assert found["runs_offset"] == offset and found["runs_count"] == 45 and "runs_newer_note" not in page
        assert len(found["runs"]) == min(20, 45 - offset)
        assert all((r["first_bytes_type"], r["live_bytes"]) == ("PNG image", 0) for r in found["runs"])
        seen += found["runs"]
        offset = found["next_runs_offset"]
    assert offset is None
    assert sorted(r["offset"] for r in seen) == [r["offset"] for r in mapped["runs"]]
    assert seen == sorted(seen, key=lambda r: (-r["length"], r["offset"]))
    past = await srv._not_recovered_page(JOB, {}, 45)
    assert past["not_recovered"]["runs"] == [] and past["not_recovered"]["next_runs_offset"] is None
    assert "next_runs_call" not in past


async def test_not_recovered_of_twenty_runs_offers_no_next(mapped):
    mapped["runs"] = mapped["runs"][:20]
    first = await srv._not_recovered(JOB, {})
    assert "next_runs_offset" not in first["not_recovered"] and "next_runs_call" not in first
    assert len((await srv._not_recovered_page(JOB, {}, 5))["not_recovered"]["runs"]) == 20


async def test_not_recovered_pages_stay_in_one_list(mapped, monkeypatch):
    await srv._not_recovered(JOB, {})
    mapped["jobs"] = [*mapped["jobs"], ("1-3", "d", "0", "fat-orphans", None, "done")]
    page = await srv._not_recovered_page(JOB, {}, 20)
    assert page["runs_newer_note"] == srv.NOT_RECOVERED_NEWER
    assert [j["job_id"] for j in page["not_recovered"]["compared"]["jobs"]] == ["1-2"]
    again = await srv._not_recovered(JOB, {})  # a first page of the new list: the pages that follow are its
    page = await srv._not_recovered_page(JOB, {}, 20)
    assert "runs_newer_note" not in page and len(page["not_recovered"]["compared"]["jobs"]) == 2
    mapped["jobs"] = mapped["jobs"][:1]
    await srv._not_recovered(JOB, {})  # the first list, kept, shown again: its pages follow it
    assert len((await srv._not_recovered_page(JOB, {}, 20))["not_recovered"]["compared"]["jobs"]) == 1


async def test_not_recovered_list_no_longer_kept_is_compared_again(mapped, monkeypatch):
    monkeypatch.setattr(srv, "NOT_RECOVERED_LISTS_KEPT", 1)
    await srv._not_recovered(JOB, {})
    await srv._not_recovered({"id": "1-9", "disk": "d", "volume": "0"}, {})
    assert [k[0] for k in srv._not_recovered_lists] == ["1-9"]
    page = await srv._not_recovered_page(JOB, {}, 40)
    assert len(page["not_recovered"]["runs"]) == 5
    srv._not_recovered_lists.clear()  # no longer kept, and another job has finished since: the current list
    mapped["jobs"] = [*mapped["jobs"], ("1-3", "d", "0", "fat-orphans", None, "done")]
    page = await srv._not_recovered_page(JOB, {}, 20)
    assert page["not_recovered"]["runs_offset"] == 20 and len(page["not_recovered"]["compared"]["jobs"]) == 2


async def test_runs_offset_reads_a_real_map(call, indexed_ntfs, monkeypatch):
    for name in ("_not_recovered_kept", "_not_recovered_lists", "_not_recovered_shown"):
        monkeypatch.setattr(srv, name, {})
    started = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="nonzero-map", wait_seconds=60)
    job_id = (await call("cdexp_job_status", job_id=started["job"]["id"], wait_seconds=60))["id"]
    out = await call("cdexp_job_results", job_id=job_id, runs_offset=20, limit=5, columns=["offset"])
    assert out["analysis"] == "nonzero-map" and "rows" not in out
    assert "note" in out or "not_recovered" in out
    other = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="timeline", wait_seconds=60)
    with pytest.raises(ToolFailed, match="nonzero-map job's not_recovered only"):
        await call("cdexp_job_results", job_id=other["job"]["id"], runs_offset=20)
    assert (await call("cdexp_job_results", job_id=job_id, runs_offset=20, offset=3))["ignored"] == ["offset"]


# -- check-archive's encrypted members ----------------------------------------------------------------------------

ENCRYPTED = {"path": "a.txt", "status": "unchecked", "detail": "encrypted (AES-256)"}


@pytest.mark.parametrize("row, said", [
    (ENCRYPTED, True),
    ({"path": "a.txt", "status": "unchecked", "detail": "tar keeps no checksum of the data"}, False),
    ({"path": "a.txt", "status": "ok", "detail": "encrypted (AES-256)"}, False),
])
async def test_check_archive_says_the_route_for_encrypted_members(call, monkeypatch, row, said):
    _job(monkeypatch, [row], "check-archive", [])
    page = await call("cdexp_job_results", job_id="1-1")
    assert (page.get("encrypted_note") == srv.ARCHIVE_ENCRYPTED_NOTE) is said
    status = await srv._finished(_done("check-archive"))
    assert (status.get("encrypted_note") == srv.ARCHIVE_ENCRYPTED_NOTE) is said


async def test_another_analysis_gives_no_archive_note(call, monkeypatch):
    _job(monkeypatch, [ENCRYPTED], "grep", [])
    assert "encrypted_note" not in await call("cdexp_job_results", job_id="1-1")


def test_the_archive_note_names_the_route():
    for words in ("cdexp_unlock", "cdexp_open_inner", "1Password", "without path"):
        assert words in srv.ARCHIVE_ENCRYPTED_NOTE


# -- search_bytes' page room for recovered_note -------------------------------------------------------------------

async def test_search_bytes_leaves_room_for_the_recovered_note(call, monkeypatch):
    """A term in the page's room that no test held: with a long note, a full page stays within PAGE_BUDGET."""
    label = "at:1048576"
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    await call("cdexp_run_analysis", disk="hidden", volume=label, kind="fat-orphans", wait_seconds=30)
    real = srv._recovered_job

    async def with_rows(*a, **k):
        return {**await real(*a, **k), "rows": 3}

    monkeypatch.setattr(srv, "_recovered_job", with_rows)
    monkeypatch.setattr(srv, "RECOVERED_HINT_NOTE", "x" * 20_000)
    out = await call("cdexp_search_bytes", disk="hidden", volume=label, pattern="00", hex=True, max_matches=1000,
                     context=64)
    assert out["stopped"] == "page_budget" and out["recovered_note"] == srv.RECOVERED_HINT_NOTE
    assert srv._size(out) <= srv.PAGE_BUDGET


# -- names_outside_bin cut: the ready call ------------------------------------------------------------------------

NAMES = json.dumps([{"path": "/Users/a/" + "n" * 200, "last_seen": "2015-03-25T15:14:45Z"}] * 3)


def _recycled(monkeypatch, cut_rows):
    rows = [{"path": f"/p{i}", "names_outside_bin": NAMES if i in cut_rows else None} for i in range(6)]
    _job(monkeypatch, rows, "journal", ["separator-safe-lists"])


async def test_cut_names_outside_bin_come_with_a_call_for_them(call, monkeypatch):
    _recycled(monkeypatch, {1, 3})
    page = await call("cdexp_job_results", job_id="1-1", max_cell_chars=300)
    asked = page["names_outside_bin_call"]
    assert asked == {"tool": "cdexp_job_results", "arguments": {
        "job_id": "1-1", "offset": 1, "limit": 3, "columns": ["names_outside_bin"]}}
    assert page["names_outside_bin_call_note"] == srv.NAMES_CALL_NOTE
    got = await call(asked["tool"], **asked["arguments"])
    assert got["rows"][0]["names_outside_bin"] == NAMES and got["rows"][2]["names_outside_bin"] == NAMES


async def test_the_names_call_follows_the_page_s_where(call, monkeypatch):
    _recycled(monkeypatch, {3, 5})
    where = {"names_outside_bin": {"exists": True}}
    page = await call("cdexp_job_results", job_id="1-1", where=where, max_cell_chars=300)
    arguments = page["names_outside_bin_call"]["arguments"]
    assert arguments["where"] == where and arguments["offset"] == 0 and arguments["limit"] == 2
    got = await call("cdexp_job_results", **arguments)
    assert [r["names_outside_bin"] for r in got["rows"]] == [NAMES, NAMES]
    later = await call("cdexp_job_results", job_id="1-1", where={"path": {"prefix": "/p"}}, rows_from=2,
                       items={"names_outside_bin": {"not_contains": "zzz"}}, max_cell_chars=300)
    arguments = later["names_outside_bin_call"]["arguments"]
    assert arguments["rows_from"] == 2 and arguments["offset"] == 1 and arguments["limit"] == 3
    assert arguments["items"] == {"names_outside_bin": {"not_contains": "zzz"}}


async def test_no_names_call_where_nothing_was_cut(call, monkeypatch):
    _recycled(monkeypatch, {1})
    assert "names_outside_bin_call" not in await call("cdexp_job_results", job_id="1-1")
    _job(monkeypatch, [{"path": "/x", "hard_links": json.dumps(["/a" * 60, "/b" * 60, "/c" * 60])}], "journal",
         ["separator-safe-lists"])
    page = await call("cdexp_job_results", job_id="1-1", max_cell_chars=260)
    assert page["lists_cut"] and "names_outside_bin_call" not in page
