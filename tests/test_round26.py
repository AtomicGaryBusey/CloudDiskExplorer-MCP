"""Fixes from eval round 26: next_calls offered only where they fit the volume (evtx on Vista and later, search-index
where Outlook stores and Windows.edb are), never the job's own kind again, google-drive on a shadow copy when the
databases are gone; search-index and sticky-notes from more rows; notes never cut; a capped search_files selection
refused; the ext-deleted time range pointed at; where on keys inside JSON cells and ISO bounds on epoch columns;
burn_note once per job; kinds sqlite, shellbags device and exif gps_edit_signs."""
from __future__ import annotations

import json
import re

import pytest
from conftest import ToolFailed, _indexed

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(srv, "_saved_sources", None)
    monkeypatch.setattr(srv, "_cost_tokens", {})
    monkeypatch.setattr(srv, "_search_pace", {})
    monkeypatch.setattr(srv, "_job_options", {})
    monkeypatch.setattr(srv, "_has_cache", {})
    monkeypatch.setattr(srv, "_burn_noted", {})


def _features(monkeypatch, features: list[str]) -> None:
    async def feats():
        return features

    monkeypatch.setattr(srv, "_features", feats)


EVIDENCE = "secretword"  # a word from the rows' own text that must never reach next_calls


class Volume:
    """What the volume's index holds, as the entry and find routes answer, and which of them were asked."""

    def __init__(self, entries=(), files=(), volumes=("2",), unindexed=(), broken=False, nameless=False):
        self.entries, self.files, self.volumes = set(entries), list(files), list(volumes)
        self.nameless = nameless
        self.unindexed, self.broken = set(unindexed), broken
        self.asked: list[tuple] = []

    def answer(self, segments, params):
        if segments[:1] == ("disks",) and len(segments) == 2:
            return {"volumes": [{"label": v, "size": 1 << 20} for v in self.volumes]}, {}
        label = segments[3]
        self.asked.append((segments[-1], label, (params or {}).get("path") or (params or {}).get("pattern")))
        if self.broken:
            raise srv.CdexpApiError(500, "internal", "no")
        if label in self.unindexed:
            raise srv.CdexpApiError(409, "not_indexed", "not indexed")
        if segments[-1] == "ls":  # round r1113, item 7: the root of an index with names lists one
            return ([] if self.nameless else [{"path": "/a", "kind": "file"}]), {}
        if segments[-1] == "entry":  # only the shadow copies' index check reads it
            if params["path"] == "/":
                return {"path": params["path"], "kind": "dir"}, {}
            raise srv.CdexpApiError(404, "not_found", "no such entry")
        pattern = re.compile(srv._name_pattern(params["pattern"]).pattern + r"\Z", re.IGNORECASE)
        listed = [(p, "file") for p in self.files] + [(p, "file" if p.casefold().endswith(".edb") else "dir")
                                                       for p in self.entries]
        return [{"path": p, "kind": k, "name": p.rsplit("/", 1)[-1]} for p, k in listed
                if pattern.match(p.rsplit("/", 1)[-1])], {}


def _job(monkeypatch, rows: list[dict], analysis: str, features: list[str], volume: Volume | None = None,
         place: tuple[str, str] = ("pc", "2"), summary: dict | None = None):
    """A finished job on disk place[0], volume place[1], whose result holds rows; the volume's index is `volume`."""
    volume = volume or Volume()

    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [{"id": 1, "kind": "analysis", "analysis": analysis, "disk": place[0], "volume": place[1]}], {}
        if segments[0] == "disks":
            return volume.answer(segments, params)
        at, limit = int(params["offset"]), int(params["limit"])
        return {"analysis": analysis, "total": len(rows), "offset": at,
                "columns": [{"key": k, "label": k} for k in (list(rows[0]) if rows else [])],
                "rows": rows[at:at + limit], "summary": summary or {"notes": ["a note"]}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, features)
    return volume


def _kinds(out: dict) -> list[str]:
    return [c["arguments"].get("kind", c["tool"]) for c in out.get("next_calls", [])]


def _done(analysis: str, disk: str = "pc", volume: str = "2") -> dict:
    return {"id": "1-1", "kind": "analysis", "status": "done", "analysis": analysis, "disk": disk, "volume": volume,
            "result": {"rows": 1}}


BURN = "/Users/a/AppData/Local/Microsoft/Windows/Burn/Burn/" + EVIDENCE + ".jpg"


# -- 1a: evtx with providers cdrom only on Vista and later ------------------------------------------------------------

@pytest.mark.parametrize("row", [{"path": BURN}, {"target_path": "D:\\" + EVIDENCE, "drive_type": "CD-ROM"}])
@pytest.mark.parametrize("vista", [True, False])
async def test_the_cdrom_call_is_offered_only_where_the_evtx_logs_are(call, monkeypatch, row, vista):
    volume = _job(monkeypatch, [row], "lnk", ["evtx"], Volume(entries=[srv.VISTA_LOGS] if vista else []))
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["burn_note"]  # the note stays either way
    assert _kinds(out) == (["evtx"] if vista else [])
    assert ("find", "2", "Logs") in volume.asked
    asked = len(volume.asked)
    assert _kinds(await srv._finished(_done("lnk"))) == (["evtx"] if vista else [])
    assert len(volume.asked) == asked  # cached: one lookup per volume


async def test_an_unanswered_check_offers_nothing_and_is_asked_again(call, monkeypatch):
    volume = _job(monkeypatch, [{"path": BURN}], "journal", ["evtx"], Volume(entries=[srv.VISTA_LOGS], broken=True))
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")
    volume.broken = False
    assert _kinds(await call("cdexp_job_results", job_id="1-1")) == ["evtx"]  # the error was not cached


def test_the_evtx_folder_is_cdexps_default():
    assert srv.VISTA_LOGS == "/Windows/System32/winevt/Logs"
    assert srv.SEARCH_DB_DEFAULT == "/ProgramData/Microsoft/Search/Data/Applications/Windows/Windows.edb"


# -- 1b and 2: search-index only where Outlook stores and Windows.edb are ---------------------------------------------

def _mail(store: str, **row) -> dict:
    return {"store": store, "folder": "Inbox", "orphan": False, "subject": EVIDENCE, "body": None,
            "body_preview": "hello", "note": None, **row}


OST = "/Users/a/AppData/Local/Microsoft/Outlook/a@b.ost"
DBX = "/Documents and Settings/a/Local Settings/Application Data/Identities/{1}/Microsoft/Outlook Express/Inbox.dbx"


@pytest.mark.parametrize("rows, files, edb, wanted, why", [
    # Outlook Express orphans on Windows XP: no Outlook store, no index.
    ([_mail(DBX, orphan=True, body_preview=None)], [DBX], False, False, None),
    ([_mail(DBX, orphan=True, body_preview=None)], [DBX], True, False, None),  # Windows.edb, but no Outlook store
    # Review of aa01d02: an Outlook Express orphan is no message the index holds, whatever else the volume has.
    ([_mail(DBX, orphan=True, body_preview=None)], [DBX, OST], True, False, None),
    ([_mail(DBX, orphan=True, body_preview=None), _mail(OST, orphan=True, body_preview=None)], [], True, True,
     "recovered"),
    ([_mail(OST)], [], True, True, "outlook"),  # the page's own store: no find needed
    ([_mail(OST)], [OST], False, False, None),  # no Windows.edb
    ([_mail(OST, orphan=True, body_preview=None)], [OST], False, False, None),  # recovered, but no Windows.edb
    ([_mail(OST, folder="(unused space)", body_preview=None), _mail(OST, orphan=True, body_preview="")], [OST], True,
     True, "recovered"),
])
async def test_search_index_is_offered_where_outlook_and_the_index_are(call, monkeypatch, rows, files, edb, wanted,
                                                                       why):
    volume = _job(monkeypatch, rows, "mail", ["search-index"],
                  Volume(entries=[srv.SEARCH_DB_DEFAULT] if edb else [], files=files))
    for out in (await call("cdexp_job_results", job_id="1-1"), await srv._finished(_done("mail"))):
        assert _kinds(out) == (["search-index"] if wanted else [])
        if wanted:
            made = out["next_calls"][0]
            assert made["arguments"] == {"disk": "pc", "volume": "2", "kind": "search-index",
                                         "options": {"stores": ["mapi15"]}}
            recovered = srv._recovered_without_text(rows)
            assert made["why"] == (srv.NEXT_WHY["search-index-recovered"].format(n=recovered) if why == "recovered"
                                   else srv.NEXT_WHY["search-index"])
            assert EVIDENCE not in json.dumps(out["next_calls"])
    if why == "outlook":
        assert not [a for a in volume.asked if a[2] in ("*.pst", "*.ost")]  # the page's own store
    if why == "recovered":
        assert out["next_calls"][0]["why"].startswith(f"{srv._recovered_without_text(rows)} message(s) recovered")


@pytest.mark.parametrize("path, wanted", [
    ("/ProgramData/Microsoft/Search/Data/Applications/Windows/Windows.edb", True),
    ("C:\\ProgramData\\Microsoft\\Search\\Data\\Applications\\Windows\\GatherLogs\\SystemIndex\\a.gthr", True),
    ("/ProgramData/Microsoft/Search", True),
    ("/ProgramData/Microsoft/Searches/x", False),
])
async def test_rows_naming_windows_searchs_folder_give_search_index(call, monkeypatch, path, wanted):
    volume = Volume(entries=[srv.SEARCH_DB_DEFAULT], files=[OST])
    _job(monkeypatch, [{"path": path, "reasons": ["CLOSE"]}], "journal", ["search-index"], volume)
    out = await call("cdexp_job_results", job_id="1-1")
    assert _kinds(out) == (["search-index"] if wanted else [])
    if wanted:
        assert out["next_calls"][0]["why"] == srv.NEXT_WHY["search-index-path"]
    volume.files = []
    srv._has_cache.clear()
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")  # no Outlook store: no call


# -- 1c: never the job's own kind on its own volume; google-drive on a shadow copy ------------------------------------

GDRIVE = "/Users/a/AppData/Local/Google/Drive/user_default/sync_log.log"
GONE = {"notes": [f"/Users/a/AppData/Local/Google/Drive/user_default: deleted, read where their data still is: "
                  f"snapshot.db, sync_config.db", "x " + EVIDENCE]}
WRITTEN_OVER = {"notes": ["/Users/a/AppData/Local/Google/Drive/user_default: snapshot.db does not begin with SQLite's "
                          "header (written over?): only its -wal is read"]}


async def test_a_job_never_offers_its_own_kind_on_its_own_volume(call, monkeypatch):
    rows = [{"path": GDRIVE, "folder": "/Users/a/AppData/Local/Google/Drive/user_default", "event": "x"}]
    _job(monkeypatch, rows, "google-drive", ["google-drive", "evtx"])
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")
    assert "next_calls" not in await srv._finished(_done("google-drive"))
    _job(monkeypatch, rows, "journal", ["google-drive"])  # another kind's rows still give it
    assert _kinds(await call("cdexp_job_results", job_id="1-1")) == ["google-drive"]


@pytest.mark.parametrize("summary", [GONE, WRITTEN_OVER])
async def test_google_drive_with_its_databases_gone_points_at_the_shadow_copies(call, monkeypatch, summary):
    volume = Volume(volumes=["1", "2", "2@vss10", "2@vss2", "2@vss1", "2@vss3", "1@vss1", "2@vssx", "12@vss1"],
                    unindexed=["2@vss2"])
    _job(monkeypatch, [{"event": EVIDENCE}], "google-drive", ["google-drive"], volume, summary=summary)
    for out in (await call("cdexp_job_results", job_id="1-1"), await srv._finished(_done("google-drive"))):
        made = [(c["tool"], c["arguments"]) for c in out["next_calls"]]
        assert made == [
            ("cdexp_run_analysis", {"disk": "pc", "volume": "2@vss1", "kind": "google-drive"}),
            ("cdexp_index_volume", {"disk": "pc", "volume": "2@vss2"}),  # not indexed: indexed first
            ("cdexp_run_analysis", {"disk": "pc", "volume": "2@vss2", "kind": "google-drive"}),
            ("cdexp_run_analysis", {"disk": "pc", "volume": "2@vss3", "kind": "google-drive"}),
        ]  # oldest first, at most SHADOW_CALLS_MAX copies, only this volume's
        assert out["next_calls"][0]["why"] == srv.NEXT_WHY["google-drive-shadow"]
        assert out["next_calls"][1]["why"] == srv.NEXT_WHY["index-shadow"]
        assert EVIDENCE not in json.dumps(out["next_calls"])


@pytest.mark.parametrize("summary, volumes, features", [
    ({"notes": ["2 Google Drive account folder(s), 9 row(s)"]}, ["2", "2@vss1"], ["google-drive"]),
    (GONE, ["2"], ["google-drive"]),
    (GONE, ["2", "2@vss1"], []),
    (None, ["2", "2@vss1"], ["google-drive"]),
])
async def test_no_shadow_call_without_the_signal_a_copy_and_the_feature(call, monkeypatch, summary, volumes, features):
    _job(monkeypatch, [{"event": "x"}], "google-drive", features, Volume(volumes=volumes),
         summary=summary or {"notes": []})
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")


async def test_a_shadow_jobs_own_volume_gets_no_copy_of_a_copy(call, monkeypatch):
    _job(monkeypatch, [{"event": "x"}], "google-drive", ["google-drive"],
         Volume(volumes=["2", "2@vss1"]), place=("pc", "2@vss1"), summary=GONE)
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")


# -- 3: sticky-notes from rows naming StikyNot.exe ---------------------------------------------------------------------

STICKY = "/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"


@pytest.mark.parametrize("analysis, row", [
    ("jumplists", {"jumplist": "/x.customDestinations-ms", "application": "Sticky Notes",
                   "target_path": "C:\\Windows\\System32\\StikyNot.exe"}),
    ("prefetch", {"executable": "STIKYNOT.EXE", "path": "/Windows/Prefetch/STIKYNOT.EXE-1A2B3C4D.pf"}),
    ("execution", {"source": "userassist", "name": "{F38BF404-1D43-42F2-9305-67DE0B28FC23}\\StikyNot.exe"}),
])
@pytest.mark.parametrize("files, wanted", [
    ([STICKY], True), (["/Windows.old" + STICKY], False), ([], False)])
async def test_a_program_run_naming_sticky_notes_gives_the_call(call, monkeypatch, analysis, row, files, wanted):
    _job(monkeypatch, [row], analysis, ["sticky-notes"], Volume(files=files))
    out = await call("cdexp_job_results", job_id="1-1")
    assert _kinds(out) == (["sticky-notes"] if wanted else [])
    if wanted:
        # Round 30: the why adds how many StickyNotes.snt files the volume's check found (tests/test_round30.py).
        assert out["next_calls"][0] == {"tool": "cdexp_run_analysis",
                                        "why": srv.NEXT_WHY["sticky-notes-run"]
                                        + ". This volume holds 1 such file(s) where it reads them",
                                        "arguments": {"disk": "pc", "volume": "2", "kind": "sticky-notes"}}
    _job(monkeypatch, [row], analysis, [], Volume(files=files))
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")


async def test_other_kinds_naming_sticky_notes_give_no_call(call, monkeypatch):
    _job(monkeypatch, [{"path": "/Windows/System32/StikyNot.exe"}], "journal", ["sticky-notes"], Volume(files=[STICKY]))
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")
    _job(monkeypatch, [{"target_path": "C:\\Windows\\System32\\notepad.exe"}], "jumplists", ["sticky-notes"],
         Volume(files=[STICKY]))
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")


# -- 4: notes are never cut by max_cell_chars -------------------------------------------------------------------------

async def test_max_cell_chars_never_cuts_a_note(call, monkeypatch):
    note = "an older copy of one in the index: " + "x" * 300
    rows = [{"subject": "s" * 300, "note": note, "store_note": note, "notes": note, "footnote": "z" * 300}]
    _job(monkeypatch, rows, "mail", [])
    out = await call("cdexp_job_results", job_id="1-1", max_cell_chars=150)
    row = out["rows"][0]
    assert row["note"] == row["store_note"] == row["notes"] == note
    assert row["subject"].endswith(srv.CELL_CUT_MARK) and row["footnote"].endswith(srv.CELL_CUT_MARK)
    assert out["cells_cut"] == 2


# -- 5: cdexp_search_files refuses a capped selection -----------------------------------------------------------------

@pytest.mark.parametrize("truncated", ["1", "0"])
async def test_search_files_refuses_a_selection_cdexp_capped(call, monkeypatch, truncated):
    real_get = srv.client.get
    read: list = []

    async def get(*segments, params=None):
        if segments[-1] == "find":
            return [{"path": f"/a/{i}.txt", "kind": "file", "size": 1} for i in range(3)], \
                {"X-Cdexp-Truncated": truncated}
        return await real_get(*segments, params=params)

    async def search_stream(*args, **kwargs):
        read.append(args)
        return 1, True, None, [], {"utf16": False}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_search_stream", search_stream)
    if truncated == "1":
        with pytest.raises(ToolFailed) as refused:
            await call("cdexp_search_files", disk="meta", volume="0", pattern="x")
        assert srv.SEARCH_FILES_CAPPED in str(refused.value) and not read
        for words in ("5000", "under", "name", "exclude", "count_only", "max_seconds"):
            assert words in srv.SEARCH_FILES_CAPPED
    else:
        out = await call("cdexp_search_files", disk="meta", volume="0", pattern="x")
        assert out["files_scanned"] == 3 and len(read) == 3 and not out["incomplete"]


# -- 6: an unfiltered ext-deleted points at after and before ----------------------------------------------------------

@pytest.mark.parametrize("options, rows, size, features, noted", [
    ({"hash": False}, 2001, 1 << 20, ["ext-deleted-times"], True),
    ({}, 10, 5 << 30, ["ext-deleted-times"], True),
    ({}, 2000, 1 << 30, ["ext-deleted-times"], False),
    ({"after": "2016-10-05T11:00:00Z"}, 5000, 5 << 30, ["ext-deleted-times"], False),
    ({"before": "2016-10-06"}, 5000, 5 << 30, ["ext-deleted-times"], False),
    ({}, 5000, 5 << 30, [], False),
    (None, 5000, 5 << 30, ["ext-deleted-times"], False),  # a job this server did not start: its options unknown
])
async def test_an_unfiltered_ext_deleted_points_at_its_time_range(call, monkeypatch, options, rows, size, features,
                                                                    noted):
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [{"id": 1, "kind": "analysis", "analysis": "ext-deleted", "disk": "ext", "volume": "0"}], {}
        if segments == ("disks", "ext"):
            return {"volumes": [{"label": "0", "size": size}]}, {}
        return {"analysis": "ext-deleted", "total": rows, "offset": 0, "columns": [{"key": "inode"}],
                "rows": [{"inode": i} for i in range(min(rows, 5))], "summary": {"notes": []}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, features + ["ext-deleted"])
    if options is not None:
        srv._job_options["1-1"] = options
    finished = await srv._finished(_done("ext-deleted", "ext", "0"))
    page = await call("cdexp_job_results", job_id="1-1")
    for out in (finished, page):
        assert (out.get("ext_deleted_note") == srv.EXT_DELETED_TIMES_NOTE) == noted
    assert "ext_deleted_note" not in await call("cdexp_job_results", job_id="1-1", offset=1)
    for words in ("after and before", "since and until", "outside_times", "ISO 8601"):
        assert words in srv.EXT_DELETED_TIMES_NOTE


# -- 7: where on a key inside a JSON cell; ISO bounds on epoch columns; burn_note once ---------------------------------

EVTX_ROWS = [
    {"event_id": 4624, "computer": "INFORMANT-PC", "data": json.dumps({"TargetUserName": "SYSTEM", "LogonType": 5})},
    {"event_id": 4624, "computer": "INFORMANT-PC", "data": json.dumps({"TargetUserName": "informant", "LogonType": 2})},
    {"event_id": 4624, "computer": "X", "data": None},
    {"event_id": 4625, "computer": "X", "data": "not json {"},
]


async def test_where_tests_a_key_inside_a_json_cell(call, monkeypatch):
    _job(monkeypatch, EVTX_ROWS, "evtx", [])
    out = await call("cdexp_job_results", job_id="1-1", where={"data": "informant"})
    assert out["matched"] == 1
    out = await call("cdexp_job_results", job_id="1-1", where={"computer": "informant"})
    assert out["matched"] == 2  # the computer name, which a key test leaves out
    out = await call("cdexp_job_results", job_id="1-1", where={"data.TargetUserName": {"eq": "informant"}})
    assert out["matched"] == 1 and out["rows"][0]["data"] == EVTX_ROWS[1]["data"]
    out = await call("cdexp_job_results", job_id="1-1", where={"data.LogonType": {"in": [2, 10]}})
    assert out["matched"] == 1
    out = await call("cdexp_job_results", job_id="1-1", where={"data.TargetUserName": {"exists": False}})
    assert out["matched"] == 2  # no data, or data that is no JSON object
    out = await call("cdexp_job_results", job_id="1-1", distinct="data.TargetUserName")
    assert {v["value"] for v in out["distinct"]["values"]} == {"SYSTEM", "informant", None}
    for bad in ({"where": {"nothing.TargetUserName": "x"}}, {"columns": ["data.TargetUserName"]},
                {"where": {"nodot": "x"}}, {"distinct": "nothing.x"}):
        with pytest.raises(ToolFailed, match="have no column"):
            await call("cdexp_job_results", job_id="1-1", **bad)


def test_a_cell_reads_a_column_before_a_key():
    assert srv._cell({"a.b": 1, "a": {"b": 2}}, "a.b") == 1
    assert srv._cell({"a": {"b": 2}}, "a.b") == 2 and srv._cell({"a": '{"b": 3}'}, "a.b") == 3
    assert srv._cell({"a": ["b"]}, "a.b") is None and srv._cell({"a": "b"}, "a.b") is None
    assert srv._cell({"a": {"b.c": 4}}, "a.b.c") == 4


TIMELINE = [{"name": "/a", "mtime": 1475665200}, {"name": "/b", "mtime": 1475665199}, {"name": "/c", "mtime": 0}]


@pytest.mark.parametrize("test, names", [
    ({"gte": "2016-10-05T11:00:00Z"}, ["/a"]),
    ({"gte": "2016-10-05T11:00:00"}, ["/a"]),  # no offset: UTC
    ({"gte": "2016-10-05T13:00:00+02:00"}, ["/a"]),
    ({"lt": "2016-10-05T11:00:00Z", "gt": "1970-01-01T00:00:00Z"}, ["/b"]),
    ({"lte": "1970-01-01"}, ["/c"]),
    ({"gte": 1475665200}, ["/a"]),  # numbers as before
    ({"gte": "1475665200"}, ["/a"]),
    ({"gte": "20161005"}, ["/a", "/b"]),  # a decimal text is a number, though ISO 8601 reads it as a date
])
async def test_iso_bounds_on_timeline_epoch_columns_compare_as_times(call, monkeypatch, test, names):
    _job(monkeypatch, TIMELINE, "timeline", [])
    out = await call("cdexp_job_results", job_id="1-1", where={"mtime": test})
    assert [r["name"] for r in out["rows"]] == names
    iso = any(isinstance(v, str) and not v.isdigit() for v in test.values())
    assert (out.get("where_epoch_columns") == ["mtime"]) == iso
    assert (out.get("where_epoch_note") == srv.WHERE_EPOCH_NOTE) == iso


async def test_iso_bounds_are_read_as_times_only_on_epoch_columns(call, monkeypatch):
    _job(monkeypatch, TIMELINE, "journal", [])  # another kind's mtime is not known to be seconds
    out = await call("cdexp_job_results", job_id="1-1", where={"mtime": {"gte": "2016-10-05T11:00:00Z"}})
    assert out["matched"] == 0 and "where_epoch_columns" not in out
    assert srv.EPOCH_COLUMNS == {"timeline": frozenset({"atime", "mtime", "ctime", "crtime"})}


async def test_burn_note_is_whole_once_per_job(call, monkeypatch):
    rows = [{"path": BURN}, {"path": BURN}]
    _job(monkeypatch, rows, "journal", [], Volume(entries=[srv.VISTA_LOGS]))  # round 27: XP's note has no evtx
    first = await call("cdexp_job_results", job_id="1-1", limit=1)
    again = await call("cdexp_job_results", job_id="1-1", offset=1)
    # Round 38, item 7: a later page of the job leaves even the short note out; a status or page 0 again has it.
    assert first["burn_note"] == srv.BURN_NOTE and "burn_note" not in again
    assert len(srv.BURN_NOTE_AGAIN) < len(srv.BURN_NOTE) / 2
    assert (await srv._finished(_done("journal")))["burn_note"] == srv.BURN_NOTE_AGAIN
    other = await call("cdexp_job_results", job_id="2-1")
    assert other["burn_note"] == srv.BURN_NOTE  # another job's first
    _job(monkeypatch, [{"target_path": "D:\\x", "drive_type": "CD-ROM"}], "lnk", [])
    assert (await call("cdexp_job_results", job_id="1-1"))["burn_note"] == srv.BURN_CDROM_NOTE  # the other note
    assert (await call("cdexp_job_results", job_id="1-1"))["burn_note"] == srv.BURN_CDROM_NOTE_AGAIN
    for words in ("journal", "evtx", "cdrom"):
        assert words in srv.BURN_NOTE_AGAIN
    srv._burn_noted.clear()
    for i in range(srv.BURN_NOTED_MAX + 5):
        srv._burn_note(rows, f"{i}-1")
    assert len(srv._burn_noted) == srv.BURN_NOTED_MAX


# -- 8: kind sqlite (cdexp 7012ae8) -----------------------------------------------------------------------------------

def _post(monkeypatch) -> list:
    sent: list = []

    async def post(*segments, body=None):
        sent.append((segments, body))
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    monkeypatch.setattr(srv.client, "post", post)
    return sent


async def test_sqlite_runs_where_declared_with_cdexps_options(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, ["sqlite"])
    db = "/Users/a/AppData/Local/Google/Drive/user_default/snapshot.db"
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="sqlite",
               options={"path": db, "table": "cloud_entry", "state": ["Deleted", "older copy"]})
    assert sent[-1] == (("disks", "ntfs", "volumes", "0", "analysis", "sqlite"),
                        {"path": db, "table": ["cloud_entry"], "state": ["deleted", "older copy"]})
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="sqlite", options={"path": [db, db + "2"]})
    assert sent[-1][1] == {"path": [db, db + "2"]}
    for bad, words in (({}, "needs path"), ({"path": []}, "needs path"), ({"path": ["  "]}, "needs path"),
                       ({"path": 3}, "sqlite path"),
                       ({"path": db, "state": "gone"}, "sqlite state: each one of live, older copy, deleted"),
                       ({"path": db, "state": []}, "sqlite state"), ({"path": db, "table": [1]}, "sqlite table"),
                       ({"path": db, "table": ""}, "sqlite table"), ({"under": "/Users"}, "does not take under"),
                       ({"path": db, "grep": "x"}, "does not take")):
        with pytest.raises(ToolFailed, match=words):
            await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="sqlite", options=bad)
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="sqlite.*7012ae8"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="sqlite", options={"path": db})
    assert srv.RESULT_FORMATS["sqlite"] == ["csv", "json"] and "sqlite" in srv.AnalysisKind.__args__
    assert "sqlite" in srv.PATH_KINDS and srv.SQLITE_STATES == ("live", "older copy", "deleted")


def test_sqlite_help_says_what_a_row_is():
    text = srv.ANALYSIS_HELP["sqlite"]
    for words in ("feature sqlite", "file, table, rowid", "live", "older copy", "deleted", "-wal", "values", "blobs in hex",
                  "overflow pages", "required", "not folders", "2,000 characters", "untrusted"):
        assert words in text, words


async def test_sqlite_values_are_cut_to_fit_and_lifted_by_max_cell_chars(call, monkeypatch):
    big = json.dumps({"blob": "ab" * 500_000})
    rows = [{"file": "/a.db", "table": "t", "rowid": i, "state": "live", "where": "page 2", "values": big,
             "note": None} for i in range(3)] + [{"file": "/a.db", "table": "t", "rowid": 9, "values": "{}"}]
    _job(monkeypatch, rows, "sqlite", [])
    out = await call("cdexp_job_results", job_id="1-1")
    assert len(out["rows"]) == 4 and out["values_cut"] == 3 and out["values_cut_note"] == srv.SQLITE_VALUES_NOTE
    assert out["rows"][0]["values"] == big[:srv.SQLITE_VALUES_CHARS] + srv.CELL_CUT_MARK
    assert out["rows"][3]["values"] == "{}"
    assert srv._size(out) < srv.PAGE_BUDGET  # measured as the SDK sends it
    out = await call("cdexp_job_results", job_id="1-1", offset=1, limit=1, columns=["values"], max_cell_chars=30_000)
    assert len(out["rows"][0]["values"]) == 30_000 + len(srv.CELL_CUT_MARK) and "values_cut" not in out
    assert "max_cell_chars up to 30000" in srv.SQLITE_VALUES_NOTE
    _job(monkeypatch, rows, "mail", [])  # only sqlite's values
    assert "values_cut" not in await call("cdexp_job_results", job_id="1-1", limit=1, columns=["rowid"])


# -- 9 and 10: shellbags device (3a8b89d) and exif gps_edit_signs (650f6a3) -------------------------------------------

def test_shellbags_and_exif_help_name_the_new_columns():
    shellbags = srv.ANALYSIS_HELP["shellbags"]
    for words in ("device", "shellbags-device", "3a8b89d", "USB\\VID_xxxx&PID_xxxx\\SERIAL", "portable_devices",
                  "cdexp_usb"):
        assert words in shellbags, words
    exif = srv.ANALYSIS_HELP["exif"]
    for words in ("gps_edit_signs", "650f6a3", '"; "', "whole degrees", "no GPS time", "a sign, not a finding",
                  "none proves an edit"):
        assert words in exif, words


async def test_the_new_feature_names_are_cdexps(call):
    await call("cdexp_server_info")
    features = await srv._features() or []
    if "sqlite" not in features or "shellbags-device" not in features:
        pytest.skip("this cdexp is older than 3a8b89d")
    assert srv.NEWER_KINDS["sqlite"] == "7012ae8"


def test_no_new_text_names_an_eval_case_or_a_provisional_reader():
    words = json.dumps([srv.NEXT_WHY, srv.NEEDS, srv.BURN_NOTE_AGAIN, srv.BURN_CDROM_NOTE_AGAIN,
                        srv.SEARCH_FILES_CAPPED, srv.EXT_DELETED_TIMES_NOTE, srv.WHERE_EPOCH_NOTE,
                        srv.SQLITE_VALUES_NOTE, srv.ANALYSIS_HELP["sqlite"], srv.ANALYSIS_HELP["shellbags"],
                        srv.ANALYSIS_HELP["exif"], srv.GDRIVE_GONE_MARKS]).casefold()
    for name in ("leakage", "hacking", "schardt", "cfreds", "nist", "ngdc", "informant", "iaman", "m57", "corpora",
                 "eval", "round", "answer", "africa", "dfir", "lg q7", "gimp"):
        assert not re.search(rf"\b{name}\b", words), name
    # cdexp verifies ReiserFS 3.6 on a Linux-written image; 3.5 only on an empty volume: never named here.
    import inspect
    source = inspect.getsource(srv).casefold()
    assert "reiserfs 3.5" not in source and "reiser4" not in source and "3.5 and 3.6" not in source


async def test_reiserfs_lists_no_deleted_entries_and_is_triaged_as_linux(call, indexed_ntfs, monkeypatch):
    assert "reiserfs" in srv.NO_DELETED_FS and "ReiserFS 3.6" in srv.NO_DELETED_NOTE
    _features(monkeypatch, ["find-filters"])  # a cdexp without reiserfs-deleted

    async def fs(disk, volume):
        return "reiserfs"

    monkeypatch.setattr(srv, "_fs_type", fs)
    none = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such-name*", deleted="only")
    assert none["deleted_note"] == srv.NO_DELETED_NOTE
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "ntfs"):
            info, headers = await real_get(*segments, params=params)
            return {**info, "volumes": [{**v, "fs_type": "reiserfs"} for v in info["volumes"]]}, headers
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_triage", disk="ntfs", volume="0")
    assert out["fs_type"] == "reiserfs" and srv.TRIAGE_LINUX[0] in out["suggested_analyses"]
    for help_, words in (("ext-deleted", "commit times, first and last"), ("udf-history", "inside"),
                         ("ext-deleted", "before the inode's created time is an earlier"),
                         ("ext-deleted", "times, size and deletion time are the later file's"),
                         ("ext-deleted", "likely_from says so when likely_name is null")):
        assert words in srv.ANALYSIS_HELP[help_], help_


# -- 11: find's changed_after and changed_before (cdexp 3bb37a7) ------------------------------------------------------

async def test_find_passes_the_change_time_range_where_declared(call, monkeypatch):
    real_get = srv.client.get
    sent: list = []

    async def get(*segments, params=None):
        if segments[-1] == "find":
            sent.append(dict(params))
            return [], {"X-Cdexp-Truncated": "0"}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["find-filters", "find-changed"])
    await call("cdexp_find", disk="meta", volume="0", pattern="*", changed_after="2016-10-05T11:00:00Z",
               changed_before="2016-10-06")
    assert sent[-1]["changed_after"] == "2016-10-05T11:00:00Z" and sent[-1]["changed_before"] == "2016-10-06"
    await call("cdexp_find", disk="meta", volume="0", pattern="*")
    assert "changed_after" not in sent[-1] and "changed_before" not in sent[-1]
    _features(monkeypatch, ["find-filters", "find-times"])  # an older cdexp would ignore them and match everything
    for key in ("changed_after", "changed_before"):
        with pytest.raises(ToolFailed, match="find-changed.*3bb37a7"):
            await call("cdexp_find", disk="meta", volume="0", pattern="*", **{key: "2016-10-05"})
    assert srv.FIND_CHANGED_FEATURE == "find-changed"


# -- 12: kind packages (cdexp 1269539) --------------------------------------------------------------------------------

async def test_packages_runs_where_declared_with_no_options(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, ["packages"])
    await call("cdexp_run_analysis", disk="linux", volume="0", kind="packages")
    assert sent[-1] == (("disks", "linux", "volumes", "0", "analysis", "packages"), {})
    with pytest.raises(ToolFailed, match="does not take path"):
        await call("cdexp_run_analysis", disk="linux", volume="0", kind="packages", options={"path": "/var"})
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="packages.*1269539"):
        await call("cdexp_run_analysis", disk="linux", volume="0", kind="packages")
    assert srv.RESULT_FORMATS["packages"] == ["csv", "json"] and "packages" in srv.AnalysisKind.__args__
    for words in ("dpkg/status", "dpkg.log", "history.log", "Requested-By", "rpmdb.sqlite", "time_local",
                  "Berkeley DB", "No options", "untrusted"):
        assert words in srv.ANALYSIS_HELP["packages"], words


@pytest.mark.parametrize("features, named", [(["packages"], True), ([], False)])
async def test_linux_triage_names_packages_where_declared(call, monkeypatch, features, named):
    await _indexed(call, "linux")
    _features(monkeypatch, features)
    out = await call("cdexp_triage", disk="linux", volume="0")
    assert (srv.TRIAGE_PACKAGES in out["suggested_analyses"]) == named
    assert srv.TRIAGE_LINUX[0] in out["suggested_analyses"]


# -- 13: kind clock-changes (cdexp d2df79b) and mail's kind and index-filled fields (0f13878, b79b1d0) ----------------

async def test_clock_changes_runs_where_declared_with_no_options(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, ["clock-changes"])
    await call("cdexp_run_analysis", disk="pc", volume="2", kind="clock-changes")
    assert sent[-1] == (("disks", "pc", "volumes", "2", "analysis", "clock-changes"), {})
    with pytest.raises(ToolFailed, match="does not take"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="clock-changes", options={"after": "2015"})
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="clock-changes.*d2df79b"):
        await call("cdexp_run_analysis", disk="pc", volume="2", kind="clock-changes")
    assert srv.RESULT_FORMATS["clock-changes"] == ["csv", "json"] and "clock-changes" in srv.AnalysisKind.__args__
    for words in ("Kernel-General event 1", "4616", "logged, old_time, new_time, jump_seconds", "large",
                  "more than 60 s", "process, user, log, record", "check_times", "untrusted"):
        assert words in srv.ANALYSIS_HELP["clock-changes"], words
    assert "kind clock-changes" in srv.CLOCK_NOTE


@pytest.mark.parametrize("features, noted", [(["clock-changes", "timezone", "open-inner"], True),
                                             (["timezone", "open-inner"], False)])
async def test_time_notes_point_at_clock_changes_where_declared(call, monkeypatch, features, noted):
    _features(monkeypatch, features)
    assert (srv.TRIAGE_CLOCK in await srv._triage_newer()) == noted
    rows = [{"event_id": 1, "time_created": "2015-03-22T00:00:00Z"}]
    _job(monkeypatch, rows, "evtx", features)
    assert ((await srv._finished(_done("evtx"))).get("clock_note") == srv.CLOCK_NOTE) == noted
    assert "clock_note" not in await srv._finished(_done("lnk"))
    found = [{"source": "Windows registry", "location": "system", "name": "UTC", "standard_offset": 0}]

    vista = Volume(entries=[srv.VISTA_LOGS])  # round 27: the note only where the .evtx logs are

    async def get(*segments, params=None):
        if segments[-1] == "find":
            return vista.answer(segments, params)
        return {"found": json.loads(json.dumps(found))}, {}

    monkeypatch.setattr(srv.client, "get", get)
    srv._has_cache.clear()  # round 31: the evtx job's clock-changes offer checked the first volume, which has no logs
    assert ((await call("cdexp_timezone", disk="pc", volume="2")).get("clock_note") == srv.CLOCK_NOTE) == noted
    found[0]["source"] = "Unix zoneinfo"  # not a Windows clock's log
    assert "clock_note" not in await call("cdexp_timezone", disk="pc", volume="2")

    async def post(*segments, body=None):
        return {"name": "inner-1", "volumes": [{"label": "0", "fs_type": "ntfs"}]}

    monkeypatch.setattr(srv.client, "post", post)
    opened = await call("cdexp_open_inner", disk="case", volume="0", path="/a.vhd")
    assert (opened.get("clock_note") == srv.CLOCK_NOTE_WHERE) == noted and opened["times_note"]  # round 27


def test_mail_help_says_which_fields_come_from_the_index():
    text = srv.ANALYSIS_HELP["mail"]
    for words in ("kind", "news", "newsgroups", "0f13878", "b79b1d0", "to, cc, attachments and body_preview",
                  "text (Windows Search's index)", "the index's, not the store's"):
        assert words in text, words


async def test_the_find_and_packages_features_are_cdexps(call):
    await call("cdexp_server_info")
    features = await srv._features() or []
    if "packages" not in features or "find-changed" not in features:
        pytest.skip("this cdexp is older than 1269539")
    assert srv.NEWER_KINDS["packages"] == "1269539"


def test_new_text_of_items_11_to_13_names_no_case():
    words = json.dumps([srv.ANALYSIS_HELP["packages"], srv.TRIAGE_PACKAGES, srv.ANALYSIS_HELP["clock-changes"],
                        srv.CLOCK_NOTE, srv.TRIAGE_CLOCK, srv.ANALYSIS_HELP["mail"]]).casefold()
    for name in ("osdfcon", "eggdrop", "webserver", "round", "eval", "answer", "leakage", "msoobe", "nist"):
        assert name not in words, name


# -- review of aa01d02 ------------------------------------------------------------------------------------------------

THUNDERBIRD = "/Users/a/AppData/Roaming/Thunderbird/Profiles/p/Mail/Local Folders/Inbox"


async def test_mbox_and_dbx_orphans_are_not_counted_for_the_index(call, monkeypatch):
    rows = [_mail(THUNDERBIRD, orphan=True, body_preview=None), _mail(DBX, orphan=True, body_preview=None)]
    _job(monkeypatch, rows, "mail", ["search-index"],
         Volume(entries=[srv.SEARCH_DB_DEFAULT], files=["/Users/a/Documents/Outlook Files/old.pst"]))
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")
    assert srv._recovered_without_text(rows) == 0
    assert srv._recovered_without_text(rows + [_mail(OST, orphan=True, body_preview=None)]) == 1


@pytest.mark.parametrize("logs, edb", [
    ("/WINDOWS/system32/winevt/Logs", "/programdata/Microsoft/Search/Data/Applications/Windows/windows.EDB"),
])
async def test_the_default_paths_are_found_in_any_case(call, monkeypatch, logs, edb):
    _job(monkeypatch, [{"path": BURN}], "journal", ["evtx"], Volume(entries=[logs]))
    assert _kinds(await call("cdexp_job_results", job_id="1-1")) == ["evtx"]
    _job(monkeypatch, [_mail(OST)], "mail", ["search-index"], Volume(entries=[edb]))
    assert _kinds(await call("cdexp_job_results", job_id="1-1")) == ["search-index"]
    # Elsewhere, or a file where a folder is due: no.
    _job(monkeypatch, [{"path": BURN}], "journal", ["evtx"], Volume(files=["/Windows/System32/winevt/Logs"]))
    srv._has_cache.clear()
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")
    _job(monkeypatch, [_mail(OST)], "mail", ["search-index"], Volume(entries=["/Users/a" + srv.SEARCH_DB_DEFAULT]))
    srv._has_cache.clear()
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")


async def test_an_older_cdexps_capped_selection_names_only_name(call, monkeypatch):
    async def old(disk, volume):
        return False

    async def get(*segments, params=None):
        if segments[-1] == "find":
            return [], {"X-Cdexp-Truncated": "1"}
        return {"volumes": [{"label": "0", "fs_type": "ntfs"}]}, {}

    monkeypatch.setattr(srv, "_find_filters_server_side", old)
    monkeypatch.setattr(srv.client, "get", get)
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", name="*.txt", under="/Users/a")
    assert srv.SEARCH_FILES_CAPPED_OLD in str(refused.value) and srv.SEARCH_FILES_CAPPED not in str(refused.value)
    for words in ("Narrow name", "before c5b40e0", "cannot narrow"):
        assert words in srv.SEARCH_FILES_CAPPED_OLD


def test_the_epoch_note_names_the_timelines_time_base():
    for words in ("time base cdexp's timeline used", "FAT and exFAT without a zone of record: the writer's clock"):
        assert words in srv.WHERE_EPOCH_NOTE
    assert "seconds since 1970-01-01 UTC" not in srv.WHERE_EPOCH_NOTE


async def test_f2fs_lists_no_deleted_entries_and_is_triaged_as_linux(call, indexed_ntfs, monkeypatch):
    assert "f2fs" in srv.NO_DELETED_FS and "F2FS" in srv.NO_DELETED_NOTE
    _features(monkeypatch, ["find-filters"])  # a cdexp without f2fs-deleted
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "ntfs"):
            info, headers = await real_get(*segments, params=params)
            return {**info, "volumes": [{**v, "fs_type": "f2fs"} for v in info["volumes"]]}, headers
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    none = await call("cdexp_find", disk="ntfs", volume="0", pattern="no-such-name*", deleted="only")
    assert none["deleted_note"] == srv.NO_DELETED_NOTE
    out = await call("cdexp_triage", disk="ntfs", volume="0")
    assert out["fs_type"] == "f2fs" and srv.TRIAGE_LINUX[0] in out["suggested_analyses"]


# -- review items 6 and 8: kinds f2fs-deleted (cdexp c74e27b) and reiserfs-deleted (883bc43) ---------------------------

@pytest.mark.parametrize("kind, since, options, flags", [
    ("f2fs-deleted", "c74e27b", {"earlier": True, "hash": False}, ("earlier", "hash")),
    ("reiserfs-deleted", "883bc43", {"hash": False}, ("hash",)),
])
async def test_the_deleted_file_kinds_run_where_declared(call, monkeypatch, kind, since, options, flags):
    sent = _post(monkeypatch)
    _features(monkeypatch, [kind])

    async def start(disk, volume):
        return 1 << 20

    monkeypatch.setattr(srv, "_volume_start", start)
    out = await call("cdexp_run_analysis", disk="phone", volume="0", kind=kind, options=options)
    assert sent[-1] == (("disks", "phone", "volumes", "0", "analysis", kind), options)
    assert out["volume_disk_offset"] == 1 << 20  # data_runs are volume offsets
    assert (out.get("cost_note") == srv.COST_NOTES["f2fs-deleted"]) == (kind == "f2fs-deleted")
    for flag in flags:
        with pytest.raises(ToolFailed, match=f"{kind} {flag}: true or false"):
            await call("cdexp_run_analysis", disk="phone", volume="0", kind=kind, options={flag: "yes"})
    with pytest.raises(ToolFailed, match="does not take"):
        await call("cdexp_run_analysis", disk="phone", volume="0", kind=kind, options={"path": "/"})
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match=f"{kind}.*{since}"):
        await call("cdexp_run_analysis", disk="phone", volume="0", kind=kind)
    assert kind in srv.RECOVERED_ASSUMPTIONS and kind in srv.AnalysisKind.__args__
    assert srv.RESULT_FORMATS[kind] == ["csv", "json"]
    for words in ("data_runs", "live_overlap", "recovered", "untrusted"):
        assert words in srv.ANALYSIS_HELP[kind], (kind, words)
    if kind == "reiserfs-deleted":
        for words in ("ReiserFS 3.6 only", "ring", "outside the journal", "object and parent_object"):
            assert words in srv.ANALYSIS_HELP[kind], words


@pytest.mark.parametrize("kind", ["f2fs-deleted", "reiserfs-deleted"])
async def test_search_bytes_places_matches_in_a_deleted_file_kinds_rows(monkeypatch, kind):
    async def job(job_id):
        return {"id": job_id, "analysis": kind, "status": "done", "disk": "phone", "volume": "0"}

    async def job_in(job_id):
        return "1"

    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_job_in", job_in)
    place = await srv._recovered_job("phone", "0", "1-1")
    assert place["analysis"] == kind
    assert srv._row_extents({"data_runs": "4096+512;8192+100", "size": 612}) == [(4096, 512), (8192, 100)]


@pytest.mark.parametrize("fs_type, kind, note", [("f2fs", "f2fs-deleted", "NO_DELETED_F2FS_NOTE"),
                                                 ("reiserfs", "reiserfs-deleted", "NO_DELETED_REISERFS_NOTE")])
async def test_find_deleted_only_points_at_the_deleted_file_kind(call, indexed_ntfs, monkeypatch, fs_type, kind,
                                                                 note):
    async def fs(disk, volume):
        return fs_type

    monkeypatch.setattr(srv, "_fs_type", fs)
    for features, expected in (([kind, "find-filters"], getattr(srv, note)), (["find-filters"], srv.NO_DELETED_NOTE)):
        _features(monkeypatch, features)
        none = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such-name*", deleted="only")
        assert none["deleted_note"] == expected
    assert kind in getattr(srv, note)
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "ntfs"):
            info, headers = await real_get(*segments, params=params)
            return {**info, "volumes": [{**v, "fs_type": fs_type} for v in info["volumes"]]}, headers
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    for features in ([kind, "find-filters"], ["find-filters"]):
        _features(monkeypatch, features)
        out = await call("cdexp_triage", disk="ntfs", volume="0")
        assert (srv.TRIAGE_DELETED[fs_type] in out["suggested_analyses"]) == (kind in features)


# -- review item 7: AFF images' acquisition command line hidden in a blind examination ---------------------------------

AFF_COMMAND = "aimage /dev/sdb /cases/case-4471/suspect.aff"
AFF_IMAGE = (f"AFF image (40 pages of 16 MiB; device 'ST380011A'; serial '5JV5ABCD'; acquired '2008-07-08 10:15:20'; "
             f"command {AFF_COMMAND!r})")
AFF_EVIDENCE = [{"key": "device", "value": "ST380011A"}, {"key": "serial number", "value": "5JV5ABCD"},
                {"key": "acquired", "value": "2008-07-08 10:15:20"}, {"key": "command", "value": AFF_COMMAND},
                {"key": "made by", "value": "aimage 3.2"}, {"key": "case number", "value": "case-4471"},
                {"key": "stored MD5", "value": "b" * 32}]


async def test_a_blind_aff_hides_its_command_line_and_case_number(call, monkeypatch):
    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "aff", "description": "/cases/case-4471/suspect.aff"}], {}
        return {"name": "aff", "description": "/cases/case-4471/suspect.aff", "size": 1 << 30, "image": AFF_IMAGE,
                "evidence": [dict(e) for e in AFF_EVIDENCE],
                "volumes": [{"label": "1", "fs_type": "ntfs", "offset": 0, "size": 1 << 30}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    info = await call("cdexp_disk_info", disk="aff")
    text = json.dumps(info)
    assert "case-4471" not in text and "suspect.aff" not in text and "/dev/sdb" not in text, text
    values = {e["key"]: e["value"] for e in info["evidence"]}
    assert values["command"] == values["case number"] == srv.HIDDEN_LABEL
    assert values["device"] == "ST380011A" and values["serial number"] == "5JV5ABCD"  # kept, as an E01's model
    assert values["stored MD5"] == "b" * 32 and values["made by"] == "aimage 3.2"
    assert "device 'ST380011A'" in info["image"] and f"command {srv.HIDDEN_LABEL}" in info["image"]
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV)
    assert (await call("cdexp_disk_info", disk="aff"))["image"] == AFF_IMAGE


AFF_TXT = (f"image: {AFF_IMAGE}\npages checked: 40\ndamaged pages: 0\nmd5: {'b' * 32}\ncommand: {AFF_COMMAND}\n"
           "md5 check: matches\nverified: True\n")
AFF_JSON = json.dumps({"image": AFF_IMAGE, "pages checked": 40, "command": AFF_COMMAND, "md5 check": "matches",
                       "findings": []}, indent=2) + "\n"


@pytest.mark.parametrize("fmt, text", [("txt", AFF_TXT), ("json", AFF_JSON)])
@pytest.mark.parametrize("step", [None, 41, 100])
async def test_a_blind_aff_check_image_report_hides_the_command(call, monkeypatch, fmt, text, step):
    from test_round23 import _report
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    _report(monkeypatch, text)
    shown, offset = [], 0
    while offset is not None:
        out = await call("cdexp_job_result_text", job_id="1-1", format=fmt, offset=offset,
                         **({"max_bytes": step} if step else {}))
        shown.append(out["data"])
        offset = out["next_offset"]
    whole = "".join(shown)
    assert "case-4471" not in whole and "/dev/sdb" not in whole, whole
    assert "matches" in whole and srv.HIDDEN_LABEL in whole


# -- review item 11: VMDK descriptors and snapshot chains (cdexp 2ea72b4) ----------------------------------------------

VMDK_IMAGE = ("VMDK, monolithicSparse, 40.00 GiB, 64 KiB grains; a snapshot of 'Case-Laptop-000001.vmdk' (VMDK, "
              "twoGbMaxExtentSparse, 40.00 GiB, 21 extent(s) (SPARSE); a snapshot of \"Case-Laptop's.vmdk\" (VMDK, "
              "monolithicFlat, 40.00 GiB, 1 extent(s) (FLAT)))")


def test_a_blind_snapshot_chain_hides_each_parents_name_and_keeps_the_chain(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    shown = srv._blind_info({"image": VMDK_IMAGE})["image"]
    assert "Case-Laptop" not in shown
    assert shown.count(f"a snapshot of {srv.PARENT_HIDDEN}") == 2 and "21 extent(s) (SPARSE)" in shown
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV)
    assert srv._blind_info({"image": VMDK_IMAGE})["image"] == VMDK_IMAGE


QCOW_IMAGE = ("qcow2 version 3, 20.00 GiB; 64 KiB clusters; 2 internal snapshot(s) ('before-Case-wipe', \"Case's "
              "clean\"): the current state is read; backing file 'Case-base.qcow2' (qcow2 version 3, 20.00 GiB; 64 KiB "
              "clusters; 9 internal snapshot(s) ('a', 'b', 'c', 'd', 'e', 'f', 'g', 'Case-h', ...): the current state "
              "is read; backing file '/vm/Case-raw.img')")


def test_a_blind_qcow2_hides_backing_files_and_snapshot_names(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    shown = srv._blind_info({"image": QCOW_IMAGE})["image"]
    assert "Case" not in shown, shown
    assert shown.count(f"backing file {srv.PARENT_HIDDEN}") == 2
    assert f"2 internal snapshot(s) {srv.SNAPSHOTS_HIDDEN}: the current state is read" in shown
    assert f"9 internal snapshot(s) {srv.SNAPSHOTS_HIDDEN}" in shown and "64 KiB clusters" in shown


async def test_open_inner_sends_only_the_path(call, monkeypatch):
    # cdexp opens an inner image without a parent opener and refuses extents from inside evidence (6a77c37, 0cab78d):
    # nothing here may ask it to look for parents, backing files or extents.
    sent: list = []

    async def post(*segments, body=None):
        sent.append((segments, body))
        return {"name": "inner-1", "volumes": [{"label": "0", "fs_type": "ntfs"}]}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["open-inner"])
    await call("cdexp_open_inner", disk="case", volume="0", path="/vm/VM-000001.vmdk")
    assert sent == [(("disks", "case", "volumes", "0", "open-inner"), {"path": "/vm/VM-000001.vmdk"})]
    with pytest.raises(ToolFailed, match="parents"):
        await call("cdexp_open_inner", disk="case", volume="0", path="/vm/a.vmdk", parents=["/vm"])
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_open_inner")
    assert set(tool.input_schema["properties"]) == {"disk", "volume", "path"}
    text = tool.input_schema["properties"]["path"]["description"]
    for words in ("in the same folder of the same volume", "never on this computer", "VDI dynamic or fixed", "7322186", "VirtualBox snapshot"):
        assert words in text, words


async def test_open_inner_names_qcow2():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_open_inner")
    text = tool.input_schema["properties"]["path"]["description"]
    for words in ("qcow2 v2 and v3", "faab46c", "image_locked", "qcow v1", "backing file"):
        assert words in text, words


def test_a_vmware_snapshots_source_forms_name_its_base_disk():
    forms = srv._description_forms("/cases/VM disks/Case-Laptop-000002.vmdk")
    assert {"Case-Laptop-000002.vmdk", "Case-Laptop-000002", "Case-Laptop-", "Case-Laptop.vmdk"} <= forms
    assert "Case-Laptop" not in forms  # review of 9be56b7: never the bare name
    assert "Case-Laptop-" not in srv._description_forms("/cases/Case-Laptop-flat.vmdk")
    assert srv._description_forms("parents:/cases/base#/cases/VM-000001.vmdk") >= {"VM-000001.vmdk", "base"}


async def test_a_blind_error_naming_a_snapshots_extent_is_scrubbed(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"laptop": "/cases/Case-Laptop-000001.vmdk"})
    text = srv._scrub("cannot read extent Case-Laptop-s003.vmdk beside the descriptor")
    assert "Case-Laptop" not in text and srv.HIDDEN_SOURCE in text


async def test_open_inner_names_what_cdexp_now_reads():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_open_inner")
    text = tool.input_schema["properties"]["path"]["description"]
    for words in ("2ea72b4", "flat or split extents", "snapshot over its parent", "AFF", "-delta or -sesparse"):
        assert words in text, words
    assert "VMDK snapshots" not in text and "split or flat VMDKs" not in text


@pytest.mark.parametrize("fs_type, noted", [("erofs", True), ("ext", False)])
async def test_an_erofs_volume_says_its_compact_inodes_show_the_build_time(call, monkeypatch, fs_type, noted):
    async def get(*segments, params=None):
        return {"name": "phone", "description": "x", "size": 1 << 30,
                "volumes": [{"label": "0", "fs_type": fs_type, "offset": 0, "size": 1 << 30}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    info = await call("cdexp_disk_info", disk="phone")
    assert (info.get("erofs_note") == srv.EROFS_NOTE) == noted
    assert "erofs" in srv.NO_DELETED_FS and "EROFS" in srv.NO_DELETED_NOTE
    for words in ("build time", "not when the file was", "no data_runs", "LZMA", "mkfs.erofs", "not yet on a phone",
                  "no deleted files"):
        assert words in srv.EROFS_NOTE, words


@pytest.mark.parametrize("cut", [b"command: aimage /dev/sd", b'  "command": "aimage /dev/sd'])
def test_a_command_line_cut_at_a_pages_end_is_hidden_whole(cut):
    shown = srv._blind_lines(b"", b"md5 check: matches\n" + cut, b"")
    assert b"/dev/sd" not in shown and b"md5 check: matches" in shown


@pytest.mark.parametrize("container, note", [("aff", "CONTAINER_AFF_NOTE"), ("e01", "CONTAINER_NOTE")])
def test_a_raw_aff_says_cdexp_is_too_old_to_read_it(container, note):
    assert srv._container_note(container) == getattr(srv, note)
    assert "a3a9583" in srv.CONTAINER_AFF_NOTE and "not the disk inside" in srv.CONTAINER_AFF_NOTE


# -- review of 9be56b7 ------------------------------------------------------------------------------------------------

E01_LINE = "EnCase image (EWF-E01, 1 segment file; case number 'Case-4471'; examiner 'Ann'; acquired 2019-03-14)"


@pytest.mark.parametrize("image, evidence", [
    ("AFF image (4 pages of 16 MiB; command 'aimage /dev/sdb /cases/Case-4471/suspect.aff')",
     [{"key": "case number", "value": "Case-4471"}, {"key": "command", "value": "aimage /dev/sdb /cases/Case-4471"}]),
    (E01_LINE, [{"key": "case number", "value": "Case-4471"}, {"key": "examiner", "value": "Ann"}]),
])
async def test_open_inner_blinds_the_inner_images_line_and_evidence(call, monkeypatch, image, evidence):
    async def post(*segments, body=None):
        return {"name": "inner-1", "image": image, "evidence": [dict(e) for e in evidence],
                "volumes": [{"label": "1", "fs_type": "ntfs"}]}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["open-inner"])
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    out = await call("cdexp_open_inner", disk="case", volume="0", path="/x.img")
    assert "Case-4471" not in json.dumps(out) and srv.HIDDEN_LABEL in out["image"]
    assert all(e["value"] == srv.HIDDEN_LABEL for e in out["evidence"])
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV)
    assert (await call("cdexp_open_inner", disk="case", volume="0", path="/x.img"))["image"] == image


def test_a_blind_vdi_hides_its_description(monkeypatch):
    line = "VirtualBox VDI, dynamic, 20.00 GiB, 1 MiB blocks, UUID 1234; description 'Case-4471 suspect laptop'"
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    shown = srv._blind_info({"image": line})["image"]
    assert "Case-4471" not in shown and shown.endswith(f"description {srv.HIDDEN_LABEL}") and "UUID 1234" in shown


@pytest.mark.parametrize("message, kept", [
    ("cannot open disk 'case': its backing file could not be opened (/cases/Case-77/Case_base.qcow2: No such file); "
     "it names 'Case_base.qcow2': unwritten clusters are its, so the image is not read without it",
     "unwritten clusters are its"),
    ("its backing file '/cases/Case-77/base.img' is needed", "is needed"),
    ("a VMware snapshot (delta) disk whose parent could not be opened (/cases/Case-77/VM.vmdk: no such file; "
     "/other/VM.vmdk: not a VMDK (x)); it names 'Case-77.vmdk'; give a folder to look in as parents:DIR#CHILD",
     "give a folder to look in"),
    ("a differencing VHD whose parent could not be opened (/cases/Case-77/p.vhd: missing); it names "
     "relative=..\\Case-77\\p.vhd, absolute=C:\\Case-77\\p.vhd; give a folder to look in as parents:DIR#CHILD",
     "give a folder to look in"),
    ("a differencing VHDX whose parent could not be opened (no relative path); its locator names "
     "relative_path=Case-77.vhdx; give a folder to look in as parents:DIR#CHILD", "give a folder"),
    ("a VMware snapshot (delta) disk whose parent could not be opened (/cases/Case-77/VM.vmdk: gone)", "VMware"),
])
def test_a_blind_error_hides_a_parents_names_by_their_shape(monkeypatch, message, kept):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"case": "/cases/overlay.qcow2"})
    shown = srv._scrub(message)
    assert "Case" not in shown and "base.img" not in shown and kept in shown, shown
    assert srv.PARENT_HIDDEN in shown
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV)
    assert srv._scrub(message) == message


def test_an_image_lines_parent_name_is_hidden_there_but_never_scrubs_other_text(monkeypatch):
    # The name comes from the image's own header (evidence): a crafted image naming "Windows" as its backing file must
    # not make the scrub erase that word from later summaries. Errors naming a parent are blinded by their shape.
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"case": "/cases/overlay.qcow2"})
    for name, text in (("Windows", "product Windows; /Windows/System32 read"),
                       ("Program Files", "read /Program Files/app/a.dll")):
        shown = srv._blind_info({"image": f"qcow2 version 3, 1.00 GiB; backing file '{name}'"})
        assert name not in json.dumps(shown)
        assert srv._scrub(text) == text
        assert f"'{name}'" not in srv._scrub(f"its backing file '{name}' is needed")


def test_an_image_file_named_as_a_parent_is_scrubbed_whole_from_later_errors(monkeypatch):
    # An error raised while reading an open parent names it with no shape to blind, so a name ending in an image
    # extension is learned, but only whole: its stem elsewhere stays, and the learning stops at its cap.
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"case": "/cases/overlay.qcow2"})
    srv._blind_info({"image": "qcow2 version 3, 1.00 GiB; backing file '/srv/Golden-Image-Q.qcow2'"})
    assert "Golden-Image-Q.qcow2" not in srv._scrub("reading /srv/Golden-Image-Q.qcow2 cluster 9 failed")
    assert "Golden-Image-Q.qcow2" not in srv._scrub("reading Golden-Image-Q.qcow2 cluster 9 failed")
    assert srv._scrub("the Golden-Image-Q project") == "the Golden-Image-Q project"
    for i in range(srv.PARENT_NAMES_MAX + 3):
        srv._learn_parents(f"backing file 'parent-{i:04}.img'")
    assert len(srv._parent_names) == srv.PARENT_NAMES_MAX


def test_a_url_sources_snapshot_forms_name_its_extents():
    forms = srv._url_forms("https://example.org/cases/Case-Laptop-000001.vmdk", host_too=True, secret=False)
    assert {"Case-Laptop-", "Case-Laptop.vmdk"} <= forms and "Case-Laptop" not in forms


@pytest.mark.parametrize("source", ["/cases/Windows-000001.vmdk", "/cases/Windows 7-000001.vmdk"])
def test_a_snapshots_base_name_does_not_hide_ordinary_words(monkeypatch, source):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"vm": source})
    text = "product Windows 7 Professional; read /Windows/System32/config/SOFTWARE"
    assert srv._scrub(text) == text
    name = source.rsplit("/", 1)[1].rsplit("-", 1)[0]
    assert name not in srv._scrub(f"cannot read {name}-s003.vmdk and {name}.vmdk")


def _f2fs_rows():
    return [{"path": "/data/a.jpg", "kind": "file", "size": 12288, "data_runs": "40960+4096;81920+4096"},
            {"path": "/data/inline.txt", "kind": "file", "size": 100, "data_runs": None},
            {"path": "/data/b.bin", "kind": "file", "size": 8192, "data_runs": "163840+4096;167936+4096"}]


@pytest.mark.parametrize("analysis, known", [("f2fs-deleted", False), ("reiserfs-deleted", False),
                                             ("fat-orphans", True)])
def test_a_place_in_a_file_whose_runs_can_skip_pieces_is_not_known(analysis, known):
    matches = [{"offset": 81930}, {"offset": 167946}]
    counts = srv._place_recovered({"base": None, "analysis": analysis}, _f2fs_rows(), matches, 10 ** 6)
    first, second = matches[0]["recovered"][0], matches[1]["recovered"][0]
    assert first["offset_in_file"] is None  # 8192 of 12288 bytes have runs: the gap's place is not known
    assert second["offset_in_file"] == (4106 if known else None)  # runs as long as the file
    assert counts["unknown_offset"] == (1 if known else 2) and counts["unplaced"] == 1


@pytest.mark.parametrize("analysis, key", [("f2fs-deleted", "rows_without_runs"), ("fat-orphans", "rows_without_data")])
async def test_rows_held_inline_are_not_called_rows_without_data(monkeypatch, analysis, key):
    async def get(*segments, params=None):
        return {"total": 3, "rows": _f2fs_rows()}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await srv._recovered_in({"id": "1-1", "number": "1", "analysis": analysis, "volume": "0", "base": None},
                                  [{"offset": 81930}], 10 ** 6)
    assert out[key] == 1 and ("rows_without_data" in out) == (key == "rows_without_data")
    assert (out.get("rows_without_runs_note") == srv.RECOVERED_NO_RUNS_NOTE) == (key == "rows_without_runs")
    assert out["offset_in_file_note"] == srv.RECOVERED_OFFSET_NOTE and "f2fs-deleted" in srv.RECOVERED_OFFSET_NOTE


def test_runs_one_per_block_are_joined_before_the_runs_limit():
    blocks = ";".join(f"{4096 * (100 + i)}+4096" for i in range(5000))  # a 20 MB file, one run per block
    rows = [{"path": "/big", "kind": "file", "size": 5000 * 4096, "data_runs": blocks}]
    matches = [{"offset": 4096 * 100 + 4096 * 4000 + 7}]
    counts = srv._place_recovered({"base": None, "analysis": "fat-orphans"}, rows, matches, 10 ** 6)
    assert counts["too_many_runs"] == 0 and matches[0]["recovered"][0]["offset_in_file"] == 4096 * 4000 + 7
    gaps = ";".join(f"{8192 * (100 + i)}+4096" for i in range(srv.RECOVERED_RUNS_MAX + 1))
    counts = srv._place_recovered({"base": None, "analysis": "fat-orphans"},
                                  [{"path": "/g", "kind": "file", "data_runs": gaps}], [{"offset": 1}], 10 ** 6)
    assert counts["too_many_runs"] == 1
    assert srv._merged([(0, 4), (4, 4), (10, 2), (12, 1), (0, 1)]) == [(0, 8), (10, 3), (0, 1)]
    assert "joined" in srv.ANALYSIS_HELP["reiserfs-deleted"]


def test_an_older_cdexps_capped_selection_says_deleted_exclude_narrows():
    for words in ('deleted \\"exclude\\"', "applies itself", 'deleted \\"only\\"'):
        assert words in json.dumps(srv.SEARCH_FILES_CAPPED_OLD), words


# -- cdexp 6b8556f: data_map places a match exactly after a gap; runs_complete false is partial ------------------------

def test_a_data_map_places_a_match_exactly_after_a_gap():
    rows = [{"path": "/data/a.jpg", "kind": "file", "size": 12288, "data_runs": "40960+4096;81920+4096",
             "data_map": "0@40960+4096;8192@81920+4096", "runs_complete": False},
            {"path": "/data/b.bin", "kind": "file", "size": 8192, "data_runs": "163840+8192",
             "data_map": "0@163840+8192", "runs_complete": True},
            {"path": "/data/c.bin", "kind": "file", "size": 4096, "data_runs": "200704+4096",
             "data_map": "0@200704+4096;x", "runs_complete": True}]  # a malformed map: the runs, unknown place
    matches = [{"offset": 81930}, {"offset": 167946}, {"offset": 200710}]
    counts = srv._place_recovered({"base": None, "analysis": "f2fs-deleted"}, rows, matches, 10 ** 6)
    first, second, third = (m["recovered"][0] for m in matches)
    assert first["offset_in_file"] == 8202 and first["partial"] is True  # the hole before it is not counted in
    assert second["offset_in_file"] == 4106 and "partial" not in second
    assert third["offset_in_file"] is None
    assert counts["partial"] == 1 and counts["unknown_offset"] == 1
    assert srv._data_map({"data_map": ";".join(["0@0+1"] * (srv.RECOVERED_RUNS_MAX + 1))}) is None
    assert srv._data_map({"data_map": "1@2+3"}) == [(1, 2, 3)] and srv._data_map({"data_map": "-1@2+3"}) is None


async def test_partial_rows_get_their_note(monkeypatch):
    rows = [{"path": "/a", "kind": "file", "size": 12288, "data_map": "8192@81920+4096", "runs_complete": False}]

    async def get(*segments, params=None):
        return {"total": 1, "rows": rows}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await srv._recovered_in({"id": "1-1", "number": "1", "analysis": "reiserfs-deleted", "volume": "0",
                                   "base": None}, [{"offset": 81921}], 10 ** 6)
    assert out["partial_note"] == srv.RECOVERED_PARTIAL_NOTE and "offset_in_file_note" not in out
    for kind in ("f2fs-deleted", "reiserfs-deleted"):
        assert "data_map" in srv.ANALYSIS_HELP[kind] and "runs_complete" in srv.ANALYSIS_HELP[kind]
    assert "81920" not in json.dumps(out)  # the map is never echoed
