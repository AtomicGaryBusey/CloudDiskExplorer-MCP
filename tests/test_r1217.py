"""Round r1217's server items (section 4a of scores/r1217): the clock verdicts' double copy, index_calls, ready calls,
mail and file_types, where and the small items."""

from __future__ import annotations

import pytest
from conftest import ToolFailed  # noqa: F401
from test_r1212 import _clock_job

import clouddiskexplorer_mcp.server as srv

VERDICTS = ["times between 2019-01-01T00:00:00Z and 2019-01-02T00:00:00Z were written on a clock 18002 s fast"]


# -- item 1: the clock verdicts once, never beside a copy -----------------------------------------------------------

async def test_the_results_page_leaves_cdexps_copy_out(call, monkeypatch):
    _clock_job(monkeypatch, {"verdicts": VERDICTS, "notes": ["n"]})
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["clock_verdicts"] == VERDICTS
    assert "verdicts" not in (page.get("summary") or {}) and "verdicts" not in str(page.get("summary"))


async def test_a_started_result_gives_each_hoisted_finding_once(call, monkeypatch):
    async def waited(job, *_a):
        return {**job, "status": "done"}, 0.0

    async def finished(job, shown=True):
        return {**job, **srv._clock_windows("clock-changes", {"verdicts": VERDICTS})}

    async def nothing(*_a, **_k):
        return {}

    from test_round22 import NEW, _runs
    _runs(monkeypatch, 1 << 20, [*NEW, "clock-changes"])
    monkeypatch.setattr(srv, "_waited", waited)
    monkeypatch.setattr(srv, "_finished", finished)
    monkeypatch.setattr(srv, "_unread_jobs", nothing)
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="clock-changes")
    assert out["clock_verdicts"] == VERDICTS and "clock_verdicts" not in out["job"]
    assert "affected_windows_note" not in out["job"]
    assert str(out).count(VERDICTS[0]) == 1


# -- item 3: index_calls only for volumes not yet indexed --------------------------------------------------------

async def test_index_calls_leave_out_a_volume_already_indexed(call, monkeypatch):
    from test_round26 import _features

    async def post(*segments, body=None):
        return {"name": "inner-1", "volumes": [{"label": "0", "fs_type": "ntfs", "indexed": True},
                                               {"label": "1", "fs_type": "ntfs", "indexed": False},
                                               {"label": "2", "fs_type": "fat"}]}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["open-inner"])
    out = await call("cdexp_open_inner", disk="case", volume="0", path="/evidence/vm.zip")
    assert [c["arguments"]["volume"] for c in out["index_calls"]] == ["1", "2"]


async def test_no_index_calls_where_every_volume_is_indexed(call, monkeypatch):
    from test_round26 import _features

    async def post(*segments, body=None):
        return {"name": "inner-1", "volumes": [{"label": "0", "fs_type": "ntfs", "indexed": True}]}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["open-inner"])
    assert "index_calls" not in await call("cdexp_open_inner", disk="case", volume="0", path="/evidence/vm.zip")


# -- item 2: a page of copies gives the visits_once call ------------------------------------------------------------

@pytest.mark.parametrize("options, features, offered", [
    ({}, ["browser-history", "browser-visits-once"], True),
    ({"visits_once": True}, ["browser-history", "browser-visits-once"], False),
    ({}, ["browser-history"], False),
])
async def test_copies_on_a_page_offer_visits_once(call, monkeypatch, options, features, offered):
    from test_r1110 import _job
    rows = [{"url": "http://a", "same_as": "/W/index.dat (History)"}, {"url": "http://b"}]
    _job(monkeypatch, rows, "browser-history", features)
    monkeypatch.setattr(srv, "_runs", {})
    srv._remember_run("1-1", "pc", "2", "browser-history", options)
    out = await call("cdexp_job_results", job_id="1-1")
    assert ("visits_once_call" in out) is offered
    if offered:
        assert out["visits_once_call"]["arguments"]["options"] == {"visits_once": True}
        assert out["visits_once_note"].startswith("1 row(s) shown are copies")


# -- item 5: the prefetch refusal carries the launched call ----------------------------------------------------------

async def test_the_prefetch_refusal_gives_the_launched_call(call, monkeypatch):
    import json
    from test_round22 import NEW, _runs
    _runs(monkeypatch, 64 << 30, [*NEW, "launched"], 300)
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch")
    text = str(refused.value)
    want = json.dumps({"tool": "cdexp_run_analysis", "arguments": {"disk": "meta", "volume": "0", "kind": "launched"}})
    assert want in text and text.index(want) < text.index("The Prefetch folder holds")


# -- item 7: a lnk job finishing where cdexp_usb found unpaired volumes carries the read ----------------------------

@pytest.mark.parametrize("analysis, first", [("lnk", "lnk"), ("jumplists", "jumplist")])
async def test_a_finished_link_job_carries_the_unpaired_read(monkeypatch, analysis, first):
    from test_round25 import _done
    from test_round26 import _job as _job26
    _job26(monkeypatch, [{"lnk": "/a.lnk", "usb_volume": "STICK 1A2B"}], analysis, [analysis])
    srv._unpaired_seen[("pc", "2")] = 1
    out = await srv._finished(_done(analysis))
    assert out["read_with"]["arguments"]["where"] == {"usb_volume": {"exists": True}}
    assert out["read_with"]["arguments"]["columns"][0] == first and out["unpaired_note"].startswith("cdexp_usb found 1")


async def test_no_unpaired_read_elsewhere(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job as _job26
    _job26(monkeypatch, [{"lnk": "/a.lnk"}], "lnk", ["lnk"])
    srv._unpaired_seen[("pc", "9")] = 1  # another volume
    assert "unpaired_note" not in await srv._finished(_done("lnk"))


async def test_cdexp_usb_remembers_unpaired_volumes(call, monkeypatch):
    from test_r1216 import _usb
    _usb(monkeypatch, [{"label": "S", "volume_serial": "1", "unpaired": "x"}], [])
    await call("cdexp_usb", disk="ntfs", volume="0")
    assert srv._unpaired_seen[("ntfs", "0")] == 1


# -- item 12: on a page stopped by the budget, the collapse call comes before the rows -------------------------------

async def test_the_collapse_call_leads_a_full_page(call, monkeypatch):
    from test_r1110 import _job
    from test_r1212 import _log_rows
    _job(monkeypatch, _log_rows(400, message="Disconnecting " + "x" * 600), "text-logs",
         ["text-logs", "text-logs-collapse"])
    monkeypatch.setattr(srv, "_runs", {})
    srv._remember_run("1-1", "srv", "1", "text-logs", {})
    out = await call("cdexp_job_results", job_id="1-1", limit=400)
    assert out["stopped"] == "page_budget" and "collapse_call" in out
    keys = list(out)
    assert keys.index("collapse_call") < keys.index("rows") and keys.index("collapse_note") < keys.index("rows")


async def test_a_short_page_keeps_its_order(call, monkeypatch):
    from test_r1110 import _job
    from test_r1212 import _log_rows
    _job(monkeypatch, _log_rows(15), "text-logs", ["text-logs", "text-logs-collapse"])
    monkeypatch.setattr(srv, "_runs", {})
    srv._remember_run("1-1", "srv", "1", "text-logs", {})
    out = await call("cdexp_job_results", job_id="1-1")
    keys = list(out)
    assert "collapse_call" in out and keys.index("collapse_call") > keys.index("rows")


# -- items 4, 6, 9 --------------------------------------------------------------------------------------------------

def test_launched_reads_source_as_sources():
    assert srv.COLUMN_ALIASES["launched"]["source"] == "sources"


async def test_rows_from_two_stores_are_named_by_store_number_even_without_a_repeat(call, monkeypatch):
    from test_mail_message import INDEXED, PER_STORE
    from test_r1110 import _job as _job10  # noqa: F401
    from test_round26 import _job
    from test_round27 import FsVolume
    rows = [{"subject": "a", "identifier": 3, "store": "/home/u/Mail/Sent", "body": None},
            {"subject": "b", "identifier": 5, "store": "/home/u/Mail/Drafts", "body": None}]
    _job(monkeypatch, rows, "mail", INDEXED, FsVolume("ext4"), summary=PER_STORE)
    srv._remember_run("1-1", "pc", "2", "mail", {})
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert out["read_bodies"]["arguments"]["options"]["message"] == ["2#3", "1#5"]
    assert out["read_bodies_stores_note"].startswith("read_bodies names each message by its store's number")
    assert "identifier" in out["columns_added"]  # subject brings identifier now


async def test_one_store_keeps_bare_identifiers(call, monkeypatch):
    from test_mail_message import INDEXED, PER_STORE
    from test_round26 import _job
    from test_round27 import FsVolume
    rows = [{"subject": "a", "identifier": 3, "store": "/home/u/Mail/Sent", "body": None},
            {"subject": "b", "identifier": 4, "store": "/home/u/Mail/Sent", "body": None}]
    _job(monkeypatch, rows, "mail", INDEXED, FsVolume("ext4"), summary=PER_STORE)
    srv._remember_run("1-1", "pc", "2", "mail", {})
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert out["read_bodies"]["arguments"]["options"]["message"] == ["3", "4"]


# -- item 10: option errors in words -----------------------------------------------------------------------------

@pytest.mark.parametrize("kind, options, words", [
    ("check-archive", {"path": ["/a.zip", "/b.zip"]}, "one check-archive call per archive"),
    ("doc-meta", {"path": "/Users", "deleted": "include"}, "recovered: true reads the documents"),
])
def test_option_errors_say_what_to_do(kind, options, words):
    with pytest.raises(srv.ToolError, match=words):
        srv._check_options(kind, options, set())


# -- items 8 and 13: help wording ------------------------------------------------------------------------------------

async def test_the_where_help_shows_two_tests_on_one_column():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_job_results")
    assert '"prefix": "/users/", "not_contains": "/appdata/"' in tool.input_schema["properties"]["where"]["description"]


def test_mail_diff_help_names_an_opened_image_as_the_other_disk():
    assert "opened by cdexp_open_inner" in srv.ANALYSIS_HELP["mail-diff"]


# -- item 13: the bin hash offer listed only in offered_not_run, the shadow-copy offer still on the page ------------

async def test_the_shadow_copy_offer_stays_on_the_page(monkeypatch):
    from test_adopt1112 import SHADOW_ITEM
    from test_round25 import _done
    from test_round26 import _job as _job26
    _job26(monkeypatch, [SHADOW_ITEM], "recycle-bin", ["recycle-bin", "recycle-bin-contents-info"])
    out = await srv._finished(_done("recycle-bin"))
    assert [c for c in out.get("next_calls", []) if c["arguments"].get("kind") == "recycle-bin"]


# -- item 13 (part): an image check-image checks gets the call from cdexp_disk_info --------------------------------

async def test_disk_info_of_an_e01_points_at_check_image(call, monkeypatch):
    from test_round21 import E01_EVIDENCE, E01_IMAGE, _disks
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    _disks(monkeypatch, E01_IMAGE, E01_EVIDENCE)
    info = await call("cdexp_disk_info", disk="pc")
    assert info["check_image_call"] == {"tool": "cdexp_run_analysis", "arguments": {"disk": "pc", "kind": "check-image"}}
    assert info["check_image_note"] == srv.CHECK_IMAGE_POINTER


async def test_a_raw_image_gets_no_check_image_call(call, monkeypatch):
    from test_round21 import _disks
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    _disks(monkeypatch, "raw image", [])
    assert "check_image_call" not in await call("cdexp_disk_info", disk="pc")


# -- item 13 (part): which values value_names filtered is said beside them -----------------------------------------

@pytest.mark.parametrize("subkey_values, which", [(True, "subkeys"), (False, "key")])
async def test_value_names_says_what_it_filtered(call, monkeypatch, subkey_values, which):
    from test_r1216 import _hive
    _hive(monkeypatch, ["A", "B"], "zzz")
    out = await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="Uninstall", subkey_values=subkey_values,
                     value_names=["v1"])
    assert out["value_names_note"] == srv.REG_VALUE_NAMES_NOTE[which]
    assert "value_names_note" not in await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="Uninstall")


# -- item 8 (part): a where that left out nothing says so first ----------------------------------------------------

async def test_the_kept_all_note_leads_the_page(call, monkeypatch):
    from test_round37 import CLOCK_ROWS, _flag_job
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")
    out = await call("cdexp_job_results", job_id="1-1", where={"source": {"not_prefix": "no such source"}})
    keys = [k for k in out if k != "_untrusted"]
    assert out["where_kept_all_note"] == srv.WHERE_KEPT_ALL_NOTE and keys.index("where_kept_all_note") < keys.index(
        "rows")
    assert keys.index("where_kept_all_note") < keys.index("matched")


# -- item 8 (part): columns_only gives each column's form ------------------------------------------------------------

async def test_columns_only_gives_each_columns_form(call, monkeypatch):
    from test_r1110 import _job
    rows = [{"program": "a.exe", "paths": "C:\\\\a.exe | D:\\\\b.exe", "names": '["x", "y"]', "runs": 3,
             "large": True, "last_run": "2021-01-01T00:00:00Z", "tags": ["a"], "data": {"k": 1}, "note": None}]
    _job(monkeypatch, rows, "launched", ["launched"])
    out = await call("cdexp_job_results", job_id="1-1", columns_only=True)
    assert out["column_forms"] == {"program": "text", "paths": "joined text", "names": "JSON list", "runs": "number",
                                   "large": "boolean", "last_run": "time", "tags": "list", "data": "object",
                                   "note": "null"}
    assert out["column_forms_note"] == srv.COLUMN_FORMS_NOTE
    assert "a.exe" not in out["column_forms_note"]


# -- r1217 4b item 5, answered by cdexp: a flagged time stays in an entry's summary ----------------------------------

def test_a_flagged_time_is_kept_in_the_summary():
    flagged = {"path": "/a.pdf", "name": "a.pdf", "kind": "file", "atime": "2012-07-06T09:23:50Z",
               "times": {"atime": {"utc": "2012-07-06T09:23:50Z", "flag": "accessed before it was created: ..."},
                         "btime": {"utc": "2012-07-10T00:00:00Z"}}}
    assert srv._brief(flagged)["times"] == flagged["times"]
    plain = {**flagged, "times": {"atime": {"utc": "2012-07-06T09:23:50Z"}}}
    assert "times" not in srv._brief(plain)


# -- r1217 mail asks (cdexp 197bbb2b, c467d36e): headers bring identifier, orphan its reason -------------------------

async def test_mail_headers_bring_identifier_and_orphan_its_reason(call, monkeypatch):
    from test_r1110 import _job
    row = {"store": "/a.dbx", "from": "x", "to": "y", "date": "2004-01-01T00:00:00Z", "orphan": True,
           "orphan_basis": "no index record points to it", "identifier": "7", "subject": "s"}
    _job(monkeypatch, [row], "mail", [])
    out = await call("cdexp_job_results", job_id="1-1", columns=["from", "orphan"])
    assert set(out["columns_added"]) == {"identifier", "orphan_basis"}
    assert out["rows"][0]["identifier"] == "7" and out["rows"][0]["orphan_basis"] == row["orphan_basis"]
    assert "orphan_basis" in out["columns_added_note"]


def test_mail_help_names_orphan_basis_and_attachments_removed():
    text = srv.ANALYSIS_HELP["mail"]
    assert "orphan_basis" in text and "attachments_removed" in text


# -- item 13 (part): unread_jobs on a finished status only once no other job runs ------------------------------------

async def test_unread_jobs_wait_while_another_job_runs(monkeypatch):
    jobs = [{"id": 1, "status": "done"}, {"id": 2, "status": "running"}]
    monkeypatch.setattr(srv, "_unread_split", lambda jobs, gen: ([{"job_id": "1-3", "kind": "lnk"}], []))

    async def generation():
        return 1
    monkeypatch.setattr(srv.client, "generation", generation)
    assert await srv._unread_jobs(jobs, but="1-1") == {}
    assert (await srv._unread_jobs(jobs))["unread_jobs"] == 1  # cdexp_list_jobs: always
    jobs[1]["status"] = "done"
    assert (await srv._unread_jobs(jobs, but="1-1"))["unread_jobs"] == 1


# -- round r1218 items 3, 6, 11 ---------------------------------------------------------------------------------------

def test_a_flagged_time_asked_in_fields_brings_its_flag():
    entry = {"path": "/a.pdf", "atime": "2012-07-06T09:23:50Z", "mtime": "2012-07-10T00:00:00Z",
             "times": {"atime": {"utc": "2012-07-06T09:23:50Z", "flag": "accessed before it was created: ..."},
                       "mtime": {"utc": "2012-07-10T00:00:00Z"}, "ctime": {"flag": "x"}}}
    assert srv._shape(entry, False, ["atime", "mtime"])["time_flags"] == {"atime": "accessed before it was created: ..."}
    assert "time_flags" not in srv._shape(entry, False, ["mtime"])
    assert "time_flags" not in srv._shape(entry, False, ["atime", "times"])  # the flag is in times already


async def test_a_check_image_the_gate_would_refuse_gets_no_ready_call(call, monkeypatch):
    from test_round21 import E01_EVIDENCE, E01_IMAGE, _disks
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    _disks(monkeypatch, E01_IMAGE, E01_EVIDENCE)

    async def refused(disk):
        return srv.CHECK_IMAGE_WAITING  # round r1221, item 7: a cost refusal now gives its bound call (test_r1221)
    monkeypatch.setattr(srv, "_check_image_refusal", refused)
    info = await call("cdexp_disk_info", disk="pc")
    assert "check_image_call" not in info
    assert info["check_image_note"] == srv.CHECK_IMAGE_POINTER + srv.CHECK_IMAGE_COSTLY


async def test_a_where_on_from_owner_with_exists_says_what_it_holds(call, monkeypatch):
    from test_round26 import _job as job26
    from test_r1203 import FsVolume
    rows = [{"from": "a", "from_owner": True}, {"from": "b", "from_owner": False}]
    job26(monkeypatch, rows, "mail", ["mail"], FsVolume("ntfs"))
    out = await call("cdexp_job_results", job_id="1-1", where={"from_owner": {"exists": True}})
    assert out["from_owner_exists_note"] == srv.FROM_OWNER_EXISTS_NOTE
    out = await call("cdexp_job_results", job_id="1-1", where={"from_owner": {"eq": True}})
    assert "from_owner_exists_note" not in out


# -- round r1218 item 7: clock verdicts once per job ------------------------------------------------------------------

async def test_clock_verdicts_are_listed_once_per_job(call, monkeypatch):
    _clock_job(monkeypatch, {"verdicts": VERDICTS, "notes": ["n"]})
    first = await call("cdexp_job_results", job_id="1-1")
    assert first["clock_verdicts"] == VERDICTS
    again = await call("cdexp_job_results", job_id="1-1")
    assert "clock_verdicts" not in again and again["clock_verdicts_given"] == 1
    assert again["clock_verdicts_given_note"] == srv.CLOCK_VERDICTS_GIVEN_NOTE
    srv._jumps_given.clear()
    assert (await call("cdexp_job_results", job_id="1-1"))["clock_verdicts"] == VERDICTS


# -- round r1218 item 1: a job finished after cdexp_flagged says so; cdexp_flagged names running jobs ----------------

def test_a_job_finished_after_the_last_flagged_call_says_so():
    done = {"kind": "analysis", "status": "done", "id": "1-5"}
    assert srv._flagged_since(done) == {}  # cdexp_flagged not called yet
    srv._flagged_seen[1] = {"1-1", "1-2"}
    assert srv._flagged_since(done) == {"flagged_since": True, "flagged_since_note": srv.FLAGGED_SINCE_NOTE}
    assert srv._flagged_since({**done, "id": "1-2"}) == {}  # it was done at that call
    assert srv._flagged_since({**done, "status": "running"}) == {}
    assert srv._flagged_since({**done, "id": "2-5"}) == {}  # another cdexp gui: no call there


async def test_flagged_records_what_was_done_and_names_running_jobs(call, monkeypatch):
    from test_round36 import _flag_job
    _flag_job(monkeypatch, [{"a": 1}], "lnk")

    async def jobs(*segments, **_k):
        if segments == ("jobs",):
            return [{"id": 1, "kind": "analysis", "analysis": "lnk", "status": "done"},
                    {"id": 2, "kind": "analysis", "analysis": "evtx", "status": "running"}], {}
        return await real(*segments, **_k)
    real = srv.client.get
    monkeypatch.setattr(srv.client, "get", jobs)
    out = await call("cdexp_flagged")
    assert out["jobs_running"] == [{"job_id": "1-2", "kind": "evtx"}]
    assert out["jobs_running_note"] == srv.JOBS_RUNNING_NOTE
    assert srv._flagged_seen[1] == {"1-1"}


def test_browser_history_help_names_the_zone_in_force():
    text = srv.ANALYSIS_HELP["browser-history"]
    assert "c3416573" in text and "System log names for then" in text


# -- round r1218 item 1 (part): one count of the shadow copy's files with a checksum ---------------------------------

def test_files_with_a_checksum_are_counted_once_across_cloud_and_local():
    rows = [{"source": "snapshot.db", "event": "cloud entry", "name": "a.mp3", "doc_id": "d1", "checksum": "c1"},
            {"source": "snapshot.db", "event": "cloud entry", "name": "a.mp3", "doc_id": "d1", "checksum": "c1",
             "state": "deleted"},  # the same file in another state
            {"source": "snapshot.db", "event": "cloud entry", "name": "c.pdf", "doc_id": "d2", "checksum": "c4"},
            {"source": "snapshot.db", "event": "local entry", "name": "b.jpg", "doc_id": None, "checksum": "c2",
             "state": "deleted"},
            {"source": "snapshot.db", "event": "local entry", "name": "a.mp3", "doc_id": "d1", "checksum": "c1",
             "state": "deleted"},  # cdexp 0016bcce's matched doc ID: the cloud file again
            {"source": "snapshot.db", "event": "local entry", "name": "live.doc", "checksum": "c3", "state": "live"}]
    counts = srv._drive_entries(rows, 6, job_id="1-5")["shadow_cloud_entries"]
    assert counts["with_checksum"] == 2 and counts["deleted_local_with_checksum"] == 2
    assert counts["files_with_checksum"] == 3  # d1, d2 and b.jpg
    assert "files_with_checksum" not in srv._drive_entries(rows[:1], 1)["shadow_cloud_entries"]
    assert "files_with_checksum" in srv.DRIVE_ENTRIES_NOTE


# -- round r1218 item 10: a date alone as a range bound says how it compares ---------------------------------------

async def test_a_date_only_bound_says_how_it_compares(call, monkeypatch):
    from test_r1110 import _job
    rows = [{"modified": "2016-04-03T10:00:00Z"}, {"modified": "2016-04-02T10:00:00Z"}, {"modified": None}]
    _job(monkeypatch, rows, "persistence", [])
    out = await call("cdexp_job_results", job_id="1-1", where={"modified": {"gte": "2016-04-03"}})
    assert out["matched"] == 1 and out["where_date_bounds"] == ["modified"]
    assert out["where_date_note"] == srv.WHERE_DATE_NOTE
    out = await call("cdexp_job_results", job_id="1-1", where={"modified": {"gte": "2016-04-03T00:00:00Z"}})
    assert "where_date_bounds" not in out


# -- round r1218 item 5: renamed lifecycles counted; FILE_DELETE's limit said ----------------------------------------

def test_a_journal_counts_its_renamed_lifecycles():
    rows = [{"names": '["a.doc", "b.doc"]'}, {"names": '["c.doc"]'}, {"names": "x | y"}, {"names": None}]
    # Round r1222, item 3 adds the extension-change set (none here: a.doc to b.doc keeps .doc).
    assert srv.ROW_COUNTERS["journal"](rows) == {"renamed_lifecycles": 1, "renamed_type_changed": set(),
                                              "ntfs_deleted_only": 0}  # round r1225, item 10
    assert srv.ROW_COUNT_NOTES["renamed_lifecycles"] == srv.RENAMED_LIFECYCLES_NOTE
    assert "renamed_lifecycles" in srv.ROW_COUNTS_TOP
    test = srv.WhereTest(**{"contains": srv.RENAMED_LIFECYCLES_WHERE["names"]["contains"]})
    assert srv._passes(rows[0]["names"], test) and not srv._passes(rows[1]["names"], test)


@pytest.mark.parametrize("reason, noted", [("FILE_DELETE", True), (["usn_reason_file_delete"], True),
                                           ("RENAME_NEW_NAME", False), (None, False)])
def test_a_file_delete_lifecycle_reason_says_what_it_leaves_out(monkeypatch, reason, noted):
    monkeypatch.setitem(srv._job_options, "1-7", {"lifecycles": True, **({"lifecycle_reason": reason} if reason else {})})
    out = srv._journal_under("journal", "1-7")
    assert (out.get("lifecycle_reason_note") == srv.LIFECYCLE_DELETE_NOTE) is noted


# -- round r1218 item 4: store numbers in a mail where are read as the stores' paths --------------------------------

async def test_store_numbers_in_a_mail_where_are_read_as_paths(call, monkeypatch):
    from test_round26 import _job as job26
    from test_r1203 import FsVolume
    rows = [{"store": "/oe/Inbox.dbx", "subject": "a"}, {"store": "/oe/Sent Items.dbx", "subject": "b"}]
    summary = {"per_store": [{"store": "/oe/Inbox.dbx", "index": 1}, {"store": "/oe/Sent Items.dbx", "index": 2}]}
    job26(monkeypatch, rows, "mail", ["mail"], FsVolume("ntfs"), summary=summary)
    out = await call("cdexp_job_results", job_id="1-1", where={"store": {"in": ["2"]}})
    assert out["matched"] == 1 and out["store_read_as"] == {"2": "/oe/Sent Items.dbx"}
    assert out["store_read_as_note"] == srv.STORE_READ_AS_NOTE
    out = await call("cdexp_job_results", job_id="1-1", where={"store": {"in": ["2", "9"]}})  # 9 is no store
    assert "store_read_as" not in out and out["matched"] == 0


# -- round r1218 item 8: repeats counted as cdexp's collapse folds them (a port masked) -----------------------------

async def test_messages_differing_only_in_a_port_count_as_repeats(call, monkeypatch):
    from test_r1212 import _job as job12, _log_rows
    rows = [{**r, "message": f"Connection closed by 10.0.0.5 port {50000 + i}"} for i, r in enumerate(_log_rows(15))]
    job12(monkeypatch, rows, "text-logs", ["text-logs", "text-logs-collapse"])
    srv._remember_run("1-1", "pc", "2", "text-logs", {})
    out = await call("cdexp_job_results", job_id="1-1", columns=["line", "message"])
    assert out["collapse_note"] == srv.COLLAPSE_NOTE.format(n=14)
    other = [{**r, "message": f"uid={i} port 1"} for i, r in enumerate(_log_rows(15))]  # other numbers are never masked
    job12(monkeypatch, other, "text-logs", ["text-logs", "text-logs-collapse"])
    assert "collapse_call" not in await call("cdexp_job_results", job_id="1-1", columns=["line", "message"])


# -- round r1218 item 9: a journal read whole quickly before lets a whole journal start -----------------------------

def _journal_job(started, finished, job_id="1-4"):
    return {"id": job_id, "analysis": "journal", "disk": "pc", "volume": "2", "started": started, "finished": finished}


def test_a_finished_journal_keeps_its_time(monkeypatch):
    summary = {"notes": ["12 of 326026 records listed"]}
    monkeypatch.setitem(srv._job_options, "1-4", {"under": "/Users"})
    srv._keep_journal_pace(_journal_job(100.0, 105.0), summary)
    assert srv._journal_pace[("pc", "2")] == (5.0, 326026, 105.0)
    srv._keep_journal_pace(_journal_job(10.0, 50.0), summary)  # an older job replaces nothing
    assert srv._journal_pace[("pc", "2")][0] == 5.0
    monkeypatch.setitem(srv._job_options, "1-5", {})
    srv._keep_journal_pace(_journal_job(200.0, 400.0, "1-5"), {"notes": ["no count here"]})  # no M: not kept
    assert srv._journal_pace[("pc", "2")][0] == 5.0
    srv._keep_journal_pace(_journal_job(200.0, 400.0, "1-9"), summary)  # not this server's run (options unknown)
    assert srv._journal_pace[("pc", "2")][0] == 5.0


async def test_a_whole_journal_starts_where_one_was_read_quickly(monkeypatch):
    async def size(disk, volume):
        return 64 << 30

    async def waits(disk):
        return False
    monkeypatch.setattr(srv, "_volume_size", size)
    monkeypatch.setattr(srv, "_source_waits", waits)
    assert await srv._too_costly("pc", "2", "journal", {}) == srv.COST_REFUSED["journal"]
    srv._journal_pace[("pc", "2")] = (5.0, 326026, 105.0)
    assert await srv._too_costly("pc", "2", "journal", {}) is None
    srv._journal_pace[("pc", "2")] = (srv.JOURNAL_FAST_SECONDS + 1, 326026, 106.0)
    assert await srv._too_costly("pc", "2", "journal", {}) == srv.COST_REFUSED["journal"]


# -- round r1218 item 12: an unread job a whole where matched nothing in says so -------------------------------------

async def test_an_unread_job_names_a_where_that_matched_none(call, monkeypatch):
    from test_round36 import _flag_job
    _flag_job(monkeypatch, [{"kind": "cron", "modified": "2016-01-01T00:00:00Z"}] * 3, "persistence")
    out = await call("cdexp_job_results", job_id="1-1", where={"kind": "systemd"})
    assert out["matched"] == 0
    flagged = await call("cdexp_flagged")
    entry = next(e for e in flagged["unread"] if e["job_id"] == "1-1")
    assert entry["where_matched_none"] is True and flagged["where_matched_none_note"] == srv.WHERE_MATCHED_NONE_NOTE
    await call("cdexp_job_results", job_id="1-1", where={"kind": "cron"})  # a where that matched: read
    assert not any(e["job_id"] == "1-1" for e in (await call("cdexp_flagged")).get("unread", []))


def test_writer_offsets_is_kept_in_the_summary_and_a_field():
    entry = {"path": "/a", "writer_offsets": {"mtime": {"offset": "+04:00", "basis": "x"}}}
    assert srv._brief(entry)["writer_offsets"] == entry["writer_offsets"]
    assert "writer_offsets" in srv.EntryField.__args__


# -- round r1218 item 12: search_files stopped at max_files with no match says where to go next ----------------------

def test_the_max_files_hint_fits_within_the_room_the_page_keeps():
    assert len(srv.STOP_NOTES["max_files"]) + len(srv.MAX_FILES_NONE_NOTE) <= len(srv.STOP_NOTES[srv.LONGEST_STOP])
    assert "max_files" in srv.MAX_FILES_NONE_NOTE and "under" in srv.MAX_FILES_NONE_NOTE


async def test_search_files_stopped_at_max_files_with_no_match_gives_the_hint(call, indexed_ntfs):
    from test_tools import BIG
    none = await call("cdexp_search_files", **BIG, pattern="zzzz-none", name="file-1*.txt", max_files=3)
    assert none["stopped"] == "max_files" and srv.MAX_FILES_NONE_NOTE in none["notes"]
    some = await call("cdexp_search_files", **BIG, pattern="file", name="file-1*.txt", max_files=3)
    assert some["stopped"] == "max_files" and srv.MAX_FILES_NONE_NOTE not in some["notes"]


# -- round r1218 item 12: carved texts that differ only in their numbers are folded, the numbers kept ---------------

def test_carved_texts_differing_only_in_numbers_are_folded():
    text = ("deleted name from the directory blocks of inode {} (its own fields are another file's now, so its size, "
            "times and contents are not this name's; ext_recovery gives the inode's), entry {} of that block")
    shaped = [{"path": "/a", "carved": text.format(12, 3)}, {"path": "/b", "carved": text.format(4071, 9)},
              {"path": "/c", "carved": text.format(12, 3)}, {"path": "/d", "carved": "short 1"},
              {"path": "/e", "carved": "short 2"}]
    out = srv._fold_carved(shaped)
    assert out[0]["carved"] == text.format(12, 3)
    assert out[1] == {"path": "/b", "carved": srv.CARVED_LIKE, "carved_numbers": ["4071", "9"]}
    assert out[2]["carved"] == srv.CARVED_SAME
    assert out[4]["carved"] == "short 2"  # a short text is kept: its marker would be longer
    table = srv._entries_as_table({"entries": out}, False)
    assert table["carved_folded"] == 2


# -- round r1218 item 12: a long registry value beside others is cut, with a call reading it alone ------------------

async def test_a_long_registry_value_is_cut_with_a_read_call(call, monkeypatch):
    import json
    from test_adopt1109 import _features
    blob = "AB" * 3000

    async def get(*segments, params=None):
        return {"path": "Certs", "written": None, "subkeys": [],
                "values": [{"name": "small", "type": "REG_SZ", "data": "x"},
                           {"name": "Blob", "type": "REG_BINARY", "data": blob},
                           {"name": "Blob2", "type": "REG_BINARY", "data": blob}]}, {}
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["registry", "registry-segments"])
    out = await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="Certs")
    small, big, _big2 = out["values"]
    assert "data_cut" not in small and small["data"] == "x"
    assert big["data"] == blob[:srv.REG_VALUE_CHARS] + srv.CELL_CUT_MARK and big["data_cut"] == ["data"]
    assert big["read_call"] == {"tool": "cdexp_registry", "arguments": {
        "disk": "pc", "volume": "1", "hive": "/h", "key": "Certs", "value_offset": 1, "limit": 1}}
    assert "Blob" not in json.dumps(big["read_call"])
    alone = await call("cdexp_registry", **big["read_call"]["arguments"])
    assert alone["values"][0]["data"] == blob and "data_cut" not in alone["values"][0]
    later = await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="Certs", value_offset=0, limit=2)
    assert later["values"][1]["read_call"]["arguments"]["value_offset"] == 1
    paged = await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="Certs", value_offset=1)
    assert paged["values"][1]["read_call"]["arguments"]["value_offset"] == 2  # its place in the key, not the page


# -- round r1218 item 12: one stream for each path in cdexp_read_files --------------------------------------------

async def test_read_files_reads_a_stream_for_each_path(call, indexed_ntfs):
    out = await call("cdexp_read_files", disk=indexed_ntfs, volume="0", paths=["/$Secure", "/$Secure"],
                     streams=["$SDS", ""], max_bytes_each=64)
    first, second = out["items"]
    assert first.get("stream") == "$SDS" and "stream" not in second
    alone = await call("cdexp_read_files", disk=indexed_ntfs, volume="0", paths=["/$Secure"], stream="$SDS",
                       max_bytes_each=64)
    assert first["bytes"] == alone["items"][0]["bytes"]


@pytest.mark.parametrize("args", [{"streams": ["$SDS"], "paths": ["/a", "/b"]},
                                  {"streams": ["$SDS", ""], "paths": ["/a", "/b"], "stream": "x"}])
async def test_streams_must_match_the_paths(call, args):
    with pytest.raises(ToolFailed, match="one stream for each path"):
        await call("cdexp_read_files", disk="d", volume="0", **args)


def test_streams_rest_note_names_the_slice():
    assert srv.STREAMS_REST_NOTE.format(at=3) == ("with paths[3:], give streams[3:]: the streams of the paths not "
                                                  "read, in the same order")


# -- cdexp 5ac6d251 (logins-remote): logins takes remote ------------------------------------------------------------

def test_logins_takes_remote_checked_and_gated():
    assert "remote" in srv.ANALYSIS_OPTIONS["logins"]
    assert srv.R1203_OPTIONS[("logins", "remote")] == ("logins-remote", "5ac6d251")
    with pytest.raises(srv.ToolError, match="logins remote"):
        srv._check_r1203_options("logins", {"remote": "yes"})
    srv._check_r1203_options("logins", {"remote": True})
    assert "local_left_out" in srv.ANALYSIS_HELP["logins"]


def test_ntfs_recovery_is_kept_in_the_summary_and_a_field():
    entry = {"path": "/QuickCrypto.ini", "deleted": True,
             "ntfs_recovery": {"clusters": 2, "in_use_now": 1, "contents": "1 of 2 in use again now: ..."}}
    assert srv._brief(entry)["ntfs_recovery"] == entry["ntfs_recovery"]
    assert "ntfs_recovery" in srv.EntryField.__args__


# -- r1218 W10 r1 item 3: items filters a list cell's items -------------------------------------------------------

async def test_items_filters_the_items_of_list_cells(call, monkeypatch):
    from test_r1110 import _job
    rows = [{"executable": "A.EXE", "files": ["\\WINDOWS\\SYSTEM32\\NTDLL.DLL", "\\USERS\\X\\A.DLL"]},
            {"executable": "B.EXE", "files": '["\\\\WINDOWS\\\\SYSTEM32\\\\K.DLL", "\\\\TEMP\\\\B.DLL"]'}]
    _job(monkeypatch, rows, "prefetch", [])
    out = await call("cdexp_job_results", job_id="1-1", items={"files": {"not_contains": "\\System32\\"}})
    assert out["rows"][0]["files"] == ["\\USERS\\X\\A.DLL"]
    assert out["rows"][1]["files"] == '["\\\\TEMP\\\\B.DLL"]'
    assert out["items_left_out"] == {"files": 2} and out["items_note"] == srv.ITEMS_NOTE
    assert len(out["rows"]) == 2  # rows are not left out by it
    with pytest.raises(ToolFailed, match="where files"):
        await call("cdexp_job_results", job_id="1-1", items={"files": {"bogus": 1}})
