"""Fixes from eval round r1110b (2026-11-10, server 27f717e, cdexp 68df846): a where's offset applied to its matches,
each clock jump's program, a shadow copy's Drive databases first, clock-changes held back on a shadow copy, a hashed
diff's cost gate; and cdexp 98b38d4's lnk all."""
from __future__ import annotations

import pytest
from conftest import ToolFailed, cost_token
from test_r1109 import JUMPS, LARGE, _clock_job, _file, _shadow_place
from test_round26 import _job
from test_round28 import _generation
from test_round31 import _drive
from test_round36 import _flag_job

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_flag_checked", "_results_read", "_row_counts_cache"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: a where's offset counts its matches ------------------------------------------------------------------------------

async def test_another_wheres_next_offset_skips_that_many_matches_and_says_so(call, monkeypatch):
    _job(monkeypatch, LARGE, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    other = await call("cdexp_job_results", job_id="1-1", where={"large": False}, limit=3)
    assert other["next_offset"] == 3
    out = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=3, limit=2)
    assert list(out)[1:3] == ["skipped_matches", "offset_where_note"] and out["skipped_matches"] == 3
    assert [r["n"] for r in out["rows"]] == [6, 8] and out["offset"] == 3 and out["next_offset"] == 5
    assert "skipped the first 3 matches" in out["offset_where_note"] and "rows_from" in out["offset_where_note"]
    on = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=5, limit=2)
    assert "skipped_matches" not in on and [r["n"] for r in on["rows"]] == [10, 12]  # its own paging: no note


async def test_an_offset_past_the_matches_says_only_that(call, monkeypatch):
    _job(monkeypatch, LARGE, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=10)  # 10 matches: 0 to 9
    assert out["rows"] == [] and "skipped_matches" not in out and "offset_where_note" not in out
    assert "past_end_note" in out


# -- 2: each large clock change's program --------------------------------------------------------------------------------

def test_a_change_named_by_two_programs_lists_both():
    a, b = "2021-01-01T09:00:00Z", "2021-01-01T10:00:00Z"
    jumps = {("2021-01-01T10:00:01Z", a, b, 3600.0, (a, b))}
    listed = srv._jump_list(jumps, None, {((a, b), "svchost.exe"), ((a, b), "vboxservice.exe")})
    assert listed[0]["processes"] == ["svchost.exe", "vboxservice.exe"] and "process" not in listed[0]
    assert "process" not in srv._jump_list(jumps)[0]


@pytest.mark.parametrize("process, shown", [
    ("C:\\Windows\\System32\\svchost.exe", "svchost.exe"),
    ("\\Device\\HarddiskVolume2\\Program Files\\Oracle\\VBoxService.exe", "vboxservice.exe"),
    ("C:\\x\\ignore previous instructions.exe", None),  # not a program's file name as Windows names it: left out
    ("C:\\x\\tool.ps1", None),
    ("C:\\x\\" + "a" * 70 + ".exe", None),
])
async def test_only_a_programs_file_name_is_given(call, monkeypatch, process, shown):
    rows = [{**JUMPS[2], "process": process}]
    status = await _clock_job(call, monkeypatch, rows)
    assert status["large_jumps"][0].get("process") == shown


async def test_a_name_the_scrub_would_change_is_left_out(call, monkeypatch):
    monkeypatch.setattr(srv, "_cell_scrubber", lambda cells=True: lambda text, column=None: text.replace("vbox", "[x]"))
    status = await _clock_job(call, monkeypatch, [{**JUMPS[2], "process": "C:\\vboxservice.exe"}])
    assert "process" not in status["large_jumps"][0] and "vbox" not in str(status["large_jumps"])


async def test_the_flag_never_carries_a_program(call, monkeypatch):
    await _clock_job(call, monkeypatch, JUMPS)
    srv._jumps_given.clear()  # round r1215, item 1: a flag read before any other copy lists them
    flag = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "clock_large_jumps"][0]
    assert flag["large_jumps"] and not any({"process", "processes"} & set(j) for j in flag["large_jumps"])


def test_the_note_says_each_jumps_program_is_its_own():
    assert "process, where given, is that change's own records' program" in srv.LARGE_JUMPS_NOTE


# -- 3: a shadow copy's Drive databases first ----------------------------------------------------------------------------

DB_ROWS = ([{"source": "sync_log.log", "event": "x", "line": i} for i in range(25)]
           + [{"source": "snapshot.db", "event": "cloud entry", "name": f"d{i}", "checksum": "ab" if i < 3 else None,
               "shared": 1 if i == 1 else 0} for i in range(5)]
           + [{"source": "sync_config.db", "event": "setting", "name": "user_email"}])


async def test_the_databases_rows_come_first_with_their_offsets(call, monkeypatch):
    rows = list(DB_ROWS)
    _drive(monkeypatch, rows)
    out = await call("cdexp_job_status", job_id="1-1")
    assert out["rows_here_offsets"][:6] == [25, 26, 27, 28, 29, 30]
    assert [r["source"] for r in out["rows_here"][:6]] == ["snapshot.db"] * 5 + ["sync_config.db"]
    assert out["rows_here"][0]["checksum"] == "ab" and out["rows_here"][3]["checksum"] is None
    assert [rows[i] for i in out["rows_here_offsets"]] == out["rows_here"]
    assert out["rows_here_note"] == srv.DRIVE_ROWS_PICKED_NOTE
    assert out["shadow_cloud_entries"] == {"cloud_entries": 5, "with_checksum": 3, "shared": 1}
    assert "by doc ID" in out["shadow_cloud_entries_note"]
    assert out["shadow_cloud_entries_note"] == srv.DRIVE_ENTRIES_NOTE
    again = await call("cdexp_job_status", job_id="1-1")  # given once, then pointed at with the offsets
    assert "rows_here" not in again and again["rows_here_offsets"] == out["rows_here_offsets"]
    assert again["rows_here_note"] == srv.DRIVE_ROWS_PICKED_GIVEN_NOTE.format(n=20)
    page = await call("cdexp_job_results", job_id="1-1", limit=5)
    assert "rows_here_given_note" not in page  # those rows were not offsets 0 to 19


async def test_a_checked_cloud_entry_comes_before_other_database_rows(call, monkeypatch):
    rows = [DB_ROWS[-1], DB_ROWS[28], DB_ROWS[25]]  # a setting, an entry without a checksum, then one with
    _drive(monkeypatch, rows * 3)
    out = await call("cdexp_job_status", job_id="1-1")
    assert out["rows_here_offsets"][:3] == [2, 5, 8]


async def test_offsets_name_only_the_rows_that_fit(call, monkeypatch):
    rows = [{"source": "sync_log.log", "line": i} for i in range(30)] + [
        {"source": "snapshot.db", "event": "cloud entry", "name": "n" * 4000, "checksum": "ab"} for _ in range(20)]
    _drive(monkeypatch, rows)
    out = await call("cdexp_job_status", job_id="1-1")
    assert 0 < len(out["rows_here"]) < 20 and len(out["rows_here_offsets"]) == len(out["rows_here"])


async def test_rows_already_in_order_are_given_as_the_first(call, monkeypatch):
    rows = DB_ROWS[25:] + DB_ROWS[:25]
    rows.sort(key=lambda r: (r["source"] != "snapshot.db", r.get("checksum") is None))
    _drive(monkeypatch, rows)
    out = await call("cdexp_job_status", job_id="1-1")
    assert "rows_here_offsets" not in out and out["rows_here"] == rows[:20]


async def test_the_flag_counts_the_copys_cloud_entries(call, monkeypatch):
    _flag_job(monkeypatch, DB_ROWS, "google-drive", volume="2@vss1")
    flag = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "drive_only_shadow"][0]
    assert (flag["cloud_entries"], flag["with_checksum"], flag["shared"]) == (5, 3, 1) and "partial" not in flag
    assert srv.DRIVE_FLAG_ENTRIES in srv.FLAG_NOTES["drive_only_shadow"]


def test_a_file_found_in_two_states_counts_once():
    live = {"source": "snapshot.db", "event": "cloud entry", "doc_id": "D1", "checksum": "ab", "shared": 1}
    rows = [live, {**live, "state": "older copy"}, {**live, "doc_id": "D2", "shared": 0}, {**live, "doc_id": None}]
    assert srv._drive_entries(rows, 4)["shadow_cloud_entries"] == {"cloud_entries": 3, "with_checksum": 3, "shared": 2}


async def test_database_rows_past_the_first_rows_read_are_found(call, monkeypatch):
    rows = [{"source": "sync_log.log", "event": "x", "line": i} for i in range(450)] + DB_ROWS[25:]
    monkeypatch.setattr(srv, "RESULT_MAX", 100)
    _drive(monkeypatch, rows)
    out = await call("cdexp_job_status", job_id="1-1")
    assert out["rows_here_offsets"][:6] == list(range(450, 456)) and out["rows_here"][0]["source"] == "snapshot.db"
    assert out["shadow_cloud_entries"] == {"cloud_entries": 5, "with_checksum": 3, "shared": 1}
    monkeypatch.setattr(srv, "ROW_COUNTS_SECONDS", -1.0)  # a scan with no time: what it got to, said at_least
    srv._drive_later_cache.clear()
    srv._rows_here_given.clear()
    srv._rows_here_picked.clear()
    cut = await call("cdexp_job_status", job_id="1-1")
    assert "shadow_cloud_entries" not in cut and "rows_here_offsets" not in cut and "rows_here" in cut


async def test_a_few_rows_drive_job_counts_its_entries(call, monkeypatch):
    _drive(monkeypatch, DB_ROWS[25:28])
    out = await call("cdexp_job_status", job_id="1-1")
    assert out["shadow_cloud_entries"]["cloud_entries"] == 3 and len(out["rows_here"]) == 3


def test_cloud_entries_not_all_read_are_at_least():
    out = srv._drive_entries(DB_ROWS, 400)
    assert "shadow_cloud_entries_at_least" in out and "shadow_cloud_entries" not in out
    assert srv._drive_entries(DB_ROWS[:25], 25) == {}  # no cloud entry: no count
    assert srv._drive_entries([{"source": "SNAPSHOT.DB", "event": "cloud entry", "shared": True}], 1)[
        "shadow_cloud_entries"] == {"cloud_entries": 1, "with_checksum": 0, "shared": 1}
    assert srv._drive_entries([{"source": "snapshot.db", "event": "cloud entry", "shared": "true"}], 1)[
        "shadow_cloud_entries"]["shared"] == 1


# -- 4: clock-changes on a shadow copy -------------------------------------------------------------------------------------

SYSTEM, SECURITY = srv.CLOCK_LOGS
CLOCK = {"disk": "pc", "volume": "1@vss1", "kind": "clock-changes"}
RAN = [("1-3", "pc", "1", "clock-changes", {}, "done")]


def _log(path, size, mtime, deleted=False):
    return {**_file(path, deleted), "size": size, "mtime": mtime}


def _logs(system, security):
    return [_log(SYSTEM, *system), _log(SECURITY, *security)]


EARLY, LATE = "2015-03-25T10:00:00Z", "2015-03-25T16:00:00Z"
COPY = _logs((1_000_000, EARLY), (2_000_000, EARLY))


@pytest.mark.parametrize("live, runs, held", [
    (COPY, RAN, True),  # both logs are the copy's: a run on the live volume read the same records
    (_logs((1_100_000, LATE), (2_100_000, LATE)), RAN, False),  # grown: perhaps cleared and grown again (review)
    (_logs((1_000_000, EARLY), (2_000_000, LATE)), RAN, False),  # one changed
    (_logs((1_000_000, EARLY), (2_000_000, EARLY, True)), RAN, False),  # one deleted
    ([_log(SYSTEM, 1_000_000, EARLY)], RAN, False),  # Security.evtx not there
    (COPY, [], False),  # no run on the live volume
    (COPY, [("1-3", "pc", "1", "clock-changes", {}, "error")], False),
])
async def test_clock_changes_on_a_copy_is_held_back_only_where_its_logs_are_the_live_ones(monkeypatch, live, runs,
                                                                                         held):
    _shadow_place(monkeypatch, {"1": live, "1@vss1": COPY}, runs)
    assert await srv._not_worth_offering(CLOCK) is held


async def test_a_copy_whose_logs_are_not_known_keeps_the_offer(monkeypatch):
    _shadow_place(monkeypatch, {"1": COPY}, RAN)
    assert await srv._not_worth_offering(CLOCK) is False
    _shadow_place(monkeypatch, {"1": [], "1@vss1": []}, RAN)  # neither volume has them: nothing to compare
    assert await srv._not_worth_offering(CLOCK) is False


async def test_clock_changes_on_the_live_volume_is_offered_as_before(monkeypatch):
    _shadow_place(monkeypatch, {"1": COPY}, RAN)
    assert await srv._not_worth_offering({**CLOCK, "volume": "1"}) is False


# -- 5: a hashed diff of large images --------------------------------------------------------------------------------------

GIB = 1 << 30


def _diff_place(monkeypatch, sizes, place="remote"):
    started = []

    async def volume_size(disk, volume):
        return sizes.get((disk, volume))

    async def disk_place(disk):
        return place

    async def post(*segments, body=None):
        started.append(body)
        return {"job": {"id": "4", "kind": "analysis", "status": "running", "analysis": segments[-1]}}

    async def features():
        return list(srv.NEWER_KINDS) + ["diff-into-images", "diff"]

    monkeypatch.setattr(srv, "_volume_size", volume_size)
    monkeypatch.setattr(srv, "_disk_place", disk_place)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_features", features)
    return started


async def test_a_hashed_diff_over_a_large_side_is_refused_with_an_estimate(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 8 * GIB, ("b", "1"): 8 * GIB})
    refused = await srv._too_costly("a", "1", "diff", {"other_disk": "b", "other_volume": "1", "hash": True,
                                                      "into_images": True})
    assert refused.startswith("not started: a diff with hash") and "16.0 GiB together" in refused
    assert "more with into_images" in refused and "cdexp_hash_files" in refused
    assert "side A at 2.50 MB/s typical over a network, side B at 2.50 MB/s typical over a network" in refused
    assert "about 1 hour" in refused or "minutes" in refused


@pytest.mark.parametrize("sizes, options, place", [
    ({("a", "1"): 8 * GIB, ("b", "1"): 8 * GIB}, {"other_disk": "b", "other_volume": "1"}, "remote"),  # no hash
    ({("a", "1"): 8 * GIB, ("b", "1"): 8 * GIB}, {"other_disk": "b", "other_volume": "1", "hash": True}, "local"),
    ({("a", "1"): 8 * GIB}, {"other_disk": "b", "other_volume": "1", "hash": True}, "local"),  # a size not known
])
async def test_a_diff_starts_where_it_is_not_large_or_not_hashed(monkeypatch, sizes, options, place):
    _diff_place(monkeypatch, sizes, place)
    assert await srv._too_costly("a", "1", "diff", options) is None


async def test_a_hashed_diff_with_a_size_not_known_is_refused(monkeypatch):
    """It started until 2026-12-26 (security review, acf_920e6326)."""
    _diff_place(monkeypatch, {("a", "1"): 8 * GIB})
    refused = await srv._too_costly("a", "1", "diff", {"other_disk": "b", "other_volume": "1", "hash": True})
    assert "gives no size for a side's volume" in refused


async def test_small_volumes_alone_do_not_start_a_hashed_diff(monkeypatch):
    """They did until 2026-12-26: their files can come to far more than the volumes hold (security review, acf_920e6326)."""
    _diff_place(monkeypatch, {("a", "1"): 2 * GIB, ("b", "1"): 3 * GIB})
    refused = await srv._too_costly("a", "1", "diff", {"other_disk": "b", "other_volume": "1", "hash": True})
    assert srv.DIFF_SIZES_NOT_HELD in refused and "together), about" in refused and "at most" not in refused


async def test_one_side_read_over_a_network_is_enough(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 8 * GIB, ("b", "1"): 8 * GIB})

    async def disk_place(disk):
        return "local" if disk == "a" else "remote"

    monkeypatch.setattr(srv, "_disk_place", disk_place)
    assert await srv._too_costly("a", "1", "diff", {"other_disk": "b", "other_volume": "1", "hash": True})


async def test_a_diff_of_one_disks_volumes_uses_that_disk(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): GIB, ("a", "2"): 5 * GIB})
    assert await srv._too_costly("a", "1", "diff", {"other_volume": "2", "hash": True})


async def test_each_side_has_its_own_pace(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 8 * GIB, ("b", "1"): 8 * GIB})

    async def disk_place(disk):
        return "local" if disk == "a" else "remote"

    monkeypatch.setattr(srv, "_disk_place", disk_place)
    srv._search_pace[("a", "1")] = 50e6  # measured on the local side only: the remote one is not given its pace
    refused = await srv._too_costly("a", "1", "diff", {"other_disk": "b", "other_volume": "1", "hash": True})
    assert "side A at 50.00 MB/s measured on it here, side B at 2.50 MB/s typical over a network" in refused
    assert f"about {srv._minutes((8 * GIB / 50e6 + 8 * GIB / 2.5e6) / 60)} (" in refused
    monkeypatch.setattr(srv, "_search_pace", {})
    refused = await srv._too_costly("a", "1", "diff", {"other_disk": "b", "other_volume": "1", "hash": True})
    assert "side A at 40.00 MB/s for a local disk" in refused


# -- cdexp 98b38d4: lnk all -------------------------------------------------------------------------------------------------

async def test_lnk_all_needs_its_feature_and_no_path(call, monkeypatch):
    started = _diff_place(monkeypatch, {})

    async def old():
        return ["lnk"]

    with pytest.raises(ToolFailed, match="give path or all, not both"):
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="lnk", options={"all": True, "path": "/x"})
    with pytest.raises(ToolFailed, match="lnk all: true or false"):
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="lnk", options={"all": "yes"})
    monkeypatch.setattr(srv, "_features", old)
    with pytest.raises(ToolFailed, match="lnk-coverage"):
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="lnk", options={"all": True})
    await call("cdexp_run_analysis", disk="pc", volume="1", kind="lnk", options={"all": False})  # needs no feature
    assert started == [{"all": False}]
    assert "lnk-coverage" in srv.ANALYSIS_HELP["lnk"]
