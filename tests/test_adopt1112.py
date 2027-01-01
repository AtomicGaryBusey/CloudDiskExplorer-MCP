"""cdexp adoptions of 2026-11-12 (cdexp 46f0ae9..e326a19, backlog items 5 and 17, with a1f6be6's and 6215081's
semantics): zipscan's implausible end records and scan_on, prefetch's executable_path and loaded_only_here,
browser-history's search_once, the journal's recycled and no-delete-record deletions, clock-changes' slow clock,
recycle-bin's contents_info, mail's attachment hashes, ext deleted names in ls and owner on ls and find rows, text-logs'
repeated lines, a diff's images_older, doc-meta's .xls and .ppt text, Linux accounts' moved lines, Linux network and
persistence."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import CDEXP_SRC, ToolFailed, _indexed
from test_parity import _cdexp_kinds, _run
from test_round26 import EVIDENCE, _done, _features, _job, _post
from test_round28 import _generation, _jobs_listed, _real_features

import clouddiskexplorer_mcp.server as srv

ADOPTED = ("zipscan-implausible", "prefetch-only-here", "browser-search-once", "journal-recycled", "clock-changes-slow",
           "recycle-bin-contents-info", "mail-attachment-hashes", "ext-deleted-entries", "accounts-line-moved",
           "network-linux", "persistence-linux", "doc-meta-xls-ppt-text")


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_options", "_job_wanted", "_offers", "_job_offers",
                 "_burn_noted", "_row_counts_cache", "_flag_checked", "_results_read", "_ls_indexed", "_tool_flags",
                 "_where_matched", "_plain_pages", "_read_as_next"):
        monkeypatch.setattr(srv, name, {})


def test_cdexp_declares_every_feature_adopted_and_the_readme_names_each():
    real = _real_features(burns=True)
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    for feature in ADOPTED:
        assert feature in real, feature
        assert f"`{feature}`" in readme, feature


def test_the_new_options_are_cdexps():
    kinds = _cdexp_kinds()
    for kind in ("recycle-bin", "browser-history"):
        ours, theirs = srv.ANALYSIS_OPTIONS[kind], kinds[kind] - {"format", "output"}
        # every option of the cdexp tested against; beyond it, only options newer than that cdexp, each refused
        # without its feature (R1203_OPTIONS): browser-history's clock_corrected came after the stable pin
        assert theirs <= ours and ours - theirs <= {key for k, key in srv.R1203_OPTIONS if k == kind}, kind
    assert "contents_info" in srv.ANALYSIS_OPTIONS["recycle-bin"]
    assert "search_once" in srv.ANALYSIS_OPTIONS["browser-history"]


# -- options, each refused without its feature --------------------------------------------------------------------------

@pytest.mark.parametrize("kind, options, feature", [
    ("browser-history", {"search_once": True}, "browser-search-once"),
    ("browser-history", {"search_once": True, "kinds": ["search"]}, "browser-search-once"),
    ("recycle-bin", {"contents_info": True}, "recycle-bin-contents-info"),
])
async def test_each_option_is_sent_where_declared_and_refused_without(call, monkeypatch, kind, options, feature):
    sent = _post(monkeypatch)
    _features(monkeypatch, [kind])
    with pytest.raises(ToolFailed, match=f"no {feature} support"):
        await _run(call, kind, options)
    assert not sent
    _features(monkeypatch, [kind, feature])
    await _run(call, kind, options)
    assert sent[-1][1] == options


@pytest.mark.parametrize("kind, options", [("browser-history", {"search_once": False}),
                                           ("recycle-bin", {"contents_info": False})])
async def test_false_asks_for_nothing_and_needs_no_feature(call, monkeypatch, kind, options):
    sent = _post(monkeypatch)
    _features(monkeypatch, [kind])
    await _run(call, kind, options)
    assert sent[-1][1] == options


@pytest.mark.parametrize("kind, options, words", [
    ("browser-history", {"search_once": "yes"}, "browser-history search_once: true or false"),
    ("recycle-bin", {"contents_info": 1}, "recycle-bin contents_info: true or false"),
])
async def test_bad_values_are_refused_before_anything_is_sent(call, monkeypatch, kind, options, words):
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features(burns=True))
    with pytest.raises(ToolFailed, match=words):
        await _run(call, kind, options)
    assert not sent


async def test_contents_info_over_a_network_says_its_cost(call, monkeypatch):
    _post(monkeypatch)
    _features(monkeypatch, ["recycle-bin", "recycle-bin-contents-info"])
    places = {"remote": True}

    async def place(disk):
        return "remote" if places["remote"] else "local"

    monkeypatch.setattr(srv, "_disk_place", place)
    assert (await _run(call, "recycle-bin", {"contents_info": True}))["cost_note"] == srv.CONTENTS_INFO_COST_NOTE
    places["remote"] = False
    assert "cost_note" not in await _run(call, "recycle-bin", {"contents_info": True})
    places["remote"] = True
    assert "cost_note" not in await _run(call, "recycle-bin", {})


# -- coverage -----------------------------------------------------------------------------------------------------------

def _offer(kind, options=None):
    return {"disk": "pc", "volume": "2", "kind": kind, **({"options": options} if options is not None else {})}


@pytest.mark.parametrize("ran, offered, covers", [
    ({"search_once": True}, None, True),  # visits stay: no narrower
    ({"search_once": True, "kinds": ["visit", "search"]}, {"kinds": ["visit", "search"]}, True),
    ({"search_once": True, "kinds": ["search"]}, {"kinds": ["search"]}, False),  # one row per search: narrower
    ({"search_once": True, "kinds": ["search", "download"]}, {"kinds": ["search", "download"]}, False),
    ({"search_once": False, "kinds": ["search"]}, {"kinds": ["search"]}, True),
    ({"search_once": True}, {"search_once": True}, True),
])
def test_search_once_narrows_only_without_visits(ran, offered, covers):
    assert srv._covered(_offer("browser-history", offered), [("pc", "2", "browser-history", ran)]) is covers
    note = srv._narrower_note(_offer("browser-history", offered), [("pc", "2", "browser-history", ran)], "")
    assert (note is not None and "to one row per search" in note) is (not covers)


@pytest.mark.parametrize("ran, offered, covers", [
    ({"contents_info": True}, None, True),  # more columns on the same rows
    ({}, {"contents_info": True}, False),
    ({"contents_info": True}, {"contents_info": True}, True),
])
def test_contents_info_covers_an_offer_without_it(ran, offered, covers):
    assert srv._covered(_offer("recycle-bin", offered), [("pc", "2", "recycle-bin", ran)]) is covers
    assert srv._narrower_note(_offer("recycle-bin", None), [("pc", "2", "recycle-bin", ran)], "") is None


def test_the_options_select_nothing_away_in_general():
    for key in ("contents_info", "search_once"):
        assert key in srv.COVERING_EXTRAS and key in srv.NOT_NARROWING
    assert not srv._narrows("browser-history", "search_once", {"search_once": True, "kinds": []})
    assert not srv._narrows("recycle-bin", "contents_info", {"contents_info": True})


# -- recycle-bin: items only in a shadow copy offer contents_info -------------------------------------------------------

SHADOW_ITEM = {"original_path": "C:\\Users\\a\\" + EVIDENCE + ".docx", "contents_kind":
               "not on the volume; in shadow copy 1@vss1:/$Recycle.Bin/S-1/$R1.docx (a file) (read it with -v "
               "LABEL@vssN)"}


@pytest.mark.parametrize("rows, features, offered", [
    ([SHADOW_ITEM, SHADOW_ITEM], ["recycle-bin", "recycle-bin-contents-info"], True),
    ([SHADOW_ITEM], ["recycle-bin"], False),  # an older cdexp
    ([{**SHADOW_ITEM, "contents_sha256": "a" * 64}], ["recycle-bin", "recycle-bin-contents-info"], False),  # hashed
    # Round r1216: an item on the volume, not hashed, is offered too (recycle-bin-hashes, test_r1216)
    ([{"original_path": "C:\\x", "contents_kind": "file", "contents_sha256": "a" * 64}],
     ["recycle-bin", "recycle-bin-contents-info"], False),
])
async def test_shadow_only_items_offer_contents_info(call, monkeypatch, rows, features, offered):
    _job(monkeypatch, rows, "recycle-bin", features)
    out = await srv._finished(_done("recycle-bin"))
    calls = [c for c in out.get("next_calls", []) if c["arguments"].get("kind") == "recycle-bin"]
    assert bool(calls) is offered
    if offered:
        assert calls[0]["arguments"] == {"disk": "pc", "volume": "2", "kind": "recycle-bin",
                                         "options": {"contents_info": True}}
        assert calls[0]["why"].startswith(f"{len(rows)} of this job's items") and EVIDENCE not in json.dumps(calls)


async def test_no_contents_info_offer_after_a_run_with_it(call, monkeypatch):
    _job(monkeypatch, [SHADOW_ITEM], "recycle-bin", ["recycle-bin", "recycle-bin-contents-info"])
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [{"id": 1, "kind": "analysis", "analysis": "recycle-bin", "status": "done",
                                "disk": "pc", "volume": "2"}])
    srv._remember_run("1-1", "pc", "2", "recycle-bin", {"contents_info": True})
    out = await srv._finished(_done("recycle-bin"))
    assert not [c for c in out.get("next_calls", []) if c["arguments"].get("kind") == "recycle-bin"]


@pytest.mark.parametrize("column", ["contents_sha256", "attachment_sha256"])
def test_max_cell_chars_never_cuts_the_hashes(column):
    value = "; ".join(["a" * 64, "-", "b" * 64])
    assert srv._keep_cell(column, value)
    rows, _ = srv._cut_cells([{column: value, "other": "x" * 300}], 40)[:2]
    assert rows[0][column] == value and rows[0]["other"] != "x" * 300


# -- journal: recycled and no delete record -----------------------------------------------------------------------------

async def test_the_journal_counts_recycled_and_no_delete_record(monkeypatch):
    summary = {"deleted_as": {"recycled": 3, "no delete record": 2, "deleted": 4, EVIDENCE: 1}, "notes": []}
    _job(monkeypatch, [{"file": "1-1", "deleted_as": "recycled: moved into the Recycle Bin as /$Recycle.Bin/" + EVIDENCE}],
         "journal", ["journal"], summary=summary)
    out = await srv._finished(_done("journal"))
    assert out["deleted_as_counts"] == {"recycled": 3, "no delete record": 2, "deleted": 4}
    assert EVIDENCE not in json.dumps(out["deleted_as_counts"])
    for words in ('"recycled"', '"no delete record"', "ref \\\"SEGMENT-SEQUENCE\\\" alone", "restored from the bin"):
        assert words.replace('\\"', '"') in srv.DELETED_AS_NOTE, words


def test_a_restored_then_deleted_file_is_counted_as_deleted_by_its_kind():
    # cdexp a1f6be6: "deleted: not from the Recycle Bin; ..." is a reading of deleted; cdexp keys the count by the text
    # before the first colon, and this server takes cdexp's counts by those kinds only.
    text = "deleted: not from the Recycle Bin; it had been in the bin as /$Recycle.Bin/x from T, and was moved out"
    assert text.split(":", 1)[0] in srv.DELETED_AS_KINDS and text.split(":", 1)[0] == "deleted"
    assert "deleted_as" in srv.CELL_NOTE_NAMES  # quoted paths: scrubbed as a cell, never cut


# -- clock-changes: the slow clock ---------------------------------------------------------------------------------------

def _forward(record, source, past, since, stamped):
    return {"logged": "2021-04-29T19:58:30Z", "old_time": "2021-04-29T19:58:00Z", "new_time": "2021-04-30T00:58:00Z",
            "jump_seconds": 18000.0, "large": True, "source": source, "record": record, "already_past_old": past,
            "slow_since": since, "stamped_early": stamped, "process": "C:\\Windows\\System32\\svchost.exe"}


def test_each_record_carries_its_own_logs_slow_clock_counts():
    kg = "System log, Kernel-General 1"
    rows = [_forward(40, kg, 2, "2021-04-29T15:00:00Z", 17), _forward(900, srv.CLOCK_4616_SOURCE, 0, None, None)]
    counts = srv._clock_counts(rows)
    jump = srv._jump_list(counts["large_jumps"], counts["jump_records"])[0]
    assert jump["records"] == [{"source": srv.CLOCK_4616_SOURCE, "record": 900, "already_past_old": 0},
                               {"source": kg, "record": 40, "already_past_old": 2,
                                "slow_since": "2021-04-29T15:00:00Z", "stamped_early": 17}]


@pytest.mark.parametrize("past, since, stamped", [(True, "x", -1), ("2", EVIDENCE, 1.5), (None, 5, False)])
def test_values_of_another_shape_are_left_out(past, since, stamped):
    counts = srv._clock_counts([_forward(40, "x", past, since, stamped)])
    record = srv._jump_list(counts["large_jumps"], counts["jump_records"])[0]["records"][0]
    assert record == {"source": None, "record": 40}


def test_the_note_keeps_stamped_early_and_already_past_old_apart():
    note = srv.LARGE_JUMPS_NOTE
    assert srv.SLOW_CLOCK_SENTENCE in note
    sentences = [s for s in note.split(". ") if "stamped_early" in s or "already_past_old" in s]
    early = [s for s in sentences if "seconds early" in s]
    assert early and all("stamped_early" in s and "already_past_old" not in s for s in early)
    stand = [s for s in sentences if "stand" in s]
    assert stand and all("already_past_old" in s and "stamped_early" not in s for s in stand)
    assert "never read the two counts as one" in note and "Never shift the already_past_old records" in note
    assert "wrong_since" not in srv.SLOW_CLOCK_SENTENCE


def test_the_clock_help_follows_cdexps_semantics():
    help_ = srv.ANALYSIS_HELP["clock-changes"]
    for words in ("clock-changes-slow", "since its last large change", "first boot after those records",
                  "up to old_time", "about jump_seconds early", "logged_again is null where it was not counted"):
        assert words in help_, words


# -- zipscan: scan on from next_offset ----------------------------------------------------------------------------------

@pytest.mark.parametrize("options, next_offset, on", [
    ({"path": "/big.bin"}, 268_296_192, {"path": "/big.bin", "offset": 268_296_192}),
    ({"path": "/big.bin", "offset": "0x100", "length": 300 << 20}, 268_296_448,
     {"path": "/big.bin", "offset": 268_296_448, "length": 256 + (300 << 20) - 268_296_448}),
    ({"disk_offset": 1 << 30, "length": 1 << 30}, (1 << 30) + 268_296_192,
     {"disk_offset": (1 << 30) + 268_296_192, "length": (1 << 30) - 268_296_192}),
])
async def test_a_capped_zipscan_gives_the_call_that_scans_on(monkeypatch, options, next_offset, on):
    _job(monkeypatch, [{"offset": 1, "record": "local"}], "zipscan", ["zipscan"],
         summary={"bytes": 256 << 20, "next_offset": next_offset, "notes": []})
    srv._job_options["1-1"] = options
    out = await srv._finished(_done("zipscan"))
    assert out["scan_on"] == {"tool": "cdexp_run_analysis",
                              "arguments": {"disk": "pc", "volume": "2", "kind": "zipscan", "options": on}}
    assert out["scan_on_note"] == srv.ZIPSCAN_ON_NOTE and "drop the repeats by offset" in srv.ZIPSCAN_ON_NOTE


async def test_scan_on_rides_on_the_started_result(call, monkeypatch):
    _job(monkeypatch, [{"offset": 1, "record": "local"}], "zipscan", ["zipscan"],
         summary={"next_offset": 268_296_192, "notes": []})
    started_job = {"id": "1-1", "kind": "analysis", "status": "done", "analysis": "zipscan", "disk": "pc",
                   "volume": "2", "result": {"rows": 1}}

    async def post(*segments, body=None):
        return {"job": {**started_job, "id": 1}}

    async def with_job(started):
        return {"job": started_job}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_with_job", with_job)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="zipscan", options={"path": "/big.bin"})
    assert list(out)[1:3] == ["scan_on", "scan_on_note"]
    assert out["scan_on"]["arguments"]["options"] == {"path": "/big.bin", "offset": 268_296_192}


@pytest.mark.parametrize("options, summary, expected", [
    (None, {"next_offset": 5}, {"scan_on_note": srv.ZIPSCAN_ON_UNKNOWN}),  # started elsewhere
    ({"path": "/x"}, {"next_offset": None}, {}),
    ({"path": "/x"}, {"next_offset": True}, {}),
    ({"path": "/x", "length": 10}, {"next_offset": 10}, {}),  # the range is done
    ({"path": "/x", "length": "ten"}, {"next_offset": 5}, {"scan_on_note": srv.ZIPSCAN_ON_UNKNOWN}),
    ({"length": 10}, {"next_offset": 5}, {"scan_on_note": srv.ZIPSCAN_ON_UNKNOWN}),  # neither path nor disk_offset
    ({"path": "/x", "disk_offset": 0}, {"next_offset": 5}, {"scan_on_note": srv.ZIPSCAN_ON_UNKNOWN}),  # both
])
def test_no_call_where_none_can_be_built(options, summary, expected):
    if options is not None:
        srv._job_options["1-1"] = options
    assert srv._zipscan_on(_done("zipscan"), summary) == expected


def test_the_zipscan_help_names_implausible_and_the_overlap():
    help_ = srv.ANALYSIS_HELP["zipscan"]
    for words in ("zipscan-implausible", "implausible", '"not confirmed: ..."', "end_records_implausible",
                  "next_offset", "136 KiB", "by offset"):
        assert words in help_, words


# -- prefetch -----------------------------------------------------------------------------------------------------------

def test_the_prefetch_help_names_its_new_columns():
    help_ = srv.ANALYSIS_HELP["prefetch"]
    for words in ("prefetch-only-here", "executable_path", "loaded_only_here", "prefetch_hash", "There is no path "
                  "column", "Every .pf is read before the first row"):
        assert words in help_, words


async def test_a_path_column_on_prefetch_names_file_and_executable_path(call, monkeypatch):
    _job(monkeypatch, [{"executable": "A.EXE", "executable_path": "/x/a.exe", "file": "/Windows/Prefetch/A.pf"}],
         "prefetch", ["prefetch"])
    with pytest.raises(ToolFailed, match="'path': file \\(the .pf file read\\) or executable_path"):
        await call("cdexp_job_results", job_id="1-1", where={"path": "a"})
    out = await call("cdexp_job_results", job_id="1-1", columns=["path", "executable"])
    assert "file (the .pf file read) or executable_path" in out["columns_unknown_note"]
    assert srv.COLUMN_ALIASES.get("prefetch", {}).get("path") is None  # no alias: both are named


async def test_an_older_prefetch_gets_no_hint(call, monkeypatch):
    _job(monkeypatch, [{"executable": "A.EXE", "file": "/Windows/Prefetch/A.pf"}], "prefetch", ["prefetch"])
    with pytest.raises(ToolFailed) as raised:
        await call("cdexp_job_results", job_id="1-1", where={"path": "a"})
    assert "executable_path" not in str(raised.value)


@pytest.mark.parametrize("declared, noted", [(True, True), (False, False)])
async def test_a_running_prefetch_says_its_rows_come_last(call, monkeypatch, declared, noted):
    _post(monkeypatch)
    _features(monkeypatch, ["prefetch", "prefetch-names", *(["prefetch-only-here"] if declared else [])])
    out = await _run(call, "prefetch", {"name": "rundll32*"})
    assert ("rows_note" in out) is noted
    if noted:
        assert out["rows_note"] == srv.PREFETCH_ROWS_LATE_NOTE


# -- text-logs: repeated lines ------------------------------------------------------------------------------------------

LOG_ROWS = [{"message": "Failed password for root", "repeated": 0},  # no repeated line (a crafted "0 times" too)
            {"message": "Failed password for root", "repeated": 4},
            {"message": "Accepted password", "repeated": None},
            {"message": "Failed password for x", "repeated": 2}]


async def test_a_count_of_repeated_lines_says_how_many_events_they_stand_for(call, monkeypatch):
    _job(monkeypatch, LOG_ROWS, "text-logs", ["text-logs"])
    out = await call("cdexp_job_results", job_id="1-1", where={"message": "failed"}, count_only=True)
    assert (out["matched"], out["repeated_lines"], out["repeated_events"], out["events_counted"]) == (3, 2, 6, 7)
    assert out["repeated_note"] == srv.REPEATED_NOTE
    out = await call("cdexp_job_results", job_id="1-1", where={"message": "failed"}, distinct="message")
    assert out["events_counted"] == 7
    assert "repeated_lines" not in await call("cdexp_job_results", job_id="1-1", where={"message": "accepted"},
                                              count_only=True)


async def test_a_whole_count_reads_the_summary(call, monkeypatch):
    _job(monkeypatch, LOG_ROWS, "text-logs", ["text-logs"],
         summary={"repeated_lines": 2, "repeated_events": 6, "notes": []})
    out = await call("cdexp_job_results", job_id="1-1", count_only=True)
    assert (out["matched"], out["events_counted"]) == (4, 8)
    _job(monkeypatch, LOG_ROWS, "text-logs", ["text-logs"], summary={"repeated_lines": True, "notes": []})
    assert "repeated_lines" not in await call("cdexp_job_results", job_id="1-1", count_only=True)


# -- diff: images_older ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("order, noted", [
    ({"older": None, "images_older": "B", "basis": EVIDENCE, "swapped": False}, True),
    ({"older": "A", "basis": "x", "swapped": False}, False),
    ({"older": "A", "images_older": "A", "basis": "x", "swapped": False}, False),  # the sides are ordered
    ({"older": None, "basis": "not known", "swapped": False}, False),
])
def test_images_older_is_said_to_order_no_sides(order, noted):
    assert ("images_older_note" in srv._images_older("diff", {"sides_order": order})) is noted
    assert srv._images_older("mail-diff", {"sides_order": order}) == {}


def test_next_calls_with_older_first_keep_the_places_when_images_older_alone_is_given():
    srv._job_options["1-1"] = {"other_disk": "old", "other_volume": "3", "older_first": True}
    srv._runs["1-1"] = ("pc", "2", "diff", {})
    summary = {"sides_order": {"older": None, "images_older": "B", "basis": "x", "swapped": False}}
    groups = srv._wanted_groups([{"change": "removed", "path": "/a"}, {"change": "added", "path": "/b"}], "diff", "1-1", summary)
    assert [place for *_, place, _ in groups] == [None, ("old", "3")]


def test_the_diff_help_names_images_older_and_acquired_from():
    help_ = srv.ANALYSIS_HELP["diff"]
    for words in ("images_older", "acquired_from", "no order of the sides themselves", "older null"):
        assert words in help_, words


# -- ext: deleted names in ls, owner on ls and find --------------------------------------------------------------------

def _slack(n):
    return [{"path": f"/tmp/{EVIDENCE}{i}", "name": f"{EVIDENCE}{i}", "kind": "file", "ref": None if i % 2 else 1000 + i,
             "deleted": True, "carved": "a deleted name left in this folder's own directory blocks ...",
             "ext_recovery": {"inode": 1000 + i}} for i in range(n)]


def _ls(monkeypatch, indexed: int, slack: int, features=("ext-deleted-entries",)):
    rows = [{"path": f"/tmp/f{i}", "name": f"f{i}", "kind": "file", "ref": i, "deleted": False} for i in range(indexed)]
    asked: list[dict] = []

    async def get(*segments, params=None):
        assert segments[-1] == "ls"
        asked.append(dict(params))
        at, limit = params["offset"], params["limit"]
        page = rows[at:at + limit]
        more = at + limit < len(rows)
        return page + ([] if more else _slack(slack)), {"X-Cdexp-Truncated": "1"} if more else {}

    async def next_calls(*args, **kwargs):
        return {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_next_calls", next_calls)
    _features(monkeypatch, list(features))
    return asked


async def test_ls_pages_through_the_deleted_names_after_the_indexed_ones(call, monkeypatch):
    asked = _ls(monkeypatch, indexed=5, slack=12)
    seen, offset = [], 0
    for _ in range(10):  # bounded: a page that repeats the slack names would page on forever
        if offset is None:
            break
        out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=4, offset=offset)
        assert len(out["entries"]) <= 4  # cdexp's last page holds every slack name, whatever the limit
        seen += [e["path"] for e in out["entries"]]
        offset = out["next_offset"]
    assert seen == [f"/tmp/f{i}" for i in range(5)] + [f"/tmp/{EVIDENCE}{i}" for i in range(12)]
    assert out["total"] == 17
    assert [a["offset"] for a in asked] == [0, 4, 8, 12, 16]  # the indexed count remembered: no count read


async def test_an_offset_past_the_indexed_entries_is_counted_when_not_remembered(call, monkeypatch):
    asked = _ls(monkeypatch, indexed=3, slack=6)
    monkeypatch.setattr(srv, "LS_MAX", 2)  # the count reads the folder in pages
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=2, offset=7)
    assert [e["path"] for e in out["entries"]] == [f"/tmp/{EVIDENCE}4", f"/tmp/{EVIDENCE}5"]
    assert out["next_offset"] is None and out["total"] == 9
    assert [a["offset"] for a in asked[1:]] == [0, 2] and "owner" not in asked[-1]  # the count's own reads
    asked.clear()
    await call("cdexp_ls", disk="lin", volume="1", path="/tmp", limit=2, offset=5)
    assert len(asked) == 1  # remembered


async def test_the_carved_entries_keep_carved_and_a_null_ref(call, monkeypatch):
    _ls(monkeypatch, indexed=0, slack=2)
    out = await call("cdexp_ls", disk="lin", volume="1", path="/tmp")
    assert [e["ref"] for e in out["entries"]] == [1000, None]
    assert all(e["carved"] and e["ext_recovery"] for e in out["entries"])


async def test_carved_rows_with_a_null_ref_break_nothing_in_next_calls(monkeypatch):
    rows = _slack(3) + [{"path": "/var/lib/dpkg/status", "kind": "file", "ref": None, "deleted": True,
                         "carved": "x"}]
    assert list(srv._row_paths(rows))[-1] == "/var/lib/dpkg/status"
    _features(monkeypatch, ["packages", "pcap", "sticky-notes"])
    out = await srv._next_calls(rows, "lin", "1")
    assert isinstance(out, dict)
    assert srv._per_file_paths(rows, "pcap") == ([], [])  # deleted rows raise no per-file offer


@pytest.mark.parametrize("fields, full, declared, sent", [
    (["owner"], False, True, True), (["size"], False, True, False), (None, True, True, True),
    (["owner"], False, False, False), (None, False, True, False)])
async def test_owner_is_asked_for_on_ls_and_find_where_declared(call, monkeypatch, fields, full, declared, sent):
    asked = _ls(monkeypatch, indexed=2, slack=0, features=["ext-deleted-entries"] if declared else [])
    await call("cdexp_ls", disk="lin", volume="1", path="/tmp", full=full, **({"fields": fields} if fields else {}))
    assert (asked[-1].get("owner") == 1) is sent
    found: list[dict] = []

    async def select(disk, volume, pattern, deleted, under, kind, exclude, with_, utc_offset, extra, notes, whole=False):
        found.append(dict(extra))
        return [], False, True

    monkeypatch.setattr(srv, "_select", select)
    await call("cdexp_find", disk="lin", volume="1", full=full, **({"fields": fields} if fields else {}))
    assert (found[-1].get("owner") == 1) is sent


def test_the_fields_help_no_longer_says_owner_is_null():
    import typing
    text = typing.get_args(srv.Fields)[1].description
    assert "owner (ext) is null here" not in text and "ext-deleted-entries" in text
    assert "1 and 3 to 10" in srv.STAT_PATH_TEXT and "/(inode N)" in srv.STAT_PATH_TEXT


# -- Linux: accounts, network, persistence -------------------------------------------------------------------------------

async def test_accounts_with_a_moved_line_are_flagged(call, monkeypatch):
    found = {"found": [{"system": "linux", "users": [
        {"name": EVIDENCE, "line_moved": {"backup_line": 29, "line": 12}, "since_backup": ["line moved (...)"]},
        {"name": "www-data"}]}]}

    async def findings(*args, before_trim=None, **kwargs):
        data = json.loads(json.dumps(found))
        if before_trim is not None:  # the flags are counted before the page's cut (review of the 2026-11-12 work)
            before_trim(data)
        return data

    monkeypatch.setattr(srv, "_windows_findings", findings)
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])
    await call("cdexp_accounts", disk="srv", volume="1")
    out = await call("cdexp_flagged")
    assert out["flagged"] == [{"tool": "cdexp_accounts", "disk": "srv", "volume": "1", "flag": "accounts_line_moved",
                               "count": 1}]
    assert out["notes"] == {"accounts_line_moved": srv.FLAG_NOTES["accounts_line_moved"]}
    assert EVIDENCE not in json.dumps(out)


async def test_a_linux_network_finding_offers_no_windows_call(call, monkeypatch):
    finding = {"system": "linux", "host_name": "h", "interfaces": [{"name": "eth0", "method": "dhcp"}],
               "leases": [{"interface": "eth0", "address": "10.0.0.5", "start": "2019-10-05T11:00:00Z"}] * 3}

    async def get(*segments, params=None):
        return {"found": [json.loads(json.dumps(finding))]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["network", "network-linux", "evtx", "evtx-evt"])
    out = await call("cdexp_network", disk="lin", volume="1")
    assert out["found"][0]["leases"] == finding["leases"]
    assert "next_calls" not in out and "where_else" not in out
    assert "leases" in srv.NETWORK_LISTS and "interfaces" in srv.NETWORK_LISTS


def test_a_large_linux_network_finding_is_halved_by_its_lists():
    data = {"found": [{"system": "linux", "hosts": [{"line": "x" * 200}] * 400, "leases": [{"a": 1}] * 4}]}
    srv._trim_lists(data, srv.NETWORK_LISTS, 20_000, {"linux": srv.NETWORK_LINUX_OVERSIZED})
    assert data["found"][0]["hosts_total"] == 400 and len(data["found"][0]["hosts"]) < 400


def test_linux_triage_names_persistence_and_network_where_declared():
    lines = dict(srv.TRIAGE_LINUX_NEWER)
    # webapps: cdexp 4838cbc6; crypto-inventory: cdexp 14dd905b; systemd-journal: cdexp 663d85e5; containers: cdexp 5c343d33;
    # mail-maildir: cdexp 31a4aab6
    assert set(lines) == {"persistence-linux", "network-linux", "webapps", "crypto-inventory", "systemd-journal", "containers", "linuxaudit",
                          "mail-maildir"}
    assert lines["persistence-linux"].startswith("persistence (") and "authorized keys" in lines["persistence-linux"]
    assert lines["network-linux"].startswith("cdexp_network (")


@pytest.mark.parametrize("features, named", [(["packages", "persistence-linux", "network-linux", "webapps",
                                                "crypto-inventory", "systemd-journal", "containers", "linuxaudit", "mail-maildir"], True),
                                             (["packages"], False)])
async def test_linux_triage_names_persistence_and_network(call, monkeypatch, features, named):
    await _indexed(call, "linux")
    _features(monkeypatch, features)
    out = await call("cdexp_triage", disk="linux", volume="0")
    for _, line in srv.TRIAGE_LINUX_NEWER:
        assert (line in out["suggested_analyses"]) is named
    assert srv.TRIAGE_PACKAGES in out["suggested_analyses"]


def test_the_help_names_the_linux_persistence_kinds():
    help_ = srv.ANALYSIS_HELP["persistence"]
    for kind in ("cron job", "cron setting", "cron script", "anacron job", "at job", "systemd unit",
                 "systemd drop-in", "init script", "upstart job", "rc.local command", "ld.so preload",
                 "authorized key", "persistence-linux", "shown as written"):
        assert kind in help_, kind


def test_the_kinds_are_cdexps():
    source = CDEXP_SRC / "cdexp" / "linuxpersist.py"
    if not source.exists():
        pytest.skip("cdexp's source is not here")
    text = source.read_text()
    for kind in ("cron job", "cron setting", "cron script", "anacron job", "at job", "systemd unit", "systemd drop-in",
                 "init script", "upstart job", "rc.local command", "ld.so preload", "authorized key"):
        assert f'"{kind}"' in text, kind


# -- help: mail, doc-meta, browser-history, recycle-bin, text-logs ------------------------------------------------------

@pytest.mark.parametrize("kind, words", [
    ("mail", ("mail-attachment-hashes", "attachment_sha256", '"-" for one not hashed', "never cut", "damaged")),
    ("doc-meta", ("doc-meta-xls-ppt-text", ".xls", ".ppt", "no numbers or formula results", "removed from a slide")),
    ("browser-history", ("search_once", "browser-search-once", "times_seen", "last_time", "searches_merged",
                         "state says which")),
    ("recycle-bin", ("contents_info", "recycle-bin-contents-info", "contents_sha256", "contents_read_from")),
    ("text-logs", ("repeated", "repeated_lines", "repeated_events", "count such a line as N")),
    ("journal", ("journal-recycled", '"recycled: ..."', '"no delete record: ..."', "ref \"SEGMENT-SEQUENCE\"")),
])
def test_the_help_names_each_adoption(kind, words):
    help_ = srv.ANALYSIS_HELP[kind]
    for word in words:
        assert word in help_, (kind, word)
    assert ".xls and .ppt text is not read" not in srv.ANALYSIS_HELP["doc-meta"]


def test_the_new_notes_are_fixed_words():
    for text in (srv.SLOW_CLOCK_SENTENCE, srv.ZIPSCAN_ON_NOTE, srv.ZIPSCAN_ON_UNKNOWN, srv.PREFETCH_ROWS_LATE_NOTE,
                 srv.REPEATED_NOTE, srv.IMAGES_OLDER_NOTE.format(side="A"), srv.CONTENTS_INFO_COST_NOTE, srv.DELETED_AS_NOTE,
                 srv.FLAG_NOTES["accounts_line_moved"], srv.NEXT_WHY["recycle-bin-contents"].replace("{n}", "")):
        assert "{" not in text and "}" not in text
