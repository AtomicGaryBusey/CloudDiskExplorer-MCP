"""Fixes from the complete-lists eval runs of 2026-11-04 (server 711d296, cdexp bb1fbde): a mail store not read is
counted, flagged and pointed at search-index (cdexp a3345de's stores_not_read and missing_readers, else its older
per-store note), and cdexp_server_info names the optional readers missing; a lifecycle's names and name_times are cut
only past 8000 characters; a raw search's pace is kept per volume and only from data, not zero fill; search_files
reads the first files before refusing on figures not measured; journal keep_unresolved without under is left aside;
find's noise covers the browsers' caches and Defender's scan store, never evidence; a page cut by the budget says so;
doc-meta by_content has a cost note; search-index is not offered where it failed, nor a shadow copy's sticky-notes
whose files are the live ones'; where's prefix takes a list; search_bytes count_only leaves owners aside; shadow_note
and ls/find's burn_note come whole once; options_read_as leads the started result."""
from __future__ import annotations

from conftest import posix_shell_only

import itertools
import json
import re

import pytest
from conftest import ToolFailed
from test_round22 import _runs
from test_round24 import _search, _sized
from test_round26 import EVIDENCE, Volume, _job
from test_round29 import _files, _selection

import clouddiskexplorer_mcp.server as srv

REAL_PROBE_FILES = srv._probe_files  # conftest stubs it for the older tests


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_burn_seen", "_probed_pace", "_burn_files_cache", "_flag_checked", "_results_read",
                 "_prefetch_pace", "_file_seconds", "_files_run", "_files_probed", "_offers", "_job_offers"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: a mail store not read -----------------------------------------------------------------------------------------

OST = f"/Users/{EVIDENCE}/AppData/Local/Microsoft/Outlook/{EVIDENCE}.ost"
OLD_NOTE = f"{OST}: not read: libpff-python is not installed: pip install libpff-python"
NEW_SUMMARY = {"stores": 1, "messages": 0, "stores_not_read": 1, "missing_readers": ["libpff-python"],
               "notes": ["1 of 1 mail store(s) not read: ...", OLD_NOTE]}
EDB = Volume(files=[srv.SEARCH_DB_DEFAULT])


def _mail(analysis="mail"):
    return {"id": "1-1", "kind": "analysis", "status": "done", "analysis": analysis, "disk": "pc", "volume": "2",
            "result": {"rows": 0}}


@pytest.mark.parametrize("summary", [NEW_SUMMARY, {"notes": [OLD_NOTE, "1 mail store(s), 0 message(s)"]}])
async def test_a_store_not_read_leads_the_job_is_flagged_and_points_at_search_index(call, monkeypatch, summary):
    _job(monkeypatch, [], "mail", ["mail", "search-index"], EDB, summary=summary)
    out = await srv._finished(_mail())
    assert list(out)[:2] == ["stores_not_read", "stores_not_read_note"] and out["stores_not_read"] == 1
    assert ("missing_readers" in out) == ("missing_readers" in summary)
    calls = out["next_calls"]
    assert [c["arguments"] for c in calls] == [{"disk": "pc", "volume": "2", "kind": "search-index",
                                                "options": {"stores": ["mapi15"]}}]
    assert calls[0]["why"].startswith("this mail job did not read 1 mail store(s), an Outlook .pst or .ost")
    assert EVIDENCE not in json.dumps(out)  # the store's path is matched, never echoed
    flags = srv._flag_checked["1-1"]
    assert {"flag": "stores_not_read", "count": 1, **({"missing_readers": ["libpff-python"]}
                                                       if "missing_readers" in summary else {})} in flags
    assert srv.FLAG_NOTES["stores_not_read"].startswith(srv.STORES_NOT_READ_NOTE)


@pytest.mark.parametrize("summary, count, outlook", [
    ({"stores_not_read": 0, "notes": [OLD_NOTE]}, None, False),  # cdexp's own count wins
    ({"notes": ["/Users/a/Mail/Inbox: not read: OSError"]}, 1, False),  # an mbox: no Outlook store
    ({"stores_not_read": 2, "notes": ["2 of 3 ..."]}, 2, False),  # a3345de's count, no Outlook named
    ({"stores_not_read": 1, "missing_readers": ["libpff-python"], "notes": []}, 1, True),
    ({"stores_not_read": 1, "notes": [f"{OST.upper()}: not read: ValueError"]}, 1, True),
    ({"stores_not_read": True, "notes": []}, None, False),
    ({"notes": ["the rest of the file was not read"]}, None, False),
])
def test_stores_not_read_is_cdexps_count_or_its_older_notes(summary, count, outlook):
    got, _, out = srv._stores_unread(summary)
    assert (got, out) == (count, outlook)


def test_missing_readers_are_names_only():
    assert srv._stores_unread({"stores_not_read": 1, "missing_readers": ["libpff-python", "a b", 3]})[1] == [
        "libpff-python"]
    assert srv._stores_unread({"stores_not_read": 1}, {"missing_readers": ["libpff-python"]})[1] == ["libpff-python"]
    assert srv._stores_note("evtx", NEW_SUMMARY) == {}


async def test_the_first_results_page_carries_it_and_no_other(call, monkeypatch):
    rows = [{"store": "/x.dbx", "subject": "s"}] * 3
    _job(monkeypatch, rows, "mail", ["mail"], summary=NEW_SUMMARY)
    first = await call("cdexp_job_results", job_id="1-1", limit=1)
    assert first["stores_not_read"] == 1 and list(first).index("stores_not_read") < list(first).index("rows")
    assert "stores_not_read" not in await call("cdexp_job_results", job_id="1-1", offset=1)


async def test_server_info_names_the_optional_readers_missing(call, monkeypatch):
    readers = [{"module": "pypff", "package": "libpff-python", "extra": "mail", "reads": "Outlook .pst and .ost",
                "installed": False, "without": "the stores are not read"},
               {"module": "yara_x", "package": "yara-x", "extra": "yara", "reads": "YARA", "installed": True},
               {"module": "x", "package": "bad name", "installed": False}]

    async def get(*segments, params=None):
        return {"version": "1", "find_limit": 5000, "ls_limit": 10000, "optional_readers": readers}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_server_info")
    assert out["missing_readers"] == [{"package": "libpff-python", "extra": "mail", "reads": "Outlook .pst and .ost",
                                       "without": "the stores are not read"}]
    readers.clear()
    assert "missing_readers" not in await call("cdexp_server_info")


# -- 2: a lifecycle's names kept whole up to 8000 characters ----------------------------------------------------------

NAMES = [f"/Users/a/{EVIDENCE}/{i:03}/" + "n" * 40 for i in range(60)]
TIMES = [f"2015-03-24T10:{i:02}:00Z" for i in range(60)]


def test_a_lifecycles_names_are_whole_under_max_cell_chars():
    row = {"file": "1-1", "names": json.dumps(NAMES), "name_times": json.dumps(TIMES), "url": "u" * 500}
    (shown,), cut = srv._cut_cells([row], 200)
    assert len(row["names"]) < srv.NAMES_KEEP_CHARS == 8000
    assert shown["names"] == row["names"] and shown["name_times"] == row["name_times"] and cut == 1  # the url only
    many = NAMES * 3
    big = {"names": json.dumps(many), "name_times": json.dumps(TIMES * 3)}
    (shown,), cut = srv._cut_cells([big], 200)
    names, times = json.loads(shown["names"]), json.loads(shown["name_times"])
    assert cut == 1 and 200 < len(shown["names"]) <= 8000 and names[0] == many[0] and names[-1] == many[-1]
    assert len(names) == len(times) and times[-1] == (TIMES * 3)[-1]  # still aligned
    # Past 8000 characters, a larger max_cell_chars is the cap.
    assert srv._cut_cells([big], 100_000)[0][0] == big


# -- 3: a raw search's pace, per volume and from data only -------------------------------------------------------------

@pytest.mark.parametrize("fill, kept", [(b"\0", False), (b"x", True)])
async def test_a_pace_is_kept_for_the_volume_only_from_data(monkeypatch, fill, kept):
    data = fill * (60 << 20) + b"x" * (4 << 20)  # 6% data with zero fill
    _sized(monkeypatch, len(data), data)
    clock = itertools.count(0, 5)  # never runs out, whatever else reads the clock
    monkeypatch.setattr(srv.time, "monotonic", lambda: float(next(clock)))
    await _search(volume="swap")
    assert (("d", "swap") in srv._search_pace) == kept and ("d", "") not in srv._search_pace


async def test_a_pace_of_one_volume_is_not_anothers(monkeypatch):
    _sized(monkeypatch, 16 << 30)

    async def place(_disk):
        return "remote"

    monkeypatch.setattr(srv, "_disk_place", place)
    srv._search_pace[("d", "swap")] = 184.62e6
    text = await srv._search_too_costly("d", "root", 0, 3 << 30, 300)
    assert text and "184.62" not in text and "2.5 MB/s" in text
    assert await srv._search_too_costly("d", "swap", 0, 3 << 30, 300) is None
    srv._search_pace[("d", "root")] = 14.9e6
    assert srv._disk_pace("d") == 14.9e6  # check-image reads the whole image: the slowest


# -- 4: search_files reads the first files before refusing --------------------------------------------------------------

def _readable(monkeypatch, fail=False):
    read = []

    async def post(*segments, body=None):
        if fail:
            raise srv.CdexpApiError(500, "internal", "no")
        read.append(body["ref"])
        return {"ticket": "t"}

    async def chunks(_segments, _ticket, **_):
        yield b"x" * 1_100_000

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_probe_files", REAL_PROBE_FILES)
    return read


async def test_a_refusal_with_nothing_measured_reads_the_first_files(monkeypatch):
    searched = _selection(monkeypatch, [1_100_000] * 500, "remote")
    probed = _readable(monkeypatch)
    out = await _files(max_files=500, max_seconds=300)
    assert probed == list(range(srv.FILES_PROBE_MAX)) and out["files_scanned"] == 500 and len(searched) == 500
    assert srv._files_probed[("d", "1")][0] == srv.FILES_PROBE_MAX


async def test_a_slow_probe_refuses_with_its_own_pace_and_is_kept(monkeypatch):
    _selection(monkeypatch, [1_100_000] * 500, "remote")
    probes = []

    async def slow(disk, volume, rows, seconds):
        probes.append((disk, volume, len(rows), seconds))
        return 8, 8_800_000, 2.9  # about 0.36 s a file

    monkeypatch.setattr(srv, "_probe_files", slow)
    words = (r"At the pace of reading 8 of these files just now \(8800000 bytes in 2\.9 s; the search itself adds a "
             r"little\), it takes about 3 minutes")
    with pytest.raises(srv.ToolError, match=words) as refused:
        await _files(max_files=500, max_seconds=60)
    assert "a typical time" not in str(refused.value) and probes == [("d", "1", 500, 60)]
    with pytest.raises(srv.ToolError, match="this volume's files in an earlier probe here"):
        await _files(max_files=500, max_seconds=60)
    assert len(probes) == 1  # kept: not read again
    assert (await _files(max_files=500, max_seconds=300))["files_scanned"] == 500  # fits at that pace


async def test_a_failed_probe_keeps_the_typical_figures(monkeypatch):
    _selection(monkeypatch, [1_100_000] * 500, "remote")
    _readable(monkeypatch, fail=True)
    with pytest.raises(srv.ToolError, match="1.2 s a file"):
        await _files(max_files=500)
    assert srv._files_probed == {}


# -- 5: journal keep_unresolved without under -------------------------------------------------------------------------

async def test_keep_unresolved_without_under_is_left_aside(call, monkeypatch):
    started = _runs(monkeypatch, 1 << 30, [srv.JOURNAL_FILTERS_FEATURE, srv.JOURNAL_UNDER_FEATURE])
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="journal",
                     options={"keep_unresolved": True, "since": "2015-01-01T00:00:00Z"})
    assert started == [{"since": "2015-01-01T00:00:00Z"}] and out["ignored"] == ["keep_unresolved"]
    assert out["ignored_note"] == srv.KEEP_UNRESOLVED_IGNORED_NOTE
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="journal",
                     options={"keep_unresolved": True, "under": "/Users"})
    assert started[-1] == {"keep_unresolved": True, "under": "/Users"} and "ignored" not in out


# -- 6: noise -----------------------------------------------------------------------------------------------------------

NOISE = ["/Users/John/AppData/Local/Microsoft/Edge/User Data/Default/Cache/Cache_Data/f_000001",
         "/Users/John/AppData/Local/Google/Chrome/User Data/Default/Code Cache/js/abc",
         "/Users/John/AppData/Local/BraveSoftware/Brave-Browser/User Data/Default/GPUCache/data_0",
         "/Users/John/AppData/Local/Microsoft/Windows/INetCache/IE/X/a.htm",
         "/Users/John/AppData/Local/Microsoft/Windows/INetCache/Low/IE/X/a.htm",
         "/Users/John/AppData/Local/Microsoft/Windows/Temporary Internet Files/Content.IE5/X/a.gif",
         "/Users/John/AppData/Local/Microsoft/Windows/Temporary Internet Files/Low/Content.IE5/X/a.gif",
         "/Users/John/AppData/Local/Packages/App_8wekyb3d8bbwe/AC/INetCache/X1/a.gif",
         "/users/john/appdata/local/mozilla/firefox/profiles/p.default/cache2/entries/AB",
         "/.Spotlight-V100/Store-V2/x", "/$Extend/$UsnJrnl"]
# Review of 5c4129e (D3): Defender's Scans/History/Store and CacheManager hold what no source here establishes, and
# INetCache's Content.* folders hold Outlook's and Office's copies of opened files: all evidence.
EVIDENCE_PATHS = ["/ProgramData/Microsoft/Windows Defender/Scans/History/Service/DetectionHistory/02/ABC",
                  "/ProgramData/Microsoft/Windows Defender/Scans/History/Store/0A1B2C3D",
                  "/ProgramData/Microsoft/Windows Defender/Scans/History/CacheManager/x.bin",
                  "/Users/John/AppData/Local/Microsoft/Windows/INetCache/Content.Outlook/QX1/invoice.pdf",
                  "/Users/John/AppData/Local/Microsoft/Windows/INetCache/Content.Word/~WRS0001.tmp",
                  "/Users/John/AppData/Local/Microsoft/Windows/INetCache/Content.MSO/12AB.docx",
                  "/Users/John/AppData/Local/Microsoft/Windows/INetCache/Low/Content.MSO/12AB.docx",
                  "/Users/John/AppData/Local/Microsoft/Windows/Temporary Internet Files/Content.Outlook/Y/b.pdf",
                  "/Users/John/AppData/Local/Packages/App_8wekyb3d8bbwe/AC/INetCache/Content.Outlook/Y/b.pdf",
                  "/Users/John/AppData/Local/Packages/App_8wekyb3d8bbwe/AC/INetCache/Low/Content.MSO/c.doc",
                  "/ProgramData/Microsoft/Windows Defender/Quarantine/Entries/x",
                  "/Users/John/AppData/Local/Microsoft/Windows/WebCache/WebCacheV01.dat",
                  "/Users/John/AppData/Local/Microsoft/Windows/Burn/Burn/a.doc",
                  "/Users/John/AppData/Local/Temp/DAT00001.tmp",
                  "/Users/John/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt",
                  "/Users/John/AppData/Local/Google/Drive/user_default/snapshot.db",
                  "/Users/John/AppData/Local/Google/Chrome/User Data/Default/History",
                  "/Users/John/AppData/Local/Microsoft/Edge/User Data/Default/Cache.txt"]


def test_noise_covers_caches_and_the_scan_store_never_evidence():
    assert all(srv._is_noise(p) for p in NOISE)
    assert not any(srv._is_noise(p) for p in EVIDENCE_PATHS)
    assert set(srv.WINDOWS_CACHE_EXCLUDE) <= set(srv.WINDOWS_NOISE)
    kept, dropped = srv._drop_noise([{"path": p} for p in NOISE + EVIDENCE_PATHS], "exclude")
    assert dropped == len(NOISE) and [r["path"] for r in kept] == EVIDENCE_PATHS


# -- 7: a page cut by the page budget says so ---------------------------------------------------------------------------

async def test_a_page_cut_by_the_budget_says_so(call, monkeypatch):
    rows = [{"n": i, "text": "t" * 2000} for i in range(60)]
    _job(monkeypatch, rows, "jumplists", ["jumplists"])
    out = await call("cdexp_job_results", job_id="1-1", columns=["n", "text"], limit=60)
    shown = len(out["rows"])
    assert shown < 60 and out["stopped"] == "page_budget" and out["next_offset"] == shown
    assert out["stopped_note"] == srv.PAGE_BUDGET_STOP_NOTE.format(shown=shown, asked=60)
    out = await call("cdexp_job_results", job_id="1-1", columns=["n", "text"], limit=5)
    assert len(out["rows"]) == 5 and "stopped" not in out


@pytest.mark.parametrize("rows_as", ["objects", "table"])
async def test_the_last_rows_of_a_result_take_next_pages_room(call, monkeypatch, rows_as):
    # Round r1226, item 8: a page that reaches the result's end has no next_page to keep room for.
    async def ask(count, size, limit):
        _job(monkeypatch, [{"n": i, "text": "t" * size} for i in range(count)], "jumplists", ["jumplists"])
        out = await call("cdexp_job_results", job_id="1-1", columns=["n", "text"], limit=limit, rows_as=rows_as)
        assert srv._sent_bytes(out) <= srv.PAGE_BUDGET
        return out, len(out["rows"])

    size = 3500
    while "stopped" in (await ask(12, size, 12))[0]:
        size -= 20  # to the longest that all fit
    assert (await ask(12, size, 12))[1] == 12
    out, shown = await ask(13, size, 12)  # the same rows with one after them: next_page needs its room
    assert shown < 12 and out["next_page"]["offset"] == out["next_offset"] == shown and out["stopped"] == "page_budget"
    out, shown = await ask(12, size + 20, 12)
    assert shown < 12 and out["stopped"] == "page_budget"
    _job(monkeypatch, [{"n": i % 12, "text": "t" * (size - 20)} for i in range(24)], "jumplists", ["jumplists"])
    last = await call("cdexp_job_results", job_id="1-1", columns=["n", "text"], limit=12, offset=12, rows_as=rows_as)
    assert len(last["rows"]) == 12 and "stopped" not in last  # the end by the row's place, not by how many are asked for


async def test_a_page_with_more_after_it_keeps_next_pages_room(call, monkeypatch):
    # That room is given away only where the rows reach the end and all fit: else rows would be placed to be taken back again.
    budgets, real = [], srv._fit

    def fit(entries, budget=srv.PAGE_BUDGET, rows=False):
        if rows:
            budgets.append(budget)
        return real(entries, budget, rows=rows)

    monkeypatch.setattr(srv, "_fit", fit)
    _job(monkeypatch, [{"n": i, "text": "t" * 200} for i in range(400)], "jumplists", ["jumplists"])
    kept = srv.PAGE_BUDGET - srv.NEXT_PAGE_ROOM
    await call("cdexp_job_results", job_id="1-1", columns=["n", "text"], offset=250, limit=150)  # the last page
    assert max(budgets) >= kept
    for more in ({}, {"offset": 200, "limit": 199}, {"where": {"text": "t"}}, {"offset": 200, "limit": 199, "where": {"text": "t"}}):
        budgets.clear()
        out = await call("cdexp_job_results", job_id="1-1", columns=["n", "text"], **{"limit": 150, **more})
        assert out["next_page"] and budgets and max(budgets) < kept, more
    for more in ({"offset": 100, "limit": 300}, {"limit": 400}):  # to the end, but too many
        budgets.clear()
        out = await call("cdexp_job_results", job_id="1-1", columns=["n", "text"], **more)
        assert out["next_page"] and out["stopped"] == "page_budget" and budgets[-1] < kept
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 150)
    monkeypatch.setattr(srv, "RESULT_MAX", 150)  # every match read so far is here, and there are more rows to read
    budgets.clear()
    out = await call("cdexp_job_results", job_id="1-1", columns=["n", "text"], where={"text": "t"}, limit=150)
    assert out["next_rows_from"] == 150 and len(out["rows"]) == 150 and max(budgets) < kept


async def test_one_long_row_never_takes_the_page_past_the_budget(call, monkeypatch):
    for size in range(38000, 40100, 100):
        for rest in ([], [{"n": 1, "text": "t"}]):
            _job(monkeypatch, [{"n": 0, "text": "t" * size}, *rest], "jumplists", ["jumplists"])
            out = await call("cdexp_job_results", job_id="1-1", columns=["n", "text"], limit=9)
            assert srv._sent_bytes(out) <= srv.PAGE_BUDGET, (size, len(rest))


async def test_a_table_takes_the_last_rows_by_its_own_size(call, monkeypatch):
    # As objects these rows are far over a page; as a table they fit it only with next_page's room.
    name = "a_column_with_a_long_name_" * 2

    async def ask(count):
        _job(monkeypatch, [{name: i, "text": "t" * 60} for i in range(count)], "jumplists", ["jumplists"])
        return await call("cdexp_job_results", job_id="1-1", columns=[name, "text"], limit=count, rows_as="table")

    budgets, real = [], srv._table_fit
    monkeypatch.setattr(srv, "_table_fit", lambda rows, budget: budgets.append(budget) or real(rows, budget))
    count = 600
    while "stopped" in (out := await ask(count)):
        count -= 1
        budgets.clear()
    assert len(out["rows"]) == count and sum(srv._size(dict(zip(out["table_columns"], r))) for r in out["rows"]) > srv.PAGE_BUDGET
    assert budgets[-1] >= srv.PAGE_BUDGET - srv.NEXT_PAGE_ROOM


# -- 8: doc-meta by_content's cost ----------------------------------------------------------------------------------------

async def test_doc_meta_by_content_has_a_cost_note():
    note = await srv._cost_note("d", "1@vss1", "doc-meta", {"path": ["/Users"], "by_content": True})
    assert note == srv.DOC_META_BY_CONTENT_COST_NOTE and "$R" in note
    assert await srv._cost_note("d", "1@vss1", "doc-meta", {"path": ["/Users"]}) is None


# -- 9: offers not worth making -----------------------------------------------------------------------------------------

def _place(monkeypatch, jobs=(), sticky=None, runs=()):
    sticky = sticky or {}

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return list(jobs), {}
        if segments[-1] == "find":
            if segments[3] not in sticky:
                raise srv.CdexpApiError(500, "internal", "no")
            return sticky[segments[3]], {}
        raise AssertionError(segments)

    async def runs_known():
        return list(runs)

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_runs_known", runs_known)


SNT = "/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"
LIVE = [{"path": SNT, "kind": "file", "size": 20480, "mtime": "2015-03-25T10:00:00Z"}]
SI = {"disk": "pc", "volume": "1@vss1", "kind": "search-index", "options": {"stores": ["mapi15"]}}
STICKY = {"disk": "pc", "volume": "1@vss1", "kind": "sticky-notes"}
RAN = [("1-3", "pc", "1", "sticky-notes", {}, "done")]


@pytest.mark.parametrize("jobs, worth", [
    ([{"kind": "analysis", "status": "error", "analysis": "search-index", "disk": "pc", "volume": "1@vss1"}], False),
    ([{"kind": "analysis", "status": "error", "analysis": "search-index", "disk": "pc", "volume": "1"}], True),
    ([{"kind": "analysis", "status": "done", "analysis": "search-index", "disk": "pc", "volume": "1@vss1"}], True),
    ([{"kind": "analysis", "status": "error", "analysis": "mail", "disk": "pc", "volume": "1@vss1"}], True),
])
async def test_search_index_is_not_offered_where_it_failed(monkeypatch, jobs, worth):
    jobs = [{**j, "id": 4} for j in jobs]
    _place(monkeypatch, jobs)

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "generation", generation)
    srv._runs["1-4"] = (jobs[0]["disk"], jobs[0]["volume"], jobs[0]["analysis"], {})  # started here, without path
    assert await srv._not_worth_offering(SI) is not worth


@pytest.mark.parametrize("copy, runs, worth", [
    (LIVE, RAN, False),  # the same file: nothing more to read
    ([{**LIVE[0], "size": 16384}], RAN, True),
    ([{**LIVE[0], "mtime": "2015-03-20T10:00:00Z"}], RAN, True),
    ([], RAN, True),  # the copy has none where the live one has
    (LIVE, [], True),  # the live volume's sticky-notes has not run
    (LIVE, [("1-3", "pc", "1", "sticky-notes", {}, "error")], True),
    (None, RAN, False),  # not known: no offer
])
async def test_a_shadow_copys_sticky_notes_only_where_its_file_differs(monkeypatch, copy, runs, worth):
    _place(monkeypatch, sticky={"1": LIVE, **({"1@vss1": copy} if copy is not None else {})}, runs=runs)
    assert await srv._not_worth_offering(STICKY) is not worth
    assert await srv._not_worth_offering({**STICKY, "volume": "1"}) is False  # the live volume: as before


async def test_such_offers_stay_out_of_offered_not_run(monkeypatch):
    _place(monkeypatch, sticky={"1": LIVE, "1@vss1": LIVE}, runs=RAN)

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "generation", generation)
    srv._offers[("1", srv._offer_key(STICKY))] = {**STICKY, "why": "w"}
    assert await srv._offered_not_run() == []
    _place(monkeypatch, sticky={"1": LIVE, "1@vss1": [{**LIVE[0], "size": 1}]}, runs=RAN)
    assert [o["volume"] for o in await srv._offered_not_run()] == ["1@vss1"]


async def test_next_calls_leave_out_such_an_offer(monkeypatch):
    rows = [{"path": f"{SNT}", "kind": "file"}]
    volume = Volume(files=[SNT], volumes=("1", "1@vss1"))
    _job(monkeypatch, rows, "lnk", ["sticky-notes"], volume, place=("pc", "1@vss1"))

    async def worth(arguments):
        return arguments.get("volume") == "1@vss1"

    out = await srv._next_calls(rows, "pc", "1@vss1")
    assert [c["arguments"]["kind"] for c in out.get("next_calls", [])] == ["sticky-notes"]
    monkeypatch.setattr(srv, "_not_worth_offering", worth)
    assert "next_calls" not in await srv._next_calls(rows, "pc", "1@vss1")


# -- 10: where prefix takes a list ------------------------------------------------------------------------------------

def test_prefix_takes_a_list_any_may_match():
    tests = srv._where_tests({"path": {"prefix": ["/Windows/", "/Program Files/"]}})
    assert srv._passes("/program files/x.exe", tests["path"]) and srv._passes("/windows/a", tests["path"])
    assert not srv._passes("/users/a", tests["path"])
    assert srv._passes("/Windows/a", srv._where_tests({"path": {"prefix": "/windows/"}})["path"])
    with pytest.raises(srv.ToolError, match="where path: `prefix` takes texts of 1 to 1024 characters"):
        srv._where_tests({"path": {"prefix": ["/a", 3]}})
    with pytest.raises(srv.ToolError, match=r"`prefix` needs 1 to 100 values \(given 0 values\)"):
        srv._where_tests({"path": {"prefix": []}})


# -- 11: search_bytes count_only with owners is not refused --------------------------------------------------------------

async def test_a_count_stands_where_its_owners_cannot_be_named(monkeypatch):
    _sized(monkeypatch, 64)
    out = await _search(count_only=True, owners="1", volume="0")
    assert out["count"] == 1 and out["ignored"] == ["owners"] and out["ignored_note"] == srv.SEARCH_COUNT_IGNORED_NOTE
    assert "owners must be the volume searched" in out["owners_error"] and "first_matches" not in out
    assert "ignored" not in await _search(count_only=True, volume="0")


# -- 12: shadow_note and ls/find's burn_note whole once ------------------------------------------------------------------

RECYCLED = [{"original_path": "/x", "contents_kind": f"file {srv.SHADOW_MARK} 1@vss1:/x"}]
BURN_ROWS = [{"path": f"/Users/a/AppData/Local/Microsoft/Windows/Burn/Burn/{EVIDENCE}.doc"}]


def test_shadow_note_is_whole_once_per_job():
    assert srv._shadow_note(RECYCLED, "1-1") == {"shadow_note": srv.SHADOW_NOTE}
    assert srv._shadow_note(RECYCLED, "1-1") == {"shadow_note": srv.SHADOW_NOTE_AGAIN}
    assert srv._shadow_note(RECYCLED, "1-2") == {"shadow_note": srv.SHADOW_NOTE}
    assert srv._shadow_note(RECYCLED) == srv._shadow_note(RECYCLED) == {"shadow_note": srv.SHADOW_NOTE}
    assert srv._shadow_note([{"contents_kind": "on the volume"}], "1-3") == {}


async def test_shadow_note_is_left_off_later_pages(call, monkeypatch):
    _job(monkeypatch, RECYCLED * 3, "recycle-bin", ["recycle-bin"])
    assert (await call("cdexp_job_results", job_id="1-1", limit=1))["shadow_note"] == srv.SHADOW_NOTE
    assert "shadow_note" not in await call("cdexp_job_results", job_id="1-1", offset=1)


async def test_ls_and_find_give_burn_note_whole_once_per_volume(monkeypatch):
    async def get(*segments, params=None):
        raise srv.CdexpApiError(500, "internal", "no")

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._burn_note_at(BURN_ROWS, "pc", "2") == {"burn_note": srv.BURN_NOTE}
    assert await srv._burn_note_at(BURN_ROWS, "pc", "2") == {"burn_note": srv.BURN_NOTE_AGAIN}
    assert await srv._burn_note_at(BURN_ROWS, "pc", "3") == {"burn_note": srv.BURN_NOTE}
    assert all("for this job or volume" in n for n in srv.BURN_NOTES_AGAIN)


# -- 13: options_read_as leads the started result -----------------------------------------------------------------------

async def test_options_read_as_comes_first(call, monkeypatch):
    _runs(monkeypatch, 1 << 30, ["evtx"])
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="evtx", options={"event_ids": [4624]})
    assert list(out)[:3] == ["_untrusted", "options_read_as", "options_read_as_note"]
    assert any(re.search("event_ids was read as ids", n) for n in out["options_read_as"])


# -- 14: text-logs continuation rows whose time columns are left out --------------------------------------------------

LOG_ROWS = [{"file": "/var/log/apache2/error.log", "line": 195, "time": "2019-10-05T09:41:58Z", "time_from": "line",
             "kind": "apache-error", "message": "m"},
            {"file": "/var/log/apache2/error.log", "line": 196, "time": "2019-10-05T09:41:58Z",
             "time_from": "previous line", "kind": "continuation", "message": EVIDENCE},
            {"file": "/var/log/apache2/error.log", "line": 197, "time": "2019-10-05T09:41:58Z",
             "time_from": "previous line", "kind": "continuation", "message": EVIDENCE}]


@pytest.mark.parametrize("columns, count", [
    (["line", "message"], 2), (["line", "time", "kind"], None), (["line", "time", "time_from"], None),
    (["line", "time", "time_from", "kind"], None), (None, None)])
async def test_continuation_rows_say_their_time_is_the_previous_lines(call, monkeypatch, columns, count):
    _job(monkeypatch, LOG_ROWS, "text-logs", ["text-logs"])
    out = await call("cdexp_job_results", job_id="1-1", **({"columns": columns} if columns else {}))
    assert out.get("continued_left_out") == count
    assert ("continued_left_out_note" in out) == bool(count)
    _job(monkeypatch, LOG_ROWS[:1], "text-logs", ["text-logs"])
    assert "continued_left_out" not in await call("cdexp_job_results", job_id="1-1", columns=["line"])
    _job(monkeypatch, LOG_ROWS, "journal", ["journal"])
    assert "continued_left_out" not in await call("cdexp_job_results", job_id="1-1", columns=["line"])
    one = [{**LOG_ROWS[1], "kind": "error"}, {**LOG_ROWS[2], "time_from": "line"}]  # either mark alone counts
    _job(monkeypatch, one, "text-logs", ["text-logs"])
    assert (await call("cdexp_job_results", job_id="1-1", columns=["line"]))["continued_left_out"] == 2


def test_the_harness_refuses_a_cdexp_without_its_optional_readers(tmp_path):
    import pathlib, subprocess
    root = pathlib.Path(__file__).parent.parent
    fake = tmp_path / "cdexp"
    fake.write_text("#!/usr/bin/python3\nimport sys; sys.exit(3)\n", newline="\n")  # fails at once past the check
    fake.chmod(0o755)
    posix_shell_only()
    run = subprocess.run(["sh", str(root / "evals/realworld/run.sh"), str(tmp_path / "out")], capture_output=True,
                         text=True, env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "CDEXP_MCP_CDEXP": str(fake),
                                         "CASES": "hacking-case"})
    assert run.returncode == 2 and "lacks an optional reader" in run.stderr
    assert (tmp_path / "out" / "cases.tsv").read_text() == "case1\thacking-case\n"
    assert not (tmp_path / "out" / "case1").exists()
