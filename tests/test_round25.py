"""Fixes from eval round 25: pointers that give the exact next call (search-index, evtx cdrom, sticky-notes,
google-drive), notes that columns left out, not_contains on text, CLI words in result text, mail on one empty store
file, whether a costly disk's source is local, and kind google-drive."""
from __future__ import annotations

import json
import re

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(srv, "_saved_sources", None)
    monkeypatch.setattr(srv, "_cost_tokens", {})
    monkeypatch.setattr(srv, "_search_pace", {})
    monkeypatch.setattr(srv, "_job_options", {})
    monkeypatch.setattr(srv, "_burn_noted", {})

    async def has(_disk, _volume, _need):  # round 26's checks of the volume (tests/test_round26.py) all pass here
        return True

    monkeypatch.setattr(srv, "_volume_has", has)


def _features(monkeypatch, features: list[str]) -> None:
    async def feats():
        return features

    monkeypatch.setattr(srv, "_features", feats)


# A word from the rows' own text that must never reach next_calls.
EVIDENCE = "secretword"


def _job(monkeypatch, rows: list[dict], analysis: str, features: list[str] | None = None,
         place: tuple[str, str] = ("pc", "2")):
    """A finished job on disk `place[0]`, volume `place[1]`, whose result holds rows."""
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [{"id": 1, "kind": "analysis", "analysis": analysis, "disk": place[0], "volume": place[1]}], {}
        at, limit = int(params["offset"]), int(params["limit"])
        return {"analysis": analysis, "total": len(rows), "offset": at,
                "columns": [{"key": k, "label": k} for k in (list(rows[0]) if rows else [])],
                "rows": rows[at:at + limit], "summary": {"notes": ["a note"], "lines": 1}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, features or [])


def _kinds(out: dict) -> list[str]:
    return [c["arguments"]["kind"] for c in out.get("next_calls", [])]


def _done(analysis: str, disk: str = "pc", volume: str = "2") -> dict:
    return {"id": "1-1", "kind": "analysis", "status": "done", "analysis": analysis, "disk": disk, "volume": volume,
            "result": {"rows": 1}}


# -- 1a: recovered mail, or Outlook mail, gives the search-index call ------------------------------------------------

def _mail(store: str, **row) -> dict:
    return {"store": store, "folder": "Inbox", "orphan": False, "subject": EVIDENCE, "body": None,
            "body_preview": "hello", "note": None, **row}


@pytest.mark.parametrize("row, wanted", [
    (_mail("/Users/a/AppData/Local/Microsoft/Outlook/a.ost"), True),  # Outlook: on any page
    (_mail("/x/a.ost", folder="(unused space)", body_preview=None), True),  # recovered, no text
    (_mail("/x/a.pst", orphan=True, body_preview=""), True),
    # Round 26's review: an Outlook Express orphan is no message Windows Search's mapi15 holds.
    (_mail("/x/Inbox.dbx", folder="(unused space)", body_preview=None), False),
    (_mail("/x/Inbox.dbx", orphan=True, body_preview=""), False),
    (_mail("/x/Inbox.dbx", orphan=True, body_preview="text kept"), False),  # recovered with its text
    (_mail("/home/a/.thunderbird/x/Mail/Inbox"), False),
])
async def test_a_mail_page_gives_the_search_index_call_ready_to_pass(call, monkeypatch, row, wanted):
    rows = [_mail("/home/a/.thunderbird/x/Mail/Inbox"), row]
    _job(monkeypatch, rows, "mail", ["search-index"])
    out = await call("cdexp_job_results", job_id="1-1", offset=1)  # not the first page: search_index_note is not here
    assert "search_index_note" not in out
    if not wanted:
        assert "next_calls" not in out
        return
    # Round 26: a message recovered with no text gives the why in its own terms, with the count.
    why = (srv.NEXT_WHY["search-index-recovered"].format(n=1) if srv._recovered_without_text([row])
           else srv.NEXT_WHY["search-index"])
    assert out["next_calls"] == [{"tool": "cdexp_run_analysis", "why": why, "arguments": {
        "disk": "pc", "volume": "2", "kind": "search-index", "options": {"stores": ["mapi15"]}}}]
    assert out["next_calls_note"] == srv.NEXT_CALLS_NOTE and EVIDENCE not in json.dumps(out["next_calls"])
    # The same with columns that leave out every column the test reads, and on the finished job.
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject"])
    assert _kinds(out) == ["search-index"]
    assert _kinds(await srv._finished(_done("mail"))) == ["search-index"]
    _job(monkeypatch, rows, "mail", [])  # not declared: no call
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")


async def test_next_calls_are_copies_and_never_fail_a_call(call, monkeypatch):
    _job(monkeypatch, [_mail("/a.pst")], "mail", ["search-index"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert srv.NEXT_OPTIONS["search-index"] == {"stores": ["mapi15"]}
    call_one = srv._next_call("pc", "2", "search-index")
    call_one["arguments"]["options"]["stores"].append("x")
    assert srv.NEXT_OPTIONS["search-index"] == {"stores": ["mapi15"]}  # the constant is not shared out
    assert out["next_calls"][0]["arguments"]["disk"] == "pc"

    async def broken(job_id):
        raise RuntimeError("no")

    monkeypatch.setattr(srv, "_job_place", broken)
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")


# -- 1b: burning staging rows (or a CD-ROM target) give evtx with providers cdrom ------------------------------------

BURN = "C:\\Users\\a\\AppData\\Local\\Microsoft\\Windows\\Burn\\Burn\\" + EVIDENCE + ".jpg"


@pytest.mark.parametrize("analysis, row, wanted", [
    ("recycle-bin", {"original_path": BURN}, True),
    ("journal", {"path": "/Users/a/AppData/Local/Microsoft/Windows/Burn/Burn/DAT1.tmp"}, True),
    ("lnk", {"target_path": "D:\\" + EVIDENCE + ".txt", "drive_type": "CD-ROM"}, True),
    ("journal", {"path": "/Users/a/Pictures/Burn/Burn.jpg"}, False),
])
async def test_burn_rows_give_the_evtx_cdrom_call(call, monkeypatch, analysis, row, wanted):
    _job(monkeypatch, [row], analysis, ["evtx"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert "burn_note" in out if wanted else "burn_note" not in out  # the note is kept
    if not wanted:
        assert "next_calls" not in out
        return
    assert out["next_calls"][0]["arguments"] == {"disk": "pc", "volume": "2", "kind": "evtx",
                                                 "options": {"providers": ["cdrom"]}}
    # A CD-ROM target alone says a disc was read: the why is hedged as BURN_CDROM_NOTE is.
    assert out["next_calls"][0]["why"] == srv.NEXT_WHY["evtx-read" if "drive_type" in row else "evtx"]
    assert "was read here" in srv.NEXT_WHY["evtx-read"] and "if one was made" in srv.NEXT_WHY["evtx-read"]
    assert EVIDENCE not in json.dumps(out["next_calls"])
    assert _kinds(await srv._finished(_done(analysis))) == ["evtx"]
    _job(monkeypatch, [row], analysis, [])
    assert "next_calls" not in await call("cdexp_job_results", job_id="1-1")


def _listing(monkeypatch, rows: list[dict], features: list[str]):
    real_get = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] in ("find", "ls"):
            return rows, {"X-Cdexp-Truncated": "0"}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, features)


# -- 1c and 7: StickyNotes.snt and Google Drive's folder in ls and find ------------------------------------------------

STICKY = "/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"
GDRIVE = "/Users/a/AppData/Local/Google/Drive/user_default/sync_log.log"


@pytest.mark.parametrize("path, kind", [
    (STICKY, "sticky-notes"),
    (STICKY.upper(), "sticky-notes"),
    ("C:\\Users\\a\\AppData\\Roaming\\Microsoft\\Sticky Notes\\StickyNotes.snt", "sticky-notes"),  # lnk, recycle-bin
    ("/Documents and Settings/a/Application Data/Microsoft/Sticky Notes/StickyNotes.snt", "sticky-notes"),
    (STICKY + ".bak", None),
    (GDRIVE, "google-drive"),
    ("/Users/a/AppData/Local/Google/Drive/user_default/snapshot.db-wal", "google-drive"),
    ("/Users/a/AppData/Local/Google/Drive", "google-drive"),  # the client's folder itself
    ("/Documents and Settings/a/Local Settings/Application Data/Google/Drive/user_default", "google-drive"),
    ("/Users/a/Library/Application Support/Google/Drive/user_default/sync_config.db", "google-drive"),
    ("/Users/a/AppData/Local/Google/Drive/user_default/cache/x.db", None),
    ("/Users/a/Google Drive/sync_log.log", None),  # the synced files' folder, not the client's
    ("/Users/a/AppData/Local/Microsoft/Windows/Burn/Burn/a.jpg", "evtx"),
])
async def test_ls_and_find_give_the_call_for_the_file_a_kind_reads(call, monkeypatch, path, kind):
    rows = [{"path": path, "kind": "file", "name": path.rsplit("/", 1)[-1]}]
    _listing(monkeypatch, rows, ["sticky-notes", "google-drive", "evtx"])
    for out in (await call("cdexp_ls", disk="meta", volume="0", path="/x"),
                await call("cdexp_find", disk="meta", volume="0", pattern="*")):
        assert _kinds(out) == ([kind] if kind else [])
        if kind:
            assert out["next_calls"][0]["arguments"]["disk"] == "meta"
            assert out["next_calls"][0]["arguments"]["volume"] == "0"
            assert ("options" in out["next_calls"][0]["arguments"]) == (kind == "evtx")
        assert "elsewhere_note" not in out
    _listing(monkeypatch, rows, [])
    assert "next_calls" not in await call("cdexp_ls", disk="meta", volume="0", path="/x")


@pytest.mark.parametrize("path, kind", [
    # Review of 6695436: files cdexp's default (ops.STICKY_FILES, ops.GDRIVE_FILES) never reads; the call passes no path.
    ("/Windows.old/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt", "sticky-notes"),
    ("/Users/a/AppData/Local/Microsoft/Sticky Notes/StickyNotes.snt", "sticky-notes"),
    ("/Windows.old/Users/a/AppData/Local/Google/Drive/user_default/sync_log.log", "google-drive"),
    ("/Users/a/Documents/Google/Drive/user_default/snapshot.db", "google-drive"),
])
async def test_a_kinds_file_elsewhere_gets_a_note_and_no_call(call, monkeypatch, path, kind):
    rows = [{"path": path, "kind": "file", "name": path.rsplit("/", 1)[-1]}]
    _listing(monkeypatch, rows, [kind])
    for out in (await call("cdexp_ls", disk="meta", volume="0", path="/x"),
                await call("cdexp_find", disk="meta", volume="0", pattern="*")):
        assert "next_calls" not in out and out["elsewhere_note"] == srv.ELSEWHERE_NOTE
        assert "Windows.old" not in json.dumps(out["elsewhere_note"])
    _listing(monkeypatch, rows + [{"path": STICKY, "kind": "file"}], ["sticky-notes", "google-drive"])
    out = await call("cdexp_ls", disk="meta", volume="0", path="/x")
    assert "sticky-notes" in _kinds(out)  # a default file beside it still gives the call
    _listing(monkeypatch, rows, [])
    assert "elsewhere_note" not in await call("cdexp_ls", disk="meta", volume="0", path="/x")


# -- review of 6695436: a diff's rows are A's ("removed") or B's (the rest) ----------------------------------------------

DIFF_ROWS = [{"change": "added", "path": "/Users/a/AppData/Local/Microsoft/Windows/Burn/Burn/DAT1.tmp"},
             {"change": "added", "path": STICKY}]


@pytest.mark.parametrize("started", [True, False])
async def test_a_diffs_next_calls_go_to_the_side_its_rows_are_on(call, monkeypatch, started):
    _job(monkeypatch, DIFF_ROWS + [{"change": "removed", "path": GDRIVE}], "diff", ["evtx", "sticky-notes", "google-drive"],
         place=("old", "2"))
    if started:
        srv._job_options["1-1"] = {"other_disk": "new", "other_volume": "1"}
    for out in (await call("cdexp_job_results", job_id="1-1"), await srv._finished(_done("diff", "old", "2"))):
        places = [(c["arguments"]["disk"], c["arguments"]["volume"], c["arguments"]["kind"]) for c in out["next_calls"]]
        assert places == [("old", "2", "google-drive")] + (
            [("new", "1", "evtx"), ("new", "1", "sticky-notes")] if started else [])
    _job(monkeypatch, DIFF_ROWS, "diff", ["evtx", "sticky-notes"], place=("old", "2"))
    out = await call("cdexp_job_results", job_id="1-1")
    assert ("next_calls" in out) == started


async def test_triage_gives_the_call_where_the_index_has_the_file(call, monkeypatch, indexed_meta):
    real_get = srv.client.get
    found = {"StickyNotes.snt": [{"path": STICKY, "kind": "file"}], "sync_log.log": []}

    async def get(*segments, params=None):
        if segments[-1] == "find" and (params or {}).get("pattern") in found:
            return found[params["pattern"]], {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    # Round 30: triage also offers XP's evtx and browser-history where the volume checks pass, which here all do
    # (_fresh); those offers are tested in tests/test_round30.py.
    monkeypatch.setattr(srv, "XP_WHYS", ())
    out = await call("cdexp_triage", disk=indexed_meta, volume="0")
    if out["fs_type"] != "ntfs":
        pytest.skip("the fixture's volume is not NTFS")
    features = await srv._features() or []
    assert _kinds(out) == (["sticky-notes"] if "sticky-notes" in features else [])
    found["sync_log.log"] = [{"path": GDRIVE, "kind": "file"}]
    _features(monkeypatch, ["sticky-notes", "google-drive"])
    out = await call("cdexp_triage", disk="meta", volume="0")
    assert _kinds(out) == ["sticky-notes", "google-drive"]
    assert srv.TRIAGE_GDRIVE in out["suggested_analyses"]
    _features(monkeypatch, [])
    assert "next_calls" not in await call("cdexp_triage", disk="meta", volume="0")


# -- 2: columns that leave note out ------------------------------------------------------------------------------------

async def test_columns_without_note_count_the_notes_left_out(call, monkeypatch):
    rows = [{"subject": "a", "note": "the index has it in Sent Items"}, {"subject": "b", "note": None},
            {"subject": "c", "note": ""}, {"subject": "d", "note": "x"}]
    _job(monkeypatch, rows, "mail")
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject"])
    assert out["notes_left_out"] == 2 and out["notes_left_out_note"] == srv.NOTES_LEFT_OUT_NOTE
    assert '"note"' in srv.NOTES_LEFT_OUT_NOTE
    assert "notes_left_out" not in await call("cdexp_job_results", job_id="1-1", columns=["subject", "note"])
    assert "notes_left_out" not in await call("cdexp_job_results", job_id="1-1")
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject"], where={"subject": "a"})
    assert out["notes_left_out"] == 1  # counted on the page shown
    assert "notes_left_out" not in await call("cdexp_job_results", job_id="1-1", columns=["subject"], offset=1, limit=2)


async def test_notes_left_out_and_next_calls_count_only_the_rows_shown(call, monkeypatch):
    # Review of 6695436: 400 notes counted on a page of 38 rows, and again on the next page.
    rows = [{"subject": "s" * 1000, "store": "/x/Inbox", "note": f"n{i}"} for i in range(400)]
    rows[-1]["store"] = "/a.pst"  # an Outlook row past the page's end
    _job(monkeypatch, rows, "mail", ["search-index"])
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject"], limit=400)
    shown = len(out["rows"])
    # Round 27: at offset 0, next_calls come from the job's rows, the Outlook row past the page's end too.
    assert shown < 399 and out["notes_left_out"] == shown and _kinds(out) == ["search-index"]
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject"], where={"subject": "s"}, limit=400)
    assert out["notes_left_out"] == len(out["rows"]) < 399
    last = await call("cdexp_job_results", job_id="1-1", columns=["subject"], offset=399)
    # Round 38, item 7: the call the job's first page offered is not repeated on a later page; it is counted.
    assert last["notes_left_out"] == 1 and _kinds(last) == [] and last["next_calls_given"] == 1


# -- 3: not_contains on a text column ---------------------------------------------------------------------------------

async def test_not_contains_on_text_leaves_out_a_cell_holding_it(call, monkeypatch):
    # Round 25 warned that not_contains on text left out only a cell equal to it whole; round 33 made it look inside.
    rows = [{"file": "/var/log/btmp", "n": 1}, {"file": "/var/log/wtmp", "n": 2}]
    _job(monkeypatch, rows, "logins")
    out = await call("cdexp_job_results", job_id="1-1", where={"file": {"not_contains": "btmp"}})
    assert [r["n"] for r in out["rows"]] == [2] and "where_contains_note" not in out
    out = await call("cdexp_job_results", job_id="1-1", where={"file": {"contains": "/var/log/btmp"}})
    assert out["matched"] == 1 and "where_contains_note" not in out
    out = await call("cdexp_job_results", job_id="1-1", where={"file": {"contains": "BTMP"}})
    assert [r["n"] for r in out["rows"]] == [1] and "where_contains_note" not in out
    # not_contains on a list column is what it is for: no note.
    _job(monkeypatch, [{"reasons": ["RENAME"]}, {"reasons": ["CLOSE"]}], "journal")
    out = await call("cdexp_job_results", job_id="1-1", where={"reasons": {"not_contains": "close"}})
    assert out["matched"] == 1 and "where_contains_note" not in out


# -- 4: CLI words in cdexp_job_result_text ----------------------------------------------------------------------------

@pytest.mark.parametrize("text, noted", [
    (b"M /VM.vmdk\n  a disk image: diff what is inside it with inner:DISK_A#/VM.vmdk inner:DISK_B#/VM.vmdk\n", True),
    (b"M /a.txt\n", False),
])
async def test_result_text_translates_cli_words(monkeypatch, text, noted):
    async def job_in(job_id):
        return "1"

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def download(segments, ticket, offset, length):
        return text[offset:offset + length], False

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "download", download)
    out = await srv.cdexp_job_result_text(job_id="1-1", format="txt", max_bytes=None, offset=0)
    assert (out.get("notes_here") == [srv.CLI_WORDS["inner:DISK_A#"]]) == noted
    assert noted or "notes_here" not in out


# -- 5: mail on one empty store file ----------------------------------------------------------------------------------

@pytest.mark.parametrize("path, noted", [
    ("/Documents and Settings/a/Identities/{1}/Microsoft/Outlook Express/Outbox.dbx", True),
    (["/x/Inbox.DBX"], True),
    ("/x/a.pst", True),
    ("/Documents and Settings/a/Identities/{1}/Microsoft/Outlook Express", False),
    (None, False),
])
async def test_a_mail_job_of_store_files_that_found_nothing_says_to_pass_the_folder(call, monkeypatch, path, noted):
    _job(monkeypatch, [], "mail")
    if path is not None:
        srv._job_options["1-1"] = {"path": path}
    out = await call("cdexp_job_results", job_id="1-1")
    assert (out.get("mail_files_note") == srv.MAIL_FILES_EMPTY_NOTE) == noted
    assert (await srv._finished(_done("mail"))).get("mail_files_note") == out.get("mail_files_note")
    for words in ("folder", "leave path out", ".dbx"):
        assert words in srv.MAIL_FILES_EMPTY_NOTE


async def test_a_mail_job_of_a_store_file_with_messages_says_nothing(call, monkeypatch):
    _job(monkeypatch, [_mail("/x/Inbox.dbx")], "mail")
    srv._job_options["1-1"] = {"path": "/x/Inbox.dbx"}
    assert "mail_files_note" not in await call("cdexp_job_results", job_id="1-1")


# -- 6: whether a costly disk's source is local, without naming it ----------------------------------------------------

@pytest.mark.parametrize("description, place", [
    ("/cases/x.E01", "local"), ("parts:/cases/x.001+/cases/x.002", "local"), ("C:\\cases\\x.vhd", "local"),
    ("https://host.example/case/x.E01", "remote"), ("URL in /home/me/sas/web01", "remote"),
    ("URL on host.example (its path is not shown)", "remote"), ("ebs://snap-1", "remote"),
    ("inner:https://host.example/x.E01#/VM.vmdk", "remote"), ("inner:/cases/x.E01#/VM.vmdk", "local"),
    ("chain:a+b", None), ("", None),
    ("parts:/cases/x.001+https://host.example/x.002", "remote"), ("chain:a+URL in /home/me/sas/b", "remote"),
    ("/cases/URL in a name.E01", "local"),  # "URL in" counts only at a part's start
    ("parents:/cases/base.vhdx#/cases/child.avhdx", "local"),
])
def test_where_a_source_is_read_from(description, place):
    assert srv._place_of(description) == place


@pytest.mark.parametrize("description, sentence", [
    ("/cases/hidden-name.001", srv.SOURCE_PLACE_NOTE["local"]),
    ("https://hidden-host.example/hidden-name.E01", srv.SOURCE_PLACE_NOTE["remote"]),
    ("chain:a+b", None),
])
async def test_cost_refusals_say_whether_the_source_is_local(call, monkeypatch, description, sentence):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")

    async def range_size(_disk, _volume, _offset, _deadline=None):
        return 5 << 30

    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "d", "description": description}], {}
        if segments == ("disks", "d"):
            return {"volumes": [{"label": "0", "size": 64 << 30}]}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv, "_range_size", range_size)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, [])
    refusals = [await srv._search_too_costly("d", "", 0, 5 << 30)]
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="d", volume="0", kind="journal")
    refusals.append(str(refused.value))
    for text in refusals:
        assert "hidden" not in text and "example" not in text  # never the source itself
        if sentence == srv.SOURCE_PLACE_NOTE["local"] and text is refusals[0]:
            # Round 31, item 7: a raw search of a local source is estimated at a local pace, and says so.
            assert "estimated for a local source" in text and not any(s in text for s in srv.SOURCE_PLACE_NOTE.values())
        elif sentence:
            assert text.endswith(". " + sentence)
        else:
            assert not any(s in text for s in srv.SOURCE_PLACE_NOTE.values())
    srv._search_pace[("d", "")] = 50e6  # a measured pace needs no word on the source
    measured = await srv._search_too_costly("d", "", 0, 5 << 30)
    assert not any(s in measured for s in srv.SOURCE_PLACE_NOTE.values())


# -- 7: kind google-drive ---------------------------------------------------------------------------------------------

async def test_google_drive_runs_where_cdexp_declares_it(call, monkeypatch):
    sent: list = []

    async def post(*segments, body=None):
        sent.append((segments, body))
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["google-drive"])
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="google-drive", options={"path": ["/Users/a"]})
    assert sent[-1] == (("disks", "ntfs", "volumes", "0", "analysis", "google-drive"), {"path": ["/Users/a"]})
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="google-drive")
    assert sent[-1][1] == {}
    with pytest.raises(ToolFailed, match="does not take"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="google-drive", options={"grep": "x"})
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="8ef887f"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="google-drive")
    assert srv.RESULT_FORMATS["google-drive"] == ["csv", "json"] and "google-drive" in srv.PATH_KINDS
    assert "google-drive" in srv.AnalysisKind.__args__


def test_google_drive_help_says_its_limits():
    text = srv.ANALYSIS_HELP["google-drive"]
    for words in ("Backup and Sync", "not DriveFS", "sync_log.log", "snapshot.db", "sync_config.db", "doc_id",
                  "mft_entry", "file_now", "MD5", "older copy", "deleted", "never shown", "every user", "untrusted"):
        assert words in text, words


@pytest.mark.parametrize("features, named", [(["google-drive"], True), ([], False)])
async def test_triage_names_google_drive_where_declared(monkeypatch, features, named):
    _features(monkeypatch, features)
    assert (srv.TRIAGE_GDRIVE in await srv._triage_newer()) == named


async def test_the_google_drive_kind_is_known_to_cdexp(call):
    # The feature and kind names are cdexp's (gui/server.py's features, gui/analysis.py's kinds), checked live.
    await call("cdexp_server_info")
    features = await srv._features() or []
    for kind, since in (("google-drive", "8ef887f"), ("free-search", "7c40051")):
        if kind not in features:
            pytest.skip(f"this cdexp is older than {since}")
        assert srv.NEWER_KINDS[kind] == since


def test_no_new_text_names_an_eval_case():
    words = json.dumps([srv.ANALYSIS_HELP["google-drive"], srv.TRIAGE_GDRIVE, srv.NEXT_CALLS_NOTE, srv.NEXT_WHY,
                        srv.NEXT_OPTIONS, srv.NOTES_LEFT_OUT_NOTE,
                        srv.MAIL_FILES_EMPTY_NOTE, srv.SOURCE_PLACE_NOTE, srv.ELSEWHERE_NOTE,
                        srv.ANALYSIS_HELP["free-search"], srv.FREE_SEARCH_POINTER, srv.ANALYSIS_HELP["ext-deleted"],
                        srv.ANALYSIS_HELP["diff"], srv.DIFF_NOISE_NOTE, srv.TIMEZONE_EARLIER_CAUTION]).casefold()
    for name in ("leakage", "hacking", "schardt", "cfreds", "nist", "ngdc", "informant", "iaman", "m57", "corpora",
                 "eval", "round", "answer"):
        assert not re.search(rf"\b{name}\b", words), name


# -- 8: kind free-search (cdexp 7c40051) ------------------------------------------------------------------------------

async def test_free_search_runs_where_declared_with_cdexps_options(call, monkeypatch):
    sent: list = []

    async def post(*segments, body=None):
        sent.append((segments, body))
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["free-search"])
    options = {"text": ["password"], "hex": ["50 4b 03 04"], "ignore_case": True, "max_bytes": 1 << 30}
    await call("cdexp_run_analysis", disk="ext", volume="0", kind="free-search", options=options)
    assert sent[-1] == (("disks", "ext", "volumes", "0", "analysis", "free-search"), options)
    for bad, words in (({}, "1 to 64 patterns"), ({"text": []}, "1 to 64 patterns"),
                       ({"text": "x"}, "given a string"), ({"text": [""]}, "free-search text"),
                       ({"text": ["x" * 4097]}, "free-search text"), ({"hex": ["abc"]}, "free-search hex"),
                       ({"hex": ["zz"]}, "free-search hex"), ({"hex": [""]}, "free-search hex"),
                       ({"hex": ["00" * 4097]}, "free-search hex"),
                       ({"text": ["x"] * 33, "hex": ["00"] * 32}, "1 to 64 patterns"),
                       ({"text": ["x"], "ignore_case": "yes"}, "ignore_case"),
                       ({"text": ["x"], "max_bytes": 0}, "max_bytes"),
                       ({"text": ["x"], "max_bytes": True}, "max_bytes"),
                       ({"text": ["x"], "path": "/"}, "does not take")):
        with pytest.raises(ToolFailed, match=words):
            await call("cdexp_run_analysis", disk="ext", volume="0", kind="free-search", options=bad)
    await call("cdexp_run_analysis", disk="ext", volume="0", kind="free-search",
               options={"text": ["x" * 4096] * 32, "hex": ["00" * 4096] * 32})  # the limits themselves pass
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="7c40051"):
        await call("cdexp_run_analysis", disk="ext", volume="0", kind="free-search", options={"text": ["x"]})
    assert srv.RESULT_FORMATS["free-search"] == ["csv", "json"] and "free-search" in srv.AnalysisKind.__args__


def test_free_search_help_says_what_a_hit_means():
    text = srv.ANALYSIS_HELP["free-search"]
    for words in ("ext2/3/4", "refuses other", "UTF-8 and UTF-16LE", "hex", "ignore_case", "max_bytes",
                  "10,000", "free size is", "only that the bytes are in free space", "ext-deleted", "disk_offset",
                  "untrusted"):
        assert words in text, words


@pytest.mark.parametrize("fs_type, declared, regex, pointed", [
    ("ext4", True, False, True), ("ext", True, False, True), ("ntfs", True, False, False),
    ("ext4", False, False, False), ("ext4", True, True, False),
    # cdexp a9928b42: the other three file systems where it declares them, no other one
    ("ntfs", "wide", False, True), ("fat", "wide", False, True), ("exfat", "wide", False, True),
    ("exfat", True, False, False), ("apfs", "wide", False, False), (None, "wide", False, False)])
async def test_a_costly_search_on_ext_points_at_free_search(monkeypatch, fs_type, declared, regex, pointed):
    from test_round20 import _search

    async def range_size(_disk, _volume, _offset, _deadline=None):
        return 5 << 30

    async def fs(_disk, _volume):
        return fs_type

    async def get(*segments, params=None):
        raise srv.CdexpApiError(404, "not_found", "no")

    monkeypatch.setattr(srv, "_range_size", range_size)
    monkeypatch.setattr(srv, "_fs_type", fs)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["free-search", *([srv.FREE_SEARCH_WIDE] if declared == "wide" else [])] if declared else [])
    pattern = "pass" if regex else ["secreté", "other"]
    with pytest.raises(srv.ToolError) as refused:
        await _search(disk="d", volume="1", pattern=pattern, regex=regex, encodings=["utf-8"] if regex else None,
                      length=5 << 30)
    text = str(refused.value)
    assert (srv.FREE_SEARCH_POINTER in text) == pointed
    if pointed:
        assert text.split(srv.FREE_SEARCH_POINTER)[0].endswith(".")
        made = json.loads(text.split("next_call: ", 1)[1])
        assert made == {"tool": "cdexp_run_analysis", "arguments": {
            "disk": "d", "volume": "1", "kind": "free-search",
            "options": {"text": ["secreté", "other"], "ignore_case": True}}}
        assert text.isascii()  # the agent's own text, as JSON escapes


# -- 9: ext-deleted after and before (cdexp 8a0eb3b) -----------------------------------------------------------------

async def test_ext_deleted_takes_a_deletion_time_range_where_declared(call, monkeypatch):
    sent: list = []

    async def post(*segments, body=None):
        sent.append(body)
        return {"job": {"id": 1, "status": "running", "kind": "analysis"}}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["ext-deleted", "ext-deleted-times"])
    await call("cdexp_run_analysis", disk="ext", volume="0", kind="ext-deleted",
               options={"after": "2016-10-05T11:00:00Z", "before": "2016-10-06T00:00:00.123456789+02:00"})
    assert sent[-1] == {"after": "2016-10-05T11:00:00Z", "before": "2016-10-06T00:00:00.123456789+02:00"}
    out = await call("cdexp_run_analysis", disk="ext", volume="0", kind="ext-deleted",
                     options={"since": "2016-10-05", "until": "2016-10-06", "hash": False})
    assert sent[-1] == {"after": "2016-10-05", "before": "2016-10-06", "hash": False}
    assert "since was read as after" in json.dumps(out) and "until was read as before" in json.dumps(out)
    for bad in ({"after": "yesterday"}, {"before": 20161005}, {"after": ""}, {"before": "2016-13-01T00:00:00Z"}):
        with pytest.raises(ToolFailed, match="ext-deleted (after|before): an ISO 8601 time"):
            await call("cdexp_run_analysis", disk="ext", volume="0", kind="ext-deleted", options=bad)
    with pytest.raises(ToolFailed, match="another name for after"):
        await call("cdexp_run_analysis", disk="ext", volume="0", kind="ext-deleted",
                   options={"since": "2016-10-05", "after": "2016-10-05"})
    _features(monkeypatch, ["ext-deleted"])  # an older cdexp would list every deleted inode as if filtered
    with pytest.raises(ToolFailed, match="ext-deleted-times.*8a0eb3b"):
        await call("cdexp_run_analysis", disk="ext", volume="0", kind="ext-deleted", options={"before": "2016-10-06"})
    await call("cdexp_run_analysis", disk="ext", volume="0", kind="ext-deleted", options={"hash": False})
    assert sent[-1] == {"hash": False}
    text = srv.ANALYSIS_HELP["ext-deleted"]
    for words in ("after and before", "since and until", "ext-deleted-times", "before exclusive", "orphan list",
                  "outside_times", "likely_from", "ext-likely-from"):
        assert words in text, words


# -- 10: diff's noise and moved files' hashes (cdexp 6312403, 5903f87) ------------------------------------------------

def _diff_post(monkeypatch, features: list[str]) -> list:
    sent: list = []

    async def post(*segments, body=None):
        sent.append(body)
        return {"job": {"id": "998", "kind": "analysis", "status": "running", "analysis": "diff"}}

    async def saved():
        return {"meta", "other"}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_saved_names", saved)
    _features(monkeypatch, features)
    return sent


@pytest.mark.parametrize("noise", ["include", "exclude", "only"])
async def test_diff_noise_goes_to_cdexp_where_declared(call, monkeypatch, noise):
    sent = _diff_post(monkeypatch, ["diff-filters", "diff-noise"])
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="diff",
                     options={"other_disk": "other", "other_volume": "0", "noise": noise})
    assert sent[-1] == {"other_disk": "other", "other_volume": "0", "noise": noise}  # no exclude patterns added
    assert not any("noise" in n for n in out.get("options_read_as", []))
    with pytest.raises(ToolFailed, match='"include".*"exclude".*"only"'):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="diff",
                   options={"other_disk": "other", "other_volume": "0", "noise": "all"})


async def test_diff_noise_only_needs_cdexps_marks(call, monkeypatch):
    sent = _diff_post(monkeypatch, ["diff-filters"])
    with pytest.raises(ToolFailed, match="diff-noise.*6312403"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="diff",
                   options={"other_disk": "other", "other_volume": "0", "noise": "only"})
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="diff",
               options={"other_disk": "other", "other_volume": "0", "noise": "exclude"})
    assert "noise" not in sent[-1] and "/.fseventsd/*" in sent[-1]["exclude"]  # this server's filter, as before


async def test_a_diffs_noise_counts_are_surfaced(call, monkeypatch):
    rows = [{"change": "added", "path": "/.fseventsd/x", "noise": True}, {"change": "removed", "path": "/a", "noise": False}]

    async def job_in(job_id):
        return "1"

    summary = {"noise": {"added": 1, "removed": 0}, "notes": [
        "noise (...), of the changes found: 1 of 1 added; marked noise, --noise exclude leaves them out"]}

    async def get(*segments, params=None):
        return {"analysis": "diff", "total": 2, "offset": 0, "columns": [{"key": k} for k in rows[0]], "rows": rows,
                "summary": summary}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, [])
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["noise_counts"] == {"added": 1, "removed": 0} and out["noise_note"] == srv.DIFF_NOISE_NOTE
    assert srv.CLI_WORDS["--noise "] in out["notes_here"]
    finished = await srv._finished(_done("diff"))
    assert finished["noise_counts"] == {"added": 1, "removed": 0}
    summary.pop("noise")
    assert "noise_counts" not in await call("cdexp_job_results", job_id="1-1")
    for words in ("not the Trash or Recycle Bin, Prefetch or event logs", "summary.noise", "\"only\""):
        assert words in srv.DIFF_NOISE_NOTE or words in srv.ANALYSIS_HELP["diff"], words
    assert "diff-move-hash" in srv.ANALYSIS_HELP["diff"] and "same, differs or unreadable" in srv.ANALYSIS_HELP["diff"]


def test_deleted_file_folders_are_not_noise():
    # cdexp 6312403 keeps the Trash and the Recycle Bin out of its noise: a deleted file's folder is evidence.
    for path in ("/.Trashes", "/.Trashes/501/a.doc", "/$Recycle.Bin/S-1-5-21/$RA.doc", "/Windows/Prefetch/A.pf",
                 "/Windows/System32/winevt/Logs/System.evtx", "/Users/a/.Trash/x"):
        assert not srv._is_noise(path), path
    assert srv._is_noise("/.fseventsd/0001")


# -- 11: an earlier Windows zone (cdexp 7d4e0a8) ------------------------------------------------------------------------

ZONE_WORD = "Plutonic Standard Time"  # evidence: a zone name that must not reach use or caution


@pytest.mark.parametrize("earlier, cautioned", [
    ([{"value": "TimeZoneKeyName", "remains": "fic " + ZONE_WORD, "covered": 4, "zones_read": 140,
       "candidates": [{"name": ZONE_WORD, "standard_offset": -480, "daylight_offset": -420}]}], True),
    ([{"value": "TimeZoneKeyName", "remains": "xx", "covered": 4, "zones_read": 140, "candidates": []}], False),
    ([], False), (None, False)])
async def test_an_earlier_zone_is_passed_on_and_pointed_at_by_index(call, monkeypatch, earlier, cautioned):
    finding = {"source": "Windows registry", "location": "system", "name": "UTC", "standard_offset": 0,
               "active_offset": 0, **({"earlier": earlier} if earlier is not None else {})}
    other = {"source": "Windows registry", "location": "older installation", "name": "x", "standard_offset": 0}

    async def get(*segments, params=None):
        if segments[-1] == "timezone":
            return {"found": [other, json.loads(json.dumps(finding))]}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["timezone"])
    out = await call("cdexp_timezone", disk="pc", volume="2")
    assert "_untrusted" in out and out["found"][1].get("earlier") == earlier  # passed on as cdexp gave it
    assert (srv.TIMEZONE_EARLIER_CAUTION.format(i=1) in out.get("caution", "")) == cautioned
    assert srv.TIMEZONE_EARLIER_CAUTION.format(i=0) not in out.get("caution", "")
    assert ZONE_WORD not in out.get("caution", "") + out.get("use", "")
    assert "found[1].earlier" in srv.TIMEZONE_EARLIER_CAUTION.format(i=1)


async def test_ext_deleted_times_is_cdexps_feature(call):
    await call("cdexp_server_info")
    features = await srv._features() or []
    if "ext-deleted" not in features or "ext-likely-from" not in features:
        pytest.skip("this cdexp is older than 8a0eb3b")
    assert srv.EXT_DELETED_TIMES_FEATURE in features
