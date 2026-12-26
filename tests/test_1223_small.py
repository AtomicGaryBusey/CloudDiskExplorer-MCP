"""Backlog of 2026-12-23: small findings (diff help, find by_folder, secret inner disks, nonzero-map paging,
check-archive's encrypted members, search_bytes page room, names_outside_bin)."""
from __future__ import annotations

import json
import shutil
import subprocess
import tarfile

import pytest
from conftest import CDEXP, ToolFailed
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
    for name in ("_not_recovered_kept", "_not_recovered_lists"):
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
    assert first["next_runs_call"] == {"tool": "cdexp_job_results", "arguments": {"job_id": MAP_ID, "runs_offset": 20,
                                                                                     "runs_list": srv._list_id(("1-2",))}}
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


async def test_not_recovered_pages_stay_in_the_list_their_call_names(mapped, monkeypatch):
    first = await srv._not_recovered(JOB, {})
    named = first["next_runs_call"]["arguments"]["runs_list"]
    mapped["jobs"] = [*mapped["jobs"], ("1-3", "d", "0", "fat-orphans", None, "done")]
    page = await srv._not_recovered_page(JOB, {}, 20)  # the only list kept
    assert page["runs_newer_note"] == srv.NOT_RECOVERED_NEWER
    again = await srv._not_recovered(JOB, {})  # another caller, or a status read, sees the new list's first page
    newer = again["next_runs_call"]["arguments"]["runs_list"]
    assert newer != named
    for listed, jobs, noted in ((named, ["1-2"], True), (newer, ["1-2", "1-3"], False)):
        page = await srv._not_recovered_page(JOB, {}, 20, listed)
        assert [j["job_id"] for j in page["not_recovered"]["compared"]["jobs"]] == jobs and ("runs_newer_note" in page) is noted
        assert page["next_runs_call"]["arguments"] == {"job_id": MAP_ID, "runs_offset": 40, "runs_list": listed}
    with pytest.raises(srv.ToolError, match="more than one list"):
        await srv._not_recovered_page(JOB, {}, 20)


async def test_not_recovered_list_no_longer_kept_is_compared_again_or_refused(mapped, monkeypatch):
    monkeypatch.setattr(srv, "NOT_RECOVERED_LISTS_KEPT", 1)
    named = (await srv._not_recovered(JOB, {}))["next_runs_call"]["arguments"]["runs_list"]
    await srv._not_recovered({"id": "1-9", "disk": "d", "volume": "0"}, {})
    assert [k[0] for k in srv._not_recovered_lists] == ["1-9"]
    page = await srv._not_recovered_page(JOB, {}, 40, named)  # the same jobs: the same list, made again
    assert len(page["not_recovered"]["runs"]) == 5
    srv._not_recovered_kept.pop((MAP_ID, ("1-2",)))  # half of what a page needs has gone
    mapped["jobs"] = [*mapped["jobs"], ("1-3", "d", "0", "fat-orphans", None, "done")]
    with pytest.raises(srv.ToolError, match="no longer kept"):
        await srv._not_recovered_page(JOB, {}, 20, named)
    page = await srv._not_recovered_page(JOB, {}, 20)
    assert page["not_recovered"]["runs_offset"] == 20 and len(page["not_recovered"]["compared"]["jobs"]) == 2


async def test_a_named_list_that_changes_while_it_is_made_again_is_refused(mapped, monkeypatch):
    named = (await srv._not_recovered(JOB, {}))["next_runs_call"]["arguments"]["runs_list"]
    srv._not_recovered_lists.clear()

    async def other(job, summary):
        return {"not_recovered": {"runs": []}}

    monkeypatch.setattr(srv, "_not_recovered", other)
    with pytest.raises(srv.ToolError, match="no longer kept"):
        await srv._not_recovered_page(JOB, {}, 20, named)


async def test_ten_recovery_jobs_have_one_order_for_a_list_and_its_pages(mapped):
    mapped["jobs"] = [(f"1-{n}", "d", "0", "udf-history", None, "done") for n in range(2, 13)]
    await srv._not_recovered(JOB, {})
    assert "runs_newer_note" not in await srv._not_recovered_page(JOB, {}, 20)


async def test_runs_offset_reads_a_real_map(call, indexed_ntfs, monkeypatch):
    for name in ("_not_recovered_kept", "_not_recovered_lists"):
        monkeypatch.setattr(srv, name, {})
    started = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="nonzero-map", wait_seconds=60)
    job_id = (await call("cdexp_job_status", job_id=started["job"]["id"], wait_seconds=60))["id"]
    out = await call("cdexp_job_results", job_id=job_id, runs_offset=20, limit=5, columns=["offset"])
    assert out["analysis"] == "nonzero-map" and "rows" not in out
    assert "note" in out or "not_recovered" in out
    asked = []

    async def page(job, summary, offset, listed=""):
        asked.append((job["id"], offset, listed))
        return {}

    with monkeypatch.context() as patched:
        patched.setattr(srv, "_not_recovered_page", page)
        await call("cdexp_job_results", job_id=job_id, runs_offset=20, runs_list="abc")
    assert asked == [(job_id, 20, "abc")]
    other = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="timeline", wait_seconds=60)
    with pytest.raises(ToolFailed, match="nonzero-map job's not_recovered only"):
        await call("cdexp_job_results", job_id=other["job"]["id"], runs_offset=20)
    assert (await call("cdexp_job_results", job_id=job_id, runs_offset=20, runs_list="", offset=3))["ignored"] == ["offset"]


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


LISTS = ["the file list is encrypted (7z header encryption)", "the file list is encrypted (PKWARE strong encryption)",
         "the RAR headers are encrypted (file names too)"]
UNLOCK = "unlock the volume with its password (cdexp unlock -v VOLUME --password-file FILE)"


@pytest.mark.parametrize("change, said", [
    *(({"message": f"/x: not an archive this reads ({text}: {UNLOCK})"}, True) for text in LISTS),
    ({"status": "done"}, False), ({"analysis": "grep"}, False), ({"message": None}, False),
    ({"message": f"/a ({LISTS[0]}: {UNLOCK})/b.7z: not an archive this reads (bad magic)"}, False)])  # a name on the disk
def test_an_archive_whose_file_list_is_encrypted_is_the_thing_to_unlock(change, said):
    job = {"id": "1", "kind": "analysis", "analysis": "check-archive", "status": "error",
           "message": f"/x.7z: not an archive this reads ({LISTS[0]}: {UNLOCK})", **change}
    assert (srv._job_out(job, 1).get("encrypted_note") == srv.ARCHIVE_LIST_ENCRYPTED_NOTE) is said


@pytest.mark.skipif(not shutil.which("7zz"), reason="7-Zip makes the archive")
async def test_a_real_7z_with_its_file_list_encrypted(call, cdexp_env, tmp_path):
    (tmp_path / "a.txt").write_text("made up")
    subprocess.run(["7zz", "a", "-pmadeup", "-mhe=on", "x.7z", "a.txt"], cwd=tmp_path, check=True, capture_output=True)
    with tarfile.open(tmp_path / "holds.tar", "w") as tar:
        tar.add(tmp_path / "x.7z", "x.7z")
    subprocess.run([str(CDEXP), "add", "holds", str(tmp_path / "holds.tar")], env=cdexp_env, check=True, capture_output=True)
    where = {"disk": "holds", "volume": "0"}
    await call("cdexp_index_volume", **where, wait_seconds=60)
    ended = await call("cdexp_run_analysis", **where, kind="check-archive", options={"path": "/x.7z"}, wait_seconds=60)
    assert ended["job"]["status"] == "error" and ended["job"]["encrypted_note"] == srv.ARCHIVE_LIST_ENCRYPTED_NOTE
    opened = await call("cdexp_open_inner", **where, path="/x.7z")
    assert opened["locked_volumes"] == ["0"] and opened["locked_note"] == srv.INNER_LOCKED_NOTE and "warning" not in opened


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
