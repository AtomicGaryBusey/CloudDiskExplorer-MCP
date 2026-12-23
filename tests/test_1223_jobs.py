"""Hunt 4 (2026-12-23), runs, offers and unread jobs: which run covers another, cdexp's job IDs as text, the ext-deleted job
a find points at, a diff's sides, its hash estimate, runs of a disk that was closed, and options that are true or false."""
from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_results_read", "_flag_checked", "_flag_failed", "_offers", "_job_offers"):
        monkeypatch.setattr(srv, name, {})


def _job(n, kind, disk="pc", volume="2"):
    """An analysis as cdexp's job list gives it: its ID is text (gui/jobs.py: Job(str(next(ids))))."""
    return {"id": str(n), "kind": "analysis", "analysis": kind, "status": "done", "disk": disk, "volume": volume,
            "result": {"rows": 4}}


def _superseded(kind, j_options, k_options, first=1, second=2) -> bool:
    srv._remember_run(f"1-{first}", "pc", "2", kind, j_options)
    srv._remember_run(f"1-{second}", "pc", "2", kind, k_options)
    srv._results_read[f"1-{second}"] = True
    unread, over = srv._unread_split([_job(first, kind), _job(second, kind)], 1)
    assert len(unread) + len(over) == 1
    return bool(over)


# -- 1 and 2: which run covers another; job IDs are text ----------------------------------------------------------------

# Every option not in srv.COVERING_EXTRAS, reviewed against cdexp's gui/analysis.py and ops: each selects, changes what a
# row says, or reads another thing. A new option fails the test below until it is put here or there.
NOT_COVERING = {
    "check-volume": {"ram_slack", "integrity"}, "check-times": {"path", "only", "history", "also"},
    "journal": {"reason", "since", "until", "name", "ref", "under", "exclude", "rules", "summary", "closes_only",
                "lifecycles", "lifecycle_reason"},
    "logfile": {"record"}, "dedup": {"max_size"}, "mlog": set(), "index-slack": {"path", "all", "old_pages"},
    "timeline": {"deleted", "clock_corrected"}, "collect": {"targets", "deleted", "streams", "dry_run", "max_size"},
    "diff": {"other_disk", "other_volume", "only", "under", "exclude", "deleted", "hash", "noise", "root_a", "root_b",
             "folder_depth", "into_images", "hash_max_size"},
    "mail-diff": {"other_disk", "other_volume", "path"}, "check-archive": {"path", "all"}, "fat-orphans": {"hash"},
    "udf-history": {"hash"}, "owner": {"offsets", "disk_offset", "cluster"}, "recycle-bin": {"path"},
    "evtx": {"path", "ids", "providers", "after", "before", "events"},
    "browser-history": {"path", "kinds", "after", "before"}, "lnk": {"path", "all"}, "jumplists": {"path"},
    "shellbags": {"path"}, "exif": {"path"}, "prefetch": {"path", "name", "list", "run_counts", "files_matching"},
    "execution": {"sources"}, "logins": {"path", "remote"}, "zipscan": {"path", "offset", "length", "disk_offset"},
    "mail": {"path", "message"},
    "ext-deleted": {"hash", "after", "before", "journal_volume", "name", "exclude", "earlier_files", "uid"},
    "ext-journal": {"journal_volume"},
    "text-logs": {"path", "grep", "after", "before", "collapse", "group", "no_kernel", "address"},
    "doc-meta": {"path", "by_content", "recovered", "preview"},
    "search-index": {"path", "stores", "grep", "text"}, "explorer": {"path"}, "sticky-notes": {"path"},
    "google-drive": {"path"}, "free-search": {"text", "hex", "ignore_case", "max_bytes"},
    "sqlite": {"path", "table", "state"}, "packages": set(), "pcap": {"path"},
    "hashset": {"sets", "path", "show", "deleted", "max_size"}, "clock-changes": set(),
    "f2fs-deleted": {"earlier", "hash"}, "reiserfs-deleted": {"hash"}, "burns": set(), "srum": {"path", "tables"},
    "tasks": set(), "tcc": set(), "biome": {"streams"}, "quarantine": {"all"}, "fsevents": {"path", "grep", "flags"},
    "persistence": {"all"}, "installs": {"files", "check"}, "recent": set(), "ds-store": {"under", "records"},
    "spotlight": {"deleted_only", "grep", "attributes"},
    "unified-log": {"path", "after", "before", "grep", "process", "subsystem", "kinds", "levels", "fast"},
    "xfs-deleted": {"no_hash"}, "xfs-log": {"no_hash", "log_volume"},
    "yara": {"rules", "name", "under", "exclude", "deleted", "max_size", "max_bytes", "timeout"},
    "grep": {"text", "hex", "regex", "ignore_case", "name", "under", "exclude", "deleted", "max_size", "max_bytes",
             "max_file_hits", "max_hits"},
    "launched": set(), "forte-agent": set(), "webapps": set(), "zfs-history": set(), "crypto-inventory": set(),
    "ps-history": {"path"}, "nonzero-map": {"start", "min_run", "granularity", "max_runs", "live"},
}


def test_every_option_is_classified_once():
    covering = {(kind, option) for option, kinds in srv.COVERING_EXTRAS.items() for kind in kinds}
    not_covering = {(kind, option) for kind, options in NOT_COVERING.items() for option in options}
    offered = {(kind, option) for kind, options in srv.ANALYSIS_OPTIONS.items() for option in options}
    assert not covering & not_covering
    assert covering | not_covering == offered
    assert set(NOT_COVERING) == set(srv.ANALYSIS_OPTIONS)
    assert srv.DEFAULT_TRUE <= offered


@pytest.mark.parametrize("kind, option", sorted(
    (kind, option) for kind, options in NOT_COVERING.items() for option in options))
def test_an_option_not_known_to_cover_does_not(kind, option):
    # Any value but the default: a later read run with it never takes an unread run without it off the list.
    value = False if (kind, option) in srv.DEFAULT_TRUE else "x"
    assert not _superseded(kind, {}, {option: value})


@pytest.mark.parametrize("kind, option", sorted((k, o) for o, kinds in srv.COVERING_EXTRAS.items() for k in kinds))
def test_an_option_known_to_cover_does(kind, option):
    assert _superseded(kind, {}, {option: True})


@pytest.mark.parametrize("kind, j_options, k_options, superseded", [
    ("timeline", {}, {"deleted": False}, False),  # the finding: a narrow run hid the whole one
    ("timeline", {"deleted": False}, {}, True), ("timeline", {"deleted": True}, {}, True),
    ("timeline", {}, {"deleted": True}, True), ("timeline", {"deleted": False}, {"deleted": False}, True),
    ("timeline", {"deleted": False}, {"deleted": False, "fractions": True}, True),
    ("ext-deleted", {}, {"hash": False}, False), ("ext-deleted", {}, {"earlier_files": False}, False),
    ("logfile", {}, {"record": 0}, False), ("journal", {}, {"ref": 0}, False),  # 0 is a selection
    ("logfile", {"record": 0}, {"record": 0}, True), ("logfile", {"record": 0}, {}, False),
    ("diff", {}, {"hash": True}, False), ("diff", {}, {"hash": False, "deleted": False}, True),
    ("browser-history", {}, {"files": True}, False),  # an option of another kind's
    ("browser-history", {"kinds": ["search"]}, {"kinds": ["search"], "search_once": True}, False),
    ("browser-history", {"kinds": ["visit"]}, {"kinds": ["visit"], "search_once": True}, True),
    ("timeline", {"clock_corrected": False}, {}, True),
    ("evtx", {"providers": []}, {}, True),
    ("evtx", {}, {"providers": []}, True),
    ("evtx", {"providers": ["cdrom"], "free": False}, {}, True),  # an option left at nothing, and one where reads
])
def test_only_a_run_that_leaves_nothing_out_supersedes(kind, j_options, k_options, superseded):
    assert _superseded(kind, j_options, k_options) is superseded


@pytest.mark.parametrize("value, nothing", [(None, True), ("", True), ([], True), ({}, True), (False, True),
                                            (True, False), (0, False), ("x", False)])
def test_what_counts_as_an_option_left_at_nothing(value, nothing):
    assert srv._at_default("logfile", "record", value) is nothing


def test_a_wider_run_is_not_read_instead_where_it_left_something_out():
    offer = {"disk": "pc", "volume": "2", "kind": "evtx", "options": {"ids": [6005], "free": False}}
    whole, windowed = ("1-1", "pc", "2", "evtx", {}, "done"), ("1-2", "pc", "2", "evtx", {"events": ["a:1"]}, "done")
    assert srv._wider_run(offer, [windowed, whole])[0][0] == "1-1"
    assert srv._wider_run(offer, [windowed]) is None


def test_a_run_limited_by_a_default_is_named():
    call = {"disk": "pc", "volume": "2", "kind": "ext-deleted"}
    note = srv._narrower_note(call, [("pc", "2", "ext-deleted", {"hash": False, "earlier_files": True})], "")
    assert "limited by `hash` (by giving no hashes);" in note
    assert srv._narrower_note(call, [("pc", "2", "ext-deleted", {"hash": True})], "") is None


def test_job_ids_order_as_numbers():
    assert _superseded("evtx", {}, {}, first=9, second=10)
    assert sorted(["2-1", "1-10", "1-9"], key=srv._job_order) == ["1-9", "1-10", "2-1"]
    assert [srv._job_number({"id": i}) for i in ("7", 7, True, "x", "\u00b2", None)] == [7, 7, None, None, None, None]


def test_a_later_diff_is_named_by_number():
    sides = {"other_disk": "old", "other_volume": "2"}
    srv._remember_run("1-9", "pc", "2", "diff", sides)
    srv._remember_run("1-10", "pc", "2", "diff", {**sides, "deleted": True})
    srv._results_read["1-10"] = True
    listed = [_job(9, "diff"), _job(10, "diff")]
    assert srv._later_run(listed[0], "1-9", listed, 1) == {"later_run": ["1-10"]}
    srv._results_read["1-9"] = True
    assert srv._later_run(listed[1], "1-10", listed, 1) == {}


def test_hashes_across_jobs_lists_them_in_order(monkeypatch):
    kept = []
    monkeypatch.setattr(srv, "_keep_tool_flag", lambda key, flag: kept.append(key))
    for n in (9, 10):
        srv._remember_run(f"1-{n}", "pc", "2", "evtx", {})
    srv._note_hashes_across(["1-10", "1-9"], 1)
    assert kept == [("match_hashes", "1-9", "1-10")]


@pytest.mark.parametrize("k_options, kept", [({"deleted": False}, True), ({}, False)])
async def test_clear_jobs_keeps_an_unread_run_a_narrow_one_did_not_cover(call, k_options, kept):
    await call("cdexp_index_volume", disk="ntfs", volume="0", wait_seconds=30)
    ids = []
    for options in ({}, k_options):
        started = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="timeline", options=options,
                             wait_seconds=30)
        assert started["job"]["status"] == "done"
        ids.append(started["job"]["id"])
        srv._results_read.pop(started["job"]["id"], None)
    await call("cdexp_job_results", job_id=ids[1])
    jobs, _ = await srv.client.get("jobs")
    assert all(isinstance(j["id"], str) for j in jobs)  # cdexp's form, which the fakes here take
    unread, over = srv._unread_split(jobs, await srv.client.generation())
    assert (ids[0] in [j["job_id"] for j in unread]) is kept
    assert ([(j["job_id"], j["superseded_by"]) for j in over if j["job_id"] == ids[0]] == [tuple(ids)]) is not kept
    if kept:
        with pytest.raises(Exception, match="unread|not read|nothing has read"):
            await call("cdexp_clear_jobs")
