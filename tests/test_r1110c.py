"""Fixes from eval round r1110c (2026-11-10, server 8f3a33a, cdexp dfb932c): a clock-changes job's large jumps on its
first results page, a hashed diff's estimate less the files its excludes leave out, lnk all offered where the default
left shortcuts out, and text-logs' time read with its basis."""
from __future__ import annotations

import pytest
from test_r1109 import JUMPS, _clock_job
from test_r1110b import GIB, _diff_place
from test_round26 import _job, _kinds
from test_round28 import _generation

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_flag_checked", "_results_read", "_row_counts_cache"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: a clock-changes job's first results page -------------------------------------------------------------------------

async def test_the_first_results_page_of_a_clock_changes_job_gives_its_large_jumps(call, monkeypatch):
    _job(monkeypatch, JUMPS, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["large_jumps"][0]["process"] == "evil-clock.exe" and out["large_jumps_note"] == srv.LARGE_JUMPS_NOTE
    assert "clock_jumps" in out and list(out).index("large_jumps") < list(out).index("rows")
    later = await call("cdexp_job_results", job_id="1-1", offset=2)
    assert "large_jumps" not in later and "clock_jumps" not in later


async def test_a_where_page_at_offset_0_counts_the_whole_job(call, monkeypatch):
    _job(monkeypatch, JUMPS, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where={"large": False})
    assert len(out["large_jumps"]) == 3 and out["rows"] == [JUMPS[4]]  # the job's jumps, not the where's rows


async def test_the_status_and_the_first_page_give_the_same_jumps(call, monkeypatch):
    status = await _clock_job(call, monkeypatch, JUMPS)
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["large_jumps"] == status["large_jumps"]


async def test_the_first_page_keeps_room_for_the_jumps(call, monkeypatch):
    rows = JUMPS + [{"logged": "2021-04-30T00:00:00Z", "jump_seconds": 0.1, "large": False, "source": "x",
                     "pad": "p" * 3000} for _ in range(40)]
    _job(monkeypatch, rows, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", limit=50)
    assert "large_jumps" in out and srv._sent_bytes(out) <= srv.PAGE_BUDGET + 2000


# -- 2: a hashed diff's estimate less the excluded files -----------------------------------------------------------------

@pytest.mark.parametrize("pattern, expected", [
    ("/VM.vmdk", ("/", "VM.vmdk")),
    ("/Users/x/big.iso", ("/Users/x", "big.iso")),
    ("*/Temp/*", ("/", "*")),
    ("/Windows/*.log", ("/Windows", "*.log")),
    ("/pagefile.sys", ("/", "pagefile.sys")),
])
def test_an_exclude_is_found_by_its_folder_and_name(pattern, expected):
    assert srv._exclude_find(pattern) == expected


def _found(monkeypatch, rows, truncated=False):
    asked = []

    async def select(disk, volume, pattern, deleted, under, kind, exclude, *rest, **kw):
        asked.append((disk, pattern, under))
        return rows, truncated, True

    monkeypatch.setattr(srv, "_select", select)
    return asked


VM = {"path": "/VM.vmdk", "kind": "file", "size": 8 * GIB}
OPTIONS = {"other_disk": "b", "other_volume": "1", "hash": True, "exclude": ["/VM.vmdk"]}


async def test_a_diffs_excludes_are_taken_off_its_figure(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    asked = _found(monkeypatch, [VM])
    assert f"come to {2 * GIB} and {2 * GIB} bytes" in await srv._too_costly("a", "1", "diff", OPTIONS)
    assert asked == [("a", "VM.vmdk", "/"), ("b", "VM.vmdk", "/")]


async def test_a_refusal_says_what_the_excludes_took_off(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 20 * GIB, ("b", "1"): 20 * GIB})
    _found(monkeypatch, [VM])
    refused = await srv._too_costly("a", "1", "diff", OPTIONS)
    assert f"less the {8 * GIB} and {8 * GIB} bytes of files the excludes leave out, come to {12 * GIB}" in refused
    assert "24.0 GiB together" in refused


@pytest.mark.parametrize("rows, truncated", [
    ([VM], True),  # cdexp's limit cut the find off: nothing taken off
    ([{**VM, "path": "/VM.vmdk.bak"}], False),  # not the excluded path
    ([{**VM, "stream": "ads"}], False),  # a stream row
    ([{**VM, "size": "8"}], False),  # a size not a number
])
async def test_what_is_not_known_to_be_excluded_takes_nothing_off(monkeypatch, rows, truncated):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    _found(monkeypatch, rows, truncated)
    assert await srv._too_costly("a", "1", "diff", OPTIONS)


async def test_a_wildcard_exclude_matches_as_cdexps_does(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    _found(monkeypatch, [{"path": "/Users/x/AppData/Local/Temp/big.tmp", "kind": "file", "size": 4 * GIB},
                         {"path": "/Users/x/AppData/Local/Temp/sub/more.tmp", "kind": "file", "size": 4 * GIB}])
    assert f"come to {2 * GIB} and {2 * GIB} bytes" in await srv._too_costly("a", "1", "diff", {**OPTIONS, "exclude": ["*/TEMP/*"]})


async def test_a_file_two_patterns_name_is_taken_off_once(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 13 * GIB, ("b", "1"): 13 * GIB})
    _found(monkeypatch, [VM])
    assert await srv._too_costly("a", "1", "diff", {**OPTIONS, "exclude": ["/VM.vmdk", "/VM*"]})


async def test_an_excluded_folder_takes_off_what_it_holds_only_with_a_star(monkeypatch):
    # Review of 30f9016 (D1): cdexp's "/VMs" leaves out the folder's entry alone; "/VMs*" leaves out what it holds.
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    asked = _found(monkeypatch, [{"path": "/VMs/disk.vmdk", "kind": "file", "size": 8 * GIB}])
    assert await srv._too_costly("a", "1", "diff", {**OPTIONS, "exclude": ["/VMs"]})
    assert asked[0] == ("a", "VMs", "/")
    assert f"come to {2 * GIB} and {2 * GIB} bytes" in await srv._too_costly("a", "1", "diff", {**OPTIONS, "exclude": ["/VMs*"]})
    assert asked[-1] == ("b", "*", "/")


async def test_an_exclude_that_fails_takes_nothing_off(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})

    async def select(*args, **kw):
        raise RuntimeError("boom")

    monkeypatch.setattr(srv, "_select", select)
    assert await srv._too_costly("a", "1", "diff", OPTIONS)


# -- 3: lnk all offered where the default left shortcuts out -------------------------------------------------------------

LNK_ROWS = [{"path": "/Users/x/AppData/Roaming/Microsoft/Windows/Recent/a.lnk", "target": "C:\\a.txt"}]


@pytest.mark.parametrize("features, elsewhere, offered", [
    (["lnk", "lnk-coverage"], 153, True),
    (["lnk"], 153, False),  # an older cdexp: no all to offer
    (["lnk", "lnk-coverage"], 0, False),
    (["lnk", "lnk-coverage"], None, False),  # a run with path or all
    (["lnk", "lnk-coverage"], True, False),
])
async def test_lnk_all_is_offered_where_the_default_left_shortcuts_out(call, monkeypatch, features, elsewhere,
                                                                       offered):
    summary = {"notes": ["read: the Recent folders"], "elsewhere": elsewhere}
    _job(monkeypatch, LNK_ROWS, "lnk", features, summary=summary)
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1")
    calls = [c for c in out.get("next_calls", []) if c["arguments"].get("kind") == "lnk"]
    assert bool(calls) is offered
    if offered:
        assert calls[0]["arguments"] == {"disk": "pc", "volume": "2", "kind": "lnk", "options": {"all": True}}
        assert "153 other .lnk file(s)" in calls[0]["why"]


async def test_lnk_all_is_not_offered_once_a_run_with_all_ran(call, monkeypatch):
    _job(monkeypatch, LNK_ROWS, "lnk", ["lnk", "lnk-coverage"], summary={"elsewhere": 9})
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "lnk", {})
    srv._remember_run("1-2", "pc", "2", "lnk", {"all": True})

    async def runs_known():
        return [("1-2", "pc", "2", "lnk", {"all": True}, "done")]

    monkeypatch.setattr(srv, "_runs_known", runs_known)
    out = await call("cdexp_job_results", job_id="1-1")
    assert "lnk" not in _kinds(out)


async def test_other_kinds_still_offer_nothing_of_their_own_kind(call, monkeypatch):
    rows = [{"path": "/Users/x/AppData/Local/Google/Drive/sync_log.log"}]
    _job(monkeypatch, rows, "google-drive", ["google-drive"], summary={"elsewhere": 5})
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1")
    assert "google-drive" not in _kinds(out)


# -- 4: text-logs' time with its basis -------------------------------------------------------------------------------

LOG = [{"time": "2015-01-01T09:41:58Z", "time_from": "line", "kind": "line", "line": "boot"},
       {"time": "2015-01-01T09:41:58Z", "time_from": "previous line", "kind": "continuation", "line": "exploit"},
       {"time": "2015-01-01T10:00:00Z", "time_from": "line", "kind": "line", "line": "later"}]


async def test_a_text_logs_page_asked_for_time_shows_time_from(call, monkeypatch):
    _job(monkeypatch, LOG, "text-logs", ["text-logs"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", columns=["time", "line"])
    assert out["columns_added"] == ["time_from"] and out["rows"][1]["time_from"] == "previous line"
    assert out["columns_added_note"] == srv.COLUMNS_ADDED_NOTES["text-logs"] and "continued_left_out" not in out


async def test_a_where_on_time_counts_the_rows_it_matched_by_an_inherited_time(call, monkeypatch):
    _job(monkeypatch, LOG, "text-logs", ["text-logs"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where={"time": {"prefix": "2015-01-01T09"}})
    assert out["continued_in_where"] == 1 and out["continued_in_where_note"] == srv.CONTINUED_WHERE_NOTE
    other = await call("cdexp_job_results", job_id="1-1", where={"line": "exploit"})
    assert "continued_in_where" not in other  # no time test
    none = await call("cdexp_job_results", job_id="1-1", where={"time": {"prefix": "2015-01-01T10"}})
    assert "continued_in_where" not in none


# -- cdexp 5cdea2e, 722dce2, 6a189ec: outage waits and residues ----------------------------------------------------------

def test_a_waiting_job_says_so_and_its_text_is_scrubbed():
    out = srv._job_out({"id": 3, "kind": "analysis", "status": "running", "source_waiting": "waiting 15 s (1 of 4)"}, 1)
    assert out["source_waiting_note"] == srv.JOB_WAITING_NOTE and out["id"] == "1-3"
    assert "source_waiting_note" not in srv._job_out({"id": 3, "kind": "analysis", "status": "running"}, 1)


@pytest.mark.parametrize("job, summary, expected", [
    ({"reads_recovered": 2}, None, 2), (None, {"reads_recovered": 3}, 3), ({"reads_recovered": 0}, None, None),
    ({"reads_recovered": True}, None, None),
])
def test_reads_recovered_is_given_with_its_note(job, summary, expected):
    out = srv._read_failures(job, summary)
    assert out.get("reads_recovered") == expected
    assert ("reads_recovered_note" in out) is (expected is not None) and "read_failures" not in out


def test_reads_recovered_rides_beside_read_failures():
    out = srv._read_failures({"read_failures": 1, "reads_recovered": 4}, None)
    assert out["read_failures"] == 1 and out["reads_recovered"] == 4


@pytest.mark.parametrize("info, skipped", [
    ({"layout_skipped": True}, True), ({"layout_skipped": True, "volumes": [{"label": "1"}]}, False),
    ({"volumes": []}, False), (None, False),
])
def test_a_skipped_layout_is_unknown(info, skipped):
    assert srv._layout_skipped(info) is skipped


def _disk(monkeypatch, info):
    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "pc"}], {}
        if segments == ("info",):
            return {}, {}
        return info, {}

    monkeypatch.setattr(srv.client, "get", get)


async def test_disk_info_while_its_source_waits(call, monkeypatch):
    _disk(monkeypatch, {"name": "pc", "description": "x", "layout_skipped": True, "source_waiting": "waiting 30 s"})
    out = await call("cdexp_disk_info", disk="pc")
    assert out["source_waiting_note"] == srv.DISK_WAITING_NOTE and out["layout_skipped"] is True


async def test_an_export_while_the_source_waits_is_refused_as_waiting_not_as_no_volume(call, monkeypatch):
    _disk(monkeypatch, {"name": "pc", "layout_skipped": True, "source_waiting": "waiting"})
    monkeypatch.setenv("CDEXP_MCP_EXPORT_ROOT", "/nonexistent-root-for-test")
    with pytest.raises(Exception) as caught:
        await call("cdexp_export", disk="pc", volume="1", paths=["/a"], folder="f", purpose="checking an outage refusal")
    assert "waiting out an outage" in str(caught.value) and "has no volume" not in str(caught.value)


async def test_check_image_is_not_started_while_the_source_waits(monkeypatch):
    _disk(monkeypatch, {"name": "pc", "layout_skipped": True, "source_waiting": "waiting"})

    async def place(disk):
        return "remote"

    monkeypatch.setattr(srv, "_disk_place", place)
    assert await srv._check_image_refusal("pc") == srv.CHECK_IMAGE_WAITING
