"""Round r1113 (2026-11-13): the server fixes from its friction.

1. lnk-all: a job read only through cdexp_job_results keeps its pace (once per job) before its next_calls are built,
   and the why says what lnk all adds, counted by folder kind.
2. explorer: offered from cdexp_system where users' NTUSER.DAT hives are, and a flag for Explorer search rows.
3. cdexp_find and cdexp_ls say stopped page_budget when the page fit stops before limit.
4. A shadow copy's google-drive job, and its flag, give read_with for the cloud entries with a checksum.
5. cdexp_match_hashes gives each group's sha256_short.
6. cdexp_job_results gives next_page, the next page's arguments.
7. nonzero-map's live offer needs an index with names."""
from __future__ import annotations

import json

import pytest
from test_batchC import _lnk_place
from test_r1110 import _find
from test_r1110c import LNK_ROWS
from test_round26 import STICKY, Volume, _done, _job
from test_round28 import _generation
from test_round29 import _hash_jobs
from test_round34 import _system

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_job_options", "_search_pace", "_files_run", "_file_seconds", "_lnk_pace", "_nonzero_pace",
                 "_probed_pace", "_has_cache", "_has_facts", "_cost_tokens", "_probe_failed", "_offers", "_job_offers",
                 "_job_wanted", "_flag_checked", "_results_read", "_row_counts_cache", "_where_matched",
                 "_plain_pages", "_read_as_next", "_prefetch_pace", "_drive_later_cache", "_burn_noted"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_paces_seen", set())


def _status(monkeypatch, **job):
    """cdexp's job list answers one finished job 1 with these fields (the rest as _job's get answers)."""
    inner = srv.client.get
    asked = []

    async def get(*segments, params=None):
        if segments == ("jobs",):
            asked.append(segments)
            return [{"id": 1, "kind": "analysis", "status": "done", **job}], {}
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    return asked


# -- 1a: a results page keeps the job's pace ---------------------------------------------------------------------------

def _lnk_why(out: dict) -> str:
    return next(c["why"] for c in out["next_calls"] if c["arguments"].get("kind") == "lnk")


async def test_a_lnk_job_read_only_through_its_results_prices_lnk_all_at_its_own_pace(call, monkeypatch):
    _job(monkeypatch, LNK_ROWS, "lnk", ["lnk", "lnk-coverage"], place=("pc", "1"),
         summary={"files": 10, "elsewhere": 13})
    _generation(monkeypatch)
    _lnk_place(monkeypatch, 300)
    _status(monkeypatch, analysis="lnk", disk="pc", volume="1", started=100.0, finished=101.0)
    srv._job_options["1-1"] = {}
    out = await call("cdexp_job_results", job_id="1-1")
    why = _lnk_why(out)
    assert "at 0.1 s a file (measured on this volume by an earlier lnk job here)" in why
    assert "typical over a network" not in why
    assert srv._lnk_pace[("pc", "1")] == (0.1, 101.0)
    assert srv._paces_seen == {"1-1"}


async def test_a_results_page_keeps_the_pace_once_per_job_and_only_at_offset_0(call, monkeypatch):
    _job(monkeypatch, LNK_ROWS * 3, "lnk", ["lnk"], place=("pc", "1"), summary={"files": 10})
    _generation(monkeypatch)
    _status(monkeypatch, analysis="lnk", disk="pc", volume="1", started=100.0, finished=101.0)
    srv._job_options["1-1"] = {}
    kept = []
    monkeypatch.setattr(srv, "_keep_lnk_pace", lambda *a, **k: kept.append(a))
    await call("cdexp_job_results", job_id="1-1", offset=1)
    assert kept == [] and srv._paces_seen == set()
    await call("cdexp_job_results", job_id="1-1")
    await call("cdexp_job_results", job_id="1-1")
    assert len(kept) == 1


@pytest.mark.parametrize("analysis, keeper", [("lnk", "_keep_lnk_pace"), ("prefetch", "_keep_prefetch_pace"),
                                              ("nonzero-map", "_keep_nonzero_pace")])
async def test_each_kinds_pace_is_kept_from_a_results_page_before_its_next_calls(call, monkeypatch, analysis, keeper):
    _job(monkeypatch, [{"offset": 0, "length": 1}], analysis, [analysis], place=("pc", "1"), summary={"files": 10})
    _generation(monkeypatch)
    _status(monkeypatch, analysis=analysis, disk="pc", volume="1", started=100.0, finished=101.0)
    order: list[str] = []
    monkeypatch.setattr(srv, keeper, lambda *a, **k: order.append("pace"))

    async def calls(*args, **kwargs):
        order.append("calls")
        return {}

    monkeypatch.setattr(srv, "_job_next_calls", calls)
    await call("cdexp_job_results", job_id="1-1")
    assert order == ["pace", "calls"]


@pytest.mark.parametrize("status", ["running", "error"])
async def test_a_job_not_done_keeps_no_pace_and_is_tried_again(call, monkeypatch, status):
    _job(monkeypatch, LNK_ROWS, "lnk", ["lnk"], place=("pc", "1"), summary={"files": 10})
    _generation(monkeypatch)
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [{"id": 1, "kind": "analysis", "status": status, "analysis": "lnk", "disk": "pc", "volume": "1",
                     "started": 100.0, "finished": 101.0}], {}
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    kept = []
    monkeypatch.setattr(srv, "_keep_lnk_pace", lambda *a, **k: kept.append(a))
    await call("cdexp_job_results", job_id="1-1")
    assert kept == [] and srv._paces_seen == set()


async def test_a_cancelled_lnk_job_keeps_no_pace_from_its_page(call, monkeypatch):
    _job(monkeypatch, LNK_ROWS, "lnk", ["lnk"], place=("pc", "1"), summary={"files": 10})
    _generation(monkeypatch)
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [{"id": 1, "kind": "analysis", "status": "cancelled", "partial_rows": 1, "analysis": "lnk",
                     "disk": "pc", "volume": "1", "started": 100.0, "finished": 101.0}], {}
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    srv._job_options["1-1"] = {}
    await call("cdexp_job_results", job_id="1-1")
    assert srv._lnk_pace == {} and srv._paces_seen == {"1-1"}


async def test_another_kinds_page_reads_no_job_status(call, monkeypatch):
    _job(monkeypatch, [{"a": 1}], "evtx", ["evtx"], place=("pc", "1"))
    _generation(monkeypatch)
    asked = _status(monkeypatch, analysis="evtx", disk="pc", volume="1")
    await srv._page_paces("1-1", {"analysis": "evtx"})
    assert asked == [] and srv._paces_seen == set()


# -- 1b: what lnk all adds ---------------------------------------------------------------------------------------------

LNK_PATHS = [
    "/Users/a/AppData/Roaming/Microsoft/Windows/Recent/r.lnk",  # the default's: not added
    "/Users/a/AppData/Roaming/Microsoft/Office/Recent/o.LNK",
    "/Documents and Settings/b/Recent/x.lnk",
    "/Documents and Settings/b/Application Data/Microsoft/Office/Recent/y.lnk",
    "/Users/a/Desktop/d.lnk", "/Documents and Settings/b/Desktop/e.lnk",
    "/ProgramData/Microsoft/Windows/Start Menu/Programs/s.lnk",
    "/Users/a/AppData/Roaming/Microsoft/Windows/Network Shortcuts/n.lnk",
    "/Documents and Settings/b/NetHood/share/target.lnk",
    "/Users/a/AppData/Roaming/Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar/q.lnk",
    "/Users/a/AppData/Roaming/Microsoft/Windows/Recent/sub/deeper.lnk",  # below Recent: not the default's
    "/Windows/x.lnk",
    "/Windows.old/Users/a/AppData/Roaming/Microsoft/Windows/Recent/w.lnk",  # not where the default reads
]


def test_lnk_kinds_counts_the_shortcuts_outside_recent_by_folder_kind():
    assert srv._lnk_kinds(LNK_PATHS) == {"Desktop": 2, "Start Menu": 1, "network shortcuts (NetHood)": 2,
                                         "Quick Launch and taskbar": 1, "Windows' own folders": 1, "other": 2}
    assert srv._lnk_kinds([p.replace("/", "\\") for p in LNK_PATHS[4:6]]) == {"Desktop": 2}
    assert srv._lnk_kinds(LNK_PATHS[:4]) == {}


async def test_lnk_alls_cost_words_name_the_kinds_it_adds(monkeypatch):
    _lnk_place(monkeypatch, 300)

    async def listing(disk, volume):
        return LNK_PATHS

    monkeypatch.setattr(srv, "_lnk_listing", listing)
    words = await srv._lnk_all_cost("pc", "1", 13)
    # Backlog item 70: the count is the listing's own (one find for both), not a second find's
    assert words.startswith("; the shortcuts it adds, by folder: Desktop 2, Start Menu 1, network shortcuts "
                            f"(NetHood) 2, Quick Launch and taskbar 1, Windows' own folders 1, other 2; cost: {len(LNK_PATHS)} .lnk file(s)")
    monkeypatch.setattr(srv, "_disk_place", lambda disk: _local())
    assert (await srv._lnk_all_cost("pc", "1", 13)).startswith("; the shortcuts it adds, by folder: Desktop 2")
    assert "quick" in await srv._lnk_all_cost("pc", "1", 13)


async def _local():
    return "local"


async def test_lnk_alls_cost_words_name_no_kinds_where_the_listing_is_not_known(monkeypatch):
    _lnk_place(monkeypatch, 300)

    async def listing(disk, volume):
        return None

    monkeypatch.setattr(srv, "_lnk_listing", listing)
    # Backlog item 70: with no listing the count is not known either, so the job's own count is a least one
    assert (await srv._lnk_all_cost("pc", "1", 13)).startswith("; cost: at least 13")


async def test_lnk_listing_gives_the_finds_paths_and_files_counts_them(monkeypatch):
    async def select(disk, volume, pattern, deleted, under, kinds, exclude):
        assert (pattern, deleted, kinds) == ("*.lnk", "include", ["file"])
        return [{"path": p} for p in LNK_PATHS], None, None

    async def server_side(disk, volume):
        return True

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_find_filters_server_side", server_side)
    assert await srv._lnk_listing("pc", "1") == LNK_PATHS
    assert await srv._lnk_files("pc", "1") == len(LNK_PATHS)


def test_lnk_alls_why_says_what_a_shortcut_row_gives():
    why = srv.NEXT_WHY["lnk-all"]
    assert "the target's path, size and times" in why and "network share" in why and "NetHood" in why


# -- 2: explorer from cdexp_system, and its flag ------------------------------------------------------------------------

HIVE = "/Users/a/NTUSER.DAT"


async def test_system_offers_explorer_where_user_hives_are(call, monkeypatch):
    _system(monkeypatch, files=(STICKY, HIVE, "/Documents and Settings/b/NTUSER.DAT"),
            features=("system", "sticky-notes", "clock-changes", "explorer"))
    out = await call("cdexp_system", disk="pc", volume="2")
    explorer = [c for c in out["next_calls"] if c["arguments"]["kind"] == "explorer"]
    assert explorer == [{"tool": "cdexp_run_analysis", "arguments": {"disk": "pc", "volume": "2", "kind": "explorer"},
                         "why": srv.NEXT_WHY["explorer-system"]
                         + ". This volume holds 2 user hive(s) where explorer reads them"}]
    assert [c["arguments"]["kind"] for c in out["next_calls"]] == ["sticky-notes", "clock-changes", "explorer"]


@pytest.mark.parametrize("files, features", [
    ((HIVE,), ("system",)),  # an older cdexp: no explorer
    (("/Users/a/Desktop/NTUSER.DAT", "/Windows/System32/config/NTUSER.DAT", "/Windows.old/Users/a/NTUSER.DAT"),
     ("system", "explorer")),  # elsewhere
    ((), ("system", "explorer")),
])
async def test_system_offers_no_explorer_where_it_would_read_nothing(call, monkeypatch, files, features):
    _system(monkeypatch, files=files, entries=(), features=features)
    out = await call("cdexp_system", disk="pc", volume="2")
    assert "explorer" not in [c["arguments"]["kind"] for c in out.get("next_calls", [])]


async def test_a_deleted_hive_is_no_user_hive(monkeypatch):
    _generation(monkeypatch)

    async def get(*segments, params=None):
        return [{"path": HIVE, "kind": "file", "name": "NTUSER.DAT", "deleted": True},
                {"path": HIVE, "kind": "file", "name": "NTUSER.DAT", "stream": "x"}], {}

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._volume_check("pc", "2", "user-hive") is False


async def test_system_offers_no_explorer_once_run(call, monkeypatch):
    from test_round28 import _jobs_listed
    _system(monkeypatch, files=(HIVE,), entries=(), features=("system", "explorer"))
    _jobs_listed(monkeypatch, [{"id": 4, "kind": "analysis", "analysis": "explorer", "status": "done",
                                "disk": "pc", "volume": "2"}])
    srv._remember_run("1-4", "pc", "2", "explorer", {})
    assert "next_calls" not in await call("cdexp_system", disk="pc", volume="2")


def test_the_explorer_why_is_wired():
    why = "explorer-system"
    assert srv.NEXT_KIND[why] == "explorer" and srv.NEEDS[why] == ("user-hive",) and why in srv.WHY_ORDER
    assert srv.NEXT_OPTIONS["explorer"] == {}
    assert "WordWheelQuery" in srv.NEXT_WHY[why] and "TypedPaths" in srv.NEXT_WHY[why]


EXPLORER_ROWS = [{"hive": HIVE, "user": "a", "list": "WordWheelQuery", "position": 0, "text": "t1"},
                 {"hive": HIVE, "user": "a", "list": "WordWheelQuery", "position": 1, "text": "t2"},
                 {"hive": HIVE, "user": "a", "list": "TypedPaths", "position": 0, "text": "C:\\x"},
                 {"hive": HIVE, "user": "a", "list": "wordwheelquery", "position": 0, "text": "t3"}]


async def test_an_explorer_job_with_search_rows_carries_their_count_and_a_flag(monkeypatch):
    _job(monkeypatch, EXPLORER_ROWS, "explorer", ["explorer"])
    _generation(monkeypatch)
    out = await srv._finished(_done("explorer"))
    assert out["explorer_searches"] == 2 and out["explorer_searches_note"] == srv.EXPLORER_SEARCHES_NOTE
    flags = srv._flags_of(out, None)
    assert {"flag": "explorer_searches", "count": 2} in flags
    assert srv.FLAG_NOTES["explorer_searches"] == srv.EXPLORER_SEARCHES_NOTE
    assert json.dumps(srv.EXPLORER_SEARCH_WHERE) in srv.EXPLORER_SEARCHES_NOTE
    assert "explorer_searches" in srv.ROW_COUNTS_TOP


async def test_an_explorer_jobs_first_results_page_leads_with_the_count(call, monkeypatch):
    _job(monkeypatch, EXPLORER_ROWS, "explorer", ["explorer"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["explorer_searches"] == 2
    assert list(out).index("explorer_searches") < list(out).index("rows")
    assert "explorer_searches" not in await call("cdexp_job_results", job_id="1-1", offset=1)


async def test_an_explorer_job_without_search_rows_has_no_count(monkeypatch):
    _job(monkeypatch, EXPLORER_ROWS[2:3], "explorer", ["explorer"])
    _generation(monkeypatch)
    out = await srv._finished(_done("explorer"))
    assert "explorer_searches" not in out
    assert not any(f["flag"] == "explorer_searches" for f in srv._flags_of(out, None))


# -- 3: find and ls say when the page budget stopped them ---------------------------------------------------------------

LONG = "x" * 400


async def test_find_says_when_the_page_budget_stopped_it(call, monkeypatch):
    _find(monkeypatch, [{"path": f"/d/{LONG}{i}", "kind": "file", "name": f"{LONG}{i}"} for i in range(300)])
    out = await call("cdexp_find", disk="web", volume="2", pattern="*", limit=300)
    assert out["stopped"] == "page_budget" and out["next_offset"] == len(out["entries"]) < 300
    # round r1223, item 10: a first page of find points at by_folder too
    assert out["stopped_note"] == srv.ENTRIES_BUDGET_STOP_NOTE.format(shown=len(out["entries"]), asked=300) \
        + srv.ENTRIES_TABLE_SENTENCE + srv.FIND_BY_FOLDER_SENTENCE
    later = await call("cdexp_find", disk="web", volume="2", pattern="*", limit=200, offset=50)
    assert later["stopped"] == "page_budget" and srv.FIND_BY_FOLDER_SENTENCE not in later["stopped_note"]
    # Round r1214, item 1: a table page is told nothing of the table it already is.
    table = await call("cdexp_find", disk="web", volume="2", pattern="*", limit=300, rows_as="table")
    assert table["stopped"] == "page_budget" and srv.ENTRIES_TABLE_SENTENCE not in table["stopped_note"]
    small = await call("cdexp_find", disk="web", volume="2", pattern="*", limit=5)
    assert "stopped" not in small and small["next_offset"] == 5
    last = await call("cdexp_find", disk="web", volume="2", pattern="*", limit=10, offset=295)
    assert "stopped" not in last and len(last["entries"]) == 5  # fewer than limit, but every one left


def _ls(monkeypatch, rows, truncated=False):
    async def get(*segments, params=None):
        if segments[-1] == "ls":
            at, limit = int(params.get("offset") or 0), int(params["limit"])
            more = truncated or at + limit < len(rows)
            return rows[at:at + limit], ({"X-Cdexp-Truncated": "1"} if more else {})
        if segments == ("info",):
            return {"features": []}, {}
        if segments == ("jobs",):
            return [], {}
        if segments[:2] == ("disks", "web") and len(segments) == 2:
            return {"volumes": [{"label": "2", "fs_type": "ntfs"}]}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)


async def test_ls_says_when_the_page_budget_stopped_it(call, monkeypatch):
    rows = [{"path": f"/d/{LONG}{i}", "kind": "file", "name": f"{LONG}{i}"} for i in range(300)]
    _ls(monkeypatch, rows)
    out = await call("cdexp_ls", disk="web", volume="2", path="/d", limit=300)
    assert out["stopped"] == "page_budget" and out["next_offset"] == len(out["entries"]) < 300
    assert out["stopped_note"] == srv.ENTRIES_BUDGET_STOP_NOTE.format(shown=len(out["entries"]), asked=300) + srv.ENTRIES_TABLE_SENTENCE
    assert "stopped" not in await call("cdexp_ls", disk="web", volume="2", path="/d", limit=5)
    last = await call("cdexp_ls", disk="web", volume="2", path="/d", limit=10, offset=295)
    assert "stopped" not in last and len(last["entries"]) == 5  # fewer than limit, but every one left
    deleted = [{**r, "deleted": True} for r in rows]
    _ls(monkeypatch, deleted)
    out = await call("cdexp_ls", disk="web", volume="2", path="/d", limit=300, deleted="only")
    assert out["stopped"] == "page_budget"
    assert out["stopped_note"] == srv.ENTRIES_BUDGET_STOP_NOTE.format(shown=len(out["entries"]), asked=300) + srv.ENTRIES_TABLE_SENTENCE
    out = await call("cdexp_ls", disk="web", volume="2", path="/d", limit=10, offset=295, deleted="only")
    assert "stopped" not in out and len(out["entries"]) == 5
    # Round r1214, item 1: a table page (either ls path) is told nothing of the table it already is.
    for deleted_ in ("only", "include"):
        _ls(monkeypatch, deleted if deleted_ == "only" else rows)
        table = await call("cdexp_ls", disk="web", volume="2", path="/d", limit=300, deleted=deleted_, rows_as="table")
        assert table["stopped"] == "page_budget" and srv.ENTRIES_TABLE_SENTENCE not in table["stopped_note"]


def test_budget_stop_only_when_fewer_were_shown_than_asked():
    assert srv._budget_stop(3, 3) == {} and srv._budget_stop(0, 0) == {}
    assert srv._budget_stop(2, 3)["stopped"] == "page_budget"


# -- 4: the shadow copy's google-drive job gives read_with --------------------------------------------------------------

DRIVE_ROWS = [{"source": "sync_log.log", "event": "sync", "name": "a"},
              {"source": "snapshot.db", "event": "cloud entry", "doc_id": "d1", "checksum": "ab" * 16, "shared": 1},
              {"source": "snapshot.db", "event": "cloud entry", "doc_id": "d2", "checksum": None, "shared": 0}]


@pytest.mark.parametrize("rows", [DRIVE_ROWS, DRIVE_ROWS * 4])  # few rows, and more than FEW_ROWS
async def test_a_shadow_drive_job_with_checksums_gives_read_with_on_its_status_and_flag(monkeypatch, rows):
    _job(monkeypatch, rows, "google-drive", ["google-drive"], place=("pc", "2@vss1"))
    _generation(monkeypatch)
    out = await srv._finished(_done("google-drive", volume="2@vss1"))
    assert out["read_with"] == {"tool": "cdexp_job_results",
                                "arguments": {"job_id": "1-1", "where": srv.DRIVE_CHECKSUM_WHERE,
                                              "columns": srv.DRIVE_CHECKSUM_COLUMNS},
                                "why": srv.DRIVE_CHECKSUM_WHY}
    assert out["read_with"]["arguments"]["where"] is not srv.DRIVE_CHECKSUM_WHERE  # a copy
    flag = next(f for f in srv._flags_of(out, None) if f["flag"] == "drive_only_shadow")
    assert flag["read_with"] == out["read_with"] and flag["with_checksum"] == 1


async def test_a_shadow_drive_job_without_checksums_gives_no_read_with(monkeypatch):
    _job(monkeypatch, [DRIVE_ROWS[0], DRIVE_ROWS[2]], "google-drive", ["google-drive"], place=("pc", "2@vss1"))
    _generation(monkeypatch)
    out = await srv._finished(_done("google-drive", volume="2@vss1"))
    assert "read_with" not in out
    assert "read_with" not in next(f for f in srv._flags_of(out, None) if f["flag"] == "drive_only_shadow")


def test_the_drive_read_with_names_columns_cdexp_gives():
    columns = {"user", "folder", "source", "time", "event", "name", "path", "doc_id", "ino", "mft_entry",
               "mft_sequence", "file_now", "size", "modified", "created", "checksum", "shared", "value", "state",
               "where", "line", "note"}  # cdexp's ops.GDRIVE_COLUMNS
    assert set(srv.DRIVE_CHECKSUM_COLUMNS) <= columns and set(srv.DRIVE_CHECKSUM_WHERE) <= columns
    assert srv._drive_read_with(None) == {} and srv._drive_read_with("") == {}


def test_another_read_with_is_not_put_on_the_drive_flag():
    out = {"drive_only_here": srv.DRIVE_ONLY_SHADOW, "shadow_cloud_entries": {"cloud_entries": 1},
           "read_with": {"why": "other"}}
    flag = next(f for f in srv._flags_of(out, None) if f["flag"] == "drive_only_shadow")
    assert "read_with" not in flag


# -- 5: match_hashes' short form ----------------------------------------------------------------------------------------

async def test_match_hashes_gives_each_groups_short_form(call, monkeypatch):
    a = "0123456789ab" + "c" * 48 + "def0"
    _hash_jobs(monkeypatch, {"1": [{"path": "/x", "size": 1, "sha256": a}], "2": [{"path": "/y", "size": 1,
                                                                                    "sha256": a.upper()}]})
    out = await call("cdexp_match_hashes", job_ids=["1-1", "1-2"])
    assert out["groups"][0]["sha256"] == a and out["groups"][0]["sha256_short"] == "0123456789ab…def0"
    assert out["sha256_short_note"] == srv.HASH_SHORT_NOTE
    assert len(srv._hash_short(a)) == 12 + 1 + 4


# -- 6: next_page -------------------------------------------------------------------------------------------------------

ROWS = [{"n": i, "kind": "a" if i % 2 else "b"} for i in range(40)]


async def test_a_where_page_gives_its_next_pages_arguments_and_they_page_on(call, monkeypatch):
    _job(monkeypatch, ROWS, "evtx", ["evtx"])
    _generation(monkeypatch)
    where = {"kind": {"eq": "a"}}
    out = await call("cdexp_job_results", job_id="1-1", where=where, limit=5, columns=["n"], max_cell_chars=100)
    assert out["next_page"] == {"job_id": "1-1", "where": where, "columns": ["n"], "limit": 5, "max_cell_chars": 100,
                                "offset": 5}
    assert out["next_page_note"] == srv.NEXT_PAGE_NOTE
    seen = [r["n"] for r in out["rows"]]
    while "next_page" in out:
        out = await call("cdexp_job_results", **out["next_page"])
        assert "skipped_matches" not in out and "offset_read_as" not in out
        seen += [r["n"] for r in out["rows"]]
    assert seen == [r["n"] for r in ROWS if r["kind"] == "a"]


async def test_a_plain_page_gives_next_page_and_the_last_none(call, monkeypatch):
    _job(monkeypatch, ROWS, "evtx", ["evtx"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", limit=30)
    assert out["next_page"] == {"job_id": "1-1", "limit": 30, "offset": 30}
    last = await call("cdexp_job_results", **out["next_page"])
    assert "next_page" not in last and "next_page_note" not in last and last["next_offset"] is None


async def test_an_offset_read_as_rows_from_gives_that_rows_from_in_next_page(call, monkeypatch):
    _job(monkeypatch, ROWS, "evtx", ["evtx"])
    _generation(monkeypatch)
    plain = await call("cdexp_job_results", job_id="1-1", limit=10)
    where = {"kind": "a"}
    out = await call("cdexp_job_results", job_id="1-1", where=where, offset=plain["next_offset"], limit=5)
    assert out["offset_read_as"] == "rows_from"
    assert out["next_page"] == {"job_id": "1-1", "where": where, "limit": 5, "offset": 5, "rows_from": 10}
    following = await call("cdexp_job_results", **out["next_page"])
    assert [r["n"] for r in following["rows"]] == [21, 23, 25, 27, 29]
    assert "skipped_matches" not in following


async def test_a_capped_scan_past_its_matches_gives_next_rows_from(call, monkeypatch):
    _job(monkeypatch, ROWS, "evtx", ["evtx"])
    _generation(monkeypatch)
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 10)
    monkeypatch.setattr(srv, "RESULT_MAX", 10)
    where = {"kind": "a"}
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert out["next_offset"] is None and out["next_rows_from"] == 10
    assert out["next_page"] == {"job_id": "1-1", "where": where, "rows_from": 10}


def test_next_page_needs_an_offset_or_rows_from():
    assert srv._next_page("1-1", {"where": None, "columns": None}, None, None, 0, srv.RESULT_DEFAULT, None) == {}
    assert srv._next_page("1-1", {}, True, None, 0, srv.RESULT_DEFAULT, None) == {}
    assert srv._next_page("1-1", {}, None, 7, 3, srv.RESULT_DEFAULT, None)["next_page"] == {"job_id": "1-1",
                                                                                           "rows_from": 7}


# -- 7: nonzero-map's live offer needs names ----------------------------------------------------------------------------

async def test_an_index_with_no_names_is_no_index_for_live(monkeypatch):
    _generation(monkeypatch)
    listed: list = []

    async def get(*segments, params=None):
        if segments[-1] == "entry":
            return {"path": "/", "kind": "dir"}, {}
        assert segments[-1] == "ls" and params == {"path": "/", "deleted": True, "limit": 1}
        return listed, {}

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._volume_check("pc", "0", "indexed") is False
    listed.append({"path": "/a", "kind": "file"})
    assert await srv._volume_check("pc", "0", "indexed") is True  # the empty answer was not cached


async def test_a_map_on_an_index_with_no_names_offers_no_live(monkeypatch):
    from test_adopt1113b import MAP_ROWS, MAP_SUMMARY, _live_calls
    for nameless, offered in ((True, 0), (False, 1)):
        srv._has_cache.clear()
        _job(monkeypatch, MAP_ROWS, "nonzero-map", ["nonzero-map", "nonzero-live"], Volume(nameless=nameless),
             summary=MAP_SUMMARY)
        _generation(monkeypatch)
        srv._job_options["1-1"] = {}
        assert len(_live_calls(await srv._finished(_done("nonzero-map")))) == offered


async def test_a_volume_not_indexed_is_still_no_index(monkeypatch):
    _generation(monkeypatch)

    async def get(*segments, params=None):
        raise srv.CdexpApiError(409, "not_indexed", "not indexed")

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._volume_check("pc", "0", "indexed") is False


def test_volume_fixture_answers_the_find():
    assert Volume(files=[HIVE]).answer(("disks", "pc", "volumes", "2", "find"), {"pattern": "NTUSER.DAT"})[0]


async def test_a_where_page_keeps_room_for_its_next_page(call, monkeypatch):
    rows = [{"n": i, "t": "y" * 300} for i in range(400)]
    _job(monkeypatch, rows, "evtx", ["evtx"])
    _generation(monkeypatch)
    where = {"t": {"any": ["y" * 60 + str(i) for i in range(99)] + ["y"]}}
    out = await call("cdexp_job_results", job_id="1-1", where=where, limit=400)
    assert out["stopped"] == "page_budget" and out["next_page"]["where"] == where
    # The page's notes are not budgeted (they overrun by a few hundred bytes); next_page's where (about 7 KB) is.
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET + 2000
