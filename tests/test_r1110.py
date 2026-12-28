"""Fixes from eval round r1110 (2026-11-10, server cb9e9ef), and cdexp's answers to round r1109 (7e675fa, e7a061f,
fe8566c, 9928d11): retryable source errors, find's note under an unreadable directory, per-job read failures, and the
scorer's server fixes."""
from __future__ import annotations

import asyncio
import json
from urllib.parse import quote

import pytest
from conftest import CDEXP_SRC, ToolFailed, cost_token
from test_r1109 import SI, _failing_disk, _file, _shadow_place
from test_round26 import _job
from test_round28 import _generation

from clouddiskexplorer_mcp.client import CdexpApiError

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_burn_seen", "_probed_pace", "_burn_files_cache", "_flag_checked", "_results_read",
                 "_prefetch_pace", "_file_seconds", "_files_run"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- cdexp 7e675fa: source_unreachable -------------------------------------------------------------------------------

UNREACHABLE = CdexpApiError(503, "source_unreachable", "the source of disk 'w10' did not answer: timed out. The network "
                                                       "or the server failed, not the image: try again")


def test_a_source_that_did_not_answer_says_call_again():
    assert srv.OPEN_FAILED_NOTE in srv._describe(UNREACHABLE)


async def test_check_image_is_refused_where_the_source_did_not_answer(call, monkeypatch):
    started = _failing_disk(monkeypatch, "https://images.example.org/x/disk.E01")
    original = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "w10"):
            raise UNREACHABLE
        return await original(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="w10", kind="check-image")
    assert srv.CHECK_IMAGE_NOT_OPEN in str(refused.value) and not started
    await call("cdexp_run_analysis", disk="w10", kind="check-image", confirm_cost=cost_token(str(refused.value)))
    assert started == [("check-image", {})]


async def test_calls_waiting_are_counted_on_a_source_that_did_not_answer(call, monkeypatch):
    release = asyncio.Event()

    async def get(*segments, params=None):
        if params and params.get("path") == "/first":
            raise UNREACHABLE
        await release.wait()
        raise CdexpApiError(404, "not_found", "no such entry")

    monkeypatch.setattr(srv.client, "get", get)
    waiting = [asyncio.create_task(call("cdexp_stat", disk="slow", volume="2", path=f"/w{i}")) for i in range(2)]
    await asyncio.sleep(0.05)
    with pytest.raises(ToolFailed) as first:
        await call("cdexp_stat", disk="slow", volume="2", path="/first")
    assert "2 other calls of this server on this disk were still waiting" in str(first.value)
    release.set()
    await asyncio.gather(*waiting, return_exceptions=True)


# -- cdexp e7a061f: find under a directory the index build could not read ---------------------------------------------

UNREAD = ("/usr/php could not be read when the index was built (TimeoutError: the source did not answer): what it "
          "holds is missing from the index, not absent from the volume; index the volume again to try it again")


def _find(monkeypatch, rows, note=None, under_exists=True):
    async def get(*segments, params=None):
        if segments[-1] == "find":
            return rows, ({"X-Cdexp-Note": quote(note, safe=" :;,()/$")} if note else {})
        if segments[-1] == "entry":
            if under_exists:
                return {"path": params["path"], "kind": "dir"}, {}
            raise CdexpApiError(404, "not_found", "no such entry")
        if segments == ("info",):
            return {"features": ["find-filters", "find-unread-note"]}, {}
        if segments == ("disks", "web"):
            return {"volumes": [{"label": "2", "fs_type": "ext"}]}, {}
        if segments == ("jobs",):
            return [], {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)

    async def server_side(disk, volume):
        return True

    monkeypatch.setattr(srv, "_find_filters_server_side", server_side)


async def test_find_under_an_unread_directory_says_so_not_that_nothing_matches(call, monkeypatch):
    _find(monkeypatch, [], UNREAD)
    out = await call("cdexp_find", disk="web", volume="2", under="/usr/php")
    assert out["not_read"] is True and out["note"] == UNREAD and "under_note" not in out


async def test_find_with_no_note_keeps_its_under_note(call, monkeypatch):
    _find(monkeypatch, [])
    out = await call("cdexp_find", disk="web", volume="2", under="/usr/php")
    assert out["under_note"] == "the folder exists; nothing in it matches" and "not_read" not in out


async def test_finds_note_is_scrubbed_in_a_blind_examination(call, monkeypatch):
    from test_r1109 import STEM, _blind
    _blind(monkeypatch)
    monkeypatch.setitem(srv._saved_sources, "web", f"/Volumes/cases/{STEM}.001")
    _find(monkeypatch, [], f"/x could not be read when the index was built (from /Volumes/cases/{STEM}.001): what "
                           "it holds is missing from the index, not absent from the volume; index the volume "
                           "again to try it again")
    out = await call("cdexp_find", disk="web", volume="2", under="/x")
    assert STEM not in out["note"] and srv.HIDDEN_SOURCE in out["note"] and out["not_read"] is True


async def test_a_note_that_is_not_the_unread_one_is_passed_without_not_read(call, monkeypatch):
    _find(monkeypatch, [{"path": "/usr/php/a", "kind": "file", "name": "a"}], "something else cdexp says")
    out = await call("cdexp_find", disk="web", volume="2", under="/usr/php")
    assert out["note"] == "something else cdexp says" and "not_read" not in out


# -- cdexp 7e675fa: read failures per job ----------------------------------------------------------------------------

def test_per_job_read_failures_have_their_own_note():
    failed = [{"source": "the disk's source", "file": "0123456789ab", "offset": 4096, "length": 65536}]
    assert srv._read_failures({"read_failures": 2, "failed_reads": failed}, None)["read_failures_note"] \
        == srv.READ_FAILURES_JOB_NOTE
    assert srv._read_failures(None, {"read_failures": 2, "failed_reads": failed})["read_failures_note"] \
        == srv.READ_FAILURES_JOB_NOTE
    assert srv._read_failures({"read_failures": 2}, None)["read_failures_note"] == srv.READ_FAILURES_NOTE
    assert "another job" not in srv.READ_FAILURES_JOB_NOTE and "another job" in srv.READ_FAILURES_NOTE


def test_a_source_that_did_not_answer_stops_a_run_of_files():
    assert "source_unreachable" in srv.FATAL


def test_text_logs_help_names_the_utc_year():
    assert "text-logs-utc-year" in srv.ANALYSIS_HELP["text-logs"] and "time (UTC) stays null" \
        in srv.ANALYSIS_HELP["text-logs"]


# -- 1: an offset from a page without where, sent with where ----------------------------------------------------------

LARGE = [{"n": i, "large": i % 2 == 0} for i in range(20)]


async def test_a_plain_pages_next_offset_with_where_is_read_as_rows_from(call, monkeypatch):
    _job(monkeypatch, LARGE, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    plain = await call("cdexp_job_results", job_id="1-1", limit=5)
    assert plain["next_offset"] == 5
    out = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=5)
    assert list(out)[1:4] == ["offset_read_as", "rows_from", "offset_read_as_note"]
    assert out["offset_read_as"] == "rows_from" and out["rows_from"] == 5 and out["offset"] == 0
    assert [r["n"] for r in out["rows"]] == [6, 8, 10, 12, 14, 16, 18] and "skipped_matches" not in out
    assert "offset 5 was read as rows_from 5" in out["offset_read_as_note"]


async def test_paging_on_from_a_read_as_page_without_rows_from_goes_on(call, monkeypatch):
    _job(monkeypatch, LARGE, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    await call("cdexp_job_results", job_id="1-1", limit=5)
    first = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=5, limit=3)
    assert [r["n"] for r in first["rows"]] == [6, 8, 10] and first["next_offset"] == 3
    srv._plain_pages["1-1"].add(3)  # the same number as a plain page's next_offset: the collision the review found
    again = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=3, limit=3)
    assert again["rows_from_kept"] == 5 and "offset_read_as" not in again and "skipped_matches" not in again
    assert [r["n"] for r in again["rows"]] == [12, 14, 16] and again["rows_from"] == 5


async def test_an_offset_no_page_gave_counts_the_matches(call, monkeypatch):
    _job(monkeypatch, LARGE, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    await call("cdexp_job_results", job_id="1-1", limit=5)
    out = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=7)
    assert out["skipped_matches"] == 7 and "offset_read_as" not in out and [r["n"] for r in out["rows"]] == [14, 16, 18]
    assert srv.OFFSET_WHERE_NOTE.format(offset=7).startswith("offset 7 counts this where's matching rows")
    # nor with rows_from given: the agent chose where to start
    given = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=5, rows_from=2)
    assert given["skipped_matches"] == 5 and "offset_read_as" not in given


async def test_another_jobs_page_does_not_count(call, monkeypatch):
    _job(monkeypatch, LARGE, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    srv._plain_pages["1-9"] = {5}
    out = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=5)
    assert out["skipped_matches"] == 5


def test_a_cleared_job_forgets_its_plain_pages():
    srv._plain_pages["1-1"] = {5}
    srv._read_as_next[("1-1", "{}")] = {3: 5}
    srv._read_as_next[("1-2", "{}")] = {3: 5}
    srv._forget_jobs({"1-1"})
    assert "1-1" not in srv._plain_pages and list(srv._read_as_next) == [("1-2", "{}")]


# -- 2: an ext index whose prefetch stopped early -----------------------------------------------------------------------

def _index_job(message, status="running", finished=None):
    return {"id": "1-4", "kind": "index", "status": status, "disk": "web", "volume": "2", "message": message,
            **({"finished": finished} if finished else {})}


def test_a_prefetch_that_stopped_early_is_a_doubt_on_the_build():
    seen = srv._index_seen(_index_job("ext prefetch stopped early (the source did not answer); walking directories"))
    assert seen == {"prefetch_stopped": True, "prefetch_stopped_note": srv.PREFETCH_STOPPED_NOTE}
    done = srv._index_seen(_index_job("indexed 1000 entries", "done", 10))
    assert done["prefetch_stopped"] is True and srv._prefetch_stopped[("web", "2")] == "1-4"
    warning = srv._index_warning("web", "2")
    assert warning == {"index_warning": srv.PREFETCH_STOPPED_WARNING, "index_job": "1-4"}
    clean = {**_index_job("indexed 1000 entries", "done", 20), "id": "1-5"}
    assert srv._index_seen(clean) == {} and ("web", "2") not in srv._prefetch_stopped
    assert srv._index_warning("web", "2") == {}


def test_a_cdexp_that_counts_missed_inodes_is_no_doubt(monkeypatch):
    monkeypatch.setattr(srv, "_features_seen", [srv.FIND_UNREAD_FEATURE])
    assert srv._index_seen(_index_job("ext prefetch stopped early (x); walking directories")) == {}


async def test_features_seen_is_what_cdexp_last_declared(monkeypatch):
    async def get(*segments, params=None):
        return {"features": ["a", "b"]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._features() == ["a", "b"] and srv._features_seen == ["a", "b"]


def test_an_older_build_read_again_keeps_the_doubt():
    srv._index_seen({**_index_job("ext prefetch stopped early (x)", "done", 20), "id": "1-6"})
    srv._index_seen({**_index_job("indexed", "done", 10), "id": "1-2"})  # older, clean
    assert srv._prefetch_stopped[("web", "2")] == "1-6"


def test_a_cleared_build_says_so_in_its_warning():
    srv._index_seen(_index_job("ext prefetch stopped early (x)", "done", 10))
    srv._prefetch_cleared.add(("web", "2"))
    assert srv._index_warning("web", "2")["index_warning"] == srv.PREFETCH_STOPPED_CLEARED
    srv._index_seen({**_index_job("ext prefetch stopped early (y)", "done", 20), "id": "1-7"})  # built again
    assert srv._index_warning("web", "2")["index_warning"] == srv.PREFETCH_STOPPED_WARNING


def test_other_messages_are_no_doubt():
    assert srv._index_seen(_index_job("walking directories (1000 names)")) == {}
    assert srv._index_seen(_index_job("fat prefetch stopped early (x)")) == {}


def _etc(monkeypatch, kind=None, fs="ext"):
    async def fs_type(disk, volume):
        return fs

    monkeypatch.setattr(srv, "_fs_type", fs_type)

    async def get(*segments, params=None):
        if segments == ("disks", "web"):  # backlog item 21: asked only where the file system is not known
            return {"name": "web", "volumes": []}, {}
        assert segments[-1] == "entry" and params == {"path": "/etc"}
        if kind is None:
            raise CdexpApiError(404, "not_found", "no such entry")
        return {"path": "/etc", "kind": kind}, {}

    monkeypatch.setattr(srv.client, "get", get)


@pytest.mark.parametrize("kind, doubt", [(None, False), ("dir", False), ("other", True)])
async def test_an_etc_of_kind_other_doubts_an_absence(monkeypatch, kind, doubt):
    _etc(monkeypatch, kind)
    out = await srv._etc_doubt("web", "2")
    assert bool(out) is doubt
    if doubt:
        assert "kind other" in out["etc_note"]


async def test_a_build_that_logged_failed_reads_doubts_an_absence_without_asking(monkeypatch):
    _etc(monkeypatch, "dir")
    srv._prefetch_stopped[("web", "2")] = "1-4"
    assert "reads that failed" in (await srv._etc_doubt("web", "2"))["etc_note"]
    srv._prefetch_stopped.clear()
    srv._incomplete[("web", "2")] = {"index_job": "1-4", "unreadable_dirs": 1, "paths": []}
    try:
        assert "could not read some directories" in (await srv._etc_doubt("web", "2"))["etc_note"]
    finally:
        srv._incomplete.clear()


@pytest.mark.parametrize("fs", ["fat", "ntfs", None])
async def test_no_doubt_on_a_volume_that_is_not_linux(monkeypatch, fs):
    _etc(monkeypatch, "other", fs)
    srv._prefetch_stopped[("web", "2")] = "1-4"
    srv._incomplete[("web", "2")] = {"index_job": "1-4", "unreadable_dirs": 1, "paths": []}
    try:
        assert await srv._etc_doubt("web", "2") == {}
    finally:
        srv._incomplete.clear()


async def test_no_accounts_and_no_zone_carry_the_doubt(call, monkeypatch):
    async def fs_type(disk, volume):
        return "ext"

    monkeypatch.setattr(srv, "_fs_type", fs_type)
    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["accounts", "timezone", "linux-accounts"]}, {}
        if segments[-1] in ("accounts", "timezone"):
            return {"found": []}, {}
        if segments[-1] == "entry":
            return {"path": "/etc", "kind": "other"}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)
    accounts = await call("cdexp_accounts", disk="web", volume="2")
    assert accounts["note"] == srv.NO_ACCOUNTS_NOTE and "etc_note" in accounts
    zone = await call("cdexp_timezone", disk="web", volume="2")
    assert "none_found_note" in zone and "etc_note" in zone


# -- 3: each large clock change's own records ---------------------------------------------------------------------------

def _change(record, source, logged="2021-04-25T10:00:01Z", old="2021-04-25T12:00:00Z", new="2021-04-25T10:00:00Z",
            process="C:\\Windows\\System32\\svchost.exe"):
    return {"logged": logged, "old_time": old, "new_time": new, "jump_seconds": -7200.0, "large": True,
            "source": source, "record": record, "process": process}


def test_each_change_lists_its_own_records_and_no_process():
    rows = [_change(11, "System log, Kernel-General 1"), _change(900, srv.CLOCK_4616_SOURCE),
            _change(12, "System log, Kernel-General 1", "2021-04-29T19:00:00Z", "2021-04-29T19:00:00Z",
                    "2021-04-30T00:00:02Z", "VBoxService.exe")]
    counts = srv._clock_counts(rows)
    jumps = srv._jump_list(counts["large_jumps"], counts["jump_records"])
    kg = "System log, Kernel-General 1"
    assert [j["records"] for j in jumps] == [[{"source": srv.CLOCK_4616_SOURCE, "record": 900},
                                              {"source": kg, "record": 11}], [{"source": kg, "record": 12}]]
    assert "svchost" not in repr(jumps) and "VBox" not in repr(jumps)


def test_a_change_without_times_keeps_its_own_record():
    rows = [{"logged": None, "jump_seconds": 120.0, "large": True, "source": "x", "record": 5},
            {"logged": None, "jump_seconds": 300.0, "large": True, "source": "x", "record": 6}]
    counts = srv._clock_counts(rows)
    jumps = srv._jump_list(counts["large_jumps"], counts["jump_records"])
    assert sorted(j["records"][0]["record"] for j in jumps) == [5, 6] and all(len(j["records"]) == 1 for j in jumps)


def test_a_record_that_is_no_integer_is_left_out():
    counts = srv._clock_counts([_change("12", "x"), _change(True, "y")])
    assert "records" not in srv._jump_list(counts["large_jumps"], counts["jump_records"])[0]


async def test_records_survive_pages_and_reach_the_status(call, monkeypatch):
    from test_r1109 import _clock_job
    rows = [_change(11, "System log, Kernel-General 1"), _change(900, srv.CLOCK_4616_SOURCE),
            {"logged": "2021-04-29T21:00:00Z", "jump_seconds": 0.5, "large": False, "source": "x", "record": 13}]
    monkeypatch.setattr(srv, "RESULT_MAX", 1)
    status = await _clock_job(call, monkeypatch, rows)
    assert status["large_jumps"][0]["records"] == [{"source": srv.CLOCK_4616_SOURCE, "record": 900},
                                                   {"source": "System log, Kernel-General 1", "record": 11}]
    assert '"source"' in srv.LARGE_JUMPS_NOTE and '"record"' in srv.LARGE_JUMPS_NOTE


def test_a_source_that_is_not_cdexps_own_text_is_not_echoed():
    counts = srv._clock_counts([_change(5, "evidence text " + "x" * 10)])
    assert srv._jump_list(counts["large_jumps"], counts["jump_records"])[0]["records"] == [{"source": None, "record": 5}]


# -- 4: programs removed since a shadow copy -------------------------------------------------------------------------

def _volumes(monkeypatch, labels, fail=False, unindexed=(), broken=()):
    async def get(*segments, params=None):
        if segments[-1] == "entry":
            if segments[3] in unindexed:
                raise CdexpApiError(409, "not_indexed", "not indexed")
            if segments[3] in broken:
                raise CdexpApiError(500, "internal", "no")
            return {"path": "/", "kind": "dir"}, {}
        assert segments == ("disks", "pc")
        if fail:
            raise CdexpApiError(503, "source_unreachable", "no")
        return {"volumes": [{"label": v} for v in labels]}, {}

    monkeypatch.setattr(srv.client, "get", get)


async def test_system_points_at_each_shadow_copy_oldest_first(monkeypatch):
    _volumes(monkeypatch, ["1", "1@vss10", "1@vss2", "2", "2@vss1", "1@vss1", "11@vss1"])
    out = await srv._system_shadows("pc", "1")
    assert [c["arguments"]["volume"] for c in out["compare_with"]] == ["1@vss1", "1@vss2", "1@vss10"]
    assert all(c == {"tool": "cdexp_system", "arguments": {"disk": "pc", "volume": c["arguments"]["volume"]}}
               for c in out["compare_with"]) and out["compare_with_note"] == srv.SYSTEM_SHADOWS_NOTE


async def test_cdexp_system_carries_the_copies(call, monkeypatch):
    async def findings(*args, **kwargs):
        return {"_untrusted": srv.UNTRUSTED, "found": [{"product": "Windows 7"}]}

    async def nothing(*args, **kwargs):
        return {}

    async def offers(*args, **kwargs):
        return {}

    monkeypatch.setattr(srv, "_windows_findings", findings)
    monkeypatch.setattr(srv, "_sticky_present", nothing)
    monkeypatch.setattr(srv, "_offer_on", offers)
    _volumes(monkeypatch, ["1", "1@vss1"])
    out = await call("cdexp_system", disk="pc", volume="1")
    assert out["compare_with"] == [{"tool": "cdexp_system", "arguments": {"disk": "pc", "volume": "1@vss1"}}]


@pytest.mark.parametrize("volume, labels, fail", [("1@vss1", ["1", "1@vss1"], False), ("1", ["1", "2"], False),
                                                  ("1", ["1@vss1"], True)])
async def test_no_pointer_on_a_copy_without_copies_or_unanswered(monkeypatch, volume, labels, fail):
    _volumes(monkeypatch, labels, fail)
    assert await srv._system_shadows("pc", volume) == {}


async def test_a_copy_not_indexed_is_indexed_first(monkeypatch):
    _volumes(monkeypatch, ["1", "1@vss1", "1@vss2", "1@vss3"], unindexed={"1@vss1"}, broken={"1@vss3"})
    calls = (await srv._system_shadows("pc", "1"))["compare_with"]
    assert [(c["tool"], c["arguments"]["volume"]) for c in calls] == [
        ("cdexp_index_volume", "1@vss1"), ("cdexp_system", "1@vss1"), ("cdexp_system", "1@vss2")]


async def test_at_most_three_copies_are_named(monkeypatch):
    _volumes(monkeypatch, [f"1@vss{i}" for i in range(1, 7)])
    assert len((await srv._system_shadows("pc", "1"))["compare_with"]) == srv.SHADOW_CALLS_MAX


# -- 5: names other kinds give their columns ---------------------------------------------------------------------------

@pytest.mark.parametrize("analysis, asked, read", [
    ("evtx", "time", "time_created"), ("mail", "preview", "body_preview"),
    ("mail", "attachment_names", "attachments"), ("browser-history", "file", "database")])
async def test_names_agents_asked_for_are_read_as_the_kinds_own(call, monkeypatch, analysis, asked, read):
    _job(monkeypatch, [{read: "x", "other": 1}], analysis, [analysis])
    out = await call("cdexp_job_results", job_id="1-1", columns=[asked])
    assert out["columns_read_as"] == {asked: read} and out["columns_read_as_note"] == srv.COLUMNS_READ_AS_OTHER
    assert out["rows"] == [{read: "x"}]


async def test_lnk_keeps_its_own_read_as_note(call, monkeypatch):
    _job(monkeypatch, [{"lnk_modified": "x"}], "lnk", ["lnk"])
    out = await call("cdexp_job_results", job_id="1-1", columns=["time"])
    assert out["columns_read_as_note"] == srv.COLUMNS_READ_AS_NOTE


# -- 6: execution's default columns ----------------------------------------------------------------------------------

async def test_execution_pages_leave_its_long_key_and_note_out_by_default(call, monkeypatch):
    row = {c: "v" for c in ("source", "path", "time", "time_is", "run_count", "focus_count", "focus_time_ms",
                            "position", "sha1", "size", "link_date", "user", "artifact", "key", "note")}
    _job(monkeypatch, [row], "execution", ["execution"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["columns_default"] == list(srv.COLUMNS_DEFAULT["execution"])
    assert "key" not in out["rows"][0] and "note" not in out["rows"][0] and out["rows"][0]["sha1"] == "v"
    assert out.get("notes_left_out")  # the note column's rows are counted, as for any page that leaves it out


# -- 7: long summary fields once a job ---------------------------------------------------------------------------------

async def test_a_long_summary_field_is_given_once_a_job(call, monkeypatch):
    long = [f"sudo apt-get install package-{i}" for i in range(200)]
    _job(monkeypatch, [{"n": 1}], "packages", ["packages"],
         summary={"notes": ["short"], "installs_by_hand": long, "files": 3})
    _generation(monkeypatch)
    first = await call("cdexp_job_results", job_id="1-1")
    assert first["summary"]["installs_by_hand"] == long and "summary_given_before" not in first
    again = await call("cdexp_job_results", job_id="1-1")
    assert again["summary_given_before"] == ["installs_by_hand"] and "installs_by_hand" not in again["summary"]
    assert again["summary"]["files"] == 3 and again["summary"]["notes"] == ["short"]
    assert again["summary_given_note"] == srv.SUMMARY_GIVEN_NOTE


async def test_a_changed_or_short_field_is_given_again(call, monkeypatch):
    summary = {"notes": [], "installs_by_hand": ["x" * 3000], "small": ["y"]}
    _job(monkeypatch, [{"n": 1}], "packages", ["packages"], summary=summary)
    _generation(monkeypatch)
    await call("cdexp_job_results", job_id="1-1")
    summary["installs_by_hand"] = ["z" * 3000]
    again = await call("cdexp_job_results", job_id="1-1")
    assert "summary_given_before" not in again and again["summary"]["small"] == ["y"]


async def test_many_short_notes_are_never_a_field_given_once(call, monkeypatch):
    notes = [f"note {i:03} " + "x" * 40 for i in range(60)]  # each short, together over 2,000 bytes
    _job(monkeypatch, [{"n": 1}], "packages", ["packages"], summary={"notes": notes})
    _generation(monkeypatch)
    await call("cdexp_job_results", job_id="1-1")
    again = await call("cdexp_job_results", job_id="1-1")
    assert again["summary"]["notes"] == notes and "summary_given_before" not in again


async def test_past_the_first_page_nothing_is_marked(call, monkeypatch):
    _job(monkeypatch, [{"n": 1}, {"n": 2}], "packages", ["packages"], summary={"notes": [], "x": ["a" * 3000]})
    _generation(monkeypatch)
    await call("cdexp_job_results", job_id="1-1", offset=1)
    assert "x" in (await call("cdexp_job_results", job_id="1-1"))["summary"]


# -- 8: prefetch's refusal names files with name ---------------------------------------------------------------------

def test_the_prefetch_refusal_names_files_with_name():
    assert "files: true in the same call" in srv.PREFETCH_NAMES_ONLY


# -- cdexp 9928d11: a file Windows left out of a shadow copy ------------------------------------------------------------

@pytest.mark.parametrize("copy, held", [
    ([_file(srv.SEARCH_DB_DEFAULT, True)], True),  # a freed record only
    ([], True),  # not there at all
    ([_file(srv.SEARCH_DB_DEFAULT)], False),  # there: as before (no run covers it here)
])
async def test_search_index_on_a_copy_without_its_index_is_held_back(monkeypatch, copy, held):
    _shadow_place(monkeypatch, {"1": [_file(srv.SEARCH_DB_DEFAULT)], "1@vss1": copy}, [])
    assert await srv._not_worth_offering(SI) is held


async def test_a_copy_without_the_index_and_no_live_one_is_offered_as_before(monkeypatch):
    _shadow_place(monkeypatch, {"1": [_file(srv.SEARCH_DB_DEFAULT, True)], "1@vss1": []}, [])
    assert await srv._not_worth_offering(SI) is False
    _shadow_place(monkeypatch, {"1@vss1": []}, [])  # the live answer not known
    assert await srv._not_worth_offering(SI) is False


async def test_evtx_on_a_copy_without_its_log_is_not_held_by_this_rule(monkeypatch):
    log = srv.VISTA_LOGS + "/System.evtx"
    _shadow_place(monkeypatch, {"1": [_file(log)], "1@vss1": []}, [])
    assert await srv._not_worth_offering({"disk": "pc", "volume": "1@vss1", "kind": "evtx"}) is False


# -- review of the change: cdexp_flagged's notes and a cleared prefetch job -------------------------------------------

def _per_job(monkeypatch, declared=True):
    real = srv._declared

    async def declared_(feature):
        return declared if feature == srv.READ_FAILURES_JOB_FEATURE else await real(feature)

    monkeypatch.setattr(srv, "_declared", declared_)


@pytest.mark.parametrize("declared", [True, False])
async def test_flagged_read_failures_note_follows_the_per_job_feature(call, monkeypatch, declared):
    from test_repeat1 import _failed_job
    _failed_job(monkeypatch, failures=2)
    _per_job(monkeypatch, declared)
    out = await call("cdexp_flagged")
    assert out["notes"]["read_failures"] == (srv.READ_FAILURES_JOB_NOTE if declared else srv.READ_FAILURES_NOTE)


@pytest.mark.parametrize("declared", [True, False])
async def test_unreadable_read_failures_note_follows_the_per_job_feature(call, monkeypatch, declared):
    from test_repeat1 import _failed_job
    _failed_job(monkeypatch, failures=5)
    _per_job(monkeypatch, declared)
    srv._flag_failed["1-1"] = None
    out = await call("cdexp_flagged")
    assert out["read_failures_note"] == (srv.READ_FAILURES_JOB_NOTE if declared else srv.READ_FAILURES_NOTE)


async def test_clearing_the_index_job_marks_its_prefetch_warning(call, monkeypatch):
    from test_parity import _live
    srv._prefetch_stopped[("pc", "2")] = "3-4"
    srv._prefetch_stopped[("pc", "3")] = "3-5"
    _live(monkeypatch, [{"id": 4, "kind": "index", "status": "done"}, {"id": 5, "kind": "index", "status": "running"}])
    await call("cdexp_clear_jobs", even_unread=True)
    assert srv._index_warning("pc", "2")["index_warning"] == srv.PREFETCH_STOPPED_CLEARED
    assert srv._index_warning("pc", "3")["index_warning"] == srv.PREFETCH_STOPPED_WARNING


# -- follow-up: cdexp fbfe6f8 (diff-sides-order) and e14572e's answers ------------------------------------------------

@pytest.mark.parametrize("value, ok", [(True, True), (False, True), ("yes", False), (1, False)])
def test_older_first_is_a_boolean(value, ok):
    if ok:
        srv._check_options("diff", {"other_disk": "pc", "other_volume": "1", "older_first": value}, {"pc"})
    else:
        with pytest.raises(srv.ToolError, match="older_first"):
            srv._check_options("diff", {"other_disk": "pc", "other_volume": "1", "older_first": value}, {"pc"})


def test_older_first_never_narrows_and_is_in_the_help():
    assert "older_first" in srv.NOT_NARROWING and "older_first" in srv.ANALYSIS_OPTIONS["diff"]
    assert "diff-sides-order" in srv.ANALYSIS_HELP["diff"] and "records_reused" in srv.ANALYSIS_HELP["diff"]


def _diff_rows():
    return [{"change": "removed", "path": "/Users/u/AppData/Local/Microsoft/Windows/Burn/Burn/x.txt"},
            {"change": "added", "path": "/Users/u/AppData/Local/Microsoft/Windows/Burn/Burn/y.txt"}]


@pytest.mark.parametrize("swapped, places", [
    (True, [("pc", "1@vss1"), ("pc", "1")]),  # A is now the other volume, B the job's own
    (False, [None, ("pc", "1@vss1")]),
    (None, None),  # not known: no row names a place
])
def test_diff_rows_follow_a_swap_of_the_sides(swapped, places):
    srv._remember_run("1-1", "pc", "1", "diff", {"other_disk": "pc", "other_volume": "1@vss1", "older_first": True})
    srv._remember_options("1-1", {"other_disk": "pc", "other_volume": "1@vss1", "older_first": True})
    summary = {"sides_order": {"older": "A", "basis": "shadow", "swapped": swapped}} if swapped is not None else {}
    groups = srv._wanted_groups(_diff_rows(), "diff", "1-1", summary)
    if places is None:
        assert groups == [([], set(), None, {})]
    else:
        assert [g[2] for g in groups] == places


def test_without_older_first_the_sides_are_as_given():
    srv._remember_run("1-1", "pc", "1", "diff", {"other_disk": "pc", "other_volume": "1@vss1"})
    srv._remember_options("1-1", {"other_disk": "pc", "other_volume": "1@vss1"})
    assert [g[2] for g in srv._wanted_groups(_diff_rows(), "diff", "1-1", {})] == [None, ("pc", "1@vss1")]


def test_jumplists_default_columns_tell_tasks_apart():
    assert {"arguments", "description"} <= set(srv.COLUMNS_DEFAULT["jumplists"])


async def test_a_cdexp_that_orders_diffs_itself_is_deferred_to(call, monkeypatch):
    from test_round26 import _features, _post

    async def names():
        return {"pc"}

    monkeypatch.setattr(srv, "_saved_names", names)
    _post(monkeypatch)
    _features(monkeypatch, ["diff", srv.DIFF_SIDES_ORDER_FEATURE])
    out = await call("cdexp_run_analysis", disk="pc", volume="1", kind="diff",
                     options={"other_disk": "pc", "other_volume": "1@vss1", "older_first": True})
    assert "sides_order" not in out
    srv._remember_run("1-1", "pc", "1", "diff", {"other_disk": "pc", "other_volume": "1@vss1"})
    order = {"older": "B", "basis": "shadow copy", "swapped": False}
    _job(monkeypatch, [{"change": "added", "path": "/x"}], "diff", ["diff"],
         summary={"notes": [], "sides_order": order})
    _generation(monkeypatch)
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["summary"]["sides_order"] == order and "sides_order_note" not in page


async def test_older_first_needs_its_feature(call, monkeypatch):
    from test_round26 import _features, _post

    async def names():
        return {"pc"}

    monkeypatch.setattr(srv, "_saved_names", names)
    _post(monkeypatch)
    _features(monkeypatch, ["diff"])
    with pytest.raises(ToolFailed, match="diff-sides-order"):
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="diff",
                   options={"other_disk": "pc", "other_volume": "1@vss1", "older_first": True})
    out = await call("cdexp_run_analysis", disk="pc", volume="1", kind="diff",
                     options={"other_disk": "pc", "other_volume": "1@vss1", "older_first": False})
    assert out["sides_order"] == {"later": "a", "basis": "shadow"}  # an older cdexp: this server's own reading


def test_doc_meta_help_names_word_97_2003_previews():
    help_ = srv.ANALYSIS_HELP["doc-meta"]
    assert "doc-meta-doc-text" in help_ and "Word 97-2003 .doc" in help_ and "doc-meta-xls-ppt-text" in help_  # 2026-11-12: .xls and .ppt read too


# -- round r1212, item 1a: recycle-bin's default columns leave other_names out ------------------------------------------

async def test_recycle_bin_pages_leave_other_names_out_by_default_and_say_so(call, monkeypatch):
    names = [{"path": f"/Users/a/Desktop/temp/{i}", "last_seen": "2015-03-25T15:13:39Z"} for i in range(8)]
    row = {"original_path": "C:\\x.jpg", "deleted": "2015-03-24T20:11:42Z", "contents_kind": "file (deleted)",
           "other_names": names, "record_file": "/$Recycle.Bin/S-1/$IX.jpg", "note": ""}
    _job(monkeypatch, [row, {**row, "other_names": None}], "recycle-bin", ["recycle-bin"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["columns_default"] == [c for c in srv.COLUMNS_DEFAULT["recycle-bin"] if c in row]  # the job's own
    assert "other_names" not in srv.COLUMNS_DEFAULT["recycle-bin"] and "other_names" not in out["rows"][0] and out["rows"][0]["record_file"] == "/$Recycle.Bin/S-1/$IX.jpg"
    assert out["substance_left_out"] == {"other_names": 1}  # the one row that has them
    asked = await call("cdexp_job_results", job_id="1-1", columns=["original_path", "other_names"])
    assert asked["rows"][0]["other_names"] == names and "substance_left_out" not in asked


async def test_a_recycled_folder_that_was_empty_is_said_where_its_column_is_left_out(call, monkeypatch):
    # cdexp c2e054d5's folder_was_empty was in no text here, and a default page left it out with nothing said
    said = "yes: the change journal has the folder's move into the bin, and nothing taken out of it after"
    row = {"original_path": "C:\\d", "deleted": "2015-03-24T20:11:42Z", "contents_kind": "dir", "folder_was_empty": said, "note": ""}
    _job(monkeypatch, [row, {**row, "contents_kind": "file", "folder_was_empty": None}], "recycle-bin", ["recycle-bin"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert "folder_was_empty" not in out["rows"][0] and out["substance_left_out"] == {"folder_was_empty": 1}
    asked = await call("cdexp_job_results", job_id="1-1", columns=["original_path", "folder_was_empty"])
    assert asked["rows"][0]["folder_was_empty"] == said and "substance_left_out" not in asked
    help_ = json.dumps(await call("cdexp_analysis_help", kind="recycle-bin"))
    assert "folder_was_empty (feature recycle-bin-was-empty" in help_ and "cannot be told" in help_
    columns = (CDEXP_SRC / "cdexp" / "ops.py").read_text(encoding="utf-8")
    assert '"folder_was_empty"' in columns or "recycle-bin-was-empty" not in (await srv._features() or [])


async def test_system_leads_with_cdexps_comparison_with_the_oldest_indexed_copy(call, monkeypatch):
    # r1221 r1 item 4 (cdexp e36c632b, system-against): the comparison is made, not only offered
    async def findings(*args, **kwargs):
        return {"_untrusted": srv.UNTRUSTED, "found": [{"product": "Windows 7"}]}

    async def nothing(*args, **kwargs):
        return {}

    async def declared(feature):
        return feature == srv.SYSTEM_AGAINST_FEATURE

    many = [{"name": f"p{i}", "key": f"k{i}"} for i in range(srv.PROGRAMS_AGAINST_SHOWN + 3)]
    asked = []
    get_volumes = None

    async def get(*segments, params=None, **_kw):
        if segments[-1] == "system":
            asked.append((segments, params))
            return {"found": [{"product": "Windows 7", "programs_against": {
                "volume": "1@vss2", "added": many, "removed": [{"name": "CCleaner", "key": "CCleaner"}],
                "changed": [], "duplicates": []}}]}, {}
        if segments[-1] == "entry":
            if segments[3] == "1@vss1":
                raise CdexpApiError(409, "not_indexed", "not indexed")
            return {"path": "/"}, {}
        return {"volumes": [{"label": v} for v in ("1", "1@vss1", "1@vss2")]}, {}

    monkeypatch.setattr(srv, "_windows_findings", findings)
    monkeypatch.setattr(srv, "_sticky_present", nothing)
    monkeypatch.setattr(srv, "_offer_on", nothing)
    monkeypatch.setattr(srv, "_declared", declared)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_system", disk="pc", volume="1")
    assert asked == [(("disks", "pc", "volumes", "1", "system"), {"against": "1@vss2"})]  # the oldest indexed
    against = out["found"][0]["programs_against"]
    assert against["removed"] == [{"name": "CCleaner", "key": "CCleaner"}]
    assert len(against["added"]) == srv.PROGRAMS_AGAINST_SHOWN and against["added_total"] == len(many)
    assert out["programs_against_note"] == srv.PROGRAMS_AGAINST_NOTE.format(label="1@vss2")
    assert "_indexed_copies" not in out and out["compare_with"]  # the offers stay

    async def undeclared(feature):
        return False

    monkeypatch.setattr(srv, "_declared", undeclared)
    asked.clear()
    out = await call("cdexp_system", disk="pc", volume="1")
    assert asked == [] and "programs_against_note" not in out and "_indexed_copies" not in out
