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

    def __init__(self, entries=(), files=(), volumes=("2",), unindexed=(), broken=False):
        self.entries, self.files, self.volumes = set(entries), list(files), list(volumes)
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
        if segments[-1] == "entry":
            if params["path"] in self.entries or params["path"] == "/":
                return {"path": params["path"], "kind": "dir"}, {}
            raise srv.CdexpApiError(404, "not_found", "no such entry")
        pattern = re.compile(srv._name_pattern(params["pattern"]).pattern + r"\Z", re.IGNORECASE)
        return [{"path": p, "kind": "file", "name": p.rsplit("/", 1)[-1]} for p in self.files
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
    assert ("entry", "2", srv.VISTA_LOGS) in volume.asked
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
    ([_mail(DBX, orphan=True, body_preview=None)], [DBX, OST], True, True, "recovered"),  # an .ost elsewhere
    ([_mail(OST)], [], True, True, "outlook"),  # the page's own store: no find needed
    ([_mail(OST)], [OST], False, False, None),  # no Windows.edb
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
        assert not [a for a in volume.asked if a[0] == "find"]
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
        assert out["next_calls"][0] == {"tool": "cdexp_run_analysis", "why": srv.NEXT_WHY["sticky-notes-run"],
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
    _job(monkeypatch, rows, "journal", [])
    first = await call("cdexp_job_results", job_id="1-1", limit=1)
    again = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert first["burn_note"] == srv.BURN_NOTE and again["burn_note"] == srv.BURN_NOTE_AGAIN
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
    for help_, words in (("ext-deleted", "commit times, first and last"), ("udf-history", "inside")):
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
                  "more than 60 s", "process, user, log, record", "No options", "untrusted"):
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

    async def get(*segments, params=None):
        return {"found": json.loads(json.dumps(found))}, {}

    monkeypatch.setattr(srv.client, "get", get)
    assert ((await call("cdexp_timezone", disk="pc", volume="2")).get("clock_note") == srv.CLOCK_NOTE) == noted
    found[0]["source"] = "Unix zoneinfo"  # not a Windows clock's log
    assert "clock_note" not in await call("cdexp_timezone", disk="pc", volume="2")

    async def post(*segments, body=None):
        return {"name": "inner-1", "volumes": [{"label": "0", "fs_type": "ntfs"}]}

    monkeypatch.setattr(srv.client, "post", post)
    opened = await call("cdexp_open_inner", disk="case", volume="0", path="/a.vhd")
    assert (opened.get("clock_note") == srv.CLOCK_NOTE) == noted and opened["times_note"]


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
