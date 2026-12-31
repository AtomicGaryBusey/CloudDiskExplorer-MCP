"""Round r1203's server fixes (scores/r1203/score-r1203.md, section 4a, in the eval data)."""

from __future__ import annotations

import json

import pytest
from test_round26 import _job
from test_round27 import FsVolume

import clouddiskexplorer_mcp.server as srv
import conftest

@pytest.fixture(autouse=True)
def _fresh_runs(monkeypatch):
    monkeypatch.setattr(srv, "_runs", {})  # the runs this server started: per test, as test_parity resets them
    # The options of the jobs these tests start (cdexp_run_analysis remembers them by tagged ID): a later file's job 1-1
    # took a journal job's lifecycles from them (test_round20 failed after this file).
    monkeypatch.setattr(srv, "_job_options", {})


DRIVE = [{"source": "snapshot.db", "event": "cloud entry", "name": "a.doc", "doc_id": "d1", "checksum": "c" * 32,
          "shared": 1},
         {"source": "snapshot.db", "event": "cloud entry", "name": "b.doc", "doc_id": "d2", "checksum": None,
          "shared": 0},
         {"source": "sync_log.log", "event": "sync", "name": "c", "doc_id": "d9", "checksum": "x", "shared": 1}]


# -- 3: the shadow copy's Drive checksum ------------------------------------------------------------------------------

@pytest.mark.parametrize("volume, read_with", [("2@vss1", True), ("2", False)])
async def test_a_drive_page_that_leaves_out_the_checksum_says_so(call, monkeypatch, volume, read_with):
    _job(monkeypatch, DRIVE, "google-drive", ["google-drive"], FsVolume("ntfs"), place=("pc", volume))
    out = await call("cdexp_job_results", job_id="1-1", columns=["source", "name", "event"])
    # cloud entries only (the sync log row's values are not counted), and a shared of 0 is no data
    assert out["substance_left_out"] == {"checksum": 1, "doc_id": 2, "shared": 1}
    assert ("read_with" in out) == read_with
    if read_with:
        assert out["read_with"]["why"] == srv.DRIVE_CHECKSUM_WHY and out["read_with"]["arguments"]["job_id"] == "1-1"


async def test_a_drive_page_showing_the_checksum_says_nothing(call, monkeypatch):
    _job(monkeypatch, DRIVE, "google-drive", ["google-drive"], FsVolume("ntfs"), place=("pc", "2@vss1"))
    out = await call("cdexp_job_results", job_id="1-1", columns=["name", "checksum", "doc_id", "shared"])
    assert "substance_left_out" not in out and "read_with" not in out


@pytest.mark.parametrize("value, empty", [(None, True), ("", True), ("0", True), (0, True), (False, True), ([], True),
                                          ({}, True), (1, False), (True, False), ("abc", False), (0.5, False)])
def test_what_counts_as_no_data(value, empty):
    assert srv._substance_empty(value) is empty


# -- 5: repeated searches point at search_once -----------------------------------------------------------------------

SEARCHES = [{"kind": "search", "time": "t", "search_terms": "qzxv kwyj"},
            {"kind": "search", "time": "t", "search_terms": "QZXV Kwyj"},
            {"kind": "visit", "time": "t", "search_terms": None},
            {"kind": "search", "time": "t", "search_terms": "ftk"}]


def _browser(monkeypatch, options, features=("browser-history", srv.SEARCH_ONCE_FEATURE)):
    _job(monkeypatch, SEARCHES, "browser-history", list(features), FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "browser-history", options)


async def test_repeated_searches_give_the_run_with_search_once(call, monkeypatch):
    _browser(monkeypatch, {"after": "2021-01-01"})
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["search_once_call"] == {"tool": "cdexp_run_analysis", "arguments": {
        "disk": "pc", "volume": "2", "kind": "browser-history",
        "options": {"after": "2021-01-01", "search_once": True}}}
    assert out["search_once_note"] == srv.SEARCH_ONCE_NOTE.format(n=1) and "qzxv" not in out["search_once_note"].casefold()


@pytest.mark.parametrize("options, features, rows", [
    ({"search_once": True}, ("browser-history", srv.SEARCH_ONCE_FEATURE), SEARCHES),  # already run so
    ({}, ("browser-history",), SEARCHES),  # cdexp without it
    ({}, ("browser-history", srv.SEARCH_ONCE_FEATURE), SEARCHES[2:]),  # nothing repeated
])
async def test_no_search_once_call_where_it_would_not_help(call, monkeypatch, options, features, rows):
    _job(monkeypatch, rows, "browser-history", list(features), FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "browser-history", options)
    out = await call("cdexp_job_results", job_id="1-1")
    assert "search_once_call" not in out


async def test_no_search_once_call_for_a_job_this_server_did_not_start(call, monkeypatch):
    _job(monkeypatch, SEARCHES, "browser-history", ["browser-history", srv.SEARCH_ONCE_FEATURE], FsVolume("ntfs"))
    srv._runs.pop("1-1", None)
    assert "search_once_call" not in await call("cdexp_job_results", job_id="1-1")


# -- 6: confirm_cost inside options ------------------------------------------------------------------------------------

async def test_confirm_cost_inside_options_is_told_where_it_goes(call, monkeypatch):
    from test_round26 import _features
    _features(monkeypatch, ["prefetch"])
    with pytest.raises(Exception, match="confirm_cost goes beside options"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="prefetch", options={"confirm_cost": "cost-x"})


async def test_the_refusal_says_confirm_cost_is_beside_options(call, monkeypatch):
    from test_round26 import _features
    _features(monkeypatch, ["prefetch"])

    async def costly(*args, **kwargs):
        return "refused for its cost"

    async def alone(*args, **kwargs):
        return None

    monkeypatch.setattr(srv, "_too_costly", costly)
    monkeypatch.setattr(srv, "_concurrent_refusal", alone)
    with pytest.raises(Exception) as refused:
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="prefetch")
    assert srv.CONFIRM_BESIDE_OPTIONS in str(refused.value) and "beside options" in srv.CONFIRM_BESIDE_OPTIONS


# -- 10: a folder read as a file ---------------------------------------------------------------------------------------

def test_is_directory_points_at_ls():
    text = srv._describe(srv.CdexpApiError(400, "is_directory", "/etc/cron.d is a directory; use export"))
    assert text.endswith(srv.IS_DIRECTORY_NOTE) and "cdexp_ls" in srv.IS_DIRECTORY_NOTE
    assert srv.IS_DIRECTORY_NOTE not in srv._describe(srv.CdexpApiError(400, "bad_request", "x"))


# -- cdexp's answers to the round's asks ------------------------------------------------------------------------------

@pytest.mark.parametrize("value, ok", [(True, True), (False, True), ("likely", True), ("Likely", False), ("yes", False),
                                       (1, False)])
def test_older_first_takes_likely(value, ok):
    options = {"other_disk": "pc", "other_volume": "1", "older_first": value}
    if ok:
        srv._check_options("diff", options, {"pc"})
    else:
        with pytest.raises(srv.ToolError, match='true, false or "likely"'):
            srv._check_options("diff", options, {"pc"})


@pytest.mark.parametrize("value, needs", [(True, {srv.DIFF_SIDES_ORDER_FEATURE}),
                                          ("likely", {srv.DIFF_SIDES_ORDER_FEATURE, srv.DIFF_OLDER_LIKELY_FEATURE})])
async def test_older_first_likely_needs_its_feature(call, monkeypatch, value, needs):
    from test_round26 import _features, _post
    sent = _post(monkeypatch)
    for missing in needs:
        _features(monkeypatch, ["diff-filters", *(needs - {missing})])
        with pytest.raises(Exception, match=missing):
            await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="diff",
                       options={"other_disk": "meta", "other_volume": "0", "older_first": value})
    assert not sent


def test_a_swap_on_likely_older_is_said_to_be_an_inference():
    order = {"older": None, "likely_older": "A", "basis": "x", "swapped": True, "swapped_on": "likely_older, an inference"}
    out = srv._images_older("diff", {"sides_order": order})
    assert out["swapped_on_note"] == srv.SWAPPED_ON_NOTE and out["likely_older"] == "A"
    assert "swapped_on_note" not in srv._images_older("diff", {"sides_order": {**order, "swapped_on": None}})
    assert 'older_first: \\"likely\\" does' in srv.LIKELY_OLDER_NOTE or 'older_first: "likely" does' in srv.LIKELY_OLDER_NOTE


LNK_PATHS = ["/Users/a/Desktop/x.lnk", "/Users/a/AppData/Roaming/Microsoft/Windows/Network Shortcuts/s/target.lnk",
             "/ProgramData/Microsoft/Windows/Start Menu/Programs/y.lnk",
             "/Users/a/AppData/Roaming/Microsoft/Windows/Recent/r.lnk"]


def test_lnk_alls_kinds_leave_out_what_a_wider_default_read():
    assert srv._lnk_kinds(LNK_PATHS) == {"Desktop": 1, "network shortcuts (NetHood)": 1, "Start Menu": 1}
    assert srv._lnk_elsewhere({"elsewhere": 3, "elsewhere_by_folder": None}, wide=True) == 3  # the sign, even null
    assert srv._lnk_kinds(LNK_PATHS) == {"Start Menu": 1}
    call = srv._next_call("pc", "2", "lnk-all", 3)
    assert call["why"].startswith("this lnk job read the default folders' shortcuts") and "3 other" in call["why"]


def test_an_older_cdexps_summary_keeps_the_old_offer():
    assert srv._lnk_elsewhere({"elsewhere": 3}, wide=True) == 3
    assert srv._lnk_elsewhere({"elsewhere": 3, "elsewhere_by_folder": {}}) == 3  # wide not asked: not noted
    assert not srv._lnk_wide_default
    assert srv._next_call("pc", "2", "lnk-all", 3)["why"].startswith("this lnk job read only the Recent folders")


# -- 2: rows as a table ------------------------------------------------------------------------------------------------

WIDE = [{"time": f"2021-01-{i % 28 + 1:02d}T10:00:00Z", "event_id": 4624, "provider": "Security-Auditing",
         "computer": "DESKTOP", "record": i, "message": "logon " + "x" * 120} for i in range(400)]


async def test_a_table_holds_more_rows_than_objects_and_reads_the_same(call, monkeypatch):
    _job(monkeypatch, WIDE, "evtx", ["evtx"], FsVolume("ntfs"))
    objects = await call("cdexp_job_results", job_id="1-1", limit=400)
    table = await call("cdexp_job_results", job_id="1-1", limit=400, rows_as="table")
    assert objects["stopped"] == "page_budget" and len(table["rows"]) > len(objects["rows"])
    header = table["table_columns"]
    assert header == list(WIDE[0])
    assert [dict(zip(header, row)) for row in table["rows"]] == WIDE[:len(table["rows"])]
    assert table["next_offset"] == len(table["rows"]) and table["next_page"]["rows_as"] == "table"
    assert "rows_as" not in objects.get("next_page", {})
    assert 0.9 * srv.PAGE_BUDGET < srv._sent_bytes(table) <= srv.PAGE_BUDGET  # filled as a table, not as objects


async def test_a_table_puts_null_where_a_row_lacks_a_column(call, monkeypatch):
    rows = [{"a": 1}, {"a": 2, "b": "x"}, {"b": "y"}]
    _job(monkeypatch, rows, "evtx", ["evtx"], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1", rows_as="table")
    assert out["table_columns"] == ["a", "b"] and out["rows"] == [[1, None], [2, "x"], [None, "y"]]


async def test_one_row_too_large_for_a_table_comes_as_an_object(call, monkeypatch):
    rows = [{"a": "y" * 60_000, "b": 1}]
    _job(monkeypatch, rows, "evtx", ["evtx"], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1", rows_as="table")
    assert out["rows_as_note"] == srv.ROWS_AS_OBJECTS_NOTE and isinstance(out["rows"][0], dict)
    assert "table_columns" not in out


def test_table_fit_counts_the_header_once():
    rows = [{"k" * 200: i} for i in range(50)]
    budget = srv._sent_bytes({"table_columns": ["k" * 200]}) + 10 * 20
    assert 0 < srv._table_fit(rows, budget) < 50
    assert srv._table_fit(rows, 10) == 0
    assert srv._table_fit(rows, srv._sent_bytes({"table_columns": ["k" * 200]})) == 0  # the header alone fills it


# -- 4: the registry read again with out_of_sequence -------------------------------------------------------------------

NOT_APPLIED = ("the logs hold entries 12 to 14, which do not follow the hive's secondary sequence number (9), so none "
               "was applied; Windows may have rewritten the hive since")
REG_ARGS = {"disk": "ntfs", "volume": "0", "hive": "/NTUSER.DAT", "key": "Software/X"}


def _two_readings(monkeypatch, plain, other, fail=False):
    asked = []

    async def get(*segments, params=None, **_kw):
        asked.append(dict(params or {}))
        if segments[-1] != "registry":
            raise AssertionError(segments)
        if params and params.get("out_of_sequence"):
            if fail:
                raise srv.CdexpApiError(500, "error", "boom")
            return {**other, "replay": {"out_of_sequence": True, "notes": []}}, {}
        return {**plain, "replay": {"out_of_sequence": False, "notes": [NOT_APPLIED]}}, {}

    monkeypatch.setattr(srv.client, "get", get)
    return asked


PLAIN = {"written": 1, "values": [{"name": "ipscan", "type": "REG_SZ", "data": "a"},
                                  {"name": "Same", "type": "REG_SZ", "data": "s"}],
         "subkeys": [{"name": "K", "written": 5}]}


async def test_the_key_read_again_says_what_differs(call, monkeypatch):
    from test_round26 import _features
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    other = {"written": 2, "values": [{"name": "ipscan", "type": "REG_SZ", "data": "b"},
                                      {"name": "Same", "type": "REG_SZ", "data": "s"},
                                      {"name": "burp", "type": "REG_SZ", "data": "c"}],
             "subkeys": [{"name": "K", "written": 5}, {"name": "New", "written": 6}]}
    asked = _two_readings(monkeypatch, PLAIN, other)
    out = await call("cdexp_registry", **REG_ARGS)
    assert out["out_of_sequence_differs"] is True and out["not_applied_note"] == srv.REG_NOT_APPLIED_SHORT  # r1204
    assert out["out_of_sequence_changed"] == {"key_written": True, "values": ["burp", "ipscan"], "subkeys": ["New"]}
    assert [v["data"] for v in out["values"]] == ["a", "s"]  # the plain reading shown
    assert asked[1].get("out_of_sequence") == "1" and asked[1]["key"] == "Software/X"


async def test_the_same_reading_says_so(call, monkeypatch):
    from test_round26 import _features
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    _two_readings(monkeypatch, PLAIN, PLAIN)
    out = await call("cdexp_registry", **REG_ARGS)
    assert out["out_of_sequence_differs"] is False and "out_of_sequence_changed" not in out


@pytest.mark.parametrize("features, fail", [(["registry"], False), (["registry", "registry-out-of-sequence"], True)])
async def test_no_comparison_without_the_feature_or_when_it_fails(call, monkeypatch, features, fail):
    from test_round26 import _features
    _features(monkeypatch, features)
    asked = _two_readings(monkeypatch, PLAIN, PLAIN, fail=fail)
    out = await call("cdexp_registry", **REG_ARGS)
    assert out["not_applied_note"] == srv.REG_NOT_APPLIED_NOTE and "out_of_sequence_differs" not in out
    assert len(asked) == (2 if fail else 1)


def test_value_names_differing_in_case_are_one():
    a = {"values": [{"name": "A", "type": "REG_SZ", "data": 1}]}
    b = {"values": [{"name": "a", "type": "REG_SZ", "data": 1}]}
    assert srv._reg_snapshot(a)[1] == srv._reg_snapshot(b)[1]


async def test_an_answer_that_ignored_out_of_sequence_is_not_compared(call, monkeypatch):
    from test_round26 import _features
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])

    async def get(*segments, params=None, **_kw):  # the second answer has no replay.out_of_sequence: the plain one
        return {**PLAIN, "written": 2 if params.get("out_of_sequence") else 1,
                "replay": {"notes": [NOT_APPLIED], **({} if params.get("out_of_sequence") else {"out_of_sequence": False})}}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_registry", **REG_ARGS)
    assert out["not_applied_note"] == srv.REG_NOT_APPLIED_NOTE and "out_of_sequence_differs" not in out


# -- 7: CLI words in ls and find notes and a job's rows_here ----------------------------------------------------------

RAW_NOTE = ("this directory's entries were not read when the index was built; the directory is not missing from the "
            "index (its raw bytes: read -v VOLUME DISK OFFSET)")


def test_the_raw_bytes_words_are_translated():
    assert any("cdexp_read_bytes" in here for here in srv._cli_words(RAW_NOTE))
    assert srv._cli_words("nothing of the kind") == []


async def test_an_ls_note_naming_the_cli_gets_notes_here(call, monkeypatch):
    from urllib.parse import quote

    from test_unread_slack import _ls
    _ls(monkeypatch, {"X-Cdexp-Note": quote(RAW_NOTE, safe=" :;,()/$")}, [srv.UNREAD_FLAG])
    out = await call("cdexp_ls", disk="ntfs", volume="0", path="/tmp")
    assert out["notes_here"] == [srv.CLI_WORDS["read -v VOLUME DISK OFFSET"]]


async def test_a_job_status_whose_rows_name_the_cli_gets_notes_here(call, monkeypatch):
    async def job(job_id):
        return {"id": "1-4", "kind": "analysis", "status": "done"}

    async def finished(job, shown=True):
        return {**job, "rows_here": [{"contents_kind": "not on the volume; in shadow copy 1@vss1:/$R (read it with "
                                                       "-v LABEL@vssN)"}]}

    async def waited(job, *_):
        return job, 0.0

    async def nothing(*_a, **_k):
        return {}

    async def no_export(*_a, **_k):
        return None

    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_finished", finished)
    monkeypatch.setattr(srv, "_waited", waited)
    monkeypatch.setattr(srv, "_unread_jobs", nothing)
    monkeypatch.setattr(srv, "_export_result", no_export)
    monkeypatch.setattr(srv, "_shown", lambda job: job)
    out = await call("cdexp_job_status", job_id="1-4")
    assert out["notes_here"] == [srv.CLI_WORDS["-v LABEL@vssN"]]


async def test_a_find_note_naming_the_cli_gets_notes_here(call, monkeypatch):
    async def select(*args, **kwargs):
        args[-1]["note"] = RAW_NOTE  # cdexp's X-Cdexp-Note, as _select passes it on
        return [], False, True

    async def unread(*args, **kwargs):
        return False

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_not_read", unread)
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*.x")
    assert out["notes_here"] == [srv.CLI_WORDS["read -v VOLUME DISK OFFSET"]]


async def test_a_started_job_whose_rows_name_the_cli_gets_notes_here(call, monkeypatch):
    from test_round26 import _features, _post
    _post(monkeypatch)
    _features(monkeypatch, ["recycle-bin"])

    async def finished(job, shown=True):
        return {**job, "status": "done", "rows_here": [{"contents_kind": "(read it with -v LABEL@vssN)"}]}

    async def waited(job, *_):
        return job, 0.0

    monkeypatch.setattr(srv, "_finished", finished)
    monkeypatch.setattr(srv, "_waited", waited)
    out = await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="recycle-bin")
    assert out["notes_here"] == [srv.CLI_WORDS["-v LABEL@vssN"]]


# -- 8: a ready call for the matches an offset skipped ----------------------------------------------------------------

async def test_skipped_matches_come_with_the_call_that_reads_them(call, monkeypatch):
    from test_round28 import _generation
    rows = [{"n": i, "large": i % 2 == 0} for i in range(10)]
    _job(monkeypatch, rows, "clock-changes", ["clock-changes"], FsVolume("ntfs"))
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=3, columns=["n"],
                     rows_as="table")
    assert out["skipped_call"] == {"tool": "cdexp_job_results", "arguments": {
        "job_id": "1-1", "where": {"large": True}, "columns": ["n"], "offset": 0, "limit": 3, "rows_as": "table"}}
    skipped = await call(out["skipped_call"]["tool"], **out["skipped_call"]["arguments"])
    assert skipped["rows"] == [[0], [2], [4]] and "skipped_matches" not in skipped


def test_the_skipped_call_reads_at_most_a_page_limit():
    call = srv._skipped_call("1-1", {"where": {"a": 1}}, srv.RESULT_MAX + 5, 40, 100)
    assert call["arguments"] == {"job_id": "1-1", "where": {"a": 1}, "offset": 0, "limit": srv.RESULT_MAX,
                                 "rows_from": 40, "max_cell_chars": 100}


# -- 13: an empty deleted "only" find on NTFS points at the journal ---------------------------------------------------

def _empty_ntfs_find(monkeypatch, features):
    from test_round26 import _features

    async def select(*args, **kwargs):
        return [], False, True

    async def fs(*_a, **_k):
        return "ntfs"

    async def unread(*args, **kwargs):
        return False

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_fs_type", fs)
    monkeypatch.setattr(srv, "_not_read", unread)
    _features(monkeypatch, features)


@pytest.mark.parametrize("features, under, sent", [
    ([srv.JOURNAL_LIFECYCLES_FEATURE, srv.JOURNAL_UNDER_FEATURE], "Users/a/", "/Users/a"),
    ([srv.JOURNAL_LIFECYCLES_FEATURE], "/Users/a", None),  # no journal-under: the name alone
    ([srv.JOURNAL_LIFECYCLES_FEATURE, srv.JOURNAL_UNDER_FEATURE], "/", None)])
async def test_an_empty_deleted_find_gives_the_journal_call(call, monkeypatch, features, under, sent):
    _empty_ntfs_find(monkeypatch, features)
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*.pf", deleted="only", under=under)
    assert out["deleted_note"] == srv.NO_DELETED_NTFS_NOTE
    options = out["read_with"]["arguments"]["options"]
    assert out["read_with"]["arguments"]["kind"] == "journal" and options["name"] == "*.pf" and options["lifecycles"]
    assert options.get("under") == sent


@pytest.mark.parametrize("pattern, features", [("*", [srv.JOURNAL_LIFECYCLES_FEATURE]),
                                               ("[x].doc", [srv.JOURNAL_LIFECYCLES_FEATURE]),
                                               ("*.pf", [])])
async def test_no_journal_call_where_it_would_not_be_the_same_search(call, monkeypatch, pattern, features):
    _empty_ntfs_find(monkeypatch, features)
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern=pattern, deleted="only")
    assert "read_with" not in out and out["deleted_note"] == srv.NO_DELETED_NTFS_NOTE


# -- 9: a find that matches nothing on ext points at a done ext-deleted job -------------------------------------------

def _empty_ext_find(monkeypatch, runs, fs="ext"):
    for job_id, disk, volume, kind, options, _ in runs:  # started by this server
        srv._remember_run(job_id, disk, volume, kind, options)
    async def select(*args, **kwargs):
        return [], False, True

    async def fs_type(*_a, **_k):
        return fs

    async def unread(*args, **kwargs):
        return False

    async def known():
        return runs

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_fs_type", fs_type)
    monkeypatch.setattr(srv, "_not_read", unread)
    monkeypatch.setattr(srv, "_runs_known", known)


async def test_an_empty_ext_find_points_at_the_ext_deleted_job(call, monkeypatch):
    _empty_ext_find(monkeypatch, [("1-2", "ntfs", "0", "ext-deleted", {}, "running"),
                                  ("1-3", "ntfs", "0", "ext-deleted", {}, "done"),
                                  ("1-4", "ntfs", "1", "ext-deleted", {}, "done"),
                                  ("1-5", "ntfs", "0", "ext-deleted", {}, "done"),  # the newest done one here
                                  ("1-6", "ntfs", "1", "ext-deleted", {}, "done")])  # another volume's
    out = await call("cdexp_find", disk="ntfs", volume="0", pattern="*37292*")
    assert out["read_instead"] == {"tool": "cdexp_job_results", "arguments": {
        "job_id": "1-5", "where": {"names": {"contains": "37292"}}}, "why": srv.EXT_NAMES_WHY.format(job_id="1-5")}


@pytest.mark.parametrize("pattern, runs, fs", [
    ("*a*", [("1-3", "ntfs", "0", "ext-deleted", {}, "done")], "ext"),  # one character: too little to look for
    ("*37292*", [("1-3", "ntfs", "0", "ext-deleted", {}, "running")], "ext"),  # not done
    ("*37292*", [], "ext"),
])
async def test_no_ext_names_pointer_otherwise(call, monkeypatch, pattern, runs, fs):
    _empty_ext_find(monkeypatch, runs, fs)
    assert "read_instead" not in await call("cdexp_find", disk="ntfs", volume="0", pattern=pattern)


def test_the_literal_part_is_the_longest_run_without_wildcards():
    assert srv._literal_part("*ab?cdef*") == "cdef" and srv._literal_part("*") == ""



async def test_an_empty_find_with_no_ext_deleted_run_here_asks_nothing(call, monkeypatch):
    asked = []

    async def known():
        asked.append("jobs")
        return []

    _empty_ext_find(monkeypatch, [])
    srv._remember_run("1-9", "ntfs", "1", "ext-deleted", {})  # another volume's
    monkeypatch.setattr(srv, "_runs_known", known)
    assert "read_instead" not in await call("cdexp_find", disk="ntfs", volume="0", pattern="*37292*")
    assert asked == []


# -- 10b: @N on FAT met as a directory ---------------------------------------------------------------------------------

@pytest.mark.parametrize("fs, path, said", [("fat", "@108392448", True), ("exfat", " @12 ", True),
                                            ("ntfs", "@108392448", False), ("fat", "/a/b", False)])
async def test_an_at_offset_read_as_a_directory_on_fat_says_what_at_n_is(call, monkeypatch, fs, path, said):
    async def get(*segments, params=None, **_kw):
        raise srv.CdexpApiError(400, "is_directory", "/[.ShellC.las is a directory; use export")

    async def post(*segments, body=None, **_kw):
        raise srv.CdexpApiError(400, "is_directory", "/[.ShellC.las is a directory; use export")

    async def fs_type(*_a, **_k):
        return fs

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_fs_type", fs_type)
    with pytest.raises(Exception) as failed:
        await call("cdexp_read_file", disk="ntfs", volume="0", path=path)
    assert (srv.FAT_AT_NOTE in str(failed.value)) == said and srv.IS_DIRECTORY_NOTE in str(failed.value)


# -- 12: where regex and not_regex -------------------------------------------------------------------------------------

LOG = [{"line": "Accepted password for root from 10.0.0.5"}, {"line": "pam_unix(sshd:session): session opened"},
       {"line": "Failed password for invalid user tor from 1.2.3.4"}, {"line": "Microsoft.Store update"},
       {"line": None}]


def _picked(rows, where):
    """The rows a where keeps, through the scan that matches a regex in its child process."""
    found = srv._Matched(0, len(rows), srv.time.monotonic() + 20, srv._where_tests(where))
    assert found.feed(rows, srv._where_tests(where)) == len(rows)
    return found.kept


@pytest.mark.parametrize("test, kept", [
    ({"regex": r"\btor\b"}, [2]),
    ({"regex": r"\bTOR\b", "case_sensitive": True}, []),
    ({"regex": r"\bTOR\b"}, [2]),
    ({"not_regex": r"^(pam_unix|Microsoft)"}, [0, 2]),
    ({"regex": r"password", "not_regex": r"invalid"}, [0]),
])
def test_regex_and_not_regex(test, kept):
    assert _picked(LOG, {"line": test}) == [LOG[i] for i in kept]


@pytest.mark.parametrize("test, words", [({"regex": "("}, "not a regular expression"),
                                         ({"not_regex": ""}, "1 to 1024"), ({"regex": 3}, "1 to 1024"),
                                         ({"regex": "x", "exists": False}, "give it alone")])
def test_a_bad_regex_is_refused_in_words(test, words):
    with pytest.raises(srv.ToolError, match=words):
        srv._where_tests({"line": test})


async def test_where_regex_on_a_job(call, monkeypatch):
    _job(monkeypatch, LOG, "text-logs", ["text-logs"], FsVolume("ext"))
    out = await call("cdexp_job_results", job_id="1-1", where={"line": {"regex": r"\btor\b"}})
    assert [r["line"] for r in out["rows"]] == [LOG[2]["line"]] and out["matched"] == 1


def test_a_regex_reads_the_text_as_written():
    # casefold turns ß into ss: the regex is matched against the cell as written, with IGNORECASE
    rows = [{"name": "Straße"}, {"name": "STRAßE"}]
    assert _picked(rows, {"name": {"regex": "^Straße$"}}) == rows


# -- 16: cdexp_system on a Linux root ----------------------------------------------------------------------------------

@pytest.mark.parametrize("fs, said", [("ext", True), ("xfs", True), ("ntfs", False), (None, False)])
async def test_an_empty_system_on_linux_points_at_the_linux_tools(call, monkeypatch, fs, said):
    async def findings(*args, **kwargs):
        return {"_untrusted": srv.UNTRUSTED, "found": []}

    async def fs_type(*_a, **_k):
        return fs

    monkeypatch.setattr(srv, "_windows_findings", findings)
    monkeypatch.setattr(srv, "_fs_type", fs_type)
    out = await call("cdexp_system", disk="ntfs", volume="0")
    assert (out.get("linux_note") == srv.LINUX_SYSTEM_NOTE) is said


async def test_a_system_with_findings_gets_no_linux_note(call, monkeypatch):
    async def findings(*args, **kwargs):
        return {"_untrusted": srv.UNTRUSTED, "found": [{"system": "windows", "product": "x"}]}

    async def fs_type(*_a, **_k):
        return "ext"

    async def nothing(*_a, **_k):
        return {}

    monkeypatch.setattr(srv, "_windows_findings", findings)
    monkeypatch.setattr(srv, "_fs_type", fs_type)
    monkeypatch.setattr(srv, "_sticky_present", nothing)
    monkeypatch.setattr(srv, "_offer_on", nothing)
    monkeypatch.setattr(srv, "_system_shadows", nothing)
    assert "linux_note" not in await call("cdexp_system", disk="ntfs", volume="0")


@pytest.mark.parametrize("options, columns, said", [({}, ["subject", "body"], True), ({"bodies": True}, ["body"], False),
                                                    ({}, ["subject"], False)])
async def test_a_mail_page_asking_body_of_a_run_without_bodies_says_so(call, monkeypatch, options, columns, said):
    _job(monkeypatch, [{"subject": "s", "body": None}], "mail", ["mail"], FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "mail", options)
    out = await call("cdexp_job_results", job_id="1-1", columns=columns)
    assert (out.get("bodies_note") == srv.MAIL_BODIES_NOTE) is said


async def test_no_bodies_note_for_a_job_this_server_did_not_start(call, monkeypatch):
    _job(monkeypatch, [{"subject": "s", "body": None}], "mail", ["mail"], FsVolume("ntfs"))
    assert "bodies_note" not in await call("cdexp_job_results", job_id="1-1", columns=["body"])


# -- the automated security review of 74bc135: where regex patterns that can backtrack without end ---------------------

@pytest.mark.parametrize("pattern", ["(a+)+$", "(a|aa)*", "(?:a{2,3})+", "(a)\\1", "(?P<x>a)(?P=x)", "(a)(?(1)b|c)",
                                     "(?:x(?:y*)*)"])
def test_a_risky_regex_is_refused(pattern):
    with pytest.raises(srv.ToolError, match="nested repetition"):
        srv._where_tests({"line": {"regex": pattern}})
    with pytest.raises(srv.ToolError, match="nested repetition"):
        srv._where_tests({"line": {"not_regex": pattern}})


@pytest.mark.parametrize("pattern", [r"\btor\b", r"^(pam_unix|Microsoft)", "a.*b", "(?:ab)+", "(?:a{2})+",
                                     r"(\d{1,3}\.){3}\d{1,3}", "[a-z]+@[a-z]+"])
def test_an_ordinary_regex_passes(pattern):
    srv._where_tests({"line": {"regex": pattern}})


def test_a_cell_is_searched_to_its_cap():
    rows = [{"line": "x" * (srv.WHERE_REGEX_TEXT_MAX - 6) + "needle"}, {"line": "x" * srv.WHERE_REGEX_TEXT_MAX + "needle"}]
    assert _picked(rows, {"line": {"regex": "needle"}}) == rows[:1]


@pytest.mark.parametrize("pattern, risky", [("(a+){2,999}", True), ("(?:ab|a){5,}", True), ("(?:a|b){5,}", False), ("(a+){5}", True),
                                            ("(a+){2,4}", False), (r"(\d{1,3}\.){3}\d{1,3}", False)])
def test_a_large_bounded_outer_repeat_counts_as_a_repeat(pattern, risky):
    # security review of d29a1bb (1): (a+){2,999} had passed, as only unbounded (or over 1000) outer repeats counted
    assert srv._regex_risky(pattern) is risky


# -- cdexp's answers to the round's asks: six new options -----------------------------------------------------------

@pytest.mark.parametrize("kind, options, sent", [
    ("journal", {"lifecycles": True, "lifecycle_reason": "FILE_DELETE"}, {"lifecycle_reason": ["FILE_DELETE"]}),
    ("text-logs", {"collapse": True}, {"collapse": True}),
    ("evtx", {"events": "Microsoft-Windows-Windows Defender:1116"},
     {"events": ["Microsoft-Windows-Windows Defender:1116"]}),
    ("prefetch", {"list": True, "run_counts": True}, {"run_counts": True}),
    ("doc-meta", {"preview": 2000}, {"preview": 2000}),
    ("ext-deleted", {"name": ["*.jpg", "x*"]}, {"name": ["*.jpg", "x*"]}),
])
async def test_each_new_option_is_sent_where_declared_and_refused_without(call, monkeypatch, kind, options, sent):
    from test_round26 import _features, _post
    from test_parity import _fs
    feature = next(f for (k, key), (f, _) in srv.R1203_OPTIONS.items() if k == kind and key in options)
    posted = _post(monkeypatch)
    await _fs(monkeypatch, "ext" if kind in ("ext-deleted", "text-logs") else "ntfs")
    _features(monkeypatch, [kind, "journal-lifecycles", "prefetch-list", feature])
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind=kind, options=options)
    assert all(posted[-1][1][k] == v for k, v in sent.items())
    _features(monkeypatch, [kind, "journal-lifecycles", "prefetch-list"])
    with pytest.raises(Exception, match=feature):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind=kind, options=options)


@pytest.mark.parametrize("kind, options, words", [
    ("journal", {"lifecycle_reason": ["FILE_DELETE"]}, "give lifecycles: true"),
    ("text-logs", {"collapse": "yes"}, "collapse: true or false"),
    ("evtx", {"events": ["Defender"]}, "PROVIDER:ID"),
    ("evtx", {"events": [":1116"]}, "PROVIDER:ID"),
    ("prefetch", {"run_counts": True}, "give list: true"),
    ("prefetch", {"run_counts": 1, "list": True}, "run_counts: true or false"),
    ("doc-meta", {"preview": 0}, "1 to 65536"),
    ("doc-meta", {"preview": 65537}, "1 to 65536"),
    ("doc-meta", {"preview": True}, "1 to 65536"),
    ("ext-deleted", {"name": [3]}, "a glob"),
])
def test_each_new_option_is_checked_as_cdexp_checks_it(kind, options, words):
    with pytest.raises(srv.ToolError, match=words):
        srv._check_r1203_options(kind, dict(options))


@pytest.mark.parametrize("option, narrows", [("collapse", False), ("preview", False), ("run_counts", False),
                                             ("lifecycle_reason", True), ("events", True), ("name", True)])
def test_which_new_options_narrow(option, narrows):
    assert (option not in srv.NOT_NARROWING) is narrows


# -- kind launched (cdexp 9476882b, round r1203's ask 6) ------------------------------------------------------------

async def test_launched_runs_where_declared_and_takes_no_options(call, monkeypatch):
    from test_round26 import _features, _post
    posted = _post(monkeypatch)
    _features(monkeypatch, ["launched"])
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="launched")
    assert posted[-1][0][-1] == "launched"
    with pytest.raises(Exception, match="does not take"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="launched", options={"path": "/x"})
    _features(monkeypatch, [])
    with pytest.raises(Exception, match="launched"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="launched")


def test_launched_has_help_formats_and_a_windows_triage_line():
    assert srv.ANALYSIS_HELP["launched"].startswith("launched (Windows, cdexp 9476882b+, feature launched")
    assert srv.RESULT_FORMATS["launched"] == ["csv", "json"] and srv.ANALYSIS_OPTIONS["launched"] == {"clock_corrected"}
    assert any(kind == "launched" for kind, _ in srv.TRIAGE_PARITY["windows"])
    assert "launched" not in srv.BASE_KINDS


# -- round r1204, item 2: the deleted local entry that is a cloud file's only trace -----------------------------------

def test_a_deleted_local_entry_with_a_checksum_is_counted_and_read():
    rows = [{"source": "snapshot.db", "event": "cloud entry", "name": "a.mp3", "doc_id": "d1", "checksum": "c1",
             "shared": 1, "state": "deleted"},
            {"source": "snapshot.db", "event": "local entry", "name": "b.jpg", "doc_id": None, "checksum": "c2",
             "state": "deleted"},
            {"source": "snapshot.db", "event": "local entry", "name": "live.doc", "checksum": "c3", "state": "live"}]
    out = srv._drive_entries(rows, 3, job_id="1-5")
    assert out["shadow_cloud_entries"]["deleted_local_with_checksum"] == 1  # the live local entry is not counted
    assert out["read_also"]["arguments"] == {"job_id": "1-5", "where": srv.DRIVE_LOCAL_DELETED_WHERE,
                                             "columns": srv.DRIVE_CHECKSUM_COLUMNS}
    assert out["read_with"]["arguments"]["where"] == srv.DRIVE_CHECKSUM_WHERE
    flagged = srv._drive_entries(rows[:1], 1, job_id="1-5")
    assert "read_also" not in flagged and "deleted_local_with_checksum" not in flagged["shadow_cloud_entries"]


@pytest.mark.parametrize("row, counted", [
    ({"source": "snapshot.db", "event": "local entry", "checksum": "c", "state": "deleted"}, True),
    ({"source": "snapshot.db", "event": "local entry", "checksum": "", "state": "deleted"}, False),
    ({"source": "snapshot.db", "event": "local entry", "checksum": "c", "state": "older copy"}, False),
    ({"source": "sync_log.log", "event": "local entry", "checksum": "c", "state": "deleted"}, False),
    ({"source": "snapshot.db", "event": "cloud entry", "checksum": "c", "state": "deleted"}, False),
])
def test_which_rows_are_deleted_local_entries_with_a_checksum(row, counted):
    assert srv._drive_local_deleted(row) is counted


def test_the_drive_flag_carries_both_calls():
    rows = [{"source": "snapshot.db", "event": "cloud entry", "doc_id": "d1", "checksum": "c1", "state": "deleted"},
            {"source": "snapshot.db", "event": "local entry", "checksum": "c2", "state": "deleted"}]
    out = {"drive_only_here": srv.DRIVE_ONLY_SHADOW, **srv._drive_entries(rows, 2, job_id="1-5")}
    flag = next(f for f in srv._flags_of(out, {}) if f["flag"] == "drive_only_shadow")
    assert flag["read_with"]["why"] == srv.DRIVE_CHECKSUM_WHY and flag["read_also"]["why"] == srv.DRIVE_LOCAL_DELETED_WHY


# -- round r1204, item 1: rows_as table on cdexp_find and cdexp_ls --------------------------------------------------

ENTRIES = [{"path": f"/Users/a/Documents/file{i:04}.docx", "name": f"file{i:04}.docx", "kind": "file", "size": i,
            "ref": 1000 + i, "deleted": False, "mtime": "2015-03-24T19:52:46Z"} for i in range(2000)]


async def test_find_as_a_table_holds_more_entries_and_reads_the_same(call, monkeypatch):
    async def select(*args, **kwargs):
        return list(ENTRIES), False, True

    monkeypatch.setattr(srv, "_select", select)
    objects = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", limit=2000, full=True)
    table = await call("cdexp_find", disk="ntfs", volume="0", pattern="*", limit=2000, full=True, rows_as="table")
    assert len(table["entries"]) > len(objects["entries"]) and table["next_offset"] == len(table["entries"])
    assert [dict(zip(table["entry_columns"], e)) for e in table["entries"]] == objects["entries"] + [
        dict(zip(table["entry_columns"], e)) for e in table["entries"][len(objects["entries"]):]]
    assert table["entry_columns"] == list(objects["entries"][0])


async def test_ls_as_a_table(call, monkeypatch):
    from test_unread_slack import _ls
    _ls(monkeypatch, {}, [], rows=[dict(e) for e in ENTRIES[:3]])
    out = await call("cdexp_ls", disk="ntfs", volume="0", path="/Users/a/Documents", full=True, rows_as="table")
    assert out["entry_columns"][0] == "path" and len(out["entries"]) == 3 and isinstance(out["entries"][0], list)
    assert "entry_columns" not in await call("cdexp_ls", disk="ntfs", volume="0", path="/Users/a/Documents", full=True)


def test_one_oversized_entry_stays_an_object():
    out = srv._entries_as_table({"entries": [{"path": "/a", "oversized": "x"}]}, True)
    assert out["rows_as_note"] == srv.ROWS_AS_ENTRIES_NOTE and isinstance(out["entries"][0], dict)
    assert srv._entries_as_table({"entries": [{"a": 1}]}, False) == {"entries": [{"a": 1}]}


async def test_ls_as_a_table_holds_more_entries_than_objects(call, monkeypatch):
    from test_unread_slack import _ls
    _ls(monkeypatch, {"X-Cdexp-Truncated": "1"}, [], rows=[dict(e) for e in ENTRIES])
    objects = await call("cdexp_ls", disk="ntfs", volume="0", path="/Users/a/Documents", full=True, limit=2000)
    table = await call("cdexp_ls", disk="ntfs", volume="0", path="/Users/a/Documents", full=True, limit=2000,
                       rows_as="table")
    assert len(table["entries"]) > len(objects["entries"])


def test_an_entry_lacking_a_field_gives_null_in_its_place():
    out = srv._entries_as_table({"entries": [{"a": 1}, {"a": 2, "b": "x"}, {"b": "y"}]}, True)
    assert out["entry_columns"] == ["a", "b"] and out["entries"] == [[1, None], [2, "x"], [None, "y"]]


async def test_the_long_not_applied_note_stays_where_no_comparison_ran(call, monkeypatch):
    from test_round26 import _features
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    _two_readings(monkeypatch, PLAIN, PLAIN, fail=True)  # the second reading fails: nothing compared
    out = await call("cdexp_registry", **REG_ARGS)
    assert out["not_applied_note"] == srv.REG_NOT_APPLIED_NOTE and "out_of_sequence_differs" not in out


# -- round r1204, item 9: identical summary notes fold into one --------------------------------------------------------

def test_identical_notes_fold_with_a_count():
    notes = ["a.ost: None", "x", "a.ost: None", {"k": 1}, "a.ost: None", "y", "x"]
    folded, repeats = srv._fold_notes(notes)
    assert folded == ["a.ost: None" + srv.NOTE_REPEAT_MARK.format(n=3), "x" + srv.NOTE_REPEAT_MARK.format(n=2),
                      {"k": 1}, "y"] and repeats == 3
    assert srv._fold_notes(["a", "b"]) == (["a", "b"], 0)


async def test_a_job_page_folds_its_repeated_notes(call, monkeypatch):
    from test_round26 import _job as job26
    job26(monkeypatch, [{"subject": "s"}], "mail", ["mail"], FsVolume("ntfs"),
          summary={"notes": ["store.ost: None"] * 14 + ["other"]})
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["notes_folded"] == 13
    assert out["summary"]["notes"][0] == "store.ost: None" + srv.NOTE_REPEAT_MARK.format(n=14)


# -- kind forte-agent (cdexp baf5fc53, round r1204's ask 3) ---------------------------------------------------------

async def test_forte_agent_runs_where_declared_and_takes_no_options(call, monkeypatch):
    from test_round26 import _features, _post
    posted = _post(monkeypatch)
    _features(monkeypatch, ["forte-agent"])
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="forte-agent")
    assert posted[-1][0][-1] == "forte-agent"
    with pytest.raises(Exception, match="does not take"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="forte-agent", options={"path": "/x"})
    _features(monkeypatch, [])
    with pytest.raises(Exception, match="forte-agent"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="forte-agent")


def test_forte_agent_has_help_formats_and_a_windows_triage_line():
    assert srv.ANALYSIS_HELP["forte-agent"].startswith("forte-agent (Windows, cdexp baf5fc53+, feature forte-agent")
    assert srv.RESULT_FORMATS["forte-agent"] == ["csv", "json"] and srv.ANALYSIS_OPTIONS["forte-agent"] == frozenset()
    assert any(kind == "forte-agent" for kind, _ in srv.TRIAGE_PARITY["windows"])


def test_launched_help_names_cdexps_current_words():
    # cdexp 77bd279a: ran is "yes" or "no run recorded" ("not shown" read as hidden)
    assert '"no run recorded"' in srv.ANALYSIS_HELP["launched"]


async def test_no_zone_found_points_at_match_hashes_time_offset(call, monkeypatch):
    # round r1204: three runs with a FAT stick's empty timezone did not reach match_hashes' time_offset
    async def get(*segments, params=None, **_kw):
        if segments[-1] == "timezone":
            return {"found": []}, {}
        if segments == ("info",):
            return {"features": ["timezone"]}, {}
        raise srv.CdexpApiError(404, "not_found", "x")

    async def fs(*_a, **_k):
        return "fat"

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_fs_type", fs)
    out = await call("cdexp_timezone", disk="ntfs", volume="0")
    assert "cdexp_match_hashes" in out["none_found_note"] and "time_offset" in out["none_found_note"]


# -- round r1204, item 3: a hashed diff's refusal names its largest files (cdexp 70ac057a, diff-root-largest) ----------

def test_largest_files_are_read_strictly():
    answer = {"largest": [{"path": "/VMs/VM.vmdk", "size": 8 << 30, "ref": "7"}, {"path": "rel", "size": 5},
                          {"path": "/b", "size": True}, {"path": "/c", "size": "12"}, {"path": "/d", "size": -1}, "x"]}
    assert srv._largest_files(answer) == [{"path": "/VMs/VM.vmdk", "size": 8 << 30}, {"path": "/c", "size": 12}]
    assert srv._largest_files({"largest": "no"}) == [] and srv._largest_files(None) == []


def test_largest_words_name_only_files_of_a_fifth_or_more():
    sizes, rates = [10e9, 2e9], [2.5e6, 2.5e6]
    largest = [[{"path": "/VMs/VM.vmdk", "size": int(8e9)}, {"path": "/small", "size": int(1e9)}], []]
    words = srv._largest_words(largest, sizes, rates, ["/", "/"])
    assert '"path": "/VMs/VM.vmdk"' in words and "/small" not in words and '"side": "A"' in words
    assert "about 3.7 GiB" in words  # 2e9 + 2e9 left
    assert srv._largest_words([[{"path": "/small", "size": int(1e9)}], []], sizes, rates, ["/", "/"]) == ""
    assert srv._largest_words([[], [{"path": "/B.iso", "size": int(1e9)}]], sizes, rates, ["/", "/"]).count('"B"') == 1


async def test_the_hashed_diff_refusal_carries_the_largest_files(monkeypatch):
    async def size(_d, _v):
        return 10 << 30

    async def root(_d, _v, _g=None):
        return "/"

    async def declared(feature):
        return feature == srv.DIFF_ROOT_BYTES

    async def answer(_d, _v, _g, _r):
        return {"root": "/", "bytes": 9 << 30, "largest": [{"path": "/VMs/VM.vmdk", "size": 8 << 30, "ref": "7"}]}

    async def short(_a):
        return False

    async def place(_d):
        return "remote"

    monkeypatch.setattr(srv, "_volume_size", size)
    monkeypatch.setattr(srv, "_tm_root", root)
    monkeypatch.setattr(srv, "_declared", declared)
    monkeypatch.setattr(srv, "_root_answer", answer)
    monkeypatch.setattr(srv, "_root_short", short)
    monkeypatch.setattr(srv, "_disk_place", place)
    monkeypatch.setattr(srv, "_pace", lambda *_a: None)
    text = await srv._diff_hash_refusal("a", "1", {"hash": True, "other_disk": "b", "other_volume": "1"})
    assert text and '"path": "/VMs/VM.vmdk"' in text and text.count('"side"') == 2


async def test_largest_files_stay_on_their_own_side(monkeypatch):
    async def size(_d, _v):
        return 10 << 30

    async def root(d, _v, _g=None):
        return None if d == "a" else "/"  # side A's root not known: no diff-root answer for it

    async def declared(feature):
        return feature == srv.DIFF_ROOT_BYTES

    async def answer(_d, _v, _g, _r):
        return {"root": "/", "bytes": 9 << 30, "largest": [{"path": "/B.iso", "size": 8 << 30}]}

    async def no(*_a, **_k):
        return False

    async def place(_d):
        return "remote"

    for name, fn in [("_volume_size", size), ("_tm_root", root), ("_declared", declared), ("_root_answer", answer),
                     ("_root_short", no), ("_disk_place", place)]:
        monkeypatch.setattr(srv, name, fn)
    monkeypatch.setattr(srv, "_pace", lambda *_a: None)
    text = await srv._diff_hash_refusal("a", "1", {"hash": True, "other_disk": "b", "other_volume": "1"})
    assert '"side": "B", "path": "/B.iso"' in text and '"side": "A"' not in text


def test_largest_words_escape_hidden_characters_in_paths():
    words = srv._largest_words([[{"path": "/a‮b", "size": int(8e9)}], []], [10e9, 1e9], [2.5e6, 2.5e6], ["/", "/"])
    assert "\\\\u202e" in words and "‮" not in words


# -- round r1204, item 7: a deleted UDF folder points at the udf-history job's rows -------------------------------------

def _udf_runs(monkeypatch, status="done", volume="0"):
    srv._remember_run("1-4", "disc", volume, "udf-history", {})

    async def known():
        return [("1-4", "disc", volume, "udf-history", {}, status)]

    monkeypatch.setattr(srv, "_runs_known", known)


DELETED_DIR = {"path": "/old/design", "kind": "dir", "deleted": True, "mtime": None, "btime": None, "ctime": None}


async def test_a_deleted_udf_folder_points_at_udf_history(monkeypatch):
    _udf_runs(monkeypatch)
    out = await srv._udf_folder_pointer("disc", "0", [{"path": "/a", "kind": "file"}, DELETED_DIR])
    assert out == {"read_instead": {"tool": "cdexp_job_results",
                                    "arguments": {"job_id": "1-4", "columns": srv.UDF_FOLDER_COLUMNS},
                                    "why": srv.UDF_FOLDER_WHY.format(job_id="1-4")}}
    # security review of 6fd03f2: the folder's name (evidence) is in neither the arguments nor the why
    assert "design" not in json.dumps(out)


def test_the_udf_folder_columns_are_udf_historys():
    import ast
    tree = conftest.cdexp_ops_tree()
    columns = next(ast.literal_eval(n.value) for n in ast.walk(tree) if isinstance(n, ast.Assign)
                   and any(getattr(t, "id", "") == "UDF_HISTORY_COLUMNS" for t in n.targets))
    assert set(srv.UDF_FOLDER_COLUMNS) <= set(columns)


@pytest.mark.parametrize("row, status, volume", [
    ({**DELETED_DIR, "mtime": "2020-01-01T00:00:00Z"}, "done", "0"),  # it has times: the index read it
    ({**DELETED_DIR, "deleted": False}, "done", "0"),
    ({**DELETED_DIR, "kind": "file"}, "done", "0"),
    (DELETED_DIR, "running", "0"),
    (DELETED_DIR, "done", "1"),  # another volume's job
])
async def test_no_udf_pointer_otherwise(monkeypatch, row, status, volume):
    _udf_runs(monkeypatch, status, volume)
    assert await srv._udf_folder_pointer("disc", "0", [row]) == {}


async def test_no_udf_run_here_asks_nothing(monkeypatch):
    asked = []

    async def known():
        asked.append(1)
        return []

    monkeypatch.setattr(srv, "_runs_known", known)
    assert await srv._udf_folder_pointer("disc", "0", [DELETED_DIR]) == {} and asked == []


async def test_stat_of_a_deleted_udf_folder_carries_the_pointer(call, monkeypatch):
    _udf_runs(monkeypatch)

    async def get(*segments, params=None, **_kw):
        if segments[-1] == "entry":
            return dict(DELETED_DIR), {}
        raise srv.CdexpApiError(404, "not_found", "x")

    async def none(*_a, **_k):
        return {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_exfat_unchecked", none)
    out = await call("cdexp_stat", disk="disc", volume="0", path="/old/design")
    assert out["read_instead"]["arguments"] == {"job_id": "1-4", "columns": srv.UDF_FOLDER_COLUMNS}


def test_largest_files_give_an_exclude_below_the_root_and_never_a_wildcard():
    # security review of ff981f7: * and ? are wildcards to cdexp's exclude; exclude is matched below a side's root
    sizes, rates = [10e9, 10e9], [2.5e6, 2.5e6]
    big = int(8e9)
    words = srv._largest_words([[{"path": "/Backups/2020/VM.vmdk", "size": big}],
                                [{"path": "/v?m*.vmdk", "size": big}]], sizes, rates, ["/Backups/2020", "/"])
    assert '"exclude": "/VM.vmdk"' in words and "v?m" not in words
    assert srv._largest_words([[{"path": "/Other/VM.vmdk", "size": big}], []], sizes, rates, ["/Backups", "/"]) == ""
    assert srv._largest_words([[{"path": "/Backups2/VM.vmdk", "size": big}], []], sizes, rates, ["/Backups", "/"]) == ""
    assert srv._largest_words([[{"path": "/VM.vmdk", "size": big}], []], sizes, rates, [None, "/"]) == ""
    assert '"exclude": "/VM.vmdk"' in srv._largest_words([[{"path": "/VM.vmdk", "size": big}], []], sizes, rates,
                                                          ["/", "/"])


@pytest.mark.parametrize("path", ["/a?b.vmdk", "/a*b.vmdk"])
def test_either_wildcard_leaves_a_largest_file_out(path):
    assert srv._largest_words([[{"path": path, "size": int(8e9)}], []], [10e9, 1e9], [2.5e6, 2.5e6], ["/", "/"]) == ""


# -- cdexp 9da91222: ext-deleted's earlier_name columns ---------------------------------------------------------------

def test_ext_deleted_earlier_name_rides_with_likely_name():
    assert srv.COLUMNS_WITH["ext-deleted"]["likely_name"][2:] == ("earlier_name", "earlier_name_basis")
    assert "earlier_name_basis" in srv.CELL_NOTE_NAMES
    help_text = srv.ANALYSIS_HELP["ext-deleted"]
    assert "live-before-reuse" in help_text and "latest-deleted-entry-before-reuse" in help_text


def test_the_earlier_name_columns_are_cdexps():
    import ast
    tree = conftest.cdexp_ops_tree()
    names = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert {"earlier_name", "earlier_name_seen", "earlier_name_basis", "live-before-reuse",
            "latest-deleted-entry-before-reuse"} <= names


def test_help_names_logins_event_and_shared_inode_fields():
    # cdexp a1109594 (logins event) and 35b573ed (ext_recovery.inode_fields)
    assert 'every btmp record "failed login"' in srv.ANALYSIS_HELP["logins"]
    assert "ext_recovery.inode_fields" in srv.SHARED_INODE_NOTE
    tree = (conftest.CDEXP_SRC / "cdexp").rglob("*.py")
    text = "".join(p.read_text() for p in tree)
    assert '"inode_fields"' in text and '"failed login"' in text


# -- round r1205, items 16 and 17 ---------------------------------------------------------------------------------------

def test_exif_position_brings_gps_edit_signs():
    for column in ("latitude", "longitude"):
        assert srv.COLUMNS_WITH["exif"][column] == ("gps_edit_signs",)
    assert "gps_edit_signs" in srv.COLUMNS_ADDED_NOTES["exif"]
    tree = conftest.cdexp_ops_text()
    assert '"gps_edit_signs"' in tree and '"latitude"' in tree


def test_journal_help_says_keep_unresolved_needs_under():
    assert "keep_unresolved needs under" in srv.ANALYSIS_HELP["journal"]


async def test_an_exif_page_with_latitude_shows_gps_edit_signs(call, monkeypatch):
    from test_round26 import _job as job26
    rows = [{"file": "/a.jpg", "latitude": 1.5, "longitude": 2.5, "gps_edit_signs": "x"}]
    job26(monkeypatch, rows, "exif", ["exif"], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1", columns=["file", "latitude"])
    assert out["columns_added"] == ["gps_edit_signs"] and out["rows"][0]["gps_edit_signs"] == "x"
    assert out["columns_added_note"] == srv.COLUMNS_ADDED_NOTES["exif"]


# -- round r1205, item 1: lnk all is not offered where its other shortcuts are only Start Menu or program ones ---------

LNK_ALL = {"disk": "pc", "volume": "1", "kind": "lnk", "options": {"all": True}}
START = "/ProgramData/Microsoft/Windows/Start Menu/Programs/App.lnk"
PROGRAM = "/Program Files/App/Uninstall.lnk"
RECENT = "/Users/a/AppData/Roaming/Microsoft/Windows/Recent/x.lnk"


@pytest.mark.parametrize("paths, held", [
    ([START, PROGRAM, RECENT], True),
    ([START], True),
    # Round r1212, item 6: Quick Launch and taskbar, and Windows' own folders, are routine too
    ([START, "/Users/a/AppData/Roaming/Microsoft/Internet Explorer/Quick Launch/q.lnk"], True),
    ([START, "/Users/a/AppData/Roaming/Microsoft/Windows/SendTo/Mail.lnk", "/Windows/WinSxS/x/y.lnk",
      "/Users/a/AppData/Local/Microsoft/Windows/WinX/Group1/1.lnk"], True),
    ([START, "/$OrphanFiles/z.lnk"], False),  # round r1216, item 7: orphaned shortcuts are evidence, not routine
    ([START, "/Windows.old/Users/a/Documents/w.lnk"], False),  # /Windows.old is no Windows folder: other
    ([START, "/Users/a/Documents/odd.lnk"], False),  # other
    ([START, "/Users/a/Desktop/d.lnk"], False),  # Desktop, where the default does not read it
    ([RECENT], False),  # nothing outside Recent: not decided here
    (None, False),  # the listing is not known
])
async def test_lnk_all_is_held_back_only_for_routine_shortcuts(monkeypatch, paths, held):
    async def listing(_d, _v):
        return paths

    monkeypatch.setattr(srv, "_lnk_listing", listing)
    monkeypatch.setattr(srv, "_lnk_wide_default", [])
    assert await srv._not_worth_offering(LNK_ALL) is held
    assert await srv._not_worth_offering({**LNK_ALL, "options": {}}) is False  # only the all call


def test_program_folders_are_their_own_kind():
    assert srv._lnk_kinds([PROGRAM, "/Program Files (x86)/B/b.lnk"]) == {"program folders": 2}
    assert srv._lnk_kinds([START]) == {"Start Menu": 1}  # ProgramData's Start Menu is the Start Menu


def test_clock_corrected_is_translated():
    # round r1205, item 3; the words are cdexp's clock-changes note's
    note = ("in it was written on the fast clock (`timeline --clock-corrected` corrects those)")
    assert srv._cli_words({"notes": [note]}) == [srv.CLI_WORDS["timeline --clock-corrected"]]
    assert "clock_corrected: true" in srv.CLI_WORDS["timeline --clock-corrected"]
    ops = conftest.cdexp_ops_text()
    assert "timeline --clock-corrected" in ops and '"--clock-corrected: ' in ops
    # a job that was run with the option: no pointer to another kind (hunt of the "Not done" notes, 2026-12-25)
    ran = ["--clock-corrected: 2 stretch(es) Windows wrote on a wrong clock (clock-changes); 5 rows"]
    assert srv._cli_words({"notes": ran}) == [srv.CLI_WORDS["--clock-corrected: "]]
    assert "timeline" not in srv.CLI_WORDS["--clock-corrected: "]


def test_journal_deleted_as_brings_name_taken_by():
    # round r1205, item 4 (a)
    assert srv.COLUMNS_WITH["journal"]["deleted_as"] == ("name_taken_by", "names_outside_bin")
    assert all(c in srv.COLUMNS_ADDED_NOTES["journal"] for c in srv.COLUMNS_WITH["journal"]["deleted_as"])
    text = conftest.cdexp_ops_text()
    assert '"deleted_as"' in text and '"name_taken_by"' in text


# -- round r1205, item 13: a mail where on the sender names from_owner ------------------------------------------------

MAIL_ROWS = [{"from": "a@x.test", "to": "b@x.test", "recipients": "b@x.test", "subject": "s", "from_owner": True}]


@pytest.mark.parametrize("where, noted", [
    ({"from": "a@x"}, True), ({"to": "b@x"}, True), ({"recipients": "b"}, True),
    ({"subject": "s"}, False), ({"from": "a@x", "from_owner": {"eq": True}}, False),
])
async def test_a_mail_where_on_the_sender_names_from_owner(call, monkeypatch, where, noted):
    from test_round26 import _job as job26
    job26(monkeypatch, MAIL_ROWS, "mail", ["mail"], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert (out.get("from_owner_note") == srv.FROM_OWNER_NOTE) is noted


async def test_no_from_owner_note_where_the_job_lacks_it(call, monkeypatch):
    from test_round26 import _job as job26
    job26(monkeypatch, [{"from": "a@x.test"}], "mail", ["mail"], FsVolume("ntfs"))
    assert "from_owner_note" not in await call("cdexp_job_results", job_id="1-1", where={"from": "a@x"})


def test_mail_party_columns_are_cdexps():
    text = conftest.cdexp_ops_text()
    for column in ("from", "to", "cc", "recipients", "sender", "from_owner"):
        assert f'"{column}"' in text


# -- round r1205, item 6: with no udf-history job yet, a deleted UDF folder offers one ----------------------------------

def _udf_volume(monkeypatch, fs="udf", features=("udf-history",)):
    from test_round26 import _features

    async def fs_type(_d, _v):
        return fs

    async def known():
        return []

    _features(monkeypatch, list(features))
    monkeypatch.setattr(srv, "_fs_type", fs_type)
    monkeypatch.setattr(srv, "_runs_known", known)


async def test_a_deleted_udf_folder_offers_udf_history(monkeypatch):
    _udf_volume(monkeypatch)
    out = await srv._udf_folder_pointer("disc", "0", [DELETED_DIR])
    assert out["next_calls"] == [{"tool": "cdexp_run_analysis",
                                  "arguments": {"disk": "disc", "volume": "0", "kind": "udf-history"},
                                  "why": srv.NEXT_WHY["udf-history-folders"]}]
    assert "design" not in json.dumps(out)


@pytest.mark.parametrize("fs, features", [("fat", ("udf-history",)), ("udf", ()), (None, ("udf-history",))])
async def test_no_udf_history_offer_off_udf_or_undeclared(monkeypatch, fs, features):
    _udf_volume(monkeypatch, fs, features)
    assert "next_calls" not in await srv._udf_folder_pointer("disc", "0", [DELETED_DIR])


async def test_no_udf_history_offer_without_a_deleted_folder(monkeypatch):
    _udf_volume(monkeypatch)
    assert await srv._udf_folder_pointer("disc", "0", [{**DELETED_DIR, "deleted": False}]) == {}


async def test_no_udf_history_offer_once_one_ran_elsewhere(monkeypatch):
    _udf_volume(monkeypatch)

    async def known():  # a run this server did not start (options unknown) covers an offer with no options
        return [("1-9", "disc", "0", "udf-history", None, "done")]

    monkeypatch.setattr(srv, "_runs_known", known)
    assert "next_calls" not in await srv._udf_folder_pointer("disc", "0", [DELETED_DIR])


# -- cdexp 49af5d50: diff hash_max_size ----------------------------------------------------------------------------------

def _cap_gate(monkeypatch, cap_declared=True):
    async def size(_d, _v):
        return 10 << 30

    async def root(_d, _v, _g=None):
        return "/"

    async def declared(feature):
        return feature in (srv.DIFF_ROOT_BYTES, "diff-held-sizes") or (cap_declared and feature == srv.DIFF_HASH_MAX_FEATURE)

    async def answer(_d, _v, _g, _r):
        return {"root": "/", "bytes": 9 << 30, "files": 2, "largest": [{"path": "/VMs/VM.vmdk", "size": 8 << 30, "ref": "7"},
                                                           {"path": "/small.bin", "size": 1 << 20, "ref": "8"}]}

    async def short(_a):
        return False

    async def place(_d):
        return "remote"

    async def fs(_d, _v):
        return "ntfs"

    for name, fn in [("_volume_size", size), ("_tm_root", root), ("_declared", declared), ("_root_answer", answer),
                     ("_root_short", short), ("_disk_place", place), ("_fs_type", fs)]:
        monkeypatch.setattr(srv, name, fn)
    monkeypatch.setattr(srv, "_pace", lambda *_a: None)


OPTS = {"hash": True, "other_disk": "b", "other_volume": "1"}


async def test_the_refusal_names_a_size_cap_where_declared(monkeypatch):
    _cap_gate(monkeypatch)
    text = await srv._diff_hash_refusal("a", "1", OPTS)
    cap_clause = text[text.index(f"add hash_max_size {(8 << 30) - 1} "):]
    assert "about 2.0 GiB" in cap_clause.split(":", 1)[1]  # 10 GiB a side less the 8 GiB file over the cap
    _cap_gate(monkeypatch, cap_declared=False)
    assert "hash_max_size" not in await srv._diff_hash_refusal("a", "1", OPTS)


async def test_a_cap_under_the_large_files_takes_them_off(monkeypatch):
    _cap_gate(monkeypatch)
    assert f"come to {1 << 30} and {1 << 30} bytes" in await srv._diff_hash_refusal("a", "1", {**OPTS, "hash_max_size": (8 << 30) - 1})
    not_over = await srv._diff_hash_refusal("a", "1", {**OPTS, "hash_max_size": 8 << 30})
    assert f"come to {9 << 30} and {9 << 30} bytes" in not_over


@pytest.mark.parametrize("value", [0, -1, True, "5", 1.5])
def test_hash_max_size_is_checked_as_cdexp_checks_it(value):
    with pytest.raises(srv.ToolError, match="hash_max_size: a whole number of bytes"):
        srv._check_options("diff", {"other_disk": "b", "other_volume": "2", "hash_max_size": value}, {"a", "b"})
    srv._check_options("diff", {"other_disk": "b", "other_volume": "2", "hash_max_size": 1}, {"a", "b"})


@pytest.mark.parametrize("features, refused", [(["diff-filters", "diff-hash-max-size"], False),
                                               (["diff-filters"], True)])
async def test_hash_max_size_needs_its_feature(call, monkeypatch, features, refused):
    from conftest import ToolFailed
    from test_round26 import _features
    _features(monkeypatch, features)
    posted = []

    async def post(*segments, body=None):
        posted.append(body)
        return {"job": {"id": 7, "status": "running", "kind": "analysis"}}

    async def generation():
        return 1

    async def saved():
        return {"a", "b"}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_saved_names", saved)
    args = {"disk": "a", "volume": "2", "kind": "diff",
            "options": {"other_disk": "b", "other_volume": "2", "hash_max_size": 100}}
    if refused:
        with pytest.raises(ToolFailed, match="diff-hash-max-size"):
            await call("cdexp_run_analysis", **args)
        assert posted == []
    else:
        await call("cdexp_run_analysis", **args)
        assert posted[-1]["hash_max_size"] == 100


# -- round r1205, item 2: repeated searches give a ready distinct call ------------------------------------------------

@pytest.mark.parametrize("features, started", [(("browser-history", srv.SEARCH_ONCE_FEATURE), True),
                                               (("browser-history",), True),
                                               (("browser-history", srv.SEARCH_ONCE_FEATURE), False)])
async def test_repeated_searches_give_a_distinct_call(call, monkeypatch, features, started):
    _browser(monkeypatch, {}, features)
    if not started:
        srv._runs.pop("1-1", None)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["search_terms_call"] == {"tool": "cdexp_job_results",
                                        "arguments": {"job_id": "1-1", "distinct": "search_terms"}}
    assert out["search_terms_note"] == srv.SEARCH_TERMS_NOTE.format(n=1)
    assert ("search_once_call" in out) is (started and srv.SEARCH_ONCE_FEATURE in features)


@pytest.mark.parametrize("options, rows", [({"search_once": True}, SEARCHES), ({}, SEARCHES[2:])])
async def test_no_distinct_call_without_repeats(call, monkeypatch, options, rows):
    _job(monkeypatch, rows, "browser-history", ["browser-history"], FsVolume("ntfs"))
    srv._remember_run("1-1", "pc", "2", "browser-history", options)
    assert "search_terms_call" not in await call("cdexp_job_results", job_id="1-1")


# -- round r1205, item 5: launched has default columns ----------------------------------------------------------------

def test_launched_default_columns_are_cdexps():
    text = conftest.cdexp_ops_text()
    for column in srv.COLUMNS_DEFAULT["launched"]:
        assert f'"{column}"' in text
    assert "paths" not in srv.COLUMNS_DEFAULT["launched"] and "prefetch_files" not in srv.COLUMNS_DEFAULT["launched"]


async def test_a_launched_page_with_no_columns_gets_the_default(call, monkeypatch):
    from test_round26 import _job as job26
    row = {"program": "a.exe", "ran": "yes", "last_run": "t", "paths": ["/x/a.exe"] * 50, "prefetch_files": ["f"] * 50,
           "sources": "prefetch", "note": None}
    job26(monkeypatch, [row], "launched", ["launched"], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["columns_default"] == ["program", "ran", "last_run", "sources", "note"]
    assert "paths" not in out["rows"][0] and out["columns_note"] == srv.COLUMNS_DEFAULT_NOTE


# -- round r1205, item 9: images_older is the parents' order, said first ------------------------------------------------

@pytest.mark.parametrize("side", ["A", "B"])
def test_images_older_note_names_the_parents_order(side):
    out = srv._images_older("diff", {"sides_order": {"older": None, "images_older": side}})
    note = out["images_older_note"]
    assert note.startswith(f"sides_order.images_older ({side}) is the order of the outer images: side {side}'s image")
    assert "parents' order" in note and "null by design" in note


# -- round r1205, item 14: a pcap job's rows counted by kind -----------------------------------------------------------

async def test_pcap_rows_are_counted_by_kind(monkeypatch):
    from test_round28 import _generation
    _generation(monkeypatch)
    monkeypatch.setattr(srv, "_row_counts_cache", {})
    rows = [{"kind": "flow"}] * 3 + [{"kind": "dns query"}] * 2 + [{"kind": "tls server name"}, {"kind": "odd text"}]
    out = await srv._row_counts("1-1", "pcap", rows, len(rows))
    assert out["rows_by_kind"] == {"flow": 3, "dns query": 2, "tls server name": 1, "other": 1}
    assert out["rows_by_kind_note"] == srv.ROWS_BY_KIND_NOTE and "odd text" not in json.dumps(out)
    assert "form_posts" not in out  # none: left out as before


def test_pcap_row_kinds_are_cdexps():
    text = conftest.cdexp_ops_text() + (conftest.CDEXP_SRC / "cdexp" / "pcap.py").read_text(encoding="utf-8")
    for kind in srv.PCAP_ROW_KINDS:
        assert f'"{kind}"' in text


async def test_cdexps_own_rows_by_kind_leaves_ours_out(monkeypatch):
    # cdexp 0b078699: summary.rows_by_kind counts every row
    from test_round28 import _generation
    _generation(monkeypatch)
    monkeypatch.setattr(srv, "_row_counts_cache", {})
    out = await srv._row_counts("1-1", "pcap", [{"kind": "flow"}], 1, {"rows_by_kind": {"flow": 1}})
    assert "rows_by_kind" not in out and "rows_by_kind_note" not in out


# -- round r1205, item 7: ext-deleted's named rows, a ready read --------------------------------------------------------

COLS = [{"key": k} for k in ("names", "likely_name", "earlier_name")]


def test_ext_named_reads_by_column():
    out = srv._ext_named_reads("1-3", COLS, 40)
    assert out["read_with"]["arguments"] == {"job_id": "1-3", "where": {"likely_name": {"exists": True}}}
    assert out["read_also"]["arguments"] == {"job_id": "1-3", "where": {"earlier_name": {"exists": True}}}
    assert "read_also" not in srv._ext_named_reads("1-3", COLS[:2], 40)  # an older cdexp: no earlier_name
    assert srv._ext_named_reads("1-3", COLS[:1], 40) == {}  # no likely_name
    assert srv._ext_named_reads("1-3", COLS, srv.FEW_ROWS) == {}  # few rows: given whole


async def test_the_first_ext_deleted_page_carries_the_named_reads(call, monkeypatch):
    from test_round26 import _job as job26
    rows = [{"names": f"n{i}", "likely_name": None, "earlier_name": None} for i in range(10)]
    job26(monkeypatch, rows, "ext-deleted", ["ext-deleted"], FsVolume("ext"))
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["read_with"]["arguments"]["where"] == {"likely_name": {"exists": True}}
    later = await call("cdexp_job_results", job_id="1-1", offset=5)
    assert "read_with" not in later
    filtered = await call("cdexp_job_results", job_id="1-1", where={"names": "n1"})
    assert "read_with" not in filtered


async def test_a_finished_ext_deleted_job_carries_the_named_reads(monkeypatch):
    from test_round26 import _done, _job as job26
    rows = [{"names": f"n{i}", "likely_name": None, "earlier_name": None} for i in range(10)]
    job26(monkeypatch, rows, "ext-deleted", ["ext-deleted"], FsVolume("ext"))
    out = await srv._finished(_done("ext-deleted"))
    assert out["read_with"]["arguments"] == {"job_id": "1-1", "where": {"likely_name": {"exists": True}}}
    assert out["read_also"]["why"] == srv.EXT_EARLIER_WHY


# -- round r1205, item 10: exFAT offsets written by macOS -----------------------------------------------------------------

MAC_ROW = {"path": "/a", "utc_offsets": {"mtime": 240}, "times": {"mtime": {
    "utc": "t", "local": "l", "basis": "recorded by macOS, which inverts the offset's sign (it recorded +04:00): the "
                                      "writer's clock corrected"}}}
MIRRORED = {"path": "/b", "times": {"btime": {"basis": "recorded +04:00, read as macOS's inverted sign: macOS wrote"}}}


def test_mac_offsets_are_counted_and_explained():
    out = srv._mac_offsets([MAC_ROW, MIRRORED, {"path": "/c", "times": {"mtime": {"basis": "UTC recorded"}}}, "x"])
    assert out == {"mac_offset_rows": 2, "mac_offset_note": srv.MAC_OFFSET_NOTE}
    assert srv._mac_offsets([{"path": "/c"}]) == {}
    assert srv._shared_inodes([MAC_ROW])["mac_offset_rows"] == 1  # on ls, find and job pages


def test_the_mac_marks_are_cdexps_words():
    text = (conftest.CDEXP_SRC / "cdexp" / "zoneofrecord.py").read_text(encoding="utf-8")
    for mark in srv.MAC_OFFSET_MARKS:
        assert mark in text


def test_mac_offsets_read_times_only_as_an_object():
    assert srv._mac_offsets([{"times": ["recorded by macOS, which inverts the offset's sign"]}]) == {}


# -- round r1205, item 12: notes_here comes before the summary it translates ---------------------------------------------

def test_put_before():
    assert list(srv._put_before({"a": 1, "summary": 2, "rows": 3}, "summary", "n", 9)) == ["a", "n", "summary", "rows"]
    assert list(srv._put_before({"a": 1, "rows": 3}, "summary", "n", 9)) == ["a", "rows", "n"]
    assert srv._put_before({"n": 0, "summary": 2}, "summary", "n", 9) == {"n": 9, "summary": 2}


async def test_notes_here_comes_before_the_summary(call, monkeypatch):
    from test_round26 import _job as job26
    job26(monkeypatch, [{"a": 1}], "check-disk", ["check-disk"], FsVolume("ntfs"),
          summary={"notes": ['export them with --extract']})
    out = await call("cdexp_job_results", job_id="1-1")
    keys = list(out)
    assert keys.index("notes_here") < keys.index("rows") and keys.index("notes_here") < keys.index("summary")


def test_put_before_moves_a_key_already_after_the_anchor():
    assert list(srv._put_before({"summary": 2, "n": 0}, "summary", "n", 9).items()) == [("n", 9), ("summary", 2)]


# -- round r1205, item 5: repeated carved texts on ls and find pages are folded ------------------------------------------

CARVED = "a deleted name left in this folder's own directory blocks " * 7


def test_repeated_carved_texts_fold_to_the_first():
    shaped = [{"path": "/a", "carved": CARVED}, {"path": "/b"}, {"path": "/c", "carved": CARVED},
              {"path": "/d", "carved": "other"}, {"path": "/e", "carved": CARVED}]
    out = srv._fold_carved(shaped)
    assert [e.get("carved") for e in out] == [CARVED, None, srv.CARVED_SAME, "other", srv.CARVED_SAME]
    assert shaped[2]["carved"] == CARVED  # not changed in place
    page = srv._entries_as_table({"entries": out}, False)
    assert page["carved_folded"] == 2 and page["carved_folded_note"] == srv.CARVED_FOLDED_NOTE
    assert "carved_folded" not in srv._entries_as_table({"entries": shaped[:2]}, False)


def test_folded_entries_fit_more_on_a_page():
    shaped = [{"path": f"/e{i}", "carved": "x" * 2000} for i in range(60)]
    assert len(srv._fit_entries(shaped, False)) == 60
    assert len(srv._fit(shaped)) < 60  # unfolded, they did not


async def test_no_stream_note_for_another_error(call, monkeypatch):
    # round r1205, item 18: only a not_found says how a stream is read
    async def post(*_a, **_k):
        raise srv.CdexpApiError(400, "bad_request", "x")

    monkeypatch.setattr(srv.client, "post", post)
    out = await call("cdexp_read_files", disk="ntfs", volume="0", paths=["/a.txt:Zone.Identifier"])
    assert "error" in out["items"][0] and "stream_note" not in out["items"][0]


# -- owner decision 2026-12-04: cdexp_server_info names this MCP server's own build -------------------------------------

async def test_mcp_build_from_this_checkout(monkeypatch):
    import subprocess
    monkeypatch.setattr(srv, "_mcp_build", {})
    out = await srv._mcp_server_build()
    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert out["commit"] == head and out["version"] == importlib_version() and isinstance(out["dirty"], bool)
    assert "commit_note" not in out


def importlib_version():
    import importlib.metadata
    return importlib.metadata.version("clouddiskexplorer-mcp")


@pytest.mark.parametrize("tags, tag", [("mcp-stable-20261204\nv1", "mcp-stable-20261204"),
                                       ("mcp-stable-20261204\nmcp-stable-20261204b", "mcp-stable-20261204b"),
                                       ("stable-20261204\nmcp-stable-x", None), ("", None)])
async def test_mcp_build_reads_only_mcp_stable_tags(monkeypatch, tags, tag):
    async def git(*args):
        return {"rev-parse": "a" * 40, "tag": tags, "status": ""}[args[0]]

    monkeypatch.setattr(srv, "_mcp_build", {})
    monkeypatch.setattr(srv, "_git", git)
    out = await srv._mcp_server_build()
    assert out["tag"] == tag and out["commit"] == "a" * 40 and out["dirty"] is False


async def test_mcp_build_without_git_is_null(monkeypatch):
    async def git(*args):
        return None

    monkeypatch.setattr(srv, "_mcp_build", {})
    monkeypatch.setattr(srv, "_git", git)
    out = await srv._mcp_server_build()
    assert out["commit"] is None and out["tag"] is None and out["dirty"] is None
    assert out["commit_note"] == srv.MCP_COMMIT_NOTE and (await srv._mcp_server_build()) == out


async def test_mcp_build_says_why_when_another_account_owns_the_checkout(monkeypatch):
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")  # git's own switch for its tests: the refusal, for real
    monkeypatch.setattr(srv, "_mcp_build", {})
    out = await srv._mcp_server_build()
    assert out["commit"] is None and "safe.directory" in out["commit_note"] and out["version"]


async def test_mcp_build_refuses_a_commit_that_is_not_one(monkeypatch):
    async def git(*args):
        return {"rev-parse": "not a commit", "tag": "", "status": " M x"}[args[0]]

    monkeypatch.setattr(srv, "_mcp_build", {})
    monkeypatch.setattr(srv, "_git", git)
    out = await srv._mcp_server_build()
    assert out["commit"] is None and out["dirty"] is True


async def test_server_info_carries_mcp_server(call, monkeypatch):
    async def get(*segments, params=None, **_k):
        return {"version": "1", "features": []}, {}

    async def build():
        return {"version": "0.1.0", "commit": "b" * 40, "tag": None, "dirty": False}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_mcp_server_build", build)
    out = await call("cdexp_server_info")
    assert out["mcp_server"] == {"version": "0.1.0", "commit": "b" * 40, "tag": None, "dirty": False}


async def test_mcp_build_is_read_once(monkeypatch):
    calls = []

    async def git(*args):
        calls.append(args[0])
        return {"rev-parse": "c" * 40, "tag": "", "status": ""}[args[0]]

    monkeypatch.setattr(srv, "_mcp_build", {})
    monkeypatch.setattr(srv, "_git", git)
    await srv._mcp_server_build()
    await srv._mcp_server_build()
    assert len(calls) == 3


async def test_every_tool_that_is_not_read_only_is_in_the_readme_table():
    from pathlib import Path as _Path
    readme = (_Path(__file__).parent.parent / "README.md").read_text()
    table = readme[readme.index("A few tools write or change state"):readme.index("An agent can:")]
    writers = sorted(t.name for t in await srv.mcp.list_tools() if not (t.annotations and t.annotations.read_only_hint))
    assert writers and all(f"`{name}`" in table for name in writers), [n for n in writers if f"`{n}`" not in table]


# -- kind ps-history (cdexp 72d88134, round r1205's item 10) ------------------------------------------------------

async def test_ps_history_runs_where_declared_and_takes_a_path(call, monkeypatch):
    from test_round26 import _features, _post
    posted = _post(monkeypatch)
    _features(monkeypatch, ["ps-history"])
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="ps-history")
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="ps-history",
               options={"path": "/Users/a/AppData/Roaming/Microsoft/Windows/PowerShell/PSReadLine/ConsoleHost_history.txt"})
    assert posted[-1][0][-1] == "ps-history"
    with pytest.raises(Exception, match="does not take"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="ps-history", options={"user": "a"})
    _features(monkeypatch, [])
    with pytest.raises(Exception, match="ps-history"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="ps-history")


def test_ps_history_has_help_formats_and_a_windows_triage_line():
    assert srv.ANALYSIS_HELP["ps-history"].startswith("ps-history (Windows, cdexp 72d88134+, feature ps-history")
    assert "candidates" in srv.ANALYSIS_HELP["ps-history"] and srv.RESULT_FORMATS["ps-history"] == ["csv", "json"]
    assert "ps-history" in srv.PATH_KINDS and srv.NEWER_KINDS["ps-history"] == "72d88134"
    assert srv.ANALYSIS_OPTIONS["ps-history"] == frozenset({"path"})


async def test_a_read_files_item_cut_to_its_share_gives_the_call_that_reads_it(call, indexed_meta, texts):
    # r1205 item 5: the item cut by its share of the page carries cdexp_read_file's call, from the caller's arguments.
    out = await call("cdexp_read_files", disk=indexed_meta, volume="0", paths=["/$MFT", "/slack.bin"],
                     max_bytes_each=65536, encoding="base64")
    cut = out["items"][0]
    assert "cut_to_fit" in cut or "note" in cut
    assert cut["read_call"] == {"tool": "cdexp_read_file", "arguments": {
        "disk": indexed_meta, "volume": "0", "path": "/$MFT", "max_bytes": 65536}}
    assert len(texts[-1].encode()) <= srv.PAGE_BUDGET + 2000
    whole = await call("cdexp_read_files", disk=indexed_meta, volume="0", paths=["/slack.bin"], max_bytes_each=16)
    assert "read_call" not in whole["items"][0]



def test_windows_own_folders_match_only_the_volumes_windows():
    assert srv._lnk_kinds(["/Windows/System32/a.lnk"]) == {"Windows' own folders": 1}
    # AppData's Microsoft/Windows folders are a user's, not /Windows: Recent's subfolder stays other
    assert srv._lnk_kinds(["/Users/a/AppData/Roaming/Microsoft/Windows/Recent/sub/d.lnk"]) == {"other": 1}
