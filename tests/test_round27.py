"""Fixes from eval round 27: next_calls from a finished job's rows, not only the page shown; search-index's why from
cdexp's indexed_only count, or a gap the agent can see; doc-meta with recovered offered on a recovery's documents;
google-drive on a shadow copy saying what it adds; packages offered on Linux volumes; a capped search_files refusal
with a narrowed call; journal's name as one pattern; burn and clock notes without evtx on Windows XP; joined name
cells cut by whole entries; doc-meta's recovered named where carved files are."""
from __future__ import annotations

import json

import pytest
from conftest import ToolFailed, _indexed
from test_round26 import BURN, EVIDENCE, GONE, Volume, _done, _features, _job, _kinds

import clouddiskexplorer_mcp.server as srv

STICKY = "/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"
OST = "/Users/a/AppData/Local/Microsoft/Outlook/a@b.ost"


class FsVolume(Volume):
    """A Volume whose disk lists each volume's fs_type, and whose entry route answers for `present` paths."""

    def __init__(self, fs_type: str, present=(), dirs=(), **kwargs):
        super().__init__(**kwargs)
        self.fs_type, self.present, self.dirs = fs_type, set(present), set(dirs)

    def answer(self, segments, params):
        if segments[:1] == ("disks",) and len(segments) == 2:
            return {"volumes": [{"label": v, "size": 1 << 20, "fs_type": self.fs_type} for v in self.volumes]}, {}
        if segments[-1] == "entry" and params["path"] in self.present | self.dirs:
            self.asked.append(("entry", segments[3], params["path"]))
            return {"path": params["path"], "kind": "dir" if params["path"] in self.dirs else "file"}, {}
        return super().answer(segments, params)


def _count_reads(monkeypatch) -> list[tuple[int, int]]:
    """The (offset, limit) of every result read, from here on."""
    reads: list[tuple[int, int]] = []
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments[:1] == ("jobs",) and segments[-1] == "result":
            reads.append((int(params["offset"]), int(params["limit"])))
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    return reads


# -- 1: next_calls from the job's rows, whatever the page shows -------------------------------------------------------

def _prefetch_rows(n: int, sticky_at: int) -> list[dict]:
    return [{"executable": "STIKYNOT.EXE" if i == sticky_at else f"APP{i}.EXE", "run_count": i} for i in range(n)]


async def test_a_finished_job_offers_what_rows_past_its_first_page_call_for(call, monkeypatch):
    # StikyNot.exe is row 250: past the 200 rows _finished reads for its columns.
    _job(monkeypatch, _prefetch_rows(300, 250), "prefetch", ["sticky-notes"], Volume(files=[STICKY]))
    reads = _count_reads(monkeypatch)
    assert _kinds(await srv._finished(_done("prefetch"))) == ["sticky-notes"]
    scanned = len(reads)
    assert _kinds(await srv._finished(_done("prefetch"))) == ["sticky-notes"]
    assert len(reads) == scanned + 1  # the job's rows are scanned once: only the columns' read again


async def test_job_results_at_offset_0_offer_the_jobs_calls_whatever_where_and_columns_show(call, monkeypatch):
    _job(monkeypatch, _prefetch_rows(300, 250), "prefetch", ["sticky-notes"], Volume(files=[STICKY]))
    out = await call("cdexp_job_results", job_id="1-1", where={"executable": "APP1.EXE"}, columns=["run_count"])
    assert out["matched"] == 1 and _kinds(out) == ["sticky-notes"]
    assert EVIDENCE not in json.dumps(out["next_calls"])
    # Past offset 0, a page offers only what its own rows call for.
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1", offset=1, limit=5)


async def test_the_job_scan_is_bounded_and_still_gated(call, monkeypatch):
    # No StickyNotes.snt where sticky-notes reads it: the job's rows call for it, the volume does not fit it.
    _job(monkeypatch, _prefetch_rows(300, 250), "prefetch", ["sticky-notes"], Volume())
    assert "next_calls" not in await srv._finished(_done("prefetch"))
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 100)
    monkeypatch.setattr(srv, "_job_wanted", {})
    monkeypatch.setattr(srv, "_has_cache", {})
    _job(monkeypatch, _prefetch_rows(300, 250), "prefetch", ["sticky-notes"], Volume(files=[STICKY]))
    reads = _count_reads(monkeypatch)
    assert "next_calls" not in await srv._finished(_done("prefetch"))  # row 250 is past the bound
    assert (0, 100) in reads and not any(at >= 100 for at, _ in reads)  # rows past the bound are never read
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 300)
    monkeypatch.setattr(srv, "_job_wanted", {})
    assert _kinds(await srv._finished(_done("prefetch"))) == ["sticky-notes"]  # the same volume, within the bound


async def test_merged_pages_keep_one_call_per_arguments(call, monkeypatch):
    rows = [{"path": BURN}] * 2 + [{"target_path": "D:\\" + EVIDENCE, "drive_type": "CD-ROM"}] * 2
    _job(monkeypatch, rows, "lnk", ["evtx"], Volume(entries=[srv.VISTA_LOGS]))
    monkeypatch.setattr(srv, "RESULT_MAX", 2)  # four rows in two pages, each calling for evtx its own way
    out = await srv._finished(_done("lnk"))
    assert _kinds(out) == ["evtx"] and out["next_calls"][0]["why"] == srv.NEXT_WHY["evtx"]


# -- 2: search-index's why from indexed_only, or a gap the agent can see ----------------------------------------------

def _message(**row) -> dict:
    return {"store": OST, "folder": "Inbox", "orphan": False, "subject": EVIDENCE, "body": "filled",
            "body_preview": "filled", "body_format": "text (Windows Search's index)", "note": None, **row}


@pytest.mark.parametrize("indexed_only", [3, 0, None])
async def test_search_index_why_states_cdexps_indexed_only_count(call, monkeypatch, indexed_only):
    summary = {"notes": ["a note"], **({"indexed_only": indexed_only} if indexed_only is not None else {})}
    _job(monkeypatch, [_message(), _message(folder="(unused space)")], "mail", ["search-index"],
         Volume(entries=[srv.SEARCH_DB_DEFAULT]), summary=summary)
    for out in (await call("cdexp_job_results", job_id="1-1", where={"subject": "matches nothing"}),
                await call("cdexp_job_results", job_id="1-1", columns=["subject"]),
                await srv._finished(_done("mail"))):
        if indexed_only == 0:  # cdexp compared: the index holds no message these rows lack
            assert "next_calls" not in out
            continue
        assert _kinds(out) == ["search-index"]
        why = out["next_calls"][0]["why"]
        if indexed_only:
            assert why == srv.NEXT_WHY["search-index-indexed-only"].format(n=3)
            assert "holds 3 Outlook message(s) that match none" in why
        else:
            assert why == srv.NEXT_WHY["search-index"]


def test_the_generic_search_index_why_claims_no_missing_text():
    why = srv.NEXT_WHY["search-index"]
    assert "no text" not in why and "no recipients" not in why
    assert "deleted from the store and the volume" in why and "fill only the recovered messages" in why


# -- 3: doc-meta with recovered on a recovery's documents -------------------------------------------------------------

DOC_FEATURES = ["doc-meta", "doc-meta-recovered"]
DOC_CALL = {"disk": "pc", "volume": "2", "kind": "doc-meta", "options": {"recovered": True}}


@pytest.mark.parametrize("analysis, fs_type, row, features, offered", [
    ("fat-orphans", "fat", {"path": f"/D/{EVIDENCE}.amr", "file_type": "Word document (Office 97-2003)"},
     DOC_FEATURES, True),
    ("udf-history", "udf", {"path": f"/de/{EVIDENCE}.PPTX", "file_type": None}, DOC_FEATURES, True),
    ("ext-deleted", "ext", {"likely_name": f"{EVIDENCE}.pdf", "file_type": None}, DOC_FEATURES, True),
    ("fat-orphans", "exfat", {"path": "/a.bin", "file_type": "PDF document"}, DOC_FEATURES, True),
    ("fat-orphans", "fat", {"path": "/a.jpg", "file_type": "JPEG image"}, DOC_FEATURES, False),
    ("fat-orphans", "fat", {"path": "/a.doc", "file_type": None}, ["doc-meta"], False),  # recovered not declared
    ("f2fs-deleted", "f2fs", {"path": "/a.doc", "file_type": None}, DOC_FEATURES, False),  # no recovery to run
    ("journal", "ntfs", {"path": "/a.doc"}, DOC_FEATURES, False),  # not a recovery's rows
])
async def test_a_recoverys_documents_call_for_doc_meta_recovered(call, monkeypatch, analysis, fs_type, row,
                                                                 features, offered):
    _job(monkeypatch, [{"path": "/x.txt", "file_type": "text"}, row], analysis, features, FsVolume(fs_type))
    for out in (await srv._finished(_done(analysis)), await call("cdexp_job_results", job_id="1-1")):
        made = [c["arguments"] for c in out.get("next_calls", [])]
        assert made == ([DOC_CALL] if offered else [])
        if offered:
            assert out["next_calls"][0]["why"] == srv.NEXT_WHY["doc-meta-recovered"]
            assert EVIDENCE not in json.dumps(out["next_calls"])


def test_doc_meta_notes_say_it_reads_recovered_files():
    for text in (srv.RECOVERED_NOT_INDEXED, srv.DOC_META_EMPTY_NOTE, srv.DOC_META_BY_CONTENT_EMPTY_NOTE):
        assert "doc-meta still reads the documents among them with recovered: true" in text
    assert "carved files with no path too" in srv.DOC_META_RECOVERED_FIRST
    assert "recovered: true" in srv.INSTRUCTIONS and len(srv.INSTRUCTIONS) < 3896


# -- 4: google-drive on a shadow copy says what it adds, on the status too ---------------------------------------------

async def test_the_shadow_copy_offer_says_what_it_adds(call, monkeypatch):
    _job(monkeypatch, [{"event": EVIDENCE}], "google-drive", ["google-drive"], Volume(volumes=["2", "2@vss1"]),
         summary=GONE)
    for out in (await srv._finished(_done("google-drive")), await call("cdexp_job_results", job_id="1-1")):
        assert [c["arguments"] for c in out["next_calls"]] == [{"disk": "pc", "volume": "2@vss1",
                                                                "kind": "google-drive"}]
        why = out["next_calls"][0]["why"]
        assert why == srv.NEXT_WHY["google-drive-shadow"]
        for words in ("snapshot.db", "sync_config.db", "live", "signed-in account", "cloud and local entry"):
            assert words in why, words


# -- 5: packages on Linux volumes -------------------------------------------------------------------------------------

@pytest.mark.parametrize("fs_type, present, features, rows, offered", [
    ("ext", [], ["packages"], [{"path": "/var/log/x"}], "dir"),  # a folder named status: not dpkg's file
    ("ext", ["/var/lib/dpkg/status"], ["packages"], [{"path": "/var/log/apt", "kind": "dir"}], True),
    ("xfs", ["/var/lib/rpm/rpmdb.sqlite"], ["packages"], [{"path": "/var/lib/" + EVIDENCE}], True),
    ("ext", [], ["packages"], [{"path": "/var/log/syslog"}], False),  # nothing packages reads
    ("ntfs", ["/var/lib/dpkg/status"], ["packages"], [{"path": "/var/log/x"}], False),
    ("ext", ["/var/lib/dpkg/status"], [], [{"path": "/var/log/x"}], False),  # not declared
    ("ext", ["/var/lib/dpkg/status"], ["packages"], [{"path": "/home/a/var/log"}], False),
])
async def test_ls_and_find_of_var_log_or_lib_offer_packages(call, monkeypatch, fs_type, present, features, rows,
                                                            offered):
    volume = FsVolume(fs_type, present, dirs=["/var/lib/dpkg/status"] if offered == "dir" else [])
    offered = offered is True

    async def get(*segments, params=None):
        return volume.answer(segments, params)

    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, features)
    out = await srv._next_calls(rows, "lx", "2")
    assert [c["arguments"] for c in out.get("next_calls", [])] == (
        [{"disk": "lx", "volume": "2", "kind": "packages"}] if offered else [])
    if offered:
        assert out["next_calls"][0]["why"] == srv.NEXT_WHY["packages"]


async def test_linux_triage_offers_packages_where_dpkg_is(call, monkeypatch):
    await _indexed(call, "linux")
    real_get = srv.client.get
    present = {"/var/lib/dpkg/status"}

    async def get(*segments, params=None):
        if segments[-1] == "entry" and (params or {}).get("path") in present:
            return {"path": params["path"], "kind": "file"}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_server_filters", {})  # decided per cdexp process: not left to later tests
    _features(monkeypatch, ["packages", "find-filters"])
    out = await call("cdexp_triage", disk="linux", volume="0")
    assert [c["arguments"] for c in out["next_calls"]] == [{"disk": "linux", "volume": "0", "kind": "packages"}]
    present.clear()
    monkeypatch.setattr(srv, "_has_cache", {})
    assert "next_calls" not in await call("cdexp_triage", disk="linux", volume="0")


# -- 6: a capped search_files refusal with a narrowed call ------------------------------------------------------------

@pytest.mark.parametrize("live_capped", [False, True])
async def test_a_capped_search_files_refusal_gives_the_live_only_call(call, monkeypatch, live_capped):
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] == "find":
            capped = params.get("deleted") != "0" or live_capped
            return [{"path": f"/a/{i}.txt", "kind": "file", "size": 1} for i in range(3)], \
                {"X-Cdexp-Truncated": "1" if capped else "0"}
        return await real_get(*segments, params=params)

    async def search_stream(*args, **kwargs):
        return 1, True, None, [], {"utf16": False}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_search_stream", search_stream)
    monkeypatch.setattr(srv, "_server_filters", {})
    _features(monkeypatch, ["find-filters"])
    given = {"disk": "meta", "volume": "0", "pattern": ["a", "b"], "under": "/Users/x", "exclude": "*/Cache/*",
             "regex": False, "max_files": 500, "context": 40}
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", **given)
    text = str(refused.value)
    assert srv.SEARCH_FILES_CAPPED in text
    if live_capped:
        assert srv.SEARCH_FILES_NARROWED not in text
        return
    narrowed = json.loads(text.split(srv.SEARCH_FILES_NARROWED, 1)[1])
    assert narrowed == {"tool": "cdexp_search_files",
                        "arguments": {**{k: v for k, v in given.items() if k != "regex"}, "deleted": "exclude"}}
    out = await call(narrowed["tool"], **narrowed["arguments"])  # ready to run as it is
    assert out["files_scanned"] == 3
    with pytest.raises(ToolFailed) as again:
        await call("cdexp_search_files", **{**given, "deleted": "only"})
    assert srv.SEARCH_FILES_NARROWED not in str(again.value)  # "only" asks for what exclude leaves out


@pytest.mark.parametrize("deleted", ["exclude", "only"])
async def test_no_narrowed_call_unless_deleted_is_included(call, monkeypatch, deleted):
    async def select(*args, **kwargs):
        return [], True, True

    monkeypatch.setattr(srv, "_select", select)
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="x", deleted=deleted)
    assert srv.SEARCH_FILES_CAPPED in str(refused.value) and srv.SEARCH_FILES_NARROWED not in str(refused.value)


# -- 7: journal's name is one pattern ---------------------------------------------------------------------------------

# cdexp a067ed9: journal's name takes a list. A one-name list goes as text, which an older cdexp takes too.

@pytest.mark.parametrize("name, sent", [(["*secret*", "a*"], ["*secret*", "a*"]), (["*secret*"], "*secret*"),
                                        ("*secret*", "*secret*")])
async def test_journal_name_takes_a_pattern_or_a_list(call, monkeypatch, name, sent):
    posted: list = []

    async def post(*segments, body=None):
        posted.append(body)
        return {"id": 1, "kind": "analysis", "status": "running", "analysis": "journal"}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["journal-under"])
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="journal",
               options={"name": name, "under": "/Users"})
    assert posted[-1]["name"] == sent


@pytest.mark.parametrize("name", [[], ["a", ""], ["a", 1], [""], "  ", ["x"] * (srv.NAMES_MAX + 1)])
def test_journal_name_refuses_what_is_not_patterns(name):
    with pytest.raises(srv.ToolError, match="journal name: a file name pattern.*a067ed9"):
        srv._check_options("journal", {"name": name}, set())


def test_journal_help_names_the_list():
    assert "name: glob, or a list of them (any one matching; cdexp a067ed9+)" in srv.ANALYSIS_HELP["journal"]


# -- cdexp's clock-changes windows, timezone history and evtx decoded column -------------------------------------------

def test_clock_changes_help_names_events_in_window():
    text = srv.ANALYSIS_HELP["clock-changes"]
    for words in ("events_in_window (cdexp 37dd34f+", "summary.events_in_windows", "200,000",
                  "process, user, log, record"):
        assert words in text, words


ZONE_A, ZONE_B = EVIDENCE + " Standard Time", "Other " + EVIDENCE


async def test_timezone_passes_history_through_and_points_at_it_by_index(call, monkeypatch):
    _features(monkeypatch, ["timezone"])
    history = [{"zone": ZONE_A, "offset": -480, "first": "1426982400000000000", "last": "1426982400000000000",
                "first_record": 521, "last_record": 521, "events": 1},
               {"zone": ZONE_B, "offset": -300, "first": "1427068800000000000", "last": "1427241600000000000",
                "first_record": 646, "last_record": 1464, "events": 3}]
    changed = {"from": ZONE_A, "to": ZONE_B, "last_seen": "1426982400000000000", "last_record": 521,
               "first_after": "1427068800000000000", "first_record_after": 646}
    found = [{"source": "Windows registry", "location": "system", "name": ZONE_B, "standard_offset": -300,
              "history": history, "earlier": [{"remains": "x", "candidates": [{"name": ZONE_A}], "changed": changed}]}]

    async def get(*segments, params=None):
        if segments[-1] == "timezone":
            return {"found": json.loads(json.dumps(found))}, {}
        return Volume().answer(segments, params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_timezone", disk="pc", volume="2")
    assert out["_untrusted"] == srv.UNTRUSTED
    got = out["found"][0]
    assert [r["zone"] for r in got["history"]] == [ZONE_A, ZONE_B]
    assert got["history"][0]["first_utc"] == "2015-03-22T00:00:00Z" and got["history"][1]["offset_utc"] == "UTC-05:00"
    assert got["earlier"][0]["changed"]["first_after_utc"] == "2015-03-23T00:00:00Z"
    assert srv.TIMEZONE_CHANGED_CAUTION.format(i=0, j=0) in out["caution"]
    assert srv.TIMEZONE_HISTORY_CAUTION.format(i=0, n=2) in out["caution"]
    assert out["history_note"] == srv.TIMEZONE_HISTORY_NOTE and "clock-changes" in srv.TIMEZONE_HISTORY_NOTE
    assert EVIDENCE not in out["caution"] + out["history_note"] + out["use"]  # zone names only as data
    found[0]["history"] = history[1:]  # one zone throughout: nothing changed
    found[0]["earlier"] = []
    out = await call("cdexp_timezone", disk="pc", volume="2")
    assert "caution" not in out and out["history_note"]
    del found[0]["history"]
    assert "history_note" not in await call("cdexp_timezone", disk="pc", volume="2")


def test_burn_texts_name_the_decoded_column_and_keep_the_burn_an_inference():
    for text in (srv.BURN_NOTE, srv.NEXT_WHY["evtx"]):
        assert "decoded column" in text and "exclusive access" in text and "caller" in text
    assert "a burn is still an inference" in srv.BURN_NOTE
    assert "decoded (cdexp eacb154+" in srv.ANALYSIS_HELP["evtx"]


# -- 8: burn and clock notes without evtx on Windows XP ---------------------------------------------------------------

@pytest.mark.parametrize("row, full, xp", [
    ({"target_path": "D:\\" + EVIDENCE, "drive_type": "CD-ROM"}, srv.BURN_CDROM_NOTE, srv.BURN_CDROM_NOTE_XP),
    ({"path": BURN}, srv.BURN_NOTE, srv.BURN_NOTE_XP),
])
@pytest.mark.parametrize("vista", [True, False, None])  # None: the check cannot be answered
async def test_burn_note_names_evtx_only_on_vista_and_later(call, monkeypatch, row, full, xp, vista):
    volume = _job(monkeypatch, [row], "lnk", [], Volume(entries=[srv.VISTA_LOGS] if vista else [],
                                                        broken=vista is None))
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["burn_note"] == (xp if vista is False else full)
    assert ("kind evtx" in out["burn_note"]) == (vista is not False)
    volume.broken = False
    monkeypatch.setattr(srv, "_burn_noted", {})
    assert (await srv._finished(_done("lnk")))["burn_note"] == (full if vista else xp)


@pytest.mark.parametrize("vista", [True, False])
async def test_clock_note_only_where_the_evtx_logs_are(call, monkeypatch, vista):
    _features(monkeypatch, ["clock-changes", "timezone", "open-inner"])
    found = [{"source": "Windows registry", "location": "system", "name": "UTC", "standard_offset": 0}]
    volume = Volume(entries=[srv.VISTA_LOGS] if vista else [])

    async def get(*segments, params=None):
        if segments[-1] == "timezone":
            return {"found": json.loads(json.dumps(found))}, {}
        return volume.answer(segments, params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_timezone", disk="pc", volume="2")
    assert out.get("clock_note") == (srv.CLOCK_NOTE if vista else None)

    async def post(*segments, body=None):
        return {"name": "inner-1", "volumes": [{"label": "0", "fs_type": "ntfs"}]}

    monkeypatch.setattr(srv.client, "post", post)
    opened = await call("cdexp_open_inner", disk="case", volume="0", path="/a.vhd")
    assert opened["clock_note"] == srv.CLOCK_NOTE_WHERE and "Vista or later" in srv.CLOCK_NOTE_WHERE


# -- 9: joined name cells cut by whole entries ------------------------------------------------------------------------

EARLY = "gshadow (dir block 7, live then, sequence 22, committed 2016-04-16T10:00:00.000000000Z)"
EARLY2 = "gshadow.lock (dir block 7, deleted, sequence 22, committed 2016-04-16T10:00:01.000000000Z)"
LATE = "dhcp.conf [likely its name when deleted] (dir block 9, deleted, sequence 900, committed 2019-10-05T11:11:30Z)"
LIKELY_FROM = "the only name first seen after this inode's file was made (2019-10-05T11:11:29Z); " + "x" * 300


def test_names_are_cut_by_whole_entries_nearest_the_rows_times():
    row = {"inode": 1, "created": "2019-10-05T11:11:29.000000000Z", "names": " | ".join([EARLY, LATE, EARLY2]),
           "likely_from": LIKELY_FROM, "recovery": "y" * 300}
    (shown,), cut = srv._cut_cells([row], len(LATE) + 10)
    assert shown["names"] == LATE + " [2 of 3 entries left out" + srv.CELL_CUT_MARK + "]"
    assert shown["likely_from"] == LIKELY_FROM  # never cut
    assert shown["recovery"].endswith(srv.CELL_CUT_MARK) and cut == 2
    # Room for two: the two nearest, in their own order.
    (shown,), _ = srv._cut_cells([row], len(EARLY2) + len(LATE) + 3)
    assert shown["names"] == LATE + " | " + EARLY2 + " [1 of 3 entries left out" + srv.CELL_CUT_MARK + "]"


def test_joined_cells_without_times_keep_their_last_entries():
    row = {"earlier_names": " | ".join(f"name{i:02d}" for i in range(10))}
    (shown,), _ = srv._cut_cells([row], 20)
    assert shown["earlier_names"] == "name08 | name09 [8 of 10 entries left out" + srv.CELL_CUT_MARK + "]"
    one = {"names": "a" * 50 + " | " + "b" * 50}  # one entry longer than the cut alone: cut, and counted
    (shown,), _ = srv._cut_cells([one], 20)
    assert shown["names"] == "b" * 20 + srv.CELL_CUT_MARK + " [1 of 2 entries left out" + srv.CELL_CUT_MARK + "]"


# -- item 10: slack layout, EA values in stat, timeline fractions, check-times records --------------------------------

async def test_read_file_slack_gives_where_the_slack_lies(call, indexed_meta, expected_meta):
    size = expected_meta["slack"]["/slack.bin"]["size"]
    slack = await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/slack.bin", variant="slack",
                       max_bytes=1 << 20)
    layout = slack["slack"]
    assert layout["file_end"] == size and layout["slack_bytes"] == slack["bytes"]
    assert layout["cluster_end"] == size + slack["bytes"] and layout["read_whole"] is True
    assert layout["nonzero_count"] == slack["nonzero"] and layout["sector_size"] in (512, 4096)
    plain = await call("cdexp_read_file", disk=indexed_meta, volume="0", path="/slack.bin")
    assert "slack" not in plain


@pytest.mark.parametrize("header, layout", [
    ('{"file_end": 10, "slack_bytes": 502, "read_whole": true, "extra": "x"}',
     {"file_end": 10, "slack_bytes": 502, "read_whole": True}),
    ('{"file_end": true, "slack_bytes": "502", "sector_end": -1, "read_whole": 1}', None),  # never coerced
    ('{"file_end": 1.5}', None), ("[1]", None), ("not json", None), (None, None),
    ('{"file_end": 10' + " " * 5000 + "}", None),  # a header longer than any layout is not read
])
def test_the_slack_header_is_read_strictly(header, layout):
    assert srv._slack_layout(header) == layout


def _stat_with(monkeypatch, eas):
    async def get(*segments, params=None):
        return {"path": "/a", "ntfs": {"eas": json.loads(json.dumps(eas)), "ea_size": 1}}, {}

    monkeypatch.setattr(srv.client, "get", get)


async def test_stat_keeps_ea_values_and_hashes_within_a_page(call, monkeypatch):
    few = [{"name": "$LXUID", "size": 4, "sha256": "ab" * 32, "value_hex": "e8030000", "preview": "...."}]
    _stat_with(monkeypatch, few)
    out = await call("cdexp_stat", disk="ntfs", volume="0", path="/a")
    assert out["entry"]["ntfs"]["eas"] == few and "ea_values_left_out" not in out and out["_untrusted"]
    many = [{"name": f"EA{i}", "size": 4096, "sha256": f"{i:02x}" * 32, "value_hex": "41" * (4096 - i),
             "preview": "AAAA"} for i in range(12)]
    _stat_with(monkeypatch, many)
    out = await call("cdexp_stat", disk="ntfs", volume="0", path="/a")
    eas = out["entry"]["ntfs"]["eas"]
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET and out["ea_values_note"] == srv.EA_VALUES_NOTE
    gone = [ea["name"] for ea in eas if "value_hex" not in ea]
    assert len(gone) == out["ea_values_left_out"] and 0 < len(gone) < 12
    assert gone == [f"EA{i}" for i in range(len(gone))]  # the longest first
    assert all(ea["sha256"] == f"{i:02x}" * 32 for i, ea in enumerate(eas))  # every hash kept
    assert "value_hex whole up to 4 KiB" in srv.cdexp_stat.__doc__


def test_timeline_fractions_and_check_times_records():
    srv._check_options("timeline", {"fractions": True, "deleted": False}, set())
    for options in ({"fractions": "yes"}, {"deleted": 1}):
        with pytest.raises(srv.ToolError, match="timeline .*: true or false"):
            srv._check_options("timeline", options, set())
    assert "fractions: bool (cdexp c000ae1+" in srv.ANALYSIS_HELP["timeline"]
    assert '"records" (cdexp efa0fce+' in srv.ANALYSIS_HELP["check-times"]
    assert "nothing independent" in srv.ANALYSIS_HELP["check-times"]
