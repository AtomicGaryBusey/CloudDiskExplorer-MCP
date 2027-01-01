"""Fixes from eval round 38 and the review of 349f274: cdexp_flagged lists the analyses offered and never run, mail
sent or recovered with attachments, and names unread jobs; flag notes ask for the finding in the report; offset with
where says it counts matches; columns_only and an unknown column to show are notes, not refusals; search_bytes names
the recovery job that holds its matches; a later page repeats no call nor burn note. From the review: ext-deleted's
type mismatches, sudo accounts without root, cdexp_flagged paged only once every job is checked, protected notes on
binary values only. And cdexp's new work: kind burns (offered in place of the staging journal and cdrom evtx),
check-archive with a path, the registry's out-of-sequence logs, and the help for the journal's name lifecycles and
hard links, text-logs' continuation note, XP's Dhcp 1007, ReFS's /$LogOnly and AFF4's block hashes."""
from __future__ import annotations

import json

import pytest
from conftest import ToolFailed
from test_round26 import BURN, EVIDENCE, STICKY, _done, _features, _job, _kinds, _post
from test_round27 import FsVolume
from test_round28 import JOURNAL_BURN, _analysis, _generation, _jobs_listed, _real_features
from test_round36 import CLOCK_ROWS, _flag_job, _place  # noqa: F401

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_job_wanted", "_burn_noted", "_job_options", "_flag_checked",
                 "_burn_files_cache", "_has_facts"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- Review of 349f274 (D1): ext-deleted's type mismatches ----------------------------------------------------------------

async def test_an_ext_deleted_type_mismatch_is_flagged_and_a_directory_is_not(call, monkeypatch):
    rows = [{"inode": 12, "kind": "file", "file_type": "doc", "type_mismatch": "a Word document, not .txt"},
            {"inode": 13, "kind": "directory", "file_type": None, "type_mismatch": "x"}]
    _flag_job(monkeypatch, rows, "ext-deleted")
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == [{"flag": "recovered_type_mismatches", "count": 1}]
    assert "ext-deleted" in srv.TYPE_MISMATCH_KINDS


# -- Review of 349f274 (D2): root's stock sudo rule is no flag ------------------------------------------------------------

def _accounts(monkeypatch, users):
    async def findings(*args, before_trim=None, **kwargs):
        data = {"found": [{"system": "linux", "users": json.loads(json.dumps(users))}]}
        if before_trim is not None:  # the flags are counted before the page's cut (review of the 2026-11-12 work)
            before_trim(data)
        return data

    monkeypatch.setattr(srv, "_windows_findings", findings)
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])


async def test_a_stock_sudoers_with_root_alone_is_no_flag(call, monkeypatch):
    rule = [{"file": "/etc/sudoers", "line": 20, "rule": "root ALL=(ALL:ALL) ALL"}]
    _accounts(monkeypatch, [{"name": "root", "uid": 0, "sudo": rule}, {"name": "www-data", "uid": 33, "sudo": []}])
    await call("cdexp_accounts", disk="srv", volume="1")
    assert (await call("cdexp_flagged"))["flagged"] == []
    _accounts(monkeypatch, [{"name": "root", "uid": 0, "sudo": rule}, {"name": "toor", "uid": 0, "sudo": rule},
                            {"name": EVIDENCE, "uid": 1000, "sudo": rule}])
    await call("cdexp_accounts", disk="srv", volume="1")
    out = await call("cdexp_flagged")  # uid 0 under another name is root too
    assert [i["count"] for i in out["flagged"]] == [1] and EVIDENCE not in json.dumps(out)
    _accounts(monkeypatch, [{"name": "root", "sudo": rule}])  # root by name, its uid not given
    await call("cdexp_accounts", disk="srv", volume="1")
    assert (await call("cdexp_flagged"))["flagged"] == []
    assert "other than root" in srv.FLAG_NOTES["sudo_accounts"] and "root among them" not in srv.FLAG_NOTES["sudo_accounts"]


# -- Review of 349f274 (D3): cdexp_flagged is paged only once every job is checked ---------------------------------------

async def test_no_next_offset_while_jobs_are_not_checked_and_no_flag_is_lost(call, monkeypatch):
    _flag_job(monkeypatch, [{"source": STICKY, "text": "x"}], "sticky-notes", n=400)
    await call("cdexp_flagged")  # every job checked
    for i in (10, 11, 12):
        srv._flag_checked.pop(f"1-{i}")
    monkeypatch.setattr(srv, "FLAGGED_SECONDS", 0.0)
    first = await call("cdexp_flagged")
    assert first["not_checked"][:1] == ["1-10"] and len(first["not_checked"]) + first.get("not_checked_left_out", 0) == 3
    assert first["flagged_left_out"]
    assert "next_offset" not in first and first["paging_note"] == srv.FLAGGED_PAGING_NOTE
    with pytest.raises(ToolFailed, match="an offset alone could skip"):  # an offset taken then is no cursor either
        await call("cdexp_flagged", offset=5)
    monkeypatch.setattr(srv, "FLAGGED_SECONDS", 60.0)
    seen, offset = [], 0
    while True:
        out = await call("cdexp_flagged", offset=offset)
        assert "not_checked" not in out and "paging_note" not in out
        seen += [i["job_id"] for i in out["flagged"]]
        if out.get("next_offset") is None:
            break
        offset = out["next_offset"]
    assert seen == [f"1-{i}" for i in range(1, 401)]


def test_not_checked_is_never_cut_to_nothing():
    flag = {"job_id": "1-1", "kind": "sticky-notes", "disk": "pc", "volume": "2", "flag": "sticky_notes_with_text",
            "count": 1}
    out = srv._flagged_fitted({"flagged": [flag] * 2000, "not_checked": ["1-7", "1-8"], "notes": {}})
    assert out["not_checked"] == ["1-7"] and out["not_checked_left_out"] == 1
    assert out["flagged_left_out"] and srv._sent_bytes(out) <= srv.PAGE_BUDGET


# -- Review of 349f274 (D4): the protected note on binary values only ----------------------------------------------------

def _registry(monkeypatch, values, asked=None, replay=None):
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments[-1] == "registry":
            if asked is not None:
                asked.append(dict(params))
            at = params.get("key") or "/".join(json.loads(params.get("segments") or "[]"))
            subkeys = [{"name": "Storage2", "written": None}] if at.endswith("IntelliForms") else []
            return {"key": at, "written": None, "subkeys": subkeys, "values": json.loads(json.dumps(values)),
                    **({"replay": dict(replay)} if replay is not None else {})}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)


PSTORE = "Software/Microsoft/Protected Storage System Provider/S-1-5-21-1/Data/{e161255a-37c3-11d2-bcaa-00c04fd929db}"


async def test_a_protected_store_keys_dword_and_text_are_not_called_protected(call, monkeypatch):
    _registry(monkeypatch, [{"name": "Behavior", "type": "REG_DWORD", "data": 0},
                            {"name": "Display String", "type": "REG_SZ", "data": "Internet Explorer"},
                            {"name": "Item Data", "type": "REG_BINARY", "data": "0102"},
                            {"name": "POP3 Password2", "type": "REG_SZ", "data": "plain"}])
    values = (await call("cdexp_registry", disk="ntfs", volume="0", hive="/NTUSER.DAT", key=PSTORE))["values"]
    assert [("protected_note" in v) for v in values] == [False, False, True, False]
    assert "REG_BINARY" in srv.PROTECTED_NOTE


def test_installs_by_hand_counts_command_lines_and_asks_for_the_report():
    note = srv.FLAG_NOTES["installs_by_hand"]
    assert "distinct install command lines run outside the installer, by hand or by a script" in note and "report it with its time" in note
    assert "report it with its time" in srv.FLAG_NOTES["sticky_notes_with_text"]


# -- Round 38, item 1: offers made and never run ---------------------------------------------------------------------------

BURNS_FEATURES = [f for f in _real_features(burns=True) if f != "journal-lifecycles"]


async def test_an_offer_never_run_is_listed_until_a_run_covers_it(call, monkeypatch):
    _job(monkeypatch, [{"path": BURN}], "lnk", BURNS_FEATURES, FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    # Review of c035a91 (D1): evtx with providers cdrom is offered beside burns, and a burns run does not cover it.
    assert _kinds(await srv._finished(_done("lnk"))) == ["evtx", "burns"]
    out = await call("cdexp_flagged")
    assert out["offered_not_run"][1:] == [{"kind": "burns", "disk": "pc", "volume": "2",
                                           "why": srv.NEXT_WHY["burns"]}]
    assert out["offered_not_run_note"] == srv.OFFERED_NOT_RUN_NOTE and EVIDENCE not in json.dumps(out)
    srv._remember_run("1-5", "pc", "2", "burns", {})
    _jobs_listed(monkeypatch, [_analysis(5, "burns", "error")])  # a failed run covers nothing
    assert len((await call("cdexp_flagged"))["offered_not_run"]) == 2
    _jobs_listed(monkeypatch, [_analysis(5, "burns", "running")])
    assert [o["kind"] for o in (await call("cdexp_flagged"))["offered_not_run"]] == ["evtx"]
    srv._remember_run("1-6", "pc", "2", "evtx", {"providers": ["cdrom"]})
    _jobs_listed(monkeypatch, [_analysis(5, "burns", "running"), _analysis(6, "evtx")])
    assert "offered_not_run" not in await call("cdexp_flagged")
    _generation(monkeypatch, 2)  # another cdexp gui: the offer was of the one before
    _jobs_listed(monkeypatch, [])
    assert "offered_not_run" not in await call("cdexp_flagged")


async def test_a_remembered_run_of_unknown_status_covers_no_offer(call, monkeypatch):
    _job(monkeypatch, [{"path": BURN}], "lnk", BURNS_FEATURES, FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    await srv._finished(_done("lnk"))
    srv._remember_run("1-5", "pc", "2", "burns", {})
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments == ("jobs",):
            raise srv.CdexpApiError(500, "internal", "no")
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)  # no job list: the run may have failed (review of 92e87d8, D2)
    assert [o["kind"] for o in await srv._offered_not_run()] == ["evtx", "burns"]


async def test_an_offer_with_options_keeps_them_and_a_wider_run_covers_it(call, monkeypatch):
    _job(monkeypatch, [{"path": BURN}], "lnk", ["evtx"], FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    assert _kinds(await srv._finished(_done("lnk"))) == ["evtx"]
    listed = (await call("cdexp_flagged"))["offered_not_run"]
    assert listed == [{"kind": "evtx", "disk": "pc", "volume": "2", "options": {"providers": ["cdrom"]},
                       "why": srv.NEXT_WHY["evtx"]}]
    srv._remember_run("1-5", "pc", "2", "evtx", {})  # a whole evtx: its rows hold the cdrom records (read_instead)
    _jobs_listed(monkeypatch, [_analysis(5, "evtx")])
    assert "offered_not_run" not in await call("cdexp_flagged")


# -- Round 38, item 2: mail sent or recovered with attachments --------------------------------------------------------------

MAIL = [{"folder": "Sent Items", "subject": EVIDENCE, "attachment_count": 1, "attachments": EVIDENCE + ".mp4"},
        {"folder": "(unused space)", "subject": "re", "attachment_count": 2, "attachments": "a; b"},
        {"folder": "Inbox", "subject": "in", "attachment_count": 1, "attachments": "c", "orphan": True},
        {"folder": "Inbox", "subject": "in", "attachment_count": 3, "attachments": "d"},
        {"folder": "Sent Items", "subject": "none", "attachment_count": 0, "attachments": None},
        {"folder": "Presentation", "subject": "x", "attachment_count": 1, "deleted": False}]


async def test_mail_sent_or_recovered_with_attachments_is_flagged(call, monkeypatch):
    _flag_job(monkeypatch, MAIL, "mail")
    status = await call("cdexp_job_status", job_id="1-1")
    assert status["mail_attachments"] == 3 and status["mail_attachments_note"] == srv.MAIL_ATTACHMENTS_NOTE
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"] if i["flag"] == "mail_attachments"] == [
        {"flag": "mail_attachments", "count": 3}]
    assert "report it with its time" in out["notes"]["mail_attachments"] and EVIDENCE not in json.dumps(out)
    tests = srv._where_tests(srv.MAIL_ATTACHMENTS_WHERE)  # the where reads every one counted
    kept = [r for r in MAIL if all(srv._passes(srv._cell(r, k), t) for k, t in tests.items())]
    assert all(r in kept for r in MAIL if srv._mail_attachment_row(r))


async def test_mail_with_no_attachment_sent_or_recovered_is_no_flag(call, monkeypatch):
    _flag_job(monkeypatch, MAIL[3:5], "mail")
    assert not [i for i in (await call("cdexp_flagged"))["flagged"] if i["flag"] == "mail_attachments"]


# -- Round 38, item 3: unread_jobs names the jobs -----------------------------------------------------------------------------

async def test_unread_jobs_names_the_first_ones(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS * 2, "clock-changes", n=7)
    listed = await call("cdexp_list_jobs")
    assert listed["unread_jobs"] == 7
    assert listed["unread_jobs_listed"] == [{"job_id": f"1-{i}", "kind": "clock-changes"} for i in range(1, 6)]
    assert "unread_jobs_listed names the first 5" in srv.UNREAD_JOBS_NOTE
    status = await call("cdexp_job_status", job_id="1-1")
    assert "1-1" not in [j["job_id"] for j in status["unread_jobs_listed"]]  # never the job shown


# -- Round 38, item 4: offset with where counts matches ---------------------------------------------------------------------

async def test_offset_with_where_says_it_counts_matching_rows(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS * 4, "clock-changes")
    out = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=2)
    assert out["offset_where_note"] == srv.OFFSET_WHERE_NOTE.format(offset=2) and "counts this where's matching rows" in out[
        "offset_where_note"]
    for args in ({"where": {"large": True}}, {"offset": 2}, {"where": {"large": True}, "offset": 2, "count_only": True}):
        assert "offset_where_note" not in await call("cdexp_job_results", job_id="1-1", **args), args


# -- Round 38, item 5: notes, not refusals, where nothing is selected differently ----------------------------------------

async def test_columns_only_with_where_leaves_it_aside(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")
    out = await call("cdexp_job_results", job_id="1-1", columns_only=True, where={"$any": "x"}, columns=["source"])
    assert out["ignored"] == ["columns", "where"] and out["ignored_note"] == (
        srv.COLUMNS_IGNORED_NOTE + srv.COLUMNS_IGNORED_WHERE)  # backlog 2026-11-12: where gets count_only's pointer
    assert out["columns"] == list(CLOCK_ROWS[0]) and out["total"] == 5


async def test_an_unknown_column_to_show_is_left_out_with_a_note(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")
    out = await call("cdexp_job_results", job_id="1-1", columns=["logged", "created", "source"])
    assert out["columns_unknown"] == ["created"] and list(out["rows"][0]) == ["logged", "source"]
    assert out["columns_unknown_note"].startswith(srv.COLUMNS_UNKNOWN_NOTE)
    for bad in ({"columns": ["created"]}, {"columns": ["logged"], "where": {"created": "x"}},
                {"distinct": "created"}):  # nothing left to show, or a test that would select other rows
        with pytest.raises(ToolFailed, match="no column 'created'"):
            await call("cdexp_job_results", job_id="1-1", **bad)


# -- Round 38, item 6: the recovery job whose volume holds the matches ----------------------------------------------------

def _recoveries(monkeypatch, jobs: dict, sizes: dict):
    async def recovered_job(disk, volume, job_id, owner=False):
        place = jobs[job_id]
        if volume and volume != place["volume"]:
            raise srv.ToolError("another volume")
        return {"id": job_id, "number": job_id[2:], "analysis": "fat-orphans", **place}

    async def volume_size(disk, volume):
        return sizes.get(volume)

    monkeypatch.setattr(srv, "_recovered_job", recovered_job)
    monkeypatch.setattr(srv, "_volume_extent", volume_size)
    monkeypatch.setattr(srv, "_recovered_started", list(jobs))

    async def no_listed_starts(disk):
        return []

    monkeypatch.setattr(srv, "_volume_starts", no_listed_starts)


async def test_a_disk_wide_search_names_the_job_with_rows_whose_volume_holds_the_matches(monkeypatch):
    jobs = {"1-5": {"volume": "0", "base": 65536, "rows": 17}, "1-6": {"volume": "at:16384", "base": 16384, "rows": 0}}
    _recoveries(monkeypatch, jobs, {"0": 1 << 30})
    assert (await srv._recovered_hint("rm2", "", [{"offset": 70000}]))["recovered_job"] == "1-5"
    _recoveries(monkeypatch, jobs, {})  # no size known for either: the empty newest is still not named
    assert (await srv._recovered_hint("rm2", "", [{"offset": 70000}]))["recovered_job"] == "1-5"
    jobs["1-6"]["rows"] = 5
    _recoveries(monkeypatch, jobs, {"0": 1 << 30})
    assert (await srv._recovered_hint("rm2", "", [{"offset": 70000}]))["recovered_job"] == "1-5"  # sized first
    assert (await srv._recovered_hint("rm2", "", [{"offset": 20000}]))["recovered_job"] == "1-6"  # before 0's start
    # Review of c035a91 (D4): an unknown size ends at the next start above it (0's, 65536): past 0's end, neither
    assert await srv._recovered_hint("rm2", "", [{"offset": 2 << 30}]) == {}
    assert (await srv._recovered_hint("rm2", "0", [{"offset": 5}]))["recovered_job"] == "1-5"  # that volume's own
    jobs["1-5"]["rows"] = 0
    _recoveries(monkeypatch, jobs, {"0": 1 << 30})
    assert await srv._recovered_hint("rm2", "0", [{"offset": 5}]) == {}
    jobs = {"1-5": {"volume": "0", "base": 65536, "rows": 17}}
    _recoveries(monkeypatch, jobs, {"0": 1 << 30})  # its only job's volume holds none of the matches
    assert await srv._recovered_hint("rm2", "", [{"offset": 20000}]) == {}
    jobs = {"1-5": {"volume": "0", "base": 65536, "rows": 17}, "1-7": {"volume": "0", "base": 65536, "rows": 2}}
    _recoveries(monkeypatch, jobs, {"0": 1 << 30})  # a tie: the newest (started last)
    assert (await srv._recovered_hint("rm2", "0", [{"offset": 5}]))["recovered_job"] == "1-7"
    assert (await srv._recovered_hint("rm2", "", [{"offset": 70000}]))["recovered_job"] == "1-7"


async def test_a_volumes_size_comes_from_its_label_or_the_disks_volumes(monkeypatch):
    async def get(*segments, params=None):
        return {"volumes": [{"label": "0", "offset": 65536, "size": 1024}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._volume_extent("d", "at:16384:4096") == 4096 and await srv._volume_extent("d", "at:16384") is None
    assert await srv._volume_extent("d", "0") == 1024 and await srv._volume_extent("d", "9") is None


# -- Round 38, item 7: a later page repeats no call ----------------------------------------------------------------------

async def test_a_later_page_counts_the_calls_given_already(monkeypatch, call):
    rows = [{"path": BURN}] * 3
    _job(monkeypatch, rows, "lnk", ["evtx"], FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    first = await call("cdexp_job_results", job_id="1-1", limit=1)
    assert _kinds(first) == ["evtx"] and first["burn_note"]
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert "next_calls" not in later and later["next_calls_given"] == 1 and "burn_note" not in later
    assert later["next_calls_given_note"] == srv.NEXT_CALLS_GIVEN_NOTE
    again = await call("cdexp_job_results", job_id="1-1")  # page 0 again: the job's calls, as before
    assert _kinds(again) == ["evtx"] and "next_calls_given" not in again


# -- cdexp 2d109bb: kind burns --------------------------------------------------------------------------------------------------

async def test_burns_is_offered_in_place_of_the_staging_journal_and_cdrom_evtx(monkeypatch):
    _job(monkeypatch, [{"path": BURN}], "lnk", BURNS_FEATURES, FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    out = await srv._finished(_done("lnk"))
    # Review of c035a91 (D1): in the staging journal's place only; evtx (its decoded caller) stays offered.
    assert out["next_calls"][1:] == [{"tool": "cdexp_run_analysis", "arguments": {"disk": "pc", "volume": "2",
                                                                                 "kind": "burns"},
                                      "why": srv.NEXT_WHY["burns"]}]
    assert out["next_calls"][0]["arguments"]["kind"] == "evtx"
    cdrom = [{"provider": "cdrom", "event_id": 1, "time_created": "x"}]
    _job(monkeypatch, cdrom, "evtx", BURNS_FEATURES, FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    assert _kinds(await srv._next_calls(cdrom, "pc", "2", "evtx")) == ["burns"]
    disc = [{"target_path": "D:\\x", "drive_type": "CD-ROM"}]
    _job(monkeypatch, disc, "lnk", BURNS_FEATURES, FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    calls = (await srv._next_calls(disc, "pc", "2", "lnk"))["next_calls"]
    assert [c["why"] for c in calls] == [srv.NEXT_WHY["burns-read"]] and calls[0]["arguments"]["kind"] == "burns"


async def test_a_burns_run_covers_the_offers_it_replaces_and_they_cover_it(monkeypatch):
    _job(monkeypatch, [{"path": BURN}], "lnk", _real_features(), FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    srv._remember_run("1-5", "pc", "2", "burns", {})
    _jobs_listed(monkeypatch, [_analysis(5, "burns")])
    # a cdexp offering the two; review of c035a91 (D1): burns covers the staging journal, not evtx
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == ["evtx"]
    srv._runs.clear()
    srv._remember_run("1-5", "pc", "3", "burns", {})  # another volume's covers nothing here
    _jobs_listed(monkeypatch, [_analysis(5, "burns", volume="3")])
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == ["evtx", "journal"]
    _job(monkeypatch, [{"path": BURN}], "lnk", BURNS_FEATURES, FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    srv._runs.clear()
    srv._remember_run("1-6", "pc", "2", "evtx", {"providers": ["cdrom"]})
    _jobs_listed(monkeypatch, [_analysis(6, "evtx")])
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == ["burns"]  # one of the two only (and
    # evtx itself is run)
    srv._remember_run("1-7", "pc", "2", "journal", {**JOURNAL_BURN["options"], "lifecycles": True})
    _jobs_listed(monkeypatch, [_analysis(6, "evtx"), _analysis(7, "journal")])
    assert _kinds(await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")) == []


async def test_burns_runs_where_declared_and_its_help_infers_no_burn_type(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, ["burns"])
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="burns")
    assert sent[-1] == (("disks", "ntfs", "volumes", "0", "analysis", "burns"), {})
    with pytest.raises(ToolFailed, match="does not take"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="burns", options={"under": "/Users"})
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="burns.*2d109bb"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="burns")
    assert srv.RESULT_FORMATS["burns"] == ["csv", "json"] and "burns" in srv.AnalysisKind.__args__
    for text in (srv.ANALYSIS_HELP["burns"], srv.NEXT_WHY["burns"], srv.NEXT_WHY["burns-read"]):
        assert "not infer" in text and "mastered" not in text and "staging files" in text
    help_ = srv.ANALYSIS_HELP["burns"]
    for words in ("DAT#####.tmp", "drive_events", "session null", "a ring", "summary: burns"):
        assert words in help_


# -- cdexp ea9f681: check-archive with a path inside a volume ------------------------------------------------------------

async def test_check_archive_takes_a_path_where_cdexp_has_it(call, monkeypatch):
    sent = _post(monkeypatch)
    _features(monkeypatch, [srv.CHECK_ARCHIVE_PATH_FEATURE])
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="check-archive", options={"path": "/a/b.zip"})
    assert sent[-1] == (("disks", "ntfs", "volumes", "0", "analysis", "check-archive"), {"path": "/a/b.zip"})
    for bad in ({"path": 5}, {"path": "  "}):
        with pytest.raises(ToolFailed, match=r"check-archive takes path \(and all\)"):
            await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="check-archive", options=bad)
    # Parity (2026-11-03): all is taken now (tests/test_parity.py).
    with pytest.raises(ToolFailed, match="check-archive all: true or false"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="check-archive", options={"all": "no"})
    _features(monkeypatch, [])
    with pytest.raises(ToolFailed, match="kind zipscan with path"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="check-archive", options={"path": "/a/b.zip"})
    await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="check-archive")  # a whole archive volume
    assert sent[-1][1] == {} and "ea9f681" in srv.ANALYSIS_HELP["check-archive"]


# -- cdexp 658b962: the registry's out-of-sequence logs -----------------------------------------------------------------------

async def test_without_logs_is_passed_noted_and_refused_by_an_older_cdexp(call, monkeypatch):
    asked: list = []
    note = ("the hive's logs hold entries which do not follow the hive's sequence number, so none was applied")
    replay = {"dirty": False, "format": None, "applied": 0, "out_of_sequence": False, "notes": [note]}
    long = [{"name": "long", "type": "REG_SZ", "data": "x" * 30000}, {"name": "v", "type": "REG_SZ", "data": "x"}]
    _registry(monkeypatch, long, asked, replay)
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE, srv.REG_ALONE_FEATURE])
    args = {"disk": "ntfs", "volume": "0", "hive": "/NTUSER.DAT", "key": "Software/Microsoft/Internet Explorer/IntelliForms"}
    out = await call("cdexp_registry", **args, without_logs=True, subkey_values=True)
    assert [p.get("without_logs") for p in asked] == ["1", "1"]  # the key and its subkey's values, and no comparison
    assert not any("out_of_sequence" in p for p in asked) and out["without_logs_note"] == srv.REG_ALONE_NOTE
    assert not [k for k in out if k.startswith(("out_of_sequence", "not_applied"))]
    ons = [v[k] for v in out["values"] + out["subkeys"][0]["values"] for k in ("read_call", "read_on") if k in v]
    assert len(ons) >= 2 and all((on.get("arguments") or on)["without_logs"] is True for on in ons)  # the same reading goes on
    stub = srv.client.get

    async def two(*segments, params=None):
        data, headers = await stub(*segments, params=params)
        if segments[-1] == "registry" and data["subkeys"]:
            data["subkeys"].append({"name": "Storage3", "written": None})
        return data, headers
    monkeypatch.setattr(srv.client, "get", two)
    shared = (await call("cdexp_registry", **args, without_logs=True, subkey_values=True))["subkeys"]
    assert [k["read_call"]["arguments"]["without_logs"] for k in shared] == [True, True]  # each read alone, the same way
    monkeypatch.setattr(srv.client, "get", stub)
    asked.clear()
    plain = await call("cdexp_registry", **args)
    assert "without_logs" not in asked[0] and "without_logs_note" not in plain
    asked.clear()
    with pytest.raises(ToolFailed, match="pass one of them"):
        await call("cdexp_registry", **args, without_logs=True, out_of_sequence=True)
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    with pytest.raises(ToolFailed, match="no registry-without-logs support"):
        await call("cdexp_registry", **args, without_logs=True)
    assert not asked


OLDER = ("the hive's last write did not finish (sequence numbers 11 and 10). None of its logs' entries 10 to 15 is applied: some are "
         "missing, and entries 10 to 10, which follow the hive's number, would set the time of 1 key(s) back and of none forward, so "
         "they are taken as older than the hive. This is told from the keys' times")


LATER = ("log entries 15 to 15 were not applied: entry 11 is missing or damaged. Changes newer than what is shown here are in entry 15: in a "
         "test Windows 11 showed those, and not the changes of entry 10")


@pytest.mark.parametrize("words, note", [
    ("applied as asked: the changes of entry 10 follow the hive's secondary sequence number (10), but set the time", "REG_OLDER_ASKED_NOTE"),
    ("applied as asked: the newer changes of entry 15, which do not follow the hive's secondary", "REG_LATER_ASKED_NOTE"),
    ("They are applied, because they are newer than the hive: their newest key", "REG_NEWER_NOTE"),
    ("applied out of sequence, as asked: the hive's secondary sequence number is", "REG_UNORDERED_NOTE")])
async def test_what_was_applied_as_asked_is_told_by_cdexps_words(call, monkeypatch, words, note):
    asked: list = []
    _registry(monkeypatch, [], asked, {"dirty": True, "format": "new", "applied": 1, "out_of_sequence": True, "notes": [words]})
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/NTUSER.DAT", key="K", out_of_sequence=True)
    assert out["out_of_sequence_note"] == getattr(srv, note) and len(asked) == 1


@pytest.mark.parametrize("asked, plain_notes, value, note, compared", [
    (False, [LATER], "other", "REG_LATER_NOTE", True), (False, [LATER], "x", None, True),
    (False, [LATER.split(". ")[0]], "other", None, False),  # cdexp before b849e09a: a gap, and no word of newer changes
    (False, [OLDER.replace("entries 10 to 15 is", "entry 15 is")], "other", "REG_OLDER_NOTE", True),  # cdexp 07cfbad1: one entry
    (False, [OLDER], "other", "REG_OLDER_NOTE", True), (False, [OLDER], "x", None, True),  # this key is the same in both
    (False, ["None of its logs' entries 1 to 2 is applied"], "other", None, False),
    (True, [OLDER], "other", "REG_OLDER_ASKED_NOTE", False), (True, ["entries follow on"], "other", None, False),
    (True, None, "other", None, False)])  # the plain reading failed: nothing is said, and the call stands
async def test_log_entries_older_than_the_hive_are_told(call, monkeypatch, asked, plain_notes, value, note, compared):
    """cdexp fddea847: the plain reading leaves them out and says so; the one asked for does not say that they are older."""
    def answer(params):
        on = "out_of_sequence" in params
        if not on and plain_notes is None:
            raise srv.CdexpApiError(500, "failed", "no")
        return {"key": "K", "written": None, "subkeys": [], "values": [{"name": "N", "type": "REG_SZ", "data": value if on else "x"}],
                "replay": {"dirty": True, "format": "new", "applied": int(on), "out_of_sequence": False, "notes": [] if on else plain_notes}}
    real = srv.client.get

    async def get(*segments, params=None):
        return (answer(params), {}) if segments[-1] == "registry" else await real(*segments, params=params)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/NTUSER.DAT", key="K", **({"out_of_sequence": True} if asked else {}))
    assert out.get("out_of_sequence_note" if asked else "not_applied_note") == (note and getattr(srv, note))
    assert ("out_of_sequence_differs" in out) == compared and ("not_applied_note" in out) == (bool(note) and not asked)


@pytest.mark.parametrize("dirty, applied", [(False, 2), (True, 0)])
async def test_the_plain_reading_is_looked_at_only_where_entries_can_be_older(call, monkeypatch, dirty, applied):
    asked: list = []
    _registry(monkeypatch, [], asked, {"dirty": dirty, "format": "new", "applied": applied, "out_of_sequence": False, "notes": [OLDER]})
    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/NTUSER.DAT", key="K", out_of_sequence=True)
    assert len(asked) == 1 and "out_of_sequence_note" not in out


async def test_out_of_sequence_is_passed_noted_and_refused_by_an_older_cdexp(call, monkeypatch):
    asked: list = []
    replay = {"dirty": True, "format": "new", "applied": 3, "out_of_sequence": True, "notes": ["a gap"]}
    _registry(monkeypatch, [{"name": "v", "type": "REG_SZ", "data": "x"}], asked, replay)
    args = {"disk": "ntfs", "volume": "0", "hive": "/NTUSER.DAT", "key": "Software/Microsoft/Internet Explorer/IntelliForms"}
    out = await call("cdexp_registry", **args, out_of_sequence=True, subkey_values=True)
    assert all(p.get("out_of_sequence") == "1" for p in asked) and len(asked) == 2  # the key and its subkey's values
    assert out["out_of_sequence_note"] == srv.REG_UNORDERED_NOTE and "unverified" in out["out_of_sequence_note"]
    asked.clear()
    plain = await call("cdexp_registry", **args)
    assert "out_of_sequence" not in asked[0] and plain["out_of_sequence_note"] == srv.REG_NEWER_NOTE  # not asked: applied as newer
    _registry(monkeypatch, [], asked, {**replay, "out_of_sequence": False})  # asked, and nothing was out of order
    assert "out_of_sequence_note" not in await call("cdexp_registry", **args, out_of_sequence=True)
    _registry(monkeypatch, [], asked, {"dirty": True, "format": "new", "applied": 3, "notes": []})  # older cdexp
    with pytest.raises(ToolFailed, match="658b962"):
        await call("cdexp_registry", **args, out_of_sequence=True)
    assert "out_of_sequence" not in plain  # (no such key on the reply's top level either)


# -- cdexp's new outputs in the help ------------------------------------------------------------------------------------

def test_the_help_names_cdexps_round_38_outputs():
    journal = srv.ANALYSIS_HELP["journal"]
    assert "journal-name-lifecycles" in journal and "every record of a file that had a matching name" in journal
    assert "hard_links" in journal and "HARD_LINK_CHANGE" in journal
    assert "previous line's time" in srv.ANALYSIS_HELP["text-logs"] and "2d88546" in srv.ANALYSIS_HELP["text-logs"]
    assert "Dhcp 1007" in srv.EVTX_IDS_NOTE and "APIPA" in srv.EVTX_IDS_NOTE
    for why in ("evtx-evt", "evtx-dhcp"):
        assert srv.XP_DHCP_1007_WHY in srv.NEXT_WHY[why]
    assert "/$LogOnly" in srv.ANALYSIS_HELP["mlog"] and "no ref" in srv.ANALYSIS_HELP["mlog"]
    for kind in ("check-image", "pageranges"):
        assert "block hashes" in srv.ANALYSIS_HELP[kind] and "block-map hash" in srv.ANALYSIS_HELP[kind]
    assert len(srv.ANALYSIS_HELP["evtx"]) < 1300
