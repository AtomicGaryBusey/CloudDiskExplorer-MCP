"""Round r1221's server fixes (the owner's picks by pop-up, 2026-12-19)."""
import json
import typing
import pytest

import clouddiskexplorer_mcp.server as srv
from conftest import ToolFailed

FWD = {"logged": "2021-04-29T19:00:00Z", "from": "a", "to": "b", "seconds": 18002.0, "direction": "forward"}
BACK = {"logged": "2021-04-25T10:00:01Z", "from": "c", "to": "d", "seconds": -7200.0, "direction": "back"}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(srv, "_jumps_given", {})


# -- item 1: forward clock sets lead, and stay when the list is given once -----------------------------------------------

def test_forward_changes_lead_and_stay_after_the_list_is_given():
    first = srv._jumps_once("1-7", {"_untrusted": "x", "clock_verdicts": ["v"], "large_jumps": [BACK, FWD]})
    assert list(first)[:3] == ["_untrusted", "forward_jumps", "forward_jumps_note"]
    assert first["forward_jumps"] == [FWD] and first["large_jumps"] == [BACK, FWD]
    flag = srv._jumps_once("1-7", {"large_jumps": [BACK, FWD]})
    assert "large_jumps" not in flag and flag["large_jumps_given"] == 2 and flag["forward_jumps"] == [FWD]
    assert list(flag)[0] == "forward_jumps"


def test_no_forward_change_gives_none_and_at_most_five_are_listed():
    assert "forward_jumps" not in srv._jumps_once("1-8", {"large_jumps": [BACK]})
    many = [dict(FWD, seconds=float(i)) for i in range(7)]
    assert len(srv._jumps_once("1-9", {"large_jumps": many})["forward_jumps"]) == srv.FORWARD_SHOWN


# -- item 2: ext_rows_mostly never names root, and says the newest deletions' share ----------------------------------

async def _gen(monkeypatch):
    async def generation():
        return 1
    monkeypatch.setattr(srv.client, "generation", generation)


async def test_root_is_never_named_and_the_newest_tenth_is_counted(monkeypatch):
    await _gen(monkeypatch)
    old = [{"uid": 0, "parent_dir": "/var/lib/db", "deleted": f"2019-01-01T00:00:{i:02d}Z"} for i in range(40)]
    churn = [{"uid": 113, "parent_dir": "/var/lib/db", "deleted": f"2019-02-01T00:00:{i:02d}Z"} for i in range(45)]
    attack = [{"uid": 107, "parent_dir": "/tmp", "deleted": f"2019-04-01T00:00:{i:02d}Z"} for i in range(15)]
    out = await srv._row_counts("1-40", "ext-deleted", old + churn + attack, 100)
    mostly = out["ext_rows_mostly"]
    # root not counted; round r1224, item 5: the newest deletions' own leader named
    assert mostly["uid"] == {"value": "113", "rows": 45, "of": 60, "newest": {"rows": 0, "of": 10},
                             "newest_top": {"value": "107", "rows": 10, "of": 10}}
    assert mostly["parent_dir"] == {"value": "/var/lib/db", "rows": 85, "of": 100, "newest": {"rows": 0, "of": 10},
                                    "newest_top": {"value": "/tmp", "rows": 10, "of": 10}}
    assert "newest_top" in srv.EXT_DOMINANT_NOTE
    assert "newest" in srv.EXT_DOMINANT_NOTE and "root is never named" in srv.EXT_DOMINANT_NOTE
    only_root = [{"uid": 0, "parent_dir": f"/d{i}", "deleted": "t"} for i in range(10)]
    assert "ext_rows_mostly" not in await srv._row_counts("1-41", "ext-deleted", only_root, 10)


async def test_a_running_ext_deleted_gets_the_time_range_hint_on_its_start(call, monkeypatch):
    from test_round22 import _runs as _started
    _started(monkeypatch, 16 << 30, ["ext-deleted", srv.EXT_DELETED_TIMES_FEATURE])
    started = await call("cdexp_run_analysis", disk="meta", volume="0", kind="ext-deleted")
    assert started["ext_deleted_note"] == srv.EXT_DELETED_TIMES_NOTE
    _started(monkeypatch, 16 << 30, ["ext-deleted", srv.EXT_DELETED_TIMES_FEATURE])
    ranged = await call("cdexp_run_analysis", disk="meta", volume="0", kind="ext-deleted",
                        options={"after": "2019-01-01T00:00:00Z"})
    assert "ext_deleted_note" not in ranged
    _started(monkeypatch, 1 << 30, ["ext-deleted", srv.EXT_DELETED_TIMES_FEATURE])  # a small volume: no hint
    assert "ext_deleted_note" not in await call("cdexp_run_analysis", disk="meta", volume="0", kind="ext-deleted")


# -- item 3: a flagged time on an entry with cdexp's writers line points at it ---------------------------------------

def test_a_flagged_time_with_writers_agreeing_points_at_the_writers_line():
    times = {"atime": {"flag": "accessed before it was created"}, "btime": {}}
    same = {"atime": {"offset": -240}, "btime": {"offset": -240}}
    entry = {"times": times, "writer_offsets": same, "writers": "atime by macOS; btime as recorded"}
    assert srv._writers_differ(entry) == {"time_writers_note": srv.TIME_WRITERS_SAID}
    assert srv._writers_differ({**entry, "writers": ""}) == {}
    assert srv._writers_differ({**entry, "times": {"atime": {}, "btime": {}}}) == {}
    differ = {**entry, "writer_offsets": {"atime": {"offset": 240}, "btime": {"offset": -240}}}
    assert srv._writers_differ(differ) == {"time_writers_note": srv.TIME_WRITERS_NOTE}


# -- item 8: the folded utc_offsets value given once beside the count ------------------------------------------------

def test_the_common_offsets_are_given_once_beside_the_count():
    same = {"btime": 240, "mtime": 240}
    other = {"btime": -240, "mtime": -240}
    shaped = [{"path": "/o", "utc_offsets": other}, {"path": "/a", "utc_offsets": same},
              {"path": "/b", "utc_offsets": dict(same)}, {"path": "/c", "utc_offsets": dict(same)},
              {"path": "/p", "utc_offsets": dict(other)}]
    page = srv._entries_as_table({"entries": srv._fold_offsets(shaped)}, False)
    assert page["utc_offsets_common"] == same and page["utc_offsets_folded"] == 2
    assert list(page).index("utc_offsets_common") < list(page).index("utc_offsets_folded_note")


# -- item 5: a mail job's message folds its per-store notes before any cut ---------------------------------------------

async def test_a_mail_message_folds_its_store_notes_before_cutting(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job
    same = "; ".join(f"/Users/x/{i}/Inbox.dbx: owner, from Outlook Express's accounts" for i in range(60))
    message = "300 row(s); 60 mail store(s); " + same + "; /Users/x/z/Sent.dbx: None"
    _job(monkeypatch, [{"subject": "s"}], "mail", ["mail"])
    out = await srv._finished({**_done("mail"), "message": message})
    assert out["message_notes_folded"] == 59 and "message_cut" not in out
    assert out["message"].startswith("300 row(s); 60 mail store(s); owner, from Outlook Express's accounts [said of 60")
    assert out["message"].endswith("; /Users/x/z/Sent.dbx: None")  # a "PATH: None" note is never folded
    plain = await srv._finished({**_done("mail"), "message": "3 row(s); 1 mail store(s)"})
    assert "message_notes_folded" not in plain and plain["message"] == "3 row(s); 1 mail store(s)"


# -- item 6: launched's cost said in the prefetch refusal, and its rows said to come late -----------------------------

async def test_the_launched_sentence_gives_at_least_the_prefetch_time(call, monkeypatch):
    from conftest import ToolFailed
    from test_round22 import NEW, _runs as _started
    _started(monkeypatch, 64 << 30, [*NEW, "launched"], 300)
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch")
    text = str(refused.value)
    # Round r1222, item 6: launched reads each .pf's header; prefetch's time is not given as its own.
    assert srv.PREFETCH_LAUNCHED_COST in text and "without this cost" not in text and "at least" not in text


async def test_a_running_launched_job_says_its_rows_come_at_the_end(call, monkeypatch):
    from test_round22 import _runs as _started
    _started(monkeypatch, 1 << 30, ["launched"])
    started = await call("cdexp_run_analysis", disk="meta", volume="0", kind="launched")
    assert started["rows_note"] == srv.LAUNCHED_ROWS_LATE_NOTE


# -- item 7: a check-image over the cost gate gets its cost and a call with the token bound ---------------------------

async def test_a_costly_check_image_gets_its_cost_and_a_bound_call(call, monkeypatch):
    from test_round21 import E01_EVIDENCE, E01_IMAGE, _disks
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    _disks(monkeypatch, E01_IMAGE, E01_EVIDENCE)

    async def refused(disk):
        return "not started: check-image verifies the whole image: about 358 minutes. To verify it anyway"
    monkeypatch.setattr(srv, "_check_image_refusal", refused)
    info = await call("cdexp_disk_info", disk="pc")
    args = info["check_image_call"]["arguments"]
    assert args["disk"] == "pc" and args["kind"] == "check-image" and args["confirm_cost"].startswith("cost-")
    assert info["check_image_cost"] == "check-image verifies the whole image: about 358 minutes"
    assert srv._cost_tokens[args["confirm_cost"]] == ("analysis", "pc", None, "check-image", "{}")
    assert info["check_image_note"] == srv.CHECK_IMAGE_POINTER + srv.CHECK_IMAGE_CONFIRMED


@pytest.mark.parametrize("why", ["CHECK_IMAGE_NOT_OPEN", "CHECK_IMAGE_WAITING"])
async def test_an_image_not_open_or_waiting_gets_no_token(call, monkeypatch, why):
    from test_round21 import E01_EVIDENCE, E01_IMAGE, _disks
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    _disks(monkeypatch, E01_IMAGE, E01_EVIDENCE)

    async def refused(disk):
        return getattr(srv, why)
    monkeypatch.setattr(srv, "_check_image_refusal", refused)
    info = await call("cdexp_disk_info", disk="pc")
    assert "check_image_call" not in info and "check_image_cost" not in info


async def test_the_bound_token_starts_check_image(call, monkeypatch):
    started = []

    async def refused(disk, volume, kind, options, _builds, _small):
        return "not started: about 358 minutes. To verify it anyway"

    async def post(*segments, body=None):
        started.append(segments)
        return {"job": {"id": "991", "kind": "analysis", "status": "running", "analysis": "check-image"}}

    async def nothing():
        return None

    monkeypatch.setattr(srv, "_too_costly", refused)
    monkeypatch.setattr(srv, "_concurrent_refusal", nothing)
    monkeypatch.setattr(srv.client, "post", post)
    token = srv._cost_token(("analysis", "pc", None, "check-image", "{}"))
    await call("cdexp_run_analysis", disk="pc", kind="check-image", confirm_cost=token)
    assert started == [("disks", "pc", "analysis", "check-image")]


# -- item 9: the smaller items --------------------------------------------------------------------------------------

async def test_columns_only_on_a_running_job_gives_its_status(call, monkeypatch):
    from test_round26 import _job
    _job(monkeypatch, [{"a": 1}], "evtx", ["evtx"])

    async def get(*segments, params=None):
        raise srv.CdexpApiError(409, "not_ready", "the job has no result yet")

    async def status(job_id, wait_seconds=0, ctx=None):
        return {"id": job_id, "status": "running", "progress": 0.5}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "cdexp_job_status", status)
    out = await call("cdexp_job_results", job_id="1-1", columns_only=True)
    assert out["not_ready"] is True and out["status"] == "running"


def test_path_in_fields_is_taken_and_given_once():
    assert "path" in srv.EntryField.__args__
    assert list(srv._shape({"path": "/a", "size": 3}, False, ["path", "size"])) == ["path", "size"]


def test_usb_volume_is_never_cut():
    assert "usb_volume" in srv.CELL_NOTE_NAMES


async def test_doc_metas_refusal_of_deleted_names_its_options(call):
    from conftest import ToolFailed
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="doc-meta", options={"deleted": False})
    text = str(refused.value)
    assert srv.DOC_META_DELETED in text
    assert ("doc-meta's options: by_content (true or false), path (a path or a list of them), "
            "preview (characters, 1 to 65536), recovered (true or false)") in text


def test_a_flag_keeps_its_name_first_before_the_forward_changes():
    flag = srv._jumps_once("1-12", {"flag": "clock_large_jumps", "job_id": "1-12", "large_jumps": [FWD]})
    assert list(flag)[:3] == ["flag", "job_id", "forward_jumps"]


# -- cdexp d3a9561b: a Linux accounts finding's sudoers_times is trimmed to a page with its other lists ----------------

async def test_sudoers_times_is_trimmed_with_the_other_lists(call, monkeypatch):
    real = srv.client.get
    many = [{"path": f"/etc/sudoers.d/{i}" + "x" * 300, "modified": "2019-10-05T10:00:00Z",
             "changed": "2019-10-05T10:00:00Z"} for i in range(400)]

    async def get(*segments, params=None):
        if segments[-1] != "accounts":
            return await real(*segments, params=params)
        return {"volume": "0", "found": [{"system": "linux", "users": [], "groups": [], "sudoers": [],
                                          "sudoers_times": many}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_accounts", disk="ntfs", volume="0")
    kept = out["found"][0]["sudoers_times"]
    assert 0 < len(kept) < 400 and srv._size(out) <= srv.PAGE_BUDGET


def test_diff_help_names_its_row_times():
    assert "modified_a (A's modified time" in srv.ANALYSIS_HELP["diff"]


# -- cdexp f5510c3e, 98ff64ab: diff atime, refused without diff-atime ------------------------------------------------

def test_diff_atime_is_gated_checked_and_named():
    assert srv.R1203_OPTIONS[("diff", "atime")] == ("diff-atime", "98ff64ab")
    assert "atime" in srv.ANALYSIS_OPTIONS["diff"] and "atime" in srv.NOT_NARROWING and "atime" in srv.COVERING_EXTRAS
    with pytest.raises(srv.ToolError, match="diff atime: true or false"):
        srv._check_r1203_options("diff", {"atime": "yes"})
    srv._check_r1203_options("diff", {"atime": True})
    assert "summary.accessed_only" in srv.ANALYSIS_HELP["diff"]


def test_diff_help_names_added_then_moved():
    assert "summary.added_then_moved: from alone does not mean moved" in srv.ANALYSIS_HELP["diff"]


def test_launched_shows_folders_and_the_help_names_joined_folders_and_ref_records():
    assert "folders" in srv.COLUMNS_DEFAULT["launched"]
    assert "summary.joined_folders" in srv.ANALYSIS_HELP["launched"]
    assert "summary.ref_records" in srv.ANALYSIS_HELP["journal"]


def test_burns_help_names_in_folder_at_start():
    assert "in_folder_at_start is what the burn folder held" in srv.ANALYSIS_HELP["burns"]


# -- cdexp after f5510c3e (r1220 DL r2 item 5): zipscan offset without path, the volume's bytes ------------------------

def test_zipscan_takes_offset_alone_as_the_volumes_bytes():
    srv._check_options("zipscan", {"offset": 4096, "length": 1 << 20}, set())  # no refusal
    with pytest.raises(srv.ToolError, match="disk_offset alone"):
        srv._check_options("zipscan", {"offset": 4096, "disk_offset": 0}, set())


# -- round r1222 (Linux 3/3: ext-deleted's status a bare error) ------------------------------------------------------

async def test_rows_with_no_owner_at_one_deletion_time_do_not_break_the_counts(monkeypatch):
    await _gen(monkeypatch)
    rows = [{"uid": 107, "parent_dir": "/tmp", "deleted": "2019-04-01T00:00:00Z"},
            {"uid": None, "parent_dir": None, "deleted": "2019-04-01T00:00:00Z"},
            {"uid": 107, "parent_dir": "/tmp", "deleted": "2019-04-02T00:00:00Z"}]
    out = await srv._row_counts("1-50", "ext-deleted", rows, 3)
    assert out["ext_rows_mostly"]["uid"]["value"] == "107"


# -- round r1222, item 1: typed installs by command, first and last past the cap ----------------------------------------

async def test_typed_installs_are_one_entry_a_command_and_keep_the_last_ones(monkeypatch):
    await _gen(monkeypatch)
    mark = srv.TYPED_INSTALLS_MARK
    rows = [{"time": f"2016-04-03T10:{i // 60:02d}:{i % 60:02d}Z", "action": "install", "package": f"dep{j}",
             "version": "1", "commandline": f"apt-get install tool{i}", "note": mark}
            for i in range(60) for j in range(2)]
    rows.append({"time": "2016-05-04T12:00:00Z", "action": "install", "package": "eggdrop", "version": "1.6",
                 "commandline": "apt-get install eggdrop", "note": mark})
    out = await srv._row_counts("1-60", "packages", rows, len(rows))
    listed = out["typed_installs"]
    assert len(listed) == srv.TYPED_INSTALLS_SHOWN and out["typed_installs_left_out"] == 61 - srv.TYPED_INSTALLS_SHOWN
    assert listed[0] == {"time": "2016-04-03T10:00:00Z", "action": "install", "commandline": "apt-get install tool0",
                         "packages": "dep0 1, dep1 1"}
    assert listed[-1]["commandline"] == "apt-get install eggdrop"  # the last command, past the cap, is kept
    assert "typed_installs_left_out" in srv.ROW_COUNTS_TOP


# -- round r1222, item 3: renames that changed a file's extension, counted apart --------------------------------------

async def test_renames_to_another_extension_are_counted_with_a_where_on_their_files(monkeypatch):
    import json
    await _gen(monkeypatch)
    rows = [{"file": 5001, "names": json.dumps(["design_concept.docx", "space_and_earth.mp4"])},
            {"file": "5002", "names": json.dumps(["a.txt", "b.TXT"])},  # the same extension, folded
            {"file": 5003, "names": json.dumps(["only.doc"])},
            {"file": True, "names": json.dumps(["x.doc", "x.mp4"])},  # no file reference
            {"file": 5004, "names": json.dumps(["report", "report.pdf"])}]
    out = await srv._row_counts("1-70", "journal", rows, len(rows))
    assert out["renamed_type_changed"] == 2 and out["renamed_type_changed_note"] == srv.RENAMED_TYPE_NOTE
    assert out["renamed_type_where"] == {"file": {"in": ["5001", "5004"]}}
    assert out["renamed_lifecycles"] == 4
    top = srv.ROW_COUNTS_TOP
    assert top.index("renamed_type_changed") < top.index("renamed_lifecycles")
    tests = srv._where_tests(out["renamed_type_where"])
    assert [r["file"] for r in rows if srv._passes(srv._cell(r, "file"), tests["file"])] == [5001, 5004]


# -- round r1222, item 4: the writers note once a page, with the entries it applies to ---------------------------------

def test_the_writers_note_is_given_once_a_page_with_its_entries():
    shaped = [{"path": "/a", "time_writers_note": srv.TIME_WRITERS_SAID}, {"path": "/b"},
              {"path": "/c", "time_writers_note": srv.TIME_WRITERS_SAID},
              {"path": "/d", "time_writers_note": srv.TIME_WRITERS_NOTE}]
    fitted = srv._fit_entries(shaped, False)
    assert all("time_writers_note" not in e for e in fitted)
    page = srv._entries_as_table({"entries": fitted}, False)
    assert page["time_writers"] == [{"note": srv.TIME_WRITERS_SAID, "entries": [0, 2]},
                                    {"note": srv.TIME_WRITERS_NOTE, "entries": [3]}]
    none = srv._entries_as_table({"entries": srv._fit_entries([{"path": "/x"}], False)}, False)
    assert "time_writers" not in none


# -- round r1222, item 5: the mail status drops cdexp's numbered store list before any cut -----------------------------

def test_the_numbered_store_list_is_replaced_by_its_count():
    head = ("stores by number (per_store's index; name a message N#IDENTIFIER), in /Docs/Identities/{X}/Outlook "
            "Express (per_store_folder)")
    stores = "; ".join(f"{i} = group{i}.dbx" for i in range(1, 28))
    message = f"2035 row(s). {head}: {stores}; not read here: an agent; 27 mail store(s), 2035 message(s)"
    out, n = srv._drop_store_numbers(message)
    assert n == 27 and "group5.dbx" not in out and out.endswith("not read here: an agent; 27 mail store(s), 2035 message(s)")
    assert f"{head}: 27 store(s), each named in per_store on the first results page; " in out
    assert srv._drop_store_numbers("3 row(s). 1 mail store(s)") == ("3 row(s). 1 mail store(s)", 0)


async def test_the_status_message_keeps_the_jobs_notes(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job
    head = "stores by number (per_store's index; name a message N#IDENTIFIER), in /D (per_store_folder)"
    stores = "; ".join(f"{i} = " + "g" * 150 + f"{i}.dbx" for i in range(1, 28))
    message = f"2035 row(s). {head}: {stores}; times are UTC"
    _job(monkeypatch, [{"subject": "s"}], "mail", ["mail"])
    out = await srv._finished({**_done("mail"), "message": message})
    assert out["message_stores_listed"] == 27 and "message_cut" not in out and out["message"].endswith("times are UTC")


# -- round r1222, items 10 and 11 ----------------------------------------------------------------------------------

async def test_server_info_says_whether_carving_is_on_and_an_export_root_is_set(call, monkeypatch):
    monkeypatch.delenv(srv.CARVE_ENV, raising=False)
    monkeypatch.delenv(srv.export.ROOT_ENV, raising=False)
    out = await call("cdexp_server_info")
    assert out["carving"] == "off" and out["export_root_set"] is False
    monkeypatch.setenv(srv.CARVE_ENV, "1")
    monkeypatch.setenv(srv.export.ROOT_ENV, "/tmp/x")
    out = await call("cdexp_server_info")
    assert out["carving"] == "on" and out["export_root_set"] is True


def test_no_flagged_since_for_a_job_of_no_rows(monkeypatch):
    monkeypatch.setattr(srv, "_flagged_seen", {1: set()})
    job = {"id": "1-5", "kind": "analysis", "status": "done", "result": {"rows": 0}}
    assert srv._flagged_since(job) == {}
    assert srv._flagged_since({**job, "result": {"rows": 3}})["flagged_since"] is True


async def test_no_not_applied_note_where_reading_again_changed_nothing(call, monkeypatch):
    from test_leftovers1112 import ARGS, NOT_APPLIED, _features, _registry

    async def same(*a, **k):
        return {"out_of_sequence_differs": False}

    _features(monkeypatch, ["registry", srv.REG_UNORDERED_FEATURE])
    _registry(monkeypatch, [], None, {"format": "new", "applied": 0, "out_of_sequence": False, "notes": [NOT_APPLIED]})
    monkeypatch.setattr(srv, "_out_of_sequence_compared", same)
    out = await call("cdexp_registry", **ARGS)
    assert out["out_of_sequence_differs"] is False and "not_applied_note" not in out

    async def differs(*a, **k):
        return {"out_of_sequence_differs": True}

    monkeypatch.setattr(srv, "_out_of_sequence_compared", differs)
    assert (await call("cdexp_registry", **ARGS))["not_applied_note"] == srv.REG_NOT_APPLIED_SHORT


# -- cdexp 7bb51b40 (r1221 4b item 3): text-logs group, and its call for repeats that are not one after another ---------

def _block_rows(blocks):
    rows = []
    for i in range(blocks):  # sshd's four lines a refused connection, each its own port
        rows += [{"file": "/var/log/auth.log", "host": "web", "program": "sshd", "message": m}
                 for m in (f"Connection from 10.0.0.9 port {4000 + i}", "maximum authentication attempts exceeded",
                           f"Disconnecting port {5000 + i}", "PAM 5 more authentication failures")]
    return rows


async def test_repeats_apart_offer_group_where_declared(call, monkeypatch):
    from test_r1110 import _job
    _job(monkeypatch, _block_rows(5), "text-logs", ["text-logs", "text-logs-collapse", "text-logs-group"])
    srv._remember_run("1-1", "pc", "2", "text-logs", {"path": "/var/log", "collapse": False})
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["group_call"]["arguments"]["options"] == {"path": "/var/log", "group": True}
    assert out["group_note"] == srv.GROUP_NOTE.format(n=16) and "collapse_call" not in out


async def test_no_group_call_without_the_feature_or_once_grouped(call, monkeypatch):
    from test_r1110 import _job
    _job(monkeypatch, _block_rows(5), "text-logs", ["text-logs", "text-logs-collapse"])
    srv._remember_run("1-1", "pc", "2", "text-logs", {})
    assert "group_call" not in await call("cdexp_job_results", job_id="1-1")
    _job(monkeypatch, _block_rows(5), "text-logs", ["text-logs", "text-logs-group"])
    srv._remember_run("1-1", "pc", "2", "text-logs", {"group": True})
    assert "group_call" not in await call("cdexp_job_results", job_id="1-1")


def test_group_is_gated_checked_and_not_with_collapse():
    assert srv.R1203_OPTIONS[("text-logs", "group")] == ("text-logs-group", "7bb51b40")
    assert "group" in srv.ANALYSIS_OPTIONS["text-logs"] and "group" in srv.NOT_NARROWING
    with pytest.raises(srv.ToolError, match="text-logs group: true or false"):
        srv._check_r1203_options("text-logs", {"group": "yes"})
    with pytest.raises(srv.ToolError, match="collapse or group, not both"):
        srv._check_r1203_options("text-logs", {"group": True, "collapse": True})


# -- round r1222, item 11: ls full's repeated zone given once -----------------------------------------------------------

def test_the_pages_common_zone_is_given_once():
    zone = {"name": "Europe/Brussels", "source": "the system on this volume: /etc/localtime"}
    other = {"name": "UTC", "source": "x"}
    shaped = [{"path": "/a", "zone": zone}, {"path": "/b", "zone": dict(zone)}, {"path": "/c", "zone": other},
              {"path": "/d"}]
    fitted = srv._fit_entries(shaped, False)
    assert "zone" not in fitted[0] and "zone" not in fitted[1] and fitted[2]["zone"] == other
    page = srv._entries_as_table({"entries": fitted}, False)
    assert page["zone_common"] == zone and page["zone_folded"] == 2 and page["zone_folded_note"] == srv.ZONE_FOLDED_NOTE
    single = srv._entries_as_table({"entries": srv._fit_entries([{"path": "/x", "zone": zone}], False)}, False)
    assert "zone_common" not in single


# -- round r1222, item 11: columns_only gives a where's count beside the columns ----------------------------------------

async def test_columns_only_counts_the_where_given(call, monkeypatch):
    from test_r1110 import _job
    _job(monkeypatch, [{"a": 1}, {"a": 2}, {"a": 1}], "evtx", [])
    out = await call("cdexp_job_results", job_id="1-1", columns_only=True, where={"a": 1})
    assert out["where_count"] == {"matched": 2, "rows_read": 3, "capped": False} and out["total"] == 3
    again = await call("cdexp_job_results", job_id="1-1", columns_only=True, columns=["a"])
    assert again["ignored_note"] == srv.COLUMNS_IGNORED_NOTE  # a note about the call itself: given every time


# -- round r1222, item 9: a clock job's verdicts and windows left out of its where pages once given --------------------

async def test_clock_summaries_leave_where_pages_once_given(call, monkeypatch):
    from test_round26 import _job
    summary = {"verdicts": ["v1"], "sessions": [{"boot": "b", "verdict": "x"}], "inferred_windows": [],
               "affected_windows": [{"from": "a"}], "large": 1}
    _job(monkeypatch, [{"large": True, "jump_seconds": 18002.0}], "clock-changes", ["clock-changes"], summary=summary)

    async def generation():
        return 1
    monkeypatch.setattr(srv.client, "generation", generation)
    page = await call("cdexp_job_results", job_id="1-1", where={"large": True})
    assert "sessions" in page["summary"]  # the verdicts not given yet: nothing left out
    srv._jumps_given["1-1"] = {"verdicts:abc"}
    page = await call("cdexp_job_results", job_id="1-1", where={"large": True})
    assert not set(srv.CLOCK_SUMMARY_ONCE) & set(page["summary"]) and page["summary"]["large"] == 1
    assert set(page["summary_given_before"]) >= {"sessions", "affected_windows"}  # verdicts: left out earlier (r1217)
    plain = await call("cdexp_job_results", job_id="1-1")
    assert "sessions" in plain["summary"]  # a plain page keeps them


# -- cdexp after 1872f0db: packages rows' by_hand field decides, the note only for an older cdexp ----------------------

def test_by_hand_decides_where_cdexp_gives_it():
    mark = srv.TYPED_INSTALLS_MARK
    base = {"time": "t", "action": "install", "package": "p", "version": "1", "commandline": "apt-get install p"}
    assert srv._typed_install({**base, "by_hand": True}) is not None
    assert srv._typed_install({**base, "by_hand": False, "note": mark}) is None  # the field wins over the words
    assert srv._typed_install({**base, "by_hand": None}) is None
    assert srv._typed_install({**base, "by_hand": "yes"}) is None  # only true
    assert srv._typed_install({**base, "note": f"x {mark}"}) is not None  # an older cdexp: the words
    assert srv._typed_install({**base}) is None


# -- cdexp after 1872f0db: progress_phase read where given; the lines' new "(phase K of 2)" read too ---------------------

@pytest.mark.parametrize("kind, message, expected", [
    ("fat-orphans", "checked 5 of 10 free clusters (phase 1 of 2), 3 directories found", ("scan", ("scan",), 5, 10)),
    ("fat-orphans", "read 2 of 4 entries of the directories found (phase 2 of 2), 100 of 400 bytes",
     ("read", ("read",), 100, 400)),
    ("udf-history", "read 7 of 9 blocks of partition 2 (phase 1 of 2): 4 file entries", ("scan", ("scan", "2"), 7, 9)),
    ("udf-history", "read 1 of 3 file entries found (phase 2 of 2), 50 bytes", ("read", ("read",), 50, None)),
    ("fat-orphans", "checked 5 of 10 free clusters, 3 directories found", ("scan", ("scan",), 5, 10)),  # older
])
def test_the_new_phase_wording_is_read(kind, message, expected):
    assert srv._phase_of(kind, message) == expected


def test_progress_phase_is_read_strictly():
    assert srv._phase_field({"phase": 1, "done": 3, "total": 9, "part": "partition 2"}) == ("scan", ("scan", "partition 2"), 3, 9)
    assert srv._phase_field({"phase": 2, "bytes_done": 10, "bytes_total": 40}) == ("read", ("read",), 10, 40)
    assert srv._phase_field({"phase": 2, "bytes_done": 10, "bytes_total": None}) == ("read", ("read",), 10, None)
    for bad in [None, {"phase": 1, "done": True, "total": 9}, {"phase": 1, "done": 9, "total": 3},
                {"phase": 2, "bytes_done": 50, "bytes_total": 40}, {"phase": 3, "done": 1, "total": 2}]:
        assert srv._phase_field(bad) is None


def test_the_field_wins_over_the_line(monkeypatch):
    monkeypatch.setattr(srv, "_phases", {})
    job = {"id": "1-9", "status": "running", "kind": "analysis", "analysis": "fat-orphans",
           "message": "checked 5 of 10 free clusters, 3 directories found",
           "progress_phase": {"phase": 2, "bytes_done": 7, "bytes_total": 70}}
    state = srv._observe_phase(job, now=100.0)
    assert state["phase"] == "read" and state["last"] == 7 and state["total"] == 70
    between = {**job, "progress_phase": None}  # between phases: no stretch read from the line either
    assert srv._observe_phase(between, now=101.0) is None


# -- cdexp after 1872f0db (item 5 of the fields asked): journal summary.listed and journal_records ------------------

def test_journal_counts_come_from_the_fields_else_the_note():
    assert srv._journal_counts({"listed": 200, "journal_records": 326026, "notes": []}) == (200, 326026)
    assert srv._journal_counts({"notes": ["200 of 326026 records listed"]}) == (200, 326026)
    assert srv._journal_counts({"listed": True, "journal_records": 5, "notes": []}) is None
    assert srv._journal_listed("journal", {"listed": 200, "journal_records": 9, "notes": []}, 200) == {
        "listed_note": srv.JOURNAL_LISTED_NOTE}
    assert srv._journal_listed("journal", {"listed": 199, "journal_records": 9, "notes": []}, 200) == {}


# -- cdexp after 1872f0db (items 7 and 8 of the fields asked): chunks_not_decoded and clean_unmount ---------------------

def test_chunks_not_decoded_comes_from_cdexps_count_else_its_notes():
    note = "System.evtx: a record could not be decoded at chunk 3"
    assert srv._decode_failures({"chunks_not_decoded": 4, "notes": [note]}) == 4  # cdexp's count, not the notes'
    assert srv._decode_failures({"notes": [note, note]}) == 2
    assert srv._decode_failures({"chunks_not_decoded": True, "notes": [note]}) == 1  # not a count: the notes


async def test_clean_unmount_decides_whether_free_bytes_may_lag(monkeypatch):
    answers = []

    async def get(*segments, params=None):
        return answers[-1], {}

    monkeypatch.setattr(srv.client, "get", get)
    answers.append({"fields": {"free_bytes": 10, "clean_unmount": False}, "notes": []})
    assert await srv._ext_free_bytes("d", "0") == (10, True)
    answers.append({"fields": {"free_bytes": 10, "clean_unmount": True}, "notes": [srv.EXT_FREE_LAG_MARK]})
    assert await srv._ext_free_bytes("d", "0") == (10, False)  # the field wins over the note
    answers.append({"fields": {"free_bytes": 10}, "notes": [srv.EXT_FREE_LAG_MARK + "."]})
    assert await srv._ext_free_bytes("d", "0") == (10, True)  # an older cdexp: the note


# -- cdexp after 1872f0db (item 6 of the fields asked): evtx ranges rows' doubt -----------------------------------------

def test_a_ranges_rows_doubt_field_decides():
    mark = srv.RANGES_DOUBT_MARKS[0]
    assert srv._ranges_doubt({"doubt": "cut_short", "note": None}) is True
    assert srv._ranges_doubt({"doubt": None, "note": f"x {mark}"}) is False  # the field wins over the note
    assert srv._ranges_doubt({"doubt": 3}) is True  # not cdexp's form: a doubt
    assert srv._ranges_doubt({"note": f"x {mark}"}) is True  # an older cdexp: the note
    assert srv._ranges_doubt({"note": None}) is False


# -- cdexp after 1872f0db (item 4 of the fields asked): google-drive's databases_state and shadows ---------------------

def test_drive_gone_reads_databases_state_else_the_notes():
    live = {"/Users/u/AppData/Local/Google/Drive/user_default": {"snapshot.db": {"present": True, "deleted": False,
                                                                                "sqlite": True}}}
    assert srv._drive_gone({"databases_state": live, "notes": [srv.GDRIVE_GONE_MARKS[1]]}) is False  # the field wins
    gone = {"f": {"snapshot.db": {"present": True, "deleted": True, "sqlite": None}}}
    assert srv._drive_gone({"databases_state": gone}) is True
    reused = {"f": {"sync_config.db": {"present": True, "deleted": True, "sqlite": False}}}
    assert srv._drive_gone({"databases_state": reused}) is True
    not_sqlite = {"f": {"snapshot.db": {"present": True, "deleted": False, "sqlite": False}}}
    assert srv._drive_gone({"databases_state": not_sqlite}) is True  # a live file no longer SQLite
    assert srv._drive_gone({"notes": ["x" + srv.GDRIVE_GONE_MARKS[1]]}) is True  # an older cdexp: the notes


def test_shadow_made_reads_shadows_else_the_notes():
    shadows = [{"label": "1@vss1", "made": "2015-03-25T10:00:00Z"}, {"label": "1@vss2", "made": None},
               {"label": "1@vss3", "made": "not a time"}]
    assert srv._shadow_made({"shadows": shadows}, "1@vss1") == "2015-03-25T10:00:00Z"
    assert srv._shadow_made({"shadows": shadows}, "1@vss2") is None
    assert srv._shadow_made({"shadows": shadows}, "1@vss3") is None  # not cdexp's form: no time


def test_ext_deleted_help_leads_with_its_time_options():
    help_ = srv.ANALYSIS_HELP["ext-deleted"]
    assert help_.index("give options after and before") < 200 and "whole second" in help_


# -- r1221 4b item 4 (Linux r1 item 5): ls's slack names joined with a done ext-deleted job's rows ----------------------

async def test_slack_names_carry_the_done_ext_deleted_rows_of_their_inodes(monkeypatch):
    from test_r1212 import SHARED, OWN, _ext_runs
    _ext_runs(monkeypatch, [("1-3", "web", "root", "ext-deleted", {}, "done")])
    asked = []

    async def results(job_id, keep, limit):
        asked.append((job_id, keep))
        return [{"inode": 1177373, "deleted": "2019-10-05T11:00:00Z", "likely_name": "x" * 300,
                          "likely_basis": "live-before-deletion", "kind": "file", "uid": 0, "names": "dropped"}]

    monkeypatch.setattr(srv, "_joined_rows", results)
    out = await srv._ext_slack_pointer("web", "root", "/tmp", [OWN, SHARED])
    job_id, keep = asked[0]
    assert job_id == "1-3" and [n for n in (8, 9, 1177373, "9") if keep({"inode": n})] == [9, 1177373, "9"]
    row = out["ext_deleted_rows"]["1177373"][0]
    assert row["deleted"] == "2019-10-05T11:00:00Z" and len(row["likely_name"]) == 200 and "names" not in row
    assert out["ext_deleted_rows_note"] == srv.EXT_JOINED_NOTE.format(job_id="1-3") and "read_instead" in out


async def test_no_join_for_a_running_job_or_on_an_error(monkeypatch):
    from test_r1212 import SHARED, _ext_runs
    asked = []

    async def results(job_id, keep, limit):
        asked.append((job_id, keep))
        return [{"inode": 1177373, "deleted": "t"}]

    monkeypatch.setattr(srv, "_joined_rows", results)
    _ext_runs(monkeypatch, [("1-3", "web", "root", "ext-deleted", {}, "running")])
    assert "ext_deleted_rows" not in await srv._ext_slack_pointer("web", "root", "/tmp", [SHARED]) and not asked
    _ext_runs(monkeypatch, [("1-3", "web", "root", "ext-deleted", {}, "done")])
    flagged = {**SHARED, "ext_recovery": {**SHARED["ext_recovery"], "inode": True}}
    await srv._ext_slack_pointer("web", "root", "/tmp", [flagged])
    assert not asked  # a boolean is no inode: nothing to read
    _ext_runs(monkeypatch, [("1-3", "web", "root", "ext-deleted", {}, "done")])

    async def fails(job_id, keep, limit):
        return None

    monkeypatch.setattr(srv, "_joined_rows", fails)
    out = await srv._ext_slack_pointer("web", "root", "/tmp", [SHARED])
    assert "ext_deleted_rows" not in out and "read_instead" in out


# -- r1221 4b item 5 (USB r3 item 3): a diff without into_images offers it where its sides hold images -----------------

async def test_into_images_is_offered_where_a_side_holds_images(monkeypatch):
    seen = []

    async def declared(feature):
        return True

    async def sized(disk, volume, given):
        seen.append((disk, volume, given))
        return (1, 4096, 0) if volume == "1" else (0, 0, 0)

    monkeypatch.setattr(srv, "_declared", declared)
    monkeypatch.setattr(srv, "_images_sized", sized)
    options = {"other_disk": "b", "other_volume": "2", "root_a": "/vm"}
    out = await srv._into_images_offer("a", "1", options)
    assert out["into_images_note"] == srv.INTO_IMAGES_NOTE.format(n=1) + srv.INTO_IMAGES_CHANGED  # tests/test_ad1a27c1.py
    assert out["into_images_call"]["arguments"]["options"] == {**options, "into_images": True}
    assert seen == [("a", "1", "/vm"), ("b", "2", None)]

    async def none(disk, volume, given):
        return (0, 0, 0)

    monkeypatch.setattr(srv, "_images_sized", none)
    assert await srv._into_images_offer("a", "1", options) == {}

    async def undeclared(feature):
        return feature != srv.DIFF_ROOT_IMAGES

    monkeypatch.setattr(srv, "_images_sized", sized)
    monkeypatch.setattr(srv, "_declared", undeclared)
    assert await srv._into_images_offer("a", "1", options) == {}


async def test_a_started_diff_carries_the_into_images_offer(call, indexed_ntfs, monkeypatch):
    async def offer(disk, volume, options):
        return {"into_images_note": "n", "into_images_call": {"tool": "cdexp_run_analysis"}}

    monkeypatch.setattr(srv, "_into_images_offer", offer)
    started = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="diff",
                         options={"other_disk": "ntfs", "other_volume": "0"}, wait_seconds=30)
    assert started["into_images_note"] == "n" and "sides" in started


# -- r1221 (rm3): a deleted UDF folder's two names linked through udf-history's earlier names ----------------------------

async def test_deleted_udf_folders_carry_udf_historys_names(monkeypatch):
    from test_r1203 import _udf_runs, DELETED_DIR
    _udf_runs(monkeypatch)
    asked = []

    async def results(job_id, keep, limit):
        asked.append((job_id, keep))
        return [{"path": "/elsewhere", "earlier_names": "x"},
                         {"path": "/old/de", "earlier_names_json": '["design"]', "earlier_names": "design"},
                         {"path": "/new/top", "earlier_names": "/old/top | /older/top"}]

    monkeypatch.setattr(srv, "_joined_rows", results)
    top = {**DELETED_DIR, "path": "/old/top"}
    gone = {**DELETED_DIR, "path": "/gone"}
    elsewhere = {**DELETED_DIR, "path": "/other/design"}  # a name in another parent is not linked
    out = await srv._udf_folder_pointer("disc", "0", [DELETED_DIR, top, gone, elsewhere])
    assert asked == [("1-4", srv._renamed_folder)]
    assert out["udf_folder_names"] == [
        {"path": "/old/design", "now": "/old/de", "earlier_names": ["design"]},
        {"path": "/old/top", "now": "/new/top", "earlier_names": ["/old/top", "/older/top"]}]
    assert out["udf_folder_names_note"] == srv.UDF_JOINED_NOTE.format(job_id="1-4") and "read_instead" in out


async def test_a_udf_folder_under_its_own_name_is_linked_and_errors_give_nothing(monkeypatch):
    from test_r1203 import _udf_runs, DELETED_DIR
    _udf_runs(monkeypatch)

    async def results(job_id, keep, limit):
        return [{"path": "/old/design", "earlier_names": "draft"}]

    monkeypatch.setattr(srv, "_joined_rows", results)
    out = await srv._udf_folder_pointer("disc", "0", [DELETED_DIR])
    assert out["udf_folder_names"] == [{"path": "/old/design", "now": "/old/design", "earlier_names": ["draft"]}]

    async def fails(job_id, keep, limit):
        return None

    monkeypatch.setattr(srv, "_joined_rows", fails)
    assert "udf_folder_names" not in await srv._udf_folder_pointer("disc", "0", [DELETED_DIR])


async def test_udf_names_read_the_json_list_and_only_deleted_folders(monkeypatch):
    from test_r1203 import _udf_runs, DELETED_DIR
    _udf_runs(monkeypatch)

    async def results(job_id, keep, limit):
        return [{"path": "/old/new", "earlier_names_json": '["a | b"]', "earlier_names": "a | b"},
                         {"path": "/live", "earlier_names": "older"}]

    monkeypatch.setattr(srv, "_joined_rows", results)
    piped = {**DELETED_DIR, "path": "/old/a | b"}  # a name holding " | ": only the JSON list keeps it whole
    live = {"path": "/live", "kind": "dir", "deleted": False}
    out = await srv._udf_folder_pointer("disc", "0", [piped, live])
    assert out["udf_folder_names"] == [{"path": "/old/a | b", "now": "/old/new", "earlier_names": ["a | b"]}]


async def test_udf_names_decoded_from_json_are_scrubbed_again(monkeypatch):
    # automated review of eebb2da: an escaped spelling in earlier_names_json decodes to a hidden form
    from test_r1203 import _udf_runs, DELETED_DIR
    _udf_runs(monkeypatch)

    async def results(job_id, keep, limit):
        return [{"path": "/old/de", "earlier_names_json": '["design", "S\\u0045CRET-NAME"]'}]

    monkeypatch.setattr(srv, "_joined_rows", results)
    monkeypatch.setattr(srv, "_cell_scrubber", lambda cells=True: (lambda text, *_a, **_k: text.replace("SECRET-NAME", "[hidden]")))
    out = await srv._udf_folder_pointer("disc", "0", [DELETED_DIR])
    assert out["udf_folder_names"][0]["earlier_names"] == ["design", "[hidden]"]


async def test_ps_historys_likely_run_brings_why_none(call, monkeypatch):
    # cdexp's why_no_likely_run: a line with Prefetch runs and no likely_run says which case applies
    from test_r1216 import _job
    from test_round28 import _generation
    rows = [{"command": "x", "likely_run": None, "why_no_likely_run": "2 lines run it, Prefetch counts 1 run"}]
    _job(monkeypatch, rows, "ps-history", ["ps-history"])
    _generation(monkeypatch)
    page = await call("cdexp_job_results", job_id="1-1", columns=["command", "likely_run"])
    assert page["columns_added"] == ["why_no_likely_run"]
    assert page["rows"][0]["why_no_likely_run"].startswith("2 lines")


def test_every_kind_that_adds_columns_has_its_note():
    assert set(srv.COLUMNS_WITH) <= set(srv.COLUMNS_ADDED_NOTES)


async def test_lnk_usb_volume_brings_usb_pairing_uncut(call, monkeypatch):
    # cdexp after 1872f0db: how a shortcut's volume was paired with a USB volume
    from test_r1216 import _job
    from test_round28 import _generation
    rows = [{"lnk": "a.lnk", "usb_volume": "E: KINGSTON", "usb_pairing": "by label only: likely, not proven"}]
    _job(monkeypatch, rows, "lnk", ["lnk"])
    _generation(monkeypatch)
    page = await call("cdexp_job_results", job_id="1-1", columns=["lnk", "usb_volume"], max_cell_chars=16)
    assert page["columns_added"] == ["usb_pairing"]
    assert page["rows"][0]["usb_pairing"] == "by label only: likely, not proven"
    assert page["columns_added_note"] == srv.USB_PAIRING_ADDED


async def test_renames_to_another_extension_read_the_journals_record_sequence_references(monkeypatch):
    # Round r1223, item 1 (0 of 18 transcripts): cdexp's journal gives "RECORD-SEQUENCE" text, as DL PC r1 #38 shows
    import json
    await _gen(monkeypatch)
    rows = [{"file": "74398-10", "names": json.dumps(["design_concept.docx", "space_and_earth.mp4"])},
            {"file": "9-2", "names": json.dumps(["a.xlsx", "a.jpg"])},
            {"file": "74787-3", "names": json.dumps(["x.txt", "x.TXT"])},
            {"file": "12-x", "names": json.dumps(["b.doc", "b.mp3"])},  # not a reference
            {"file": "١٢-3", "names": json.dumps(["c.doc", "c.mp3"])}]  # other scripts' digits are not
    out = await srv._row_counts("1-71", "journal", rows, len(rows))
    assert out["renamed_type_changed"] == 2
    assert out["renamed_type_where"] == {"file": {"in": ["9-2", "74398-10"]}}  # by record, then sequence
    tests = srv._where_tests(out["renamed_type_where"])
    assert [r["file"] for r in rows if srv._passes(srv._cell(r, "file"), tests["file"])] == ["74398-10", "9-2"]


async def test_the_mail_status_leaves_single_store_notes_out_and_counts_stores_with_messages(monkeypatch):
    # Round r1223, item 2 (HC r1 #24: cut at 1,160 of 5,652 characters, the rest per-store notes)
    from test_round25 import _done
    from test_round26 import _job
    stores = [f"/Mail/s{i}.dbx" for i in range(27)]
    notes = [f"{s}: {i} message(s) in {i % 3} folder(s), read from its index; " .rstrip("; ") + ", " + "x" * 160
             for i, s in enumerate(stores)]
    message = "; ".join(["2035 row(s). sent by the stores' own account: 0 of 2035", *notes,
                         "/Mail/lost.pst: None", "times are UTC"])
    per_store = [{"index": i, "store": s, "messages": i % 2} for i, s in enumerate(stores)]
    _job(monkeypatch, [{"subject": "s"}], "mail", ["mail"], summary={"notes": [], "per_store": per_store})
    out = await srv._finished({**_done("mail"), "message": message})
    assert out["message"] == "2035 row(s). sent by the stores' own account: 0 of 2035; /Mail/lost.pst: None; times are UTC"
    assert out["message_store_notes_left_out"] == 27 and out["message_store_notes_note"] == srv.STORE_NOTES_LEFT_NOTE
    assert out["stores_with_messages"] == 13 and "message_cut" not in out


async def test_a_status_with_no_store_notes_is_left_as_it_is(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job
    _job(monkeypatch, [{"subject": "s"}], "mail", ["mail"], summary={"notes": [], "per_store": [{"messages": True}]})
    out = await srv._finished({**_done("mail"), "message": "5 row(s); times are UTC"})
    assert out["message"] == "5 row(s); times are UTC"
    assert "message_store_notes_left_out" not in out and "stores_with_messages" not in out  # a boolean is no count


def test_not_live_gives_each_listed_piece_its_own_live_bytes_whatever_the_order():
    # Round r1223, item 3 (DL r1 #43): the listed pieces come largest first, not by offset
    runs = [(0, 10), (100, 1100)]
    left = [(0, 10), (100, 1100)]  # both runs wholly unplaced
    live = {(0, 10): 0, (100, 1100): 400}
    shown = [{"offset": 100, "length": 1000}, {"offset": 0, "length": 10}]  # largest first
    srv._not_live(runs, left, live, shown)
    assert [item["live_bytes"] for item in shown] == [400, 0]
    listed = {(0, 10): [(0, 10)], (100, 1100): [(100, 300)]}
    shown = [{"offset": 100, "length": 1000}, {"offset": 0, "length": 10}]
    srv._not_live(runs, left, live, shown, listed)
    assert [item["live_bytes"] for item in shown] == [800, 0]


async def test_a_pcap_mac_brings_mac_known_as_uncut(call, monkeypatch):
    # cdexp after 1872f0db: a flow MAC that matches a network the volume's Windows remembered
    from test_r1216 import _job
    from test_round28 import _generation
    known = "00:c0:02:b9:00:78: the BSSID of the wireless network N this volume's Windows remembered (WZC)"
    rows = [{"kind": "flow", "source_mac": "00:c0:02:b9:00:78", "mac_known_as": known}]
    _job(monkeypatch, rows, "pcap", ["pcap"])
    _generation(monkeypatch)
    page = await call("cdexp_job_results", job_id="1-1", columns=["kind", "source_mac"], max_cell_chars=16)
    assert page["columns_added"] == ["mac_known_as"] and page["rows"][0]["mac_known_as"] == known
    assert page["columns_added_note"] == srv.COLUMNS_ADDED_NOTES["pcap"]
    assert "Only flow rows carry MACs (source_mac, destination_mac, mac_known_as)" in page["columns_added_note"]  # r1223


async def test_the_newest_share_is_counted_on_the_same_rows_as_the_share_overall(monkeypatch):
    # Round r1223, item 5: root's rows and rows with no owner are left out of the newest tenth's count too
    await _gen(monkeypatch)
    churn = [{"uid": 113, "parent_dir": "/var/lib/db", "deleted": f"2019-02-01T00:{i // 60:02d}:{i % 60:02d}Z"}
             for i in range(70)]
    late = [{"uid": 0 if i % 2 else None, "parent_dir": None, "deleted": f"2019-05-01T00:00:{i:02d}Z"} for i in range(8)]
    late += [{"uid": 113, "parent_dir": "/var/lib/db", "deleted": "2019-05-01T00:01:00Z"},
             {"uid": 107, "parent_dir": "/tmp", "deleted": "2019-05-01T00:02:00Z"}]
    out = await srv._row_counts("1-42", "ext-deleted", churn + late, 80)
    mostly = out["ext_rows_mostly"]
    assert mostly["uid"] == {"value": "113", "rows": 71, "of": 72, "newest": {"rows": 1, "of": 2}}  # not of 8
    assert mostly["parent_dir"]["newest"] == {"rows": 1, "of": 2}
    assert "same rows" in srv.EXT_DOMINANT_NOTE


async def test_search_files_takes_a_modified_time_window(call, monkeypatch, indexed_ntfs):
    # Round r1223, item 11 (USB r1 item 1): find's modified_after and modified_before narrow the selection
    seen = []
    select = srv._select

    async def spy(*args, **kwargs):
        seen.append(kwargs.get("extra"))
        return await select(*args, **kwargs)

    monkeypatch.setattr(srv, "_select", spy)
    whole = await call("cdexp_search_files", disk=indexed_ntfs, volume="0", pattern="x")
    none = await call("cdexp_search_files", disk=indexed_ntfs, volume="0", pattern="x",
                      modified_before="1990-01-01T00:00:00Z")
    assert whole["files_scanned"] > 0 and none["files_scanned"] == 0
    assert seen[0] is None and seen[1] == {"modified_before": "1990-01-01T00:00:00Z"}


async def test_no_grep_pointer_for_a_time_window():
    given = {"pattern": "x", "name": "*", "exclude": "", "modified_after": "2020-01-01T00:00:00Z"}
    assert await srv._grep_pointer(given, "include") == ""


async def test_a_search_index_job_counts_its_files_the_volume_no_longer_holds(monkeypatch):
    # r1221 DL PC r3 item 3: on_volume is a column; the job says so and gives the where that reads them
    import json
    from test_r1212 import _job
    from test_round25 import _done
    from test_round28 import _generation
    rows = [{"url": "file:C:/a", "on_volume": "missing"}, {"url": "file:C:/b", "on_volume": "deleted"},
            {"url": "file:C:/c", "on_volume": "live"}, {"url": "mapi15:x", "on_volume": None}]
    _job(monkeypatch, rows, "search-index", ["search-index"])
    _generation(monkeypatch)
    out = await srv._finished(_done("search-index"))
    assert out["index_files_gone"] == 2 and out["index_files_gone_note"] == srv.INDEX_GONE_NOTE
    assert json.dumps(srv.INDEX_GONE_WHERE) in srv.INDEX_GONE_NOTE and "index_files_gone" in srv.ROW_COUNTS_TOP
    tests = srv._where_tests(srv.INDEX_GONE_WHERE)
    assert [r["url"] for r in rows if srv._passes(srv._cell(r, "on_volume"), tests["on_volume"])] == ["file:C:/a",
                                                                                                      "file:C:/b"]
    _job(monkeypatch, rows[2:], "search-index", ["search-index"])
    monkeypatch.setattr(srv, "_row_counts_cache", {})
    assert "index_files_gone" not in await srv._finished(_done("search-index"))


def test_execution_takes_the_recentfilecache_source():
    # cdexp after 1872f0db: Windows 7's RecentFileCache.bcf, its rows dated by the cache file's last write
    srv._check_options("execution", {"sources": ["recentfilecache", "bam"]}, set())
    assert srv.EXECUTION_TIME_IS["recentfilecache"] == "the cache file's last write (its entries carry no time)"
    assert "recentfilecache" in srv.EXECUTION_DEFAULT_NOTE


async def test_a_mail_subject_brings_filled_from_index_uncut(call, monkeypatch):
    # cdexp after 1872f0db: the fields a recovered message took from Windows Search's index, not its store
    from test_r1216 import _job
    from test_round28 import _generation
    rows = [{"subject": "s", "body_preview": "b", "identifier": "unused@9",
             "filled_from_index": "to, attachments, body_preview"}]
    _job(monkeypatch, rows, "mail", ["mail"])
    _generation(monkeypatch)
    page = await call("cdexp_job_results", job_id="1-1", columns=["subject"], max_cell_chars=16)
    assert "filled_from_index" in page["columns_added"]
    assert page["rows"][0]["filled_from_index"] == "to, attachments, body_preview"
    assert "filled_from_index" in page["columns_added_note"]


async def test_a_drive_type_where_matching_nothing_points_at_usb_volume(call, monkeypatch):
    # Round r1223, item 11 (DL PC r1 item 5): a USB stick's drive_type reads "fixed"
    from test_r1216 import _job
    from test_round28 import _generation
    rows = [{"lnk": "a.lnk", "drive_type": "fixed", "usb_volume": "E: KINGSTON"}]
    _job(monkeypatch, rows, "lnk", ["lnk"])
    _generation(monkeypatch)
    # the match first: a long note given once a job would be named, not repeated, on a later page
    hit = await call("cdexp_job_results", job_id="1-1", where={"drive_type": {"eq": "fixed"}})
    assert hit["matched"] == 1 and "drive_type_note" not in hit and "drive_type_note" not in str(hit)
    page = await call("cdexp_job_results", job_id="1-1", where={"drive_type": {"not": "fixed"}})
    assert page["matched"] == 0 and page["drive_type_note"] == srv.DRIVE_TYPE_NOTE


async def test_unlocks_method_says_an_at_volume_is_bitlocker_or_luks_only():
    # engineering review D-817 (cdexp ddc132de): an at:OFFSET volume has no file-system tree, so no APFS or ZFS unlock
    tools = {t.name: t for t in await srv.mcp.list_tools()}
    method = tools["cdexp_unlock"].input_schema["properties"]["method"]["description"]
    assert "at:OFFSET itself unlocks as BitLocker or LUKS only" in method


async def test_into_images_leaves_hash_out_where_the_hashed_form_is_refused(monkeypatch):
    # round r1224, item 1: the offer carried the first diff's hash, and the gate refused it (USB r2, r3)
    async def declared(feature):
        return True

    async def sized(disk, volume, given):
        return (1, 4096, 0)

    asked = []

    async def refusal(disk, volume, options, small=None):
        asked.append(options)
        return "refused"

    monkeypatch.setattr(srv, "_declared", declared)
    monkeypatch.setattr(srv, "_images_sized", sized)
    monkeypatch.setattr(srv, "_diff_hash_refusal", refusal)
    options = {"other_disk": "b", "other_volume": "2", "hash": True, "hash_max_size": 1000}
    out = await srv._into_images_offer("a", "1", options)
    assert out["into_images_call"]["arguments"]["options"] == {"other_disk": "b", "other_volume": "2",
                                                              "into_images": True}
    assert out["into_images_note"].endswith(srv.INTO_IMAGES_UNHASHED + srv.INTO_IMAGES_CHANGED)  # hash_changed: cdexp c8d81e8a
    assert asked == [{**options, "into_images": True}]  # the hashed form is the one sized

    async def starts(disk, volume, options, small=None):
        return None

    monkeypatch.setattr(srv, "_diff_hash_refusal", starts)
    out = await srv._into_images_offer("a", "1", options)
    assert out["into_images_call"]["arguments"]["options"] == {**options, "into_images": True}
    assert out["into_images_note"] == srv.INTO_IMAGES_NOTE.format(n=2)

    async def fails(disk, volume, options, small=None):
        raise RuntimeError("x")

    monkeypatch.setattr(srv, "_diff_hash_refusal", fails)
    out = await srv._into_images_offer("a", "1", options)
    assert out["into_images_call"]["arguments"]["options"]["hash"] is True  # not known: offered as it is

    asked.clear()
    monkeypatch.setattr(srv, "_diff_hash_refusal", refusal)
    plain = {"other_disk": "b", "other_volume": "2"}
    out = await srv._into_images_offer("a", "1", plain)
    assert asked == [] and out["into_images_call"]["arguments"]["options"] == {**plain, "into_images": True}


def test_index_files_gone_is_a_flag():
    # round r1224, item 2: the count was on the job's status only, which DL PC r3 never read
    flags = srv._flags_of({"analysis": "search-index", "id": "1-1", "index_files_gone": 29}, {})
    assert {"flag": "index_files_gone", "count": 29} in flags
    flags = srv._flags_of({"analysis": "search-index", "id": "1-1", "index_files_gone_at_least": 7}, {})
    assert {"flag": "index_files_gone", "count_at_least": 7} in flags
    assert srv.FLAG_NOTES["index_files_gone"] == srv.INDEX_GONE_NOTE
    assert not [f for f in srv._flags_of({"analysis": "search-index", "id": "1-1"}, {})
                if f.get("flag") == "index_files_gone"]


def test_the_mail_status_gives_the_empty_stores_by_count_and_leaves_numbered_store_notes_out():
    # round r1224, item 3 (HC r1, r3: still cut at 1,126 of 5,618 characters by a 2,315-character list of empty stores)
    folder = "/Documents and Settings/u/Identities/{X}/Microsoft/Outlook Express"
    empty = "13 mail store(s) read that hold no message: " + ", ".join(f"{folder}/S{i}.dbx" for i in range(13))
    parts = ["2035 row(s)", "27 mail store(s), 2035 message(s)", empty, "store 2: 1 message(s) deleted or moved",
             "store 9: 3 message text(s) no index record points to (marked orphan)", "/x/Inbox.dbx: None"]
    message = "; ".join(parts + ["padding " * 600])
    out = srv._drop_store_notes(message, None)
    assert out["message"].split("; ")[:4] == ["2035 row(s)", "27 mail store(s), 2035 message(s)",
                                             "13 mail store(s) read that hold no message (named on the first "
                                             "results page)", "/x/Inbox.dbx: None"]
    assert out["message_store_notes_left_out"] == 2
    only_empty = srv._drop_store_notes("; ".join(["a", empty, "padding " * 600]), None)
    assert only_empty["message"].startswith("a; 13 mail store(s) read that hold no message (named")
    assert "message_store_notes_left_out" not in only_empty
    short = "; ".join(["a", "store 2: x", empty[:200]])
    assert "message" not in srv._drop_store_notes(short, None)  # a little long stays whole
    assert srv._single_store("store 3: None") is False and srv._single_store("store 3: x") is True


async def test_newest_top_is_left_out_where_the_value_leads_or_the_scrub_would_change_it(monkeypatch):
    await _gen(monkeypatch)
    rows = [{"uid": 113, "parent_dir": "/d", "deleted": f"2019-02-01T00:00:{i:02d}Z"} for i in range(30)]
    out = await srv._row_counts("1-43", "ext-deleted", rows, 30)
    assert "newest_top" not in out["ext_rows_mostly"]["uid"]  # the same value leads the newest too
    attack = [{"uid": 107, "parent_dir": "/secret-host", "deleted": f"2019-04-01T00:00:{i:02d}Z"} for i in range(5)]
    monkeypatch.setattr(srv, "_cell_scrubber", lambda: lambda v: v.replace("secret-host", "[hidden]"), raising=False)
    out = await srv._row_counts("1-44", "ext-deleted", rows + attack, 35)
    assert out["ext_rows_mostly"]["uid"]["newest_top"]["value"] == "107"
    assert "newest_top" not in out["ext_rows_mostly"]["parent_dir"]  # evidence the scrub would change: left out


async def test_a_zone_of_record_gets_no_none_note(monkeypatch):
    # round r1224, item 9: the pointer is for a volume with no zone only
    async def require(*_a):
        return None

    answers = {"zone": {"zone": "America/Chicago", "source": "examiner"}}

    async def get(*parts, **_kw):
        return answers["zone"], {}

    monkeypatch.setattr(srv, "_require", require)
    monkeypatch.setattr(srv.client, "get", get)
    zone = srv.cdexp_zone.fn if hasattr(srv.cdexp_zone, "fn") else srv.cdexp_zone
    assert "zone_none_note" not in await zone("d", "0")
    answers["zone"] = {"zone": None}
    assert (await zone("d", "0"))["zone_none_note"] == srv.ZONE_NONE_NOTE


# -- round r1224's 4b: text-logs no_kernel (cdexp a5ac2353, feature text-logs-no-kernel) -------------------------------

def test_no_kernel_is_refused_without_its_feature_and_checked_as_a_boolean():
    assert srv.R1203_OPTIONS[("text-logs", "no_kernel")][0] == "text-logs-no-kernel"
    assert "no_kernel" in srv.ANALYSIS_OPTIONS["text-logs"]
    assert "no_kernel" not in srv.NOT_NARROWING  # it leaves lines out
    with pytest.raises(srv.ToolError, match="no_kernel: true or false"):
        srv._check_r1203_options("text-logs", {"no_kernel": "yes"})
    srv._check_r1203_options("text-logs", {"no_kernel": True})
    assert "forged" in srv.ANALYSIS_HELP["text-logs"] and "kernel_tagged_kept" in srv.ANALYSIS_HELP["text-logs"]


def test_a_finished_text_logs_job_gives_what_no_kernel_left_out_and_kept():
    out = srv._no_kernel_counts({"kernel_left_out": 40, "kernel_tagged_kept": 2})
    assert out == {"kernel_left_out": 40, "kernel_tagged_kept": 2, "no_kernel_note": srv.NO_KERNEL_NOTE}
    assert srv._no_kernel_counts({"kernel_tagged_kept": 3})["kernel_tagged_kept"] == 3
    assert srv._no_kernel_counts({"kernel_left_out": 0, "kernel_tagged_kept": 0}) == {}
    assert srv._no_kernel_counts({"kernel_left_out": True}) == {}
    assert srv._no_kernel_counts(None) == {} and srv._no_kernel_counts({}) == {}
    assert "forged" in srv.NO_KERNEL_NOTE


async def test_the_finished_text_logs_status_carries_the_kernel_counts(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job
    _job(monkeypatch, [{"program": "sshd", "message": "x"}], "text-logs", ["text-logs"],
         summary={"notes": [], "kernel_left_out": 12, "kernel_tagged_kept": 1})
    out = await srv._finished(_done("text-logs"))
    assert out["kernel_left_out"] == 12 and out["kernel_tagged_kept"] == 1 and out["no_kernel_note"] == srv.NO_KERNEL_NOTE


def test_a_mail_job_mostly_news_leads_with_its_kinds():
    # round r1224, item 3 (HC: 2 mail among 2,035 messages, nearly all news)
    out = srv._mail_rows_lost("mail", {"notes": [], "kinds": {"mail": 2, "news": 2033}})
    assert out == {"mail_kinds": {"mail": 2, "news": 2033}, "mail_kinds_note": srv.MAIL_KINDS_NOTE}
    assert '{"kind": {"eq": "mail"}}' in srv.MAIL_KINDS_NOTE
    assert srv._mail_rows_lost("mail", {"kinds": {"mail": 20, "news": 20}}) == {}  # not most
    assert srv._mail_rows_lost("mail", {"kinds": {"mail": 2, "news": True}}) == {}
    assert srv._mail_rows_lost("mail", {"kinds": {"mail": False, "news": 5}}) == {}  # a boolean is no count
    assert srv._mail_rows_lost("mail", {"kinds": {"news": 5}}) == {}  # a count not given
    assert srv._mail_rows_lost("mail-diff", {"kinds": {"mail": 0, "news": 5}}) == {}


async def test_the_mail_status_carries_its_kinds(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job
    _job(monkeypatch, [{"subject": "s"}], "mail", ["mail"], summary={"notes": [], "kinds": {"mail": 1, "news": 9}})
    out = await srv._finished({**_done("mail"), "message": "10 row(s)"})
    assert out["mail_kinds"] == {"mail": 1, "news": 9}


async def test_mail_kinds_lead_the_status_and_the_first_page_after_lost_rows(call, monkeypatch):
    async def job_in(job_id):
        return "1"

    async def get(*parts, params=None):
        if parts == ("info",):
            return {"features": []}, {}
        if parts == ("jobs",):
            return [{"id": 1, "kind": "analysis", "status": "done", "analysis": "mail", "message": "done",
                     "result": {"rows": 1}}], {}
        return {"analysis": "mail", "total": 1, "offset": int(params["offset"]),
                "columns": [{"key": "subject", "label": "subject"}], "rows": [{"subject": "s"}],
                "summary": {"notes": ["/u/a.ost: None"], "kinds": {"mail": 1, "news": 9}}}, {}

    async def unread(but=None):
        return {"unread_jobs": 1}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_unread_jobs", unread)
    lead = [*srv.MAIL_ROWS_LOST_TOP, *srv.MAIL_KINDS_TOP]
    for tool in ("cdexp_job_results", "cdexp_job_status"):
        got = await call(tool, job_id="1-1")
        assert [k for k in got if k != "_untrusted"][:4] == lead, tool
        assert got["mail_kinds"] == {"mail": 1, "news": 9}


# -- round r1224, item 2: the joins on the job's own status, for names listed before it was done ------------------------

def _listed_job(monkeypatch, kind, rows, status="done"):
    """One analysis job of `kind` with these rows, and the requests made for them."""
    asked = []

    async def job_in(job_id):
        return "3"

    async def get(*parts, params=None):
        asked.append(params["offset"])
        at = params["offset"]
        return {"analysis": kind, "total": len(rows), "rows": rows[at:at + params["limit"]]}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    return {"id": "1-3", "disk": "web", "volume": "root", "analysis": kind, "kind": "analysis", "status": status}, asked


EXT_ROW = {"inode": 1177373, "deleted": "2019-10-05T11:00:00Z", "likely_name": "a.s", "names": "dropped"}


@pytest.mark.parametrize("status", [None, "running"])
async def test_ext_names_listed_before_the_job_are_joined_on_its_status_once(monkeypatch, status):
    from test_r1212 import SHARED, OWN, _ext_runs
    monkeypatch.setattr(srv, "_runs", {})
    _ext_runs(monkeypatch, [("1-3", "web", "root", "ext-deleted", {}, status)] if status else [])
    await srv._ext_slack_pointer("web", "root", "/tmp", [OWN, SHARED])
    await srv._ext_slack_pointer("web", "root", "/tmp", [SHARED])  # listed twice: kept once
    assert list(srv._listed_deleted.values()) == [[9, 1177373]]
    job, _ = _listed_job(monkeypatch, "ext-deleted", [{"inode": 5}, EXT_ROW])
    assert await srv._listed_join({**job, "status": "running"}) == {}
    assert await srv._listed_join({**job, "volume": "other"}) == {}
    out = await srv._listed_join(job)
    assert out["ext_deleted_rows"] == {"1177373": [{"deleted": EXT_ROW["deleted"], "likely_name": "a.s"}]}
    assert out["ext_deleted_rows_note"].endswith(srv.LISTED_NOTE)
    assert await srv._listed_join(job) == {}  # once
    assert "1-3" not in srv._results_read  # an internal read is not the agent's


async def test_names_listed_after_the_job_are_not_kept_and_a_failed_read_keeps_them(monkeypatch):
    from test_r1212 import SHARED, _ext_runs
    job, _ = _listed_job(monkeypatch, "ext-deleted", [EXT_ROW])
    _ext_runs(monkeypatch, [("1-3", "web", "root", "ext-deleted", {}, "done")])
    assert "ext_deleted_rows" in await srv._ext_slack_pointer("web", "root", "/tmp", [SHARED])
    assert srv._listed_deleted == {} and "1-3" not in srv._results_read
    srv._remember_listed("web", "root", "ext-deleted", [1177373])

    async def fails(*parts, params=None):
        raise RuntimeError("gone")

    good = srv.client.get
    monkeypatch.setattr(srv.client, "get", fails)
    assert await srv._listed_join(job) == {} and srv._listed_deleted
    monkeypatch.setattr(srv.client, "get", good)
    assert "ext_deleted_rows" in await srv._listed_join(job)


@pytest.mark.parametrize("ran", [False, True])
async def test_udf_folders_listed_before_the_job_are_joined_on_its_status(monkeypatch, ran):
    from test_r1203 import _udf_runs, DELETED_DIR
    monkeypatch.setattr(srv, "_runs", {})
    if ran:
        _udf_runs(monkeypatch, status="running")

    async def offer(*_a):
        return {}

    monkeypatch.setattr(srv, "_offer_on", offer)
    await srv._udf_folder_pointer("disc", "0", [DELETED_DIR, {"path": "/f", "kind": "file", "deleted": True}])
    assert list(srv._listed_deleted.values()) == [["/old/design"]]
    job, _ = _listed_job(monkeypatch, "udf-history", [
        {"path": "/old/f", "kind": "file", "earlier_names": "design"},  # a file is no folder's later name
        {"path": "/old/de", "kind": "dir", "earlier_names": "design"}])
    out = await srv._listed_join({**job, "disk": "disc", "volume": "0"})
    assert out["udf_folder_names"] == [{"path": "/old/design", "now": "/old/de", "earlier_names": ["design"]}]


async def test_the_finished_status_gives_the_listed_join_only_where_it_is_shown(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job
    joined = []

    async def join(job):
        joined.append(job["analysis"])
        return {"listed": True}

    monkeypatch.setattr(srv, "_listed_join", join)
    for kind in ("ext-deleted", "udf-history"):
        _job(monkeypatch, [{"path": "/a"}], kind, [kind])
        assert (await srv._finished(_done(kind)))["listed"] is True
        assert "listed" not in await srv._finished(_done(kind), shown=False)  # cdexp_flagged's own check
    assert joined == ["ext-deleted", "udf-history"]


async def test_the_listed_join_keeps_to_its_room_and_a_closed_disk_forgets(monkeypatch):
    rows = [{"inode": n, "deleted": "t", "likely_name": "x" * 200} for n in range(1, 61)]
    job, _ = _listed_job(monkeypatch, "ext-deleted", rows)
    srv._remember_listed("web", "root", "ext-deleted", [r["inode"] for r in rows])
    out = await srv._listed_join(job)
    given = len(out["ext_deleted_rows"])
    assert 1 < given < 50 and srv._size(out["ext_deleted_rows"]) <= srv.LISTED_BYTES
    assert srv.LISTED_LEFT_NOTE.format(n=60 - given) in out["ext_deleted_rows_note"]
    srv._remember_listed("web", "root", "ext-deleted", list(range(1, 900)))
    assert len(next(iter(srv._listed_deleted.values()))) == srv.LISTED_KEPT
    srv._remember_listed("other", "0", "udf-history", ["/a"])
    srv._remember_listed("other", "0", "udf-history", [])
    srv._forget_listed("web")
    assert [k[1] for k in srv._listed_deleted] == ["other"]
    for n in range(srv.LISTED_PLACES + 5):
        srv._remember_listed(f"d{n}", "0", "udf-history", ["/a"])
    assert len(srv._listed_deleted) == srv.LISTED_PLACES


async def test_joined_rows_reads_every_page_scrubs_and_stops_at_its_limit(monkeypatch):
    rows = [{"n": n, "t": "SECRET"} for n in range(srv.RESULT_MAX + 5)]
    _, asked = _listed_job(monkeypatch, "ext-deleted", rows)
    monkeypatch.setattr(srv, "_scrub_cells", lambda found: [{**r, "t": "[hidden]"} for r in found])
    got = await srv._joined_rows("1-3", lambda r: r["n"] >= srv.RESULT_MAX, 3)
    assert got == [{"n": srv.RESULT_MAX + k, "t": "[hidden]"} for k in range(3)] and asked == [0, srv.RESULT_MAX]
    asked.clear()
    assert len(await srv._joined_rows("1-3", lambda r: True, 2)) == 2 and asked == [0]


async def test_closing_a_transient_disk_forgets_what_was_listed_on_it(call, monkeypatch):
    async def get(*parts, **_kw):
        return [{"name": "inner-a", "transient": True}], {}

    async def request(method, *parts, **_kw):
        return {"removed": "inner-a"}, {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "request", request)
    srv._remember_listed("inner-a", "0", "ext-deleted", [9])
    srv._remember_listed("web", "0", "ext-deleted", [9])
    await call("cdexp_close_inner", disk="inner-a")
    assert [k[1] for k in srv._listed_deleted] == ["web"]


# -- round r1224, item 2's follow-up: the server's own reads of a job's rows are not the agent's -----------------------

def _owner_job(monkeypatch, rows, fail=False):
    async def run(**_kw):
        return {"job": {"id": "1-7", "status": "done"}}

    async def job_in(_job_id):
        return 7

    async def get(*path, params=None, **_kw):
        assert path == ("jobs", 7, "result")
        if fail:
            raise srv.CdexpApiError(500, "error", "x")
        at = params["offset"]
        return {"rows": rows[at:at + params["limit"]], "total": len(rows), "columns": [], "summary": {},
                "analysis": "owner"}, {}

    async def generation():
        return 1
    monkeypatch.setattr(srv, "cdexp_run_analysis", run)
    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_results_read", {})


def _owner_rows(n):
    return [{"offset": i * 512, "disk_offset": i * 512, "path": "/" + "d" * 300 + f"/{i}", "stream": None,
             "deleted": False, "claimed": False, "offset_in_file": 0, "note": ""} for i in range(n)]


async def test_every_match_gets_its_owner_past_one_results_page(monkeypatch):
    rows = _owner_rows(200)  # about 100 KB: more than one cdexp_job_results page holds
    _owner_job(monkeypatch, rows)
    matches = [{"offset": r["offset"]} for r in rows]
    out = await srv._owners_of("d", "0", "0", matches, 10_000_000)
    assert [m["owner"][0]["path"] for m in matches] == [r["path"] for r in rows]
    assert out == {"job": "1-7"} and srv._results_read == {"1-7": True}  # every row is on its match


async def test_a_match_whose_owner_row_was_not_read_is_never_given_as_no_file(monkeypatch):
    _owner_job(monkeypatch, _owner_rows(2))
    matches = [{"offset": 0}, {"offset": 512}, {"offset": 1024}]
    out = await srv._owners_of("d", "0", "0", matches, 10_000_000)
    assert "owner" not in matches[2] and out["not_shown"] == 1 and out["note"] == srv.OWNERS_NOT_SHOWN
    assert srv._results_read == {}
    _owner_job(monkeypatch, [], fail=True)  # the owner rows could not be read: the search's own answer stands
    matches = [{"offset": 0}]
    assert (await srv._owners_of("d", "0", "0", matches, 10_000_000))["not_shown"] == 1 and "owner" not in matches[0]


async def test_owners_cut_from_a_match_leave_the_job_unread(monkeypatch):
    rows = [{**_owner_rows(1)[0], "path": f"/{i}"} for i in range(4)]
    _owner_job(monkeypatch, rows)
    matches = [{"offset": 0}]
    await srv._owners_of("d", "0", "0", matches, 10_000_000)
    assert len(matches[0]["owner"]) == 3 and srv._results_read == {}
    _owner_job(monkeypatch, _owner_rows(2))
    matches = [{"offset": 0}, {"offset": 512}]
    out = await srv._owners_of("d", "0", "0", matches, 600)  # room for one owner
    assert out["not_shown"] == 1 and "owner" in matches[0] and srv._results_read == {}


# -- round r1224, item 4: jobs whose main content was given another way leave the mid-session unread count -------------

PACKAGE_ROWS = [{"time": f"2021-01-{i + 1:02d}T00:00:00Z", "action": "install", "package": f"p{i}", "version": "1",
                 "commandline": f"apt install p{i}" if i < 2 else None, "by_hand": i < 2, "note": ""}
                for i in range(9)]  # more rows than rows_here gives


async def test_a_packages_job_that_gave_its_typed_installs_leaves_the_count_not_the_list(call, monkeypatch):
    from test_round36 import _flag_job
    _flag_job(monkeypatch, PACKAGE_ROWS, "packages", n=2)
    before = await srv._unread_jobs()
    assert before["unread_jobs"] == 2 and "partly_read_jobs" not in before
    status = await call("cdexp_job_status", job_id="1-1")
    assert len(status["typed_installs"]) == 2 and srv._typed_given == {"1-1": True}
    after = await srv._unread_jobs()
    assert after["unread_jobs"] == 1 and [j["job_id"] for j in after["unread_jobs_listed"]] == ["1-2"]
    assert after["partly_read_jobs"] == 1 and after["partly_read_jobs_note"] == srv.PARTLY_READ_JOBS_NOTE
    out = await call("cdexp_flagged")
    entry = next(j for j in out["unread"] if j["job_id"] == "1-1")  # not read: still listed, with why
    assert entry["typed_installs_given"] is True and out["typed_installs_given_note"] == srv.TYPED_GIVEN_NOTE
    assert not any(j.get("typed_installs_given") for j in out["unread"] if j["job_id"] == "1-2")
    assert "1-1" not in srv._results_read
    srv._forget_jobs({"1-1"})
    assert srv._typed_given == {}


async def test_flagged_alone_gives_no_typed_installs(call, monkeypatch):
    from test_round36 import _flag_job
    _flag_job(monkeypatch, PACKAGE_ROWS, "packages")
    out = await call("cdexp_flagged")  # its own check of the job is no status shown
    assert srv._typed_given == {} and "typed_installs_given_note" not in out


@pytest.mark.parametrize("job", [
    {"analysis": "packages", "typed_installs": [1], "typed_installs_left_out": 3},  # cut to its first and last
    {"analysis": "packages", "typed_installs_at_least": [1]},  # not every row read
    {"analysis": "packages"},
    {"analysis": "other", "typed_installs": [1]},
])
def test_a_typed_list_not_whole_is_not_given(job):
    srv._typed_shown({"id": "1-1", **job})
    assert srv._typed_given == {}


def test_the_typed_given_memory_is_bounded(monkeypatch):
    monkeypatch.setattr(srv, "FLAGGED_MAX", 2)
    for i in range(4):
        srv._typed_shown({"id": f"1-{i}", "analysis": "packages", "typed_installs": [1]})
    assert list(srv._typed_given) == ["1-2", "1-3"]


async def test_a_job_read_in_part_leaves_the_count_even_alone(monkeypatch):
    from test_round36 import _flag_job
    _flag_job(monkeypatch, [{"program": "a.exe"}], "prefetch", n=2)
    srv._runs["1-2"] = ("pc", "2", "launched", {})
    srv._results_read["1-2"] = True
    out = await srv._unread_jobs()
    assert out == {"partly_read_jobs": 1, "partly_read_jobs_note": srv.PARTLY_READ_JOBS_NOTE}
    assert await srv._unread_jobs(but="1-1") == {}  # the job's own status does not count itself


# -- round r1224, item 9: a flagged time's own offsets stay; a regex that does not compile says how to write it -------

def test_an_entry_with_a_flagged_time_keeps_its_own_offsets():
    same = {"atime": 240, "btime": -240, "mtime": -240}
    shaped = [{"path": "/a", "utc_offsets": same},
              {"path": "/b", "utc_offsets": dict(same), "time_flags": {"atime": "accessed before it was created"}},
              {"path": "/c", "utc_offsets": dict(same), "times": {"btime": {"utc": "x"}, "atime": {"flag": "f"}}},
              {"path": "/d", "utc_offsets": dict(same), "times": {"atime": {"utc": "x", "flag": None}}},
              {"path": "/e", "utc_offsets": dict(same), "times": None}]
    out = srv._fold_offsets(shaped)
    assert [e["utc_offsets"] for e in out] == [same, same, same, srv.OFFSETS_SAME, srv.OFFSETS_SAME]
    assert "flagged time keeps its own" in srv.OFFSETS_FOLDED_NOTE


async def test_a_regex_that_does_not_compile_says_how_to_match_the_text(call):
    from conftest import ToolFailed
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="define('VERSION'", regex=True)
    assert "unterminated subpattern" in str(failed.value) and srv.REGEX_ERROR_HINT in str(failed.value)
    assert "\\ before" in srv.REGEX_ERROR_HINT
    with pytest.raises(srv.ToolError) as plain:  # a literal's own error is not about regular expressions
        srv._needles("é€", ["latin-1"], False, False, False, False)
    assert srv.REGEX_ERROR_HINT not in str(plain.value)


async def test_the_offset_frame_notes_room_is_kept_from_the_placements(monkeypatch):
    async def get(*_path, **_kw):
        return {"rows": [], "total": 0}, {}
    rooms = []

    def place_rows(place, _rows, _matches, room):
        rooms.append(room)
        return {k: 0 for k in ("unplaced", "directories", "too_many_runs", "unknown_offset", "partial", "left", "unread")}
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_place_recovered", place_rows)
    place = {"id": "1-1", "number": 1, "analysis": "fat-orphans", "volume": "0", "base": None}
    plain = await srv._recovered_in(place, [], 20_000)
    disk_wide = await srv._recovered_in({**place, "base": 65536}, [], 20_000)
    assert rooms[0] - rooms[1] >= srv._size(disk_wide) - srv._size(plain) - 40  # volume_disk_offset itself was there


def test_only_a_placed_match_of_a_disk_wide_search_gets_its_volume_offset():
    rows = [{"path": "/a", "kind": "file", "size": 100, "data_offset": 0}]
    matches = [{"offset": 65536 + 10}, {"offset": 65536 + 500}]
    srv._place_recovered({"base": 65536, "analysis": "fat-orphans"}, rows, matches, 10 ** 6)
    assert matches[0]["recovered_volume_offset"] == 10 and matches[0]["recovered"][0]["offset_in_file"] == 10
    assert matches[1]["recovered"] == [] and "recovered_volume_offset" not in matches[1]
    at_zero = [{"offset": 10}]  # a volume that starts the disk is still a disk-wide search
    srv._place_recovered({"base": 0, "analysis": "fat-orphans"}, rows, at_zero, 10 ** 6)
    assert at_zero[0]["recovered_volume_offset"] == 10
    on_volume = [{"offset": 10}]
    srv._place_recovered({"base": None, "analysis": "fat-orphans"}, rows, on_volume, 10 ** 6)
    assert on_volume[0]["recovered"] and "recovered_volume_offset" not in on_volume[0]


# -- round r1224, item 9: a pcap page's repeated mac_known_as is given once ----------------------------------------------

KNOWN = "00:11:22:33:44:55 is the access point this volume's Windows remembered: " + "x" * 120


async def test_a_pcap_pages_common_mac_text_is_given_once(call, monkeypatch):
    from test_r1110 import _job
    other = KNOWN.replace("55 is", "66 is")
    rows = [{"kind": "flow", "source_mac": "a", "mac_known_as": KNOWN} for _ in range(4)]
    rows += [{"kind": "flow", "source_mac": "b", "mac_known_as": other}, {"kind": "dns", "mac_known_as": None}]
    _job(monkeypatch, rows, "pcap", [])
    page = await call("cdexp_job_results", job_id="1-1")
    assert [r["mac_known_as"] for r in page["rows"]] == [srv.MAC_COMMON] * 4 + [other, None]
    assert page["mac_known_as_common"] == KNOWN and page["mac_known_as_common_note"] == srv.MAC_COMMON_NOTE
    table = await call("cdexp_job_results", job_id="1-1", rows_as="table")
    assert str(table).count(KNOWN) == 1 and table["mac_known_as_common"] == KNOWN
    found = await call("cdexp_job_results", job_id="1-1", where={"mac_known_as": {"contains": "44:55"}})
    assert found["matched"] == 4  # where reads cdexp's own text, not the marker
    _job(monkeypatch, rows, "evtx", [])  # pcap's column only
    assert "mac_known_as_common" not in await call("cdexp_job_results", job_id="1-1")


@pytest.mark.parametrize("values", [[KNOWN], [KNOWN, KNOWN + "y"], ["short", "short"], [None, None], [5, 5], []])
def test_nothing_repeated_or_short_is_left_as_it_is(values):
    rows = [{"mac_known_as": v} for v in values] + ["not a row"]
    assert srv._fold_mac(rows) == (rows, {})


# -- round r1224, item 9: an exclude meant for /Windows that also drops each user's own Windows folder ----------------

@pytest.mark.parametrize("exclude, swept", [
    (["*/Windows/*"], ["*/Windows/*"]), (["/x/*", "*/windows/*"], ["*/windows/*"]), (["*Windows*"], ["*Windows*"]),
    (["/Windows/*"], []), (["*/AppData/*"], []), (["*/Windows/System32/*"], []), ([], []), (None, []), ([5], []),
])
def test_an_exclude_that_sweeps_the_profiles_says_so(exclude, swept):
    srv._remember_options("1-7", {"exclude": exclude} if exclude is not None else {})
    out = srv._journal_under("journal", "1-7")
    assert out == ({"exclude_matches_profiles": swept, "exclude_profile_note": srv.EXCLUDE_PROFILE_NOTE} if swept
                   else {})
    assert srv._journal_under("text-logs", "1-7") == {}


async def test_the_exclude_note_is_on_the_journals_page_beside_the_under_note(call, monkeypatch):
    from test_r1110 import _job
    _job(monkeypatch, [{"path": "/a", "name": "a"}], "journal", [])
    srv._remember_options("1-1", {"lifecycles": True, "under": "/Users/u", "exclude": ["*/Windows/*"]})
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["exclude_matches_profiles"] == ["*/Windows/*"] and page["under_note"] == srv.JOURNAL_UNDER_NOTE
    assert page["exclude_profile_note"] == srv.EXCLUDE_PROFILE_NOTE


# -- automated security review of 510af42: a wildcard pattern cannot hang the server ----------------------------------

def test_a_wildcard_pattern_matches_as_the_plain_regex_does():
    import random
    import re
    rng = random.Random(1222)
    hits = 0
    for _ in range(40_000):
        pattern = "".join(rng.choice("ab?*.") for _ in range(rng.randint(0, 7)))
        text = "".join(rng.choice("abA.\n") for _ in range(rng.randint(0, 9)))
        plain = re.compile("".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern),
                           re.IGNORECASE | re.DOTALL)
        want = plain.fullmatch(text) is not None
        hits += want
        assert (srv._name_pattern(pattern).fullmatch(text) is not None) is want, (pattern, text)
        assert srv._exclude_test(pattern)(text) is want, (pattern, text)
    assert hits > 3_000  # both answers are tested (4,025 matches with this seed)


@pytest.mark.parametrize("pattern", ["*" + "?*" * 40 + "q", "*" + "a*" * 200 + "q", "*" * 5_000 + "q"])
def test_a_pattern_of_many_wildcards_ends_at_once(pattern):
    import subprocess
    import sys
    # In a child with a time limit, since a regular expression under way cannot be interrupted here.
    code = ("import sys; import clouddiskexplorer_mcp.server as s; p = sys.argv[1]; t = '/Users/a' + 'a' * 4000; "
            "print(s._name_pattern(p).fullmatch(t), s._exclude_test(p)(t), s._exclude_sweeps_profiles({'exclude': [p]}))")
    done = subprocess.run([sys.executable, "-c", code, pattern], capture_output=True, text=True, timeout=30)
    assert done.stdout.strip() == "None False {}", done.stderr[-500:]


# -- a cdexp before bdef9869 hangs on a pattern of many *: refused before it is asked --------------------------------



async def test_a_pattern_of_too_many_wildcards_never_reaches_cdexp(call, monkeypatch):
    most, many = "*a*b*c*d*", "*a*b*c*d*e*"
    assert (most.count("*"), many.count("*")) == (srv.WILDCARDS_MAX, srv.WILDCARDS_MAX + 1)
    from conftest import ToolFailed
    asked = []
    real = srv.client.get

    async def get(*path, **kw):
        asked.append((path, str(kw.get("params"))))
        return await real(*path, **kw)

    async def post(*path, **kw):
        raise AssertionError("a job was asked for")
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    calls = [("cdexp_find", {"pattern": many}), ("cdexp_find", {"exclude": many}),
             ("cdexp_find", {"exclude": ["/x/*", many]}),
             ("cdexp_search_files", {"pattern": "text", "name": many}),
             ("cdexp_search_files", {"pattern": "text", "exclude": many}),
             ("cdexp_run_analysis", {"kind": "journal", "options": {"exclude": [many]}}),
             ("cdexp_run_analysis", {"kind": "diff", "options": {"other_disk": "ntfs", "other_volume": "0",
                                                                  "exclude": ["/x/*", many]}})]
    for tool, args in calls:
        with pytest.raises(ToolFailed, match=r"at most 5 \* in one pattern \(given 6\)"):
            await call(tool, disk="ntfs", volume="0", **args)
    assert not any("find" in str(path) or many in params for path, params in asked)
    for ok in (most, "*?*"):
        srv._wildcards_ok(ok, "x")
        assert srv._excludes([ok]) == [ok]


def test_this_servers_own_patterns_are_within_the_limit():
    own = [*srv.WINDOWS_NOISE, *srv.WINDOWS_DIFF_EXCLUDE, *srv.NTFS_METADATA_EXCLUDE, srv.DEFENDER_STORE_EXCLUDE]
    srv._wildcards_ok(own, "own")
    assert max(p.count("*") for p in own) == 4


# -- round r1224, item 9: a search under a link is no absence ----------------------------------------------------------

def _tree(monkeypatch, entries):
    asked = []

    async def get(*segments, params=None):
        assert segments[-1] == "entry"
        path = "/" + params["path"].strip("/")
        asked.append(path)
        found = entries.get(path)
        if found is None:
            raise srv.CdexpApiError(404, "not_found", "no such path")
        if isinstance(found, Exception):
            raise found
        return found, {}
    monkeypatch.setattr(srv.client, "get", get)
    return asked


FOLDER, LINK = {"kind": "dir", "link": None}, {"kind": "symlink", "link": "/etc/app/sites"}


@pytest.mark.parametrize("under, link_at", [("/www/sites", "/www/sites"), ("/www/sites/all/x", "/www/sites")])
async def test_a_search_under_a_link_says_so(monkeypatch, under, link_at):
    _tree(monkeypatch, {"/www": FOLDER, "/www/sites": LINK})
    out = await srv._empty_under("d", "0", under)
    assert out == {"under_link": {"path": link_at, "target": "/etc/app/sites"}, "under_note": srv.UNDER_LINK_NOTE}


async def test_a_folder_that_is_there_or_not_is_said_as_before(monkeypatch):
    asked = _tree(monkeypatch, {"/www": FOLDER, "/www/a": FOLDER})
    assert (await srv._empty_under("d", "0", "/www/a"))["under_note"].startswith("the folder exists")
    assert asked == ["/www/a"]
    out = await srv._empty_under("d", "0", "/www/b/c/d")
    assert out == {"under_note": "there is no such folder on this volume: nothing was searched"}
    assert asked[1:] == ["/www/b/c/d", "/www", "/www/b"]  # no part asked for past the first one missing
    asked.clear()
    await srv._empty_under("d", "0", "/www/b")
    assert asked == ["/www/b", "/www"]  # nor under itself again
    _tree(monkeypatch, {"/www": srv.CdexpApiError(500, "error", "x")})
    assert await srv._empty_under("d", "0", "/www") == {}


async def test_a_junction_and_a_link_with_no_target_count_and_the_target_is_scrubbed(monkeypatch):
    monkeypatch.setattr(srv, "_scrub_cells", lambda cell: {k: v.replace("SECRET", "[hidden]") for k, v in cell.items()})
    _tree(monkeypatch, {"/j": {"kind": "junction", "link": "/SECRET/" + "x" * 5000}, "/k": {"kind": "symlink"},
                        "/l": {"kind": "dir", "link": "/t"}})
    target = (await srv._empty_under("d", "0", "/j/a"))["under_link"]["target"]
    assert target.startswith("/[hidden]/") and len(target) < 1100
    assert (await srv._empty_under("d", "0", "/k/a"))["under_link"] == {"path": "/k", "target": None}
    assert (await srv._empty_under("d", "0", "/l"))["under_link"]["target"] == "/t"


async def test_a_long_path_is_not_walked_without_end(monkeypatch):
    path = "".join(f"/{n}" for n in range(200))
    asked = _tree(monkeypatch, {"/" + "/".join(str(k) for k in range(n)): FOLDER for n in range(1, 200)})
    await srv._empty_under("d", "0", path)
    assert len(asked) == srv.UNDER_PARTS_MAX


async def test_search_files_says_why_it_selected_nothing(call, indexed_ntfs, monkeypatch):
    out = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", under="/no/such/place")
    assert out["selected"] == 0 and "no such folder" in out["under_note"]
    out = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", name="*.nothing", under="/big")
    assert out["under_note"] == "the folder exists; nothing in it matches"
    out = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", name="*.nothing")
    assert out["selected"] == 0 and "under_note" not in out
    out = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", under="/big", max_files=1)
    assert out["selected"] > 0 and "under_note" not in out
    monkeypatch.setattr(srv, "_drop_noise", lambda rows, noise: ([], len(rows)))
    out = await call("cdexp_search_files", disk="ntfs", volume="0", pattern="x", under="/big", noise="exclude")
    assert out["noise_excluded"] > 0 and "under_note" not in out  # files matched: the noise filter left them out


# -- the same for every tool that takes one path: "not found" behind a link is no absence ------------------------------

@pytest.mark.parametrize("tool, args", [("cdexp_stat", {}), ("cdexp_ls", {}), ("cdexp_read_file", {})])
async def test_a_path_behind_a_link_says_so_without_its_target(call, monkeypatch, tool, args):
    from conftest import ToolFailed
    known = {"/www": FOLDER, "/www/sites": LINK}

    async def get(*segments, params=None, **_kw):
        path = (params or {}).get("path")
        if segments[-1] == "entry" and path in known:
            return known[path], {}
        if segments == ("info",):
            return {"features": []}, {}
        raise srv.CdexpApiError(404, "not_found", "no such path")

    async def post(*_segments, **_kw):
        raise srv.CdexpApiError(404, "not_found", "no such path")
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    with pytest.raises(ToolFailed) as failed:
        await call(tool, disk="d", volume="0", path="/www/sites/all/a.txt", **args)
    said = str(failed.value)
    assert srv.PATH_LINK_NOTE.format(part="/www/sites") in said and LINK["link"] not in said
    with pytest.raises(ToolFailed) as failed:
        await call(tool, disk="d", volume="0", path="/www/other/a.txt", **args)
    assert "is a link" not in str(failed.value)


@pytest.mark.parametrize("code, extra, path", [
    ("not_found", {}, "@12"), ("not_found", {}, None), ("no_disk", {}, "/www/sites/a"),
    ("not_found", {"unread": True}, "/www/sites/a"), ("not_found", {"slack_name": True, "inode": 5}, "/www/sites/a")])
async def test_no_link_is_looked_for_where_the_error_says_something_else(monkeypatch, code, extra, path):
    asked = _tree(monkeypatch, {"/www": FOLDER, "/www/sites": LINK})
    exc = srv.CdexpApiError(404, code, "x", extra)
    assert await srv._path_link_note(exc, {"disk": "d", "volume": "0", "path": path}) == "" and asked == []


async def test_a_path_given_without_its_first_slash_gets_the_note_too(monkeypatch):
    _tree(monkeypatch, {"/www": FOLDER, "/www/sites": LINK})
    said = await srv._path_link_note(srv.CdexpApiError(404, "not_found", "x"),
                                     {"disk": "d", "volume": "0", "path": "www/sites/a"})
    assert said == srv.PATH_LINK_NOTE.format(part="/www/sites")


async def test_a_failing_link_check_never_replaces_the_error(monkeypatch):
    async def broken(*_a, **_k):
        raise RuntimeError("x")
    monkeypatch.setattr(srv.client, "get", broken)
    exc = srv.CdexpApiError(404, "not_found", "x")
    assert await srv._path_link_note(exc, {"disk": "d", "volume": "0", "path": "/a/b"}) == ""


# -- cdexp a9928b42 (feature free-search-ntfs-fat-exfat): free-search on NTFS, FAT and exFAT ---------------------------

def test_the_free_search_help_names_where_it_runs_and_what_it_leaves_out():
    text = srv.ANALYSIS_HELP["free-search"]
    assert "NTFS, FAT and exFAT too" in text and srv.FREE_SEARCH_WIDE in text and "what was not searched" in text
    assert not any("reads ext" in w for w in srv.CLI_WORDS.values())


async def test_free_search_finds_text_in_a_fat_volumes_free_space(call):
    info = await call("cdexp_server_info")
    if srv.FREE_SEARCH_WIDE not in await srv._features():
        pytest.skip(f"this cdexp ({info.get('commit', '')[:8]}) has free-search on ext only")
    label = "at:1048576"  # a FAT volume other tests index too; the floppy must stay unindexed (test_tools)
    await call("cdexp_index_volume", disk="hidden", volume=label, wait_seconds=30)
    assert await srv._free_searchable("hidden", label)
    job = (await call("cdexp_run_analysis", disk="hidden", volume=label, kind="free-search",
                      options={"hex": ["00" * 16], "max_bytes": 65536}, wait_seconds=30))["job"]
    assert job["status"] == "done", job
    rows = (await call("cdexp_job_results", job_id=job["id"], limit=3))["rows"]
    assert rows and {"offset", "disk_offset", "block"} <= set(rows[0])


# -- round r1224 4b item 2: a deleted link's data, and the live file that holds a deleted one's blocks -----------------

async def test_what_a_deleted_inodes_data_is_comes_with_its_kind(call, monkeypatch):
    from test_r1110 import _job
    rows = [{"inode": 9, "kind": "symlink", "link_target": "/a\u202eb", "recovery": "inline data: held in the inode",
             "file_type": "text", "held_now_by": None, "sha256": "ab"},
            {"inode": 10, "kind": "file", "link_target": None, "recovery": "partly reallocated", "file_type": "x",
             "held_now_by": "/var/" + "n" * 90 + "\u202elog", "sha256": "cd"}]
    _job(monkeypatch, rows, "ext-deleted", [])
    page = await call("cdexp_job_results", job_id="1-1", columns=["inode", "recovery"], max_cell_chars=20)
    assert page["columns_added"] == ["kind", "link_target", "held_now_by"]
    assert "the link's target" in page["columns_added_note"] and "that file's data" in page["columns_added_note"]
    assert page["rows"][1]["held_now_by"] == rows[1]["held_now_by"]  # a path: never cut
    assert "\\u202e" in page["rows"][0]["_display"]["link_target"]
    assert "\\u202e" in page["rows"][1]["_display"]["held_now_by"]
    page = await call("cdexp_job_results", job_id="1-1", columns=["file_type"])
    assert page["columns_added"] == ["kind", "link_target"]
    page = await call("cdexp_job_results", job_id="1-1", columns=["inode"])
    assert "columns_added" not in page
    _job(monkeypatch, [{k: v for k, v in r.items() if k != "held_now_by"} for r in rows], "ext-deleted", [])
    page = await call("cdexp_job_results", job_id="1-1", columns=["recovery"])  # an older cdexp
    assert page["columns_added"] == ["kind", "link_target"]


def test_ext_deleted_help_names_the_holder():
    text = srv.ANALYSIS_HELP["ext-deleted"]
    assert "held_now_by" in text and "ext-deleted-holder" in text and "kind symlink" in text


# -- round r1224, item 9: a Recycle Bin's records among ls's or find's rows offer kind recycle-bin ---------------------

@pytest.mark.parametrize("path, offered", [
    ("/$RECYCLE.BIN/$IABC123.txt", True), ("/$Recycle.Bin/S-1-5-21-1-1000/$RABC123.docx", True),
    ("/RECYCLER/S-1-5-21-1-1003/INFO2", True), ("/RECYCLED/INFO2", True),
    ("/$RECYCLE.BIN", False), ("/$RECYCLE.BIN/desktop.ini", False), ("/$RECYCLE.BIN/S-1-5-21-1-1000", False),
    ("/$Recycle.Bin/S-1-5-21-1-1000/$RABC123/inside.txt", False), ("/work/$IABC123.txt", False),
    ("/work/INFO2", False), ("/RECYCLER/S-1-5-21-1-1003/INFO2.txt", False)])
def test_a_recycle_bins_files_ask_for_its_kind(path, offered):
    rows = [{"path": path, "kind": "file"}]
    assert ("recycle-bin" in srv._wanted_kinds(rows)[0]) is offered
    assert "recycle-bin" not in srv._wanted_kinds(rows, "journal")[0]  # an analysis's rows are its own subject


async def test_the_recycle_bin_offer_is_a_call_until_it_ran(monkeypatch):
    async def features():
        return ["recycle-bin"]

    runs: list = []

    async def known():
        return runs

    monkeypatch.setattr(srv, "_features", features)
    monkeypatch.setattr(srv, "_runs_known", known)
    rows = [{"path": "/$RECYCLE.BIN/$IABC123.txt", "kind": "file"}]
    out = await srv._next_calls(rows, "usb", "0")
    [offer] = out["next_calls"]
    assert offer["arguments"] == {"disk": "usb", "volume": "0", "kind": "recycle-bin"}
    assert "ABC123" not in offer["why"] and "UTC" in offer["why"]  # no name from the disk in the call or its why
    runs.append(("1-1", "usb", "0", "recycle-bin", {"contents_info": True}, "done"))
    assert "next_calls" not in await srv._next_calls(rows, "usb", "0")
    runs[0] = ("1-1", "usb", "0", "recycle-bin", {"path": ["/x"]}, "done")  # narrower: some records only
    assert (await srv._next_calls(rows, "usb", "0"))["next_calls"]


# -- round r1224, item 9: cdexp_accounts' lists, cut to a page, are read on --------------------------------------------

def _accounts_of(monkeypatch, found):
    async def get(*segments, params=None):
        assert segments[-1] == "accounts", segments
        return {"found": json.loads(json.dumps(found))}, {}

    async def require(*_args, **_kw):
        return None

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_require", require)


async def test_an_accounts_list_cut_to_the_page_is_read_on_to_its_end(call, monkeypatch):
    groups = [{"name": f"g{i}", "gid": i, "members": ["m" * 900]} for i in range(200)]
    users = [{"name": "a", "uid": 1000, "sudo": ["ALL"]}]
    linux = {"system": "linux", "location": "system", "users": users, "groups": groups, "backup": {"moved": []}}
    _accounts_of(monkeypatch, [linux, {"system": "macos", "groups": groups[:3]}])
    noted: list = []
    monkeypatch.setattr(srv, "_note_sudo_accounts", lambda _d, _v, data: noted.append(len(data["found"][0]["users"])))
    page = await call("cdexp_accounts", disk="srv", volume="1")
    first = page["found"][0]
    assert 1 < len(first["groups"]) < 200 and first["groups_total"] == 200 and first["users"] == users
    seen, pages = list(first["groups"]), 1
    while "rest_calls" in page:
        [rest] = page["rest_calls"]
        assert rest["tool"] == "cdexp_accounts" and rest["arguments"] == {
            "disk": "srv", "volume": "1", "section": "groups", "offset": len(seen)}
        assert srv._size(page) <= srv.PAGE_BUDGET and page["rest_calls_note"] == srv.ACCOUNTS_REST_NOTE
        page = await call("cdexp_accounts", **rest["arguments"])
        found = page["found"][0]
        assert found["system"] == "linux" and found["groups_total"] == 200 and "users" not in found
        assert "backup" not in found and page["found"][1]["groups"] == []  # the other finding's were all shown
        seen += found["groups"]
        pages += 1
        assert pages < 40
    assert [g["gid"] for g in seen] == list(range(200)) and pages > 2
    assert noted == [1] * pages  # the flag's count reads the whole answer on every page


async def test_accounts_whole_lists_and_other_sections(call, monkeypatch):
    _accounts_of(monkeypatch, [{"system": "linux", "users": [{"name": "a"}], "groups": [{"name": "g"}]}, {"error": "x"}])
    page = await call("cdexp_accounts", disk="srv", volume="1")
    assert "rest_calls" not in page and "groups_total" not in page["found"][0]
    page = await call("cdexp_accounts", disk="srv", volume="1", section="users")
    assert page["found"] == [{"system": "linux", "users": [{"name": "a"}], "users_total": 1}, {"error": "x"}]
    assert "rest_calls" not in page
    page = await call("cdexp_accounts", disk="srv", volume="1", section="users", offset=5)  # past its end
    assert page["found"][0]["users"] == [] and "rest_calls" not in page
    with pytest.raises(Exception, match="offset needs section"):
        await call("cdexp_accounts", disk="srv", volume="1", offset=5)


def test_two_findings_cut_apart_go_on_from_the_first_item_not_shown():
    data = {"found": [{"groups": [1, 2], "groups_total": 9}, {"groups": [1], "groups_total": 5, "users": [1]},
                      {"groups": [1], "groups_total": 11}, {"oversized": "x", "groups_total": 99}]}
    calls = srv._accounts_rest(data, "d", "1", 10)
    assert [c["arguments"] for c in calls] == []  # each total is at or before the end of what was shown
    assert [c["arguments"]["offset"] for c in srv._accounts_rest(data, "d", "1", 0)] == [1]


# -- cdexp e7f5b055 and 45b2b8fc (round r1224's asks): names outside the bin, a removal with its folder ----------------

async def test_a_recycled_files_other_names_and_a_removals_basis_come_with_their_columns(call, monkeypatch):
    from test_r1110 import _job
    outside = json.dumps([{"path": "/Users/a/" + "n" * 200, "last_seen": "2015-03-25T15:14:45Z"}] * 3)
    _job(monkeypatch, [{"path": "/x", "deleted_as": "recycled: moved", "name_taken_by": None,
                        "names_outside_bin": outside}], "journal", ["separator-safe-lists"])
    page = await call("cdexp_job_results", job_id="1-1", columns=["path", "deleted_as"])
    assert page["columns_added"] == ["name_taken_by", "names_outside_bin"]
    assert "not wholly recycled" in page["columns_added_note"]
    page = await call("cdexp_job_results", job_id="1-1", columns=["deleted_as"], max_cell_chars=400)
    assert json.loads(page["rows"][0]["names_outside_bin"]) == json.loads(outside)[:1]  # whole items, still JSON
    assert page["lists_cut"] == [{"row": 0, "column": "names_outside_bin", "kept": 1, "of": 3}]
    links = ["/a" * 60, "/b" * 60, "/c" * 60]
    _job(monkeypatch, [{"path": "/x", "hard_links": json.dumps(links)}], "journal", ["separator-safe-lists"])
    page = await call("cdexp_job_results", job_id="1-1", columns=["hard_links"], max_cell_chars=260)
    assert json.loads(page["rows"][0]["hard_links"]) == links[1:]
    page = await call("cdexp_job_results", job_id="1-1", where={"hard_links": {"contains": "/b/b"}})  # still text
    assert page["matched"] == 1
    _job(monkeypatch, [{"path": "/d/f", "removed": "with its folder /d: T (@9)", "removal": "went with it (inferred)"}],
         "udf-history", [])
    page = await call("cdexp_job_results", job_id="1-1", columns=["path", "removed"])
    assert page["columns_added"] == ["removal"] and "inferred" in page["columns_added_note"]


def test_help_names_cdexps_answers_to_the_round():
    for kind, words in (("journal", ("names_outside_bin", "journal-names-outside-bin")),
                        ("diff", ("accessed_only_files", "diff-accessed-named")),
                        ("udf-history", ("with its folder PATH", "an inference"))):
        assert all(w in srv.ANALYSIS_HELP[kind] for w in words), kind


# -- round r1224, item 9: cdexp_system offers launched where a whole prefetch would be refused --------------------------

@pytest.mark.parametrize("count, features, finding, offered", [
    (151, ["system", "launched"], {}, True), (150, ["system", "launched"], {}, False),
    (None, ["system", "launched"], {}, False), (151, ["system"], {}, False),
    (151, ["system", "launched"], {"system": "linux"}, False), (151, ["system", "launched"], {"system": "macos"}, False)])
async def test_system_offers_launched_on_a_volume_with_many_prefetch_files(call, monkeypatch, count, features, finding,
                                                                          offered):
    from test_r1113 import _system
    _system(monkeypatch, files=(), entries=(), features=features)
    asked: list = []

    async def files(disk, volume):
        asked.append((disk, volume))
        return count

    async def findings(*_args, **_kw):
        # cdexp's Windows finding names its SYSTEM hive in `system` (round r1225: it was taken for another system's)
        return {"_untrusted": "x", "found": [{"product": "p", "system": "/Windows/System32/config/SYSTEM", **finding},
                                             {"error": "unreadable"}]}

    monkeypatch.setattr(srv, "_prefetch_files", files)
    monkeypatch.setattr(srv, "_windows_findings", findings)
    out = await call("cdexp_system", disk="pc", volume="2")
    calls = [c for c in out.get("next_calls", []) if c["arguments"]["kind"] == "launched"]
    assert [c["arguments"] for c in calls] == ([{"disk": "pc", "volume": "2", "kind": "launched"}] if offered else [])
    assert bool(asked) is ("launched" in features and not finding)  # one find, only where it could decide something


async def test_a_real_windows_finding_can_have_launched_offered(call, monkeypatch):
    """Round r1225: the offer never came on Windows, as only a made-up finding had been tested."""
    await call("cdexp_index_volume", disk="winsys", volume="0", wait_seconds=60)
    real = (await call("cdexp_system", disk="winsys", volume="0"))["found"]
    assert real and real[0]["system"].lower().endswith("/system")

    async def files(*_args):
        return srv.PREFETCH_MANY + 1

    async def features():
        return ["launched"]

    monkeypatch.setattr(srv, "_prefetch_files", files)
    monkeypatch.setattr(srv, "_features", features)
    assert await srv._many_prefetch("winsys", "0", real) is True
    assert await srv._many_prefetch("pc", "2", [{"product": "p"}]) is True  # a finding that names no hive
    for other in ({"system": "linux"}, {"system": "macos"}, {"system": "/x", "error": "unreadable"}, None):
        assert await srv._many_prefetch("pc", "2", [other]) is False


async def test_a_prefetch_count_that_fails_offers_nothing(monkeypatch):
    async def files(*_args):
        raise RuntimeError("no answer")

    async def features():
        return ["launched"]

    monkeypatch.setattr(srv, "_prefetch_files", files)
    monkeypatch.setattr(srv, "_features", features)
    assert await srv._many_prefetch("pc", "2", [{"product": "p"}]) is False


# -- cdexp 51107d05 (round r1224's ask): the two records of one logon --------------------------------------------------

LOGONS = [{"event_id": 4624, "account": "PC\\a", "record": 1, "linked_logon": "logon ID 0x2, record 2 (likely: the next)"},
          {"event_id": 4624, "account": "PC\\a", "record": 2, "linked_logon": "logon ID 0x1, record 1 (likely: the next)"},
          {"event_id": 4624, "account": "PC\\b", "record": 3, "linked_logon": None},
          {"event_id": 4634, "account": "PC\\a", "record": 4, "linked_logon": None}]


async def test_a_count_of_logons_says_which_rows_are_one_logon_twice(call, monkeypatch):
    from test_r1110 import _job
    _job(monkeypatch, LOGONS, "evtx", ["evtx"], summary={"linked_logons": 2, "notes": []})
    out = await call("cdexp_job_results", job_id="1-1", where={"event_id": 4624}, count_only=True)
    assert (out["matched"], out["linked_logon_rows"]) == (3, 2) and srv.LINKED_LOGONS_WHY in out["linked_logon_note"]
    out = await call("cdexp_job_results", job_id="1-1", distinct="account")
    assert out["linked_logon_rows"] == 2
    out = await call("cdexp_job_results", job_id="1-1", where={"record": 1})  # a filter that keeps one of the pair
    assert (out["matched"], out["linked_logon_rows"]) == (1, 1)
    out = await call("cdexp_job_results", job_id="1-1", where={"account": "PC\\b"}, count_only=True)
    assert out["matched"] == 1 and "linked_logon_rows" not in out
    out = await call("cdexp_job_results", job_id="1-1", count_only=True)  # the whole job: cdexp's own count
    assert (out["matched"], out["linked_logon_rows"]) == (4, 2)
    _job(monkeypatch, LOGONS, "evtx", ["evtx"], summary={"linked_logons": 0, "linked_logons_unmatched": 2, "notes": []})
    assert (await call("cdexp_job_results", job_id="1-1", count_only=True))["linked_logon_rows"] == 2
    _job(monkeypatch, LOGONS, "evtx", ["evtx"], summary={"linked_logons": 2, "linked_logons_unmatched": 1, "notes": []})
    assert (await call("cdexp_job_results", job_id="1-1", count_only=True))["linked_logon_rows"] == 3
    for given in (0, True, None, "2"):
        _job(monkeypatch, LOGONS, "evtx", ["evtx"], summary={"linked_logons": given, "notes": []})
        assert "linked_logon_rows" not in await call("cdexp_job_results", job_id="1-1", count_only=True)


async def test_a_page_without_linked_logon_names_the_rows_that_have_it(call, monkeypatch):
    from test_r1110 import _job
    _job(monkeypatch, LOGONS, "evtx", ["evtx"])
    page = await call("cdexp_job_results", job_id="1-1", columns=["record", "account"])
    assert page["substance_left_out"] == {"linked_logon": 2}
    assert srv.LINKED_LOGONS_WHY in page["substance_left_out_note"]
    page = await call("cdexp_job_results", job_id="1-1", columns=["record", "linked_logon"], max_cell_chars=16)
    assert "substance_left_out" not in page and page["rows"][0]["linked_logon"] == LOGONS[0]["linked_logon"]  # never cut
    assert "evtx-linked-logon" in srv.EVTX_IDS_NOTE


# -- round r1224, item 9: launched's joined paths, tested one by one ---------------------------------------------------

LAUNCHED = [{"program": "tool.exe", "paths": "C:\\Windows\\System32\\tool.exe | C:\\Users\\a\\tool.exe"},
            {"program": "calc.exe", "paths": "C:\\Windows\\System32\\calc.exe"}, {"program": "x.exe", "paths": None}]


async def test_items_leaves_out_single_paths_of_a_launched_row(call, monkeypatch):
    from test_r1110 import _job
    _job(monkeypatch, LAUNCHED, "launched", ["launched"])
    test = {"paths": {"not_any": ["\\windows\\"]}}
    out = await call("cdexp_job_results", job_id="1-1", columns=["program", "paths"], items=test)
    assert [r["paths"] for r in out["rows"]] == ["C:\\Users\\a\\tool.exe", None, None]
    assert out["items_left_out"] == {"paths": 2} and "where_joined_note" not in out
    out = await call("cdexp_job_results", job_id="1-1", columns=["program", "paths"], where=test)
    assert [r["program"] for r in out["rows"]] == []  # every path of a row together (a null cell passes no such test)
    assert out["where_joined_note"] == srv.JOINED_WHERE_NOTE.format(columns="paths")
    assert "whose only path matches" in out["where_joined_note"]
    out = await call("cdexp_job_results", job_id="1-1", where=test, count_only=True)
    assert out["matched"] == 0 and "where_joined_note" in out  # a count too
    out = await call("cdexp_job_results", job_id="1-1", where={"paths": {"not_any": ["zzz"], "exists": True},
                                                               "program": {"in": ["tool.exe", "calc.exe"]}})
    assert out["matched"] == 2 and "where_joined_note" in out
    _job(monkeypatch, LAUNCHED[:2], "launched", ["launched"])
    out = await call("cdexp_job_results", job_id="1-1", where={"paths": {"not_any": ["zzz"]}})
    assert out["matched"] == 2 and "where_joined_note" not in out  # it left no row out
    _job(monkeypatch, LAUNCHED, "execution", ["execution"])  # another kind's text is no list
    out = await call("cdexp_job_results", job_id="1-1", columns=["paths"], items=test)
    assert out["rows"][0]["paths"] == LAUNCHED[0]["paths"]
    assert "where_joined_note" not in await call("cdexp_job_results", job_id="1-1", where=test)


@pytest.mark.parametrize("test, noted", [
    ({"not_contains": "\\windows\\"}, True), ({"not_regex": "windows"}, True), ({"any": ["users"]}, False),
    ({"not": "x"}, False), ("users", False)])
def test_only_a_where_that_leaves_out_by_inner_text_is_noted(test, noted):
    where = srv._where_tests({"paths": test})
    assert bool(srv._joined_where("launched", where)) is noted
    assert srv._joined_where("launched", {"program": where["paths"]}) == {} == srv._joined_where("launched", None)


def test_clock_changes_help_says_a_logon_logged_twice_counts_once():
    text = srv.ANALYSIS_HELP["clock-changes"]
    assert "5d68b1ef" in text and "linked_logon" in text and "second record(s) of a logon" in text
    assert "logon ID alone" in srv.LINKED_LOGONS_WHY


# -- security review of 5c16ec8: a regex never runs in this process ----------------------------------------------------

@pytest.mark.parametrize("test", [{"regex": "a.*b"}, {"not_regex": "a.*b"}, {"regex": "x", "any": ["y"]}])
async def test_items_takes_no_regex(call, monkeypatch, test):
    from test_r1110 import _job
    _job(monkeypatch, LAUNCHED, "launched", ["launched"])
    with pytest.raises(Exception, match="items paths: regex and not_regex are not taken"):
        await call("cdexp_job_results", job_id="1-1", items={"program": {"any": ["a"]}, "paths": test})


def test_a_regex_with_no_verdict_is_an_error_not_a_match_here(monkeypatch):
    monkeypatch.setattr(srv, "_where_regex", lambda *_a: pytest.fail("compiled to match in this process"))
    test = srv.WhereTest(regex="a")
    with pytest.raises(srv.ToolError, match="no verdict"):
        srv._passes("abc", test)


# -- a path behind a link among several: each item says so, the note whole once ----------------------------------------

@pytest.mark.parametrize("tool", ["cdexp_read_files", "cdexp_hash_files", "cdexp_file_types"])
async def test_items_behind_a_link_say_so_once_whole(call, monkeypatch, tool):
    known, asked = {"/www": FOLDER, "/www/sites": LINK}, []

    async def get(*segments, params=None, **_kw):
        path = (params or {}).get("path")
        if segments[-1] == "entry" and path in known:
            asked.append(path)
            return known[path], {}
        if segments == ("info",):
            return {"features": []}, {}
        raise srv.CdexpApiError(404, "not_found", "no such path")

    async def post(*_segments, **_kw):
        raise srv.CdexpApiError(404, "not_found", "no such path")
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    paths = ["/www/sites/all/a", "/www/sites/all/b", "/www/sites/c", "/www/x/d", "/www/x/e"]
    given = {"items": [{"path": p} for p in paths]} if tool == "cdexp_file_types" else {"paths": paths}
    out = await call(tool, disk="d", volume="0", **given)
    said = [i["error"] for i in out["items"]]
    assert said[0].endswith(srv.PATH_LINK_NOTE.format(part="/www/sites")) and LINK["link"] not in json.dumps(out)
    assert all(s.endswith(srv.PATH_LINK_AGAIN) for s in said[1:3])  # b, and another folder behind the same link
    assert said[3] == said[4] and "link" not in said[3]
    assert asked.count("/www") == 3  # each folder looked up once: /www/sites/all, /www/sites and /www/x


async def test_an_items_other_errors_look_for_no_link(monkeypatch):
    asked = _tree(monkeypatch, {"/www": FOLDER, "/www/sites": LINK})
    links: dict = {}
    for exc, path in ((srv.CdexpApiError(404, "not_found", "x", {"unread": True}), "/www/sites/a"),
                      (srv.CdexpApiError(500, "failed", "x"), "/www/sites/a"),
                      (srv.CdexpApiError(404, "not_found", "x"), None)):
        assert await srv._item_error(exc, "d", "0", path, links) == srv._describe(exc)
    assert asked == [] and links == {}


# -- cdexp 04446e5b (round r1224's ask): lifecycles with under follow a file out of its folder ---------------------------

@pytest.mark.parametrize("seen, follows", [(["journal-under-follows"], True), ([], False), (None, False)])
def test_a_followed_journal_needs_no_second_run(monkeypatch, seen, follows):
    options = {"lifecycles": True, "under": "/Users/a", "lifecycle_reason": "FILE_DELETE"}
    monkeypatch.setattr(srv, "_job_options", {"1-1": options, "1-2": {"under": "/Users/a"}})
    monkeypatch.setattr(srv, "_runs", {"1-1": ("pc", "2", "journal", options)})
    monkeypatch.setattr(srv, "_features_seen", seen)
    out = srv._journal_under("journal", "1-1")
    assert out["under_note"] == (srv.JOURNAL_FOLLOWS_NOTE if follows else srv.JOURNAL_UNDER_NOTE)
    assert ("without_under_call" in out) is not follows
    assert out["lifecycle_reason_note"] == srv.LIFECYCLE_DELETE_NOTE  # the job's other notes stay
    assert srv._journal_under("journal", "1-2") == {}  # records: only those inside, as before


def test_recycled_with_its_folder_is_a_kind_of_its_own():
    counts = {"recycled": 3, "recycled with its folder": 2, "deleted": 1}
    out = srv._deleted_as_counts({"deleted_as": counts})
    assert out["deleted_as_counts"] == counts and "recycled with its folder" in out["deleted_as_note"]
    assert "journal-under-follows" in srv.ANALYSIS_HELP["journal"]


# -- round r1224, item 8: what each unrecovered piece begins with ------------------------------------------------------

def _pieces(monkeypatch, data: dict[int, bytes], fail_at: int | None = None):
    from test_r1112 import _cdexp_jobs
    _cdexp_jobs(monkeypatch, {
        "1-1": {"kind": "nonzero-map", "rows": [{"offset": 0, "length": 20000, "end": 20000, "first_bytes_type": "PDF"},
                                                {"offset": 40000, "length": 9000, "end": 49000}]},
        "1-2": {"kind": "fat-orphans", "rows": [{"data_offset": 100, "size": 9900}]}})
    monkeypatch.setattr(srv, "_not_recovered_kept", {})
    read: list = []

    async def chunks(disk, volume, offset, length):
        read.append((disk, volume, offset, length))
        if offset == fail_at:
            raise srv.CdexpApiError(500, "read_failed", "x")
        yield data[offset][:length]

    monkeypatch.setattr(srv, "_raw_chunks", chunks)
    return read


async def test_each_unrecovered_piece_says_what_it_begins_with(monkeypatch):
    from test_r1112 import MAP_JOB
    read = _pieces(monkeypatch, {10000: b"\xff\xd8\xff\xe0" + b"a" * 9000, 40000: b"\x00\xd8\x01" * 3000})
    out = await srv._not_recovered(MAP_JOB, {})
    runs = {r["offset"]: r for r in out["not_recovered"]["runs"]}
    assert runs[10000] == {"offset": 10000, "length": 10000, "begins_with": "JPEG image"}
    assert runs[40000]["begins_with"] == srv.filetypes.TYPES["unknown"]
    assert runs[0] == {"offset": 0, "length": 100, "first_bytes_type": "PDF"}  # cdexp's own: not read again
    assert sorted(read) == [("pc", "1", 10000, 4096), ("pc", "1", 40000, 4096)]
    assert await srv._not_recovered(MAP_JOB, {}) == out and len(read) == 2  # kept


async def test_a_piece_that_cannot_be_read_costs_no_comparison_and_is_tried_again(monkeypatch):
    from test_r1112 import MAP_JOB
    read = _pieces(monkeypatch, {10000: b"\xff\xd8\xff\xe0" + b"a" * 9000}, fail_at=40000)
    out = await srv._not_recovered(MAP_JOB, {})
    runs = {r["offset"]: r for r in out["not_recovered"]["runs"]}
    assert runs[10000]["begins_with"] == "JPEG image" and "begins_with" not in runs[40000]
    assert out["not_recovered"]["bytes"] == 100 + 10000 + 9000
    before = len(read)

    async def rows(*_a):
        raise AssertionError("compared again")

    monkeypatch.setattr(srv, "_rows_whole", rows)
    out = await srv._not_recovered(MAP_JOB, {})  # the comparison is kept; only the piece left is read again
    assert out["not_recovered"]["bytes"] == 19100 and [r[2] for r in read[before:]] == [40000]


async def test_typing_the_pieces_ends_with_its_time(monkeypatch):
    async def chunks(*_args):
        await srv.asyncio.sleep(30)
        yield b"x"

    monkeypatch.setattr(srv, "_raw_chunks", chunks)
    monkeypatch.setattr(srv, "PIECES_TYPED_SECONDS", 0.05)
    runs = [{"offset": 0, "length": 9}]
    began = srv.time.monotonic()
    await srv._type_pieces("d", "1", runs)
    assert "begins_with" not in runs[0]
    assert srv.time.monotonic() - began < 5


async def test_a_short_piece_is_typed_by_its_own_bytes_only(monkeypatch):
    asked: list = []

    async def chunks(_disk, _volume, _offset, length):
        asked.append(length)
        yield (b"plain words " * 9)[:length]

    monkeypatch.setattr(srv, "_raw_chunks", chunks)
    runs = [{"offset": 60000, "length": 100}]
    await srv._type_pieces("d", "1", runs)
    assert asked == [100] and runs[0]["begins_with"] == srv.filetypes.TYPES["text"]


# -- round r1224, item 9: a job of 0 rows over a path that is not there, or behind a link -----------------------------

def _entries(monkeypatch, entries: dict[str, object], options: dict, code: str = "not_found", named=(), headers=None):
    asked: list = []

    async def get(*segments, params=None):
        if segments[-1] == "find":
            if isinstance(named, Exception):
                raise named
            return [{"path": p} for p in named], headers or {}
        assert segments == ("disks", "d", "volumes", "1", "entry")
        asked.append(params["path"])
        if params["path"] in entries:
            return entries[params["path"]], {}
        raise srv.CdexpApiError(404, code, "no such path")

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_job_options", {"1-9": options})
    return asked


def _job9(kind="doc-meta"):
    return {"id": "1-9", "disk": "d", "volume": "1", "analysis": kind}


async def test_paths_behind_a_link_or_not_there_are_named(monkeypatch):
    _entries(monkeypatch, {"/srv": {"kind": "symlink", "link": "/data/srv"}, "/here": {"kind": "directory"}, "/etc": {},
                           "/lnk": {"kind": "symlink", "link": "real"}},
             {"path": ["/srv/www", "/here", "etc/none", "/lnk", "@12", "/"]})
    out = await srv._paths_missing(_job9())
    assert out["paths_not_read"] == [
        {"path": "/srv/www", "why": "link", "link": {"path": "/srv", "target": "/data/srv"}},
        {"path": "etc/none", "why": "not_found"},
        {"path": "/lnk", "why": "link", "link": {"path": "/lnk", "target": "real"}}]
    assert out["paths_not_read_note"] == srv.PATHS_MISSING_NOTE


@pytest.mark.parametrize("kind,options,named", [
    ("grep", {"under": "/no", "text": ["x"]}, True), ("yara", {"under": "/no"}, True), ("mail", {"path": "/no"}, True),
    ("unified-log", {"path": "/no"}, True), ("journal", {"under": "/no"}, False), ("mail-diff", {"path": ["/no"]}, False),
    ("grep", {"path": "/no"}, False), ("doc-meta", {}, False)])
async def test_only_kinds_that_read_a_live_path_are_checked(monkeypatch, kind, options, named):
    _entries(monkeypatch, {}, options)
    assert bool(await srv._paths_missing(_job9(kind))) is named


async def test_paths_not_known_to_be_absent_say_nothing_and_the_check_is_bounded(monkeypatch):
    _entries(monkeypatch, {}, {"path": ["/no"]}, code="not_indexed")
    assert await srv._paths_missing(_job9()) == {}
    _entries(monkeypatch, {}, {"path": [f"/n{i}" for i in range(50)]})
    assert len((await srv._paths_missing(_job9()))["paths_not_read"]) == srv.PATHS_CHECKED
    monkeypatch.setattr(srv, "_job_options", {})  # started elsewhere: its options are not known
    assert await srv._paths_missing(_job9()) == {}


async def test_a_path_in_another_letter_case_was_read_and_is_not_named(monkeypatch):
    for named, headers, says in ((["/Logs", "/x/logs"], None, False), (["/x/logs"], None, True),
                                 ([], {"X-Cdexp-Truncated": "1"}, False),
                                 (srv.CdexpApiError(500, "x", "x"), None, False)):
        _entries(monkeypatch, {}, {"path": ["/logs"]}, named=named, headers=headers)
        assert bool(await srv._paths_missing(_job9())) is says


async def test_a_real_folder_in_another_letter_case_is_not_named(call, indexed_ntfs):
    out = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="doc-meta", wait_seconds=60,
                     options={"path": ["/BIG"], "by_content": True})  # /big on this image: NTFS ignores case
    assert out["job"]["status"] == "done" and "paths_not_read" not in out


async def test_a_real_grep_under_a_missing_folder_leads_with_it(call, indexed_ntfs):
    disk, volume = indexed_ntfs, "0"
    out = await call("cdexp_run_analysis", disk=disk, volume=volume, kind="grep", wait_seconds=60,
                     options={"text": ["zzqq-nowhere"], "under": "/no-such-folder"})
    assert out["paths_not_read"] == [{"path": "/no-such-folder", "why": "not_found"}]
    assert "paths_not_read" not in out["job"]
    out = await call("cdexp_run_analysis", disk=disk, volume=volume, kind="grep", wait_seconds=60,
                     options={"text": ["zzqq-nowhere"], "max_size": 1024})
    assert "paths_not_read" not in out  # no path given: nothing to say


async def test_a_job_with_rows_is_not_asked_about_its_paths(call, indexed_ntfs, monkeypatch):
    async def missing(_job):
        return {"paths_not_read": ["asked"]}

    monkeypatch.setattr(srv, "_paths_missing", missing)
    for text, asked in ((["zzqq-nowhere"], True), (None, False)):
        options = {"text": text} if text else {"regex": ["."]}
        out = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="grep", wait_seconds=60,
                         options={**options, "under": "/big"})
        assert ("paths_not_read" in out) is asked


async def test_a_path_check_that_fails_never_costs_the_job(call, indexed_ntfs, monkeypatch):
    async def broken(_job):
        raise KeyError("offset")

    monkeypatch.setattr(srv, "_paths_missing", broken)
    out = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="grep", wait_seconds=60,
                     options={"text": ["zzqq-nowhere"], "under": "/big"})
    assert out["job"]["status"] == "done" and out["job"]["columns"] and "paths_not_read" not in out


# -- cdexp 88f2d4a5: records written late at a boot are no clock change ------------------------------------------------

STEP = {"from": "2012-07-05T21:08:00Z", "clock_moved_seconds": -91454, "explained_by": None}


@pytest.mark.parametrize("extra,late,cautioned", [
    ({}, None, True), ({"steps_written_late": 12}, 12, False), ({"steps_written_late": 0}, None, False),
    ({"steps_written_late": True}, None, True), ({"steps_written_late": "12"}, None, True)])
def test_unlogged_steps_are_cautioned_where_cdexp_cannot_tell_late_records(extra, late, cautioned):
    out = srv._clock_windows("clock-changes", {"inferred_windows": [STEP], **extra})
    assert out["unlogged_clock_steps"] == 1 and out.get("steps_written_late") == late
    assert out.get("unlogged_clock_steps_note") == (srv.UNLOGGED_STEPS_OLD if cautioned else None)
    assert set(out) <= set(srv.CLOCK_WINDOWS_TOP)


def test_no_step_no_caution():
    window = {"from": "2012-07-05T21:08:00Z", "until": None, "clock_moved_seconds": 60}
    out = srv._clock_windows("clock-changes", {"affected_windows": [window], "inferred_windows": []})
    assert "unlogged_clock_steps_note" not in out and "set right silently" not in srv.CLOCK_WINDOWS_NOTE
    assert "first boot a log holds" in srv.CLOCK_WINDOWS_NOTE


# -- round r1224, item 6: clock-changes check_times (cdexp 3b549474) ---------------------------------------------------

@pytest.mark.parametrize("given,sent", [
    ("2012-07-12T19:03:33Z", ["2012-07-12T19:03:33Z"]), (["2012-07-12T19:03:33", "2012-07-12"], None),
    ([], None), (["yesterday"], "x"), ([5], "x"), (["2012-07-12T19:03:33Z"] * 51, "x"), ({"a": 1}, "x"),
    (["2012-07-12T19:03:33Z"] * 50, None)])
def test_check_times_are_checked_before_the_job(given, sent):
    options = {"check_times": given}
    if sent == "x":
        with pytest.raises(srv.ToolError, match="1 to 50 ISO 8601 times"):
            srv._check_r1203_options("clock-changes", options)
    else:
        srv._check_r1203_options("clock-changes", options)
        assert options["check_times"] == (sent or given)


async def test_check_times_needs_its_feature(call, monkeypatch):
    real = srv._declared

    async def declared(feature):
        return False if feature == "clock-changes-check-times" else await real(feature)

    monkeypatch.setattr(srv, "_features", _no_check_times(srv._features))
    monkeypatch.setattr(srv, "_declared", declared)
    with pytest.raises(Exception, match="clock-changes-check-times"):
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="clock-changes",
                   options={"check_times": ["2012-07-12T19:03:33Z"]})


def _no_check_times(features):
    async def without():
        return [f for f in await features() if f != "clock-changes-check-times"]
    return without


ANSWER = {"time": "2012-07-12T19:03", "utc": "2012-07-12T19:03:00Z", "verdict": "corrected",
          "corrected": "2012-07-12T16:03:02Z", "note": "-10798 s (clock change, record 485)"}


def test_the_answers_are_read_strictly():
    odd = {**ANSWER, "verdict": "slow", "extra": "x"}
    out = srv._clock_windows("clock-changes", {"checked_times": [ANSWER, odd, {**ANSWER, "verdict": "do this"}, "x"]})
    assert list(out) == ["checked_times", "checked_times_note"]
    assert out["checked_times"][0] == ANSWER
    assert out["checked_times"][1] == {**ANSWER, "verdict": "slow", "corrected": None}  # corrected with its verdict only
    assert out["checked_times"][2]["verdict"] == "not_checked"
    assert out["checked_times"][3] == {"time": None, "utc": None, "verdict": "not_checked", "corrected": None, "note": None}
    assert srv._clock_windows("clock-changes", {"checked_times": []}) == {}
    assert srv._clock_windows("tasks", {"checked_times": [ANSWER]}) == {}


def test_the_answers_lead_the_verdicts_and_are_scrubbed(monkeypatch):
    monkeypatch.setattr(srv, "_scrub_all", lambda text: text.replace("secret", "[hidden]"))
    out = srv._clock_windows("clock-changes", {"checked_times": [{**ANSWER, "note": "secret"}], "verdicts": ["v"]})
    assert list(out)[:3] == ["checked_times", "checked_times_note", "clock_verdicts"]
    assert out["checked_times"][0]["note"] == "[hidden]"


def test_verdict_codes_are_cdexps_and_the_notes_point_at_it():
    from conftest import CDEXP_SRC
    ops = (CDEXP_SRC / "cdexp" / "ops.py").read_text(encoding="utf-8")
    if "def times_to_check" not in ops:
        pytest.skip("this cdexp has no check_times")
    win = (CDEXP_SRC / "cdexp" / "analyses" / "winruns.py").read_text(encoding="utf-8")
    for code in srv.CHECKED_VERDICTS:
        assert f'"{code}"' in ops + win, code
        assert code in srv.CHECKED_TIMES_NOTE
    assert "check_times" in srv.CLOCK_WINDOWS_NOTE and "check_times" in srv.CLOCK_JUMPS_NOTE
    assert "check_times" in srv.ANALYSIS_HELP["clock-changes"] and "check_times" in srv.COVERING_EXTRAS and "check_times" in srv.NOT_NARROWING


async def test_real_answers_lead_each_result_once(call, indexed_ntfs):
    if "clock-changes-check-times" not in await srv._features():
        pytest.skip("this cdexp has no check_times")
    out = await call("cdexp_run_analysis", disk=indexed_ntfs, volume="0", kind="clock-changes", wait_seconds=60,
                     options={"check_times": ["2012-07-12T19:03:33+02:00", "2012-07-12"]})
    assert [r["utc"][:19] for r in out["checked_times"]] == ["2012-07-12T17:03:33", "2012-07-12T00:00:00"]
    assert {r["verdict"] for r in out["checked_times"]} <= srv.CHECKED_VERDICTS and "checked_times" not in out["job"]
    page = await call("cdexp_job_results", job_id=out["job"]["id"])
    assert page["checked_times"] == out["checked_times"] and "checked_times" not in page["summary"]


# -- round r1224, item 9: decode a payload from a job's own row --------------------------------------------------------

import base64 as _b64
import json as _json

PAYLOAD = _b64.b64encode(b"system('id'); echo done?>>" * 20).decode()


def _payload_job(monkeypatch, rows: list, endless: bool = False):
    async def job_in(_job_id):
        return "7"

    async def get(*segments, params=None):
        if segments != ("jobs", "7", "result"):
            raise srv.CdexpApiError(404, "not_found", "x")
        at = int(params["offset"])
        return {"rows": rows[at:at + 2] or (rows[:1] if endless else []), "total": len(rows)}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


async def test_a_payload_is_decoded_from_the_row_itself(call, monkeypatch):
    line = f'GET /a.php?cmd={PAYLOAD}&x=1 HTTP/1.1'
    _payload_job(monkeypatch, [{"message": "other"}, {"message": None}, {"message": line}, {"message": line}, "odd"])
    out = await call("cdexp_decode_text", job_id="1-7", column="message", piece=PAYLOAD[40:60], as_="base64")
    assert out["data"] == "system('id'); echo done?>>" * 20 and out["_untrusted"]
    assert out["encoded"] == {"characters": len(PAYLOAD), "starts": PAYLOAD[:40], "ends": PAYLOAD[-20:],
                              "after": "&x=1 HTTP/1.", "rows": 2}
    assert out["encoded_note"] == srv.ENCODED_NOTE and "rows_read" not in out


@pytest.mark.parametrize("as_,raw", [("base64", b"\xfb\xef\xbe\xff\xff hello world, this is it!"),
                                     ("base64url", b"\xfb\xef\xbe\xff\xff hello world, this is it!"), ("hex", b"hello world")])
async def test_one_payload_in_different_wrappers_is_one_payload(call, monkeypatch, as_, raw):
    """Round r1225 (3 of 3 runs): two requests held one payload, and the piece was refused as naming two."""
    payload = {"base64": _b64.b64encode(raw), "base64url": _b64.urlsafe_b64encode(raw), "hex": raw.hex().encode()}[as_].decode()
    quoted = payload
    for char, code in (("+", "%2B"), ("/", "%2f"), ("-", "%2D"), ("_", "%5f"), ("=", "%3D")):
        quoted = quoted.replace(char, code)
    _payload_job(monkeypatch, [{"m": f"a=eval%28base64_decode%28{quoted}%29%29&b=1"}, {"m": f"exec('{payload}') now"}])
    out = await call("cdexp_decode_text", job_id="1-7", column="m", piece=payload[8:18], as_=as_, encoding="hex")
    assert out["data"] == raw.hex() and out["encoded"]["rows"] == 2
    assert out["encoded"]["starts"] == quoted[:40] and out["encoded"]["after"] == "%29%29&b=1"  # as the first row has it
    # a piece that runs into the wrapper names no payload
    with pytest.raises(Exception, match="from inside the payload"):
        await call("cdexp_decode_text", job_id="1-7", column="m", piece="28" + quoted[:12], as_=as_)


async def test_lenient_takes_a_payload_over_a_full_stop(call, monkeypatch):
    whole = " ".join(f"word{n}" for n in range(30))
    payload = _b64.b64encode(whole.encode()).decode()
    split = payload[:44] + "." + payload[44:]
    _payload_job(monkeypatch, [{"m": f"x%28{split}%29"}])
    out = await call("cdexp_decode_text", job_id="1-7", column="m", piece=payload[8:30], as_="base64", lenient=True)
    assert out["data"] == whole and out["skipped"] == 1 and out["encoded"]["characters"] == len(split)
    out = await call("cdexp_decode_text", job_id="1-7", column="m", piece=payload[8:30], as_="base64")
    assert out["data"] == whole[:33] and out["encoded"]["after"] == split[44:56]  # what follows shows that it goes on
    assert "lenient" in out["encoded_note"]


async def test_two_payloads_in_one_cell_are_two(call, monkeypatch):
    _payload_job(monkeypatch, [{"m": "a=AAAABBBBCCCC&b=AAAABBBBDDDD"}])
    with pytest.raises(Exception, match="2 different payloads"):
        await call("cdexp_decode_text", job_id="1-7", column="m", piece="AAAABBBB", as_="base64")
    out = await call("cdexp_decode_text", job_id="1-7", column="m", piece="BBBBDDDD", as_="base64")
    assert out["encoded"]["characters"] == 12 and "rows" not in out["encoded"]
    _payload_job(monkeypatch, [{"m": "a%20b%21 one"}, {"m": "a%20b%21 two"}])  # url decodes the cell: the cells differ
    with pytest.raises(Exception, match="2 different cells"):
        await call("cdexp_decode_text", job_id="1-7", column="m", piece="a%20b%21", as_="url")


async def test_percent_encoded_padding_and_json_keys_are_read(call, monkeypatch):
    raw = _b64.b64encode(b"\xfb\xef\xbe hello world, this is it!").decode()
    assert "+" in raw and raw.endswith("=")
    quoted = raw.replace("+", "%2B").replace("=", "%3D")
    _payload_job(monkeypatch, [{"data": _json.dumps({"q": f"a={quoted} b"})}])
    out = await call("cdexp_decode_text", job_id="1-7", column="data.q", piece=quoted[12:24], as_="base64", encoding="hex")
    assert out["data"].startswith("fbefbe") and out["decoded_bytes"] == 28
    _payload_job(monkeypatch, [{"m": "x=68656c6c6f20776f726c64;"}, {"m": "a%20b%21 whole"}])
    assert (await call("cdexp_decode_text", job_id="1-7", column="m", piece="6c6c6f20", as_="hex"))["data"] == "hello world"
    out = await call("cdexp_decode_text", job_id="1-7", column="m", piece="%20b%21 w", as_="url")
    assert out["data"] == "a b! whole" and "encoded" not in out


@pytest.mark.parametrize("rows,piece,as_,words", [
    ([{"m": "AAAABBBBCCCC"}, {"m": "AAAABBBBDDDD"}], "AAAABBBB", "base64", "different payloads"),
    ([{"m": "AAAABBBBCCCC"}], "aaaabbbb", "base64", "no cell of 'm'"),
    ([{"m": "say AAAA BBBB now"}], "AAAA BBBB", "base64", "does not use"), ([{"n": "AAAABBBB"}], "AAAABBBB", "hex", "no cell")])
async def test_a_piece_that_does_not_name_one_payload_is_refused(call, monkeypatch, rows, piece, as_, words):
    _payload_job(monkeypatch, rows)
    with pytest.raises(Exception, match=words):
        await call("cdexp_decode_text", job_id="1-7", column="m", piece=piece, as_=as_)


@pytest.mark.parametrize("given", [
    {}, {"text": "aGk=", "job_id": "1-7", "column": "m", "piece": "AAAABBBB"}, {"job_id": "1-7", "column": "m"},
    {"piece": "AAAABBBB"}, {"text": "aGk=", "column": "m"}])
async def test_text_or_the_whole_place_is_given(call, given):
    with pytest.raises(Exception, match="either text, or job_id"):
        await call("cdexp_decode_text", as_="base64", **given)


async def test_rows_left_unread_are_said(call, monkeypatch):
    _payload_job(monkeypatch, [{"m": "aGVsbG8gd29ybGQ="}], endless=True)
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 5)
    out = await call("cdexp_decode_text", job_id="1-7", column="m", piece="aGVsbG8g", as_="base64")
    assert out["data"] == "hello world" and out["rows_read"] == 5 and "first 5 rows" in out["rows_read_note"]
    with pytest.raises(Exception, match="not all of the job"):
        await call("cdexp_decode_text", job_id="1-7", column="m", piece="zzzzzzzz", as_="base64")


@pytest.mark.parametrize("rows,column", [
    ([{"m": "x=aGVsbG8gd29ybGQ= y"}], "m"), ([{"d": '{"k": "aGVsbG8gd29ybGQ="}'}], "d.k"),
    ([{"d": '{"k": "aGVs\\u0062G8gd29ybGQ="}'}], "d.k")])
async def test_hidden_text_reads_as_not_there(call, monkeypatch, rows, column):
    """Automated security review of a8e45e5: a piece of hidden text gets the same answer as a wrong guess."""
    seen = []

    def scrub(text, column=None):
        seen.append(column)
        return text.replace("aGVsbG8gd29ybGQ=", "[hidden]")

    _payload_job(monkeypatch, rows)
    monkeypatch.setattr(srv, "_cell_scrubber", lambda cells=True: scrub)
    said = []
    for piece in ("aGVsbG8g", "zzzzzzzz"):
        with pytest.raises(Exception, match="holds this piece") as wrong:
            await call("cdexp_decode_text", job_id="1-7", column=column, piece=piece, as_="base64")
        said.append(str(wrong.value))
    assert said[0] == said[1] and set(seen) == {column[0]}  # each string scrubbed by its own column's rule


async def test_a_number_cell_holds_no_payload(call, monkeypatch):
    _payload_job(monkeypatch, [{"m": 1234567890}])
    with pytest.raises(Exception, match="no cell of 'm'"):
        await call("cdexp_decode_text", job_id="1-7", column="m", piece="12345678", as_="hex")


# -- cdexp bbe12266: what a clock correction could not judge -----------------------------------------------------------

def test_clock_doubts_lead_a_corrected_job(monkeypatch):
    monkeypatch.setattr(srv, "_scrub_all", lambda text: text.replace("secret", "[hidden]"))
    notes = ["2 rows", "clock: Security.evtx is not there secret", "a clock: inside", 5]
    out = srv._clock_windows("evtx", {"notes": notes})
    assert out == {"clock_doubts": ["Security.evtx is not there [hidden]"], "clock_doubts_note": srv.CLOCK_DOUBTS_NOTE}
    out = srv._clock_windows("timeline", {"notes": ["clock: " + "x" * 900] * 12})
    assert len(out["clock_doubts"]) == srv.CLOCK_DOUBTS_SHOWN and out["clock_doubts_left_out"] == 2
    assert len(out["clock_doubts"][0]) == srv.CLOCK_VERDICT_CHARS and set(out) <= set(srv.CLOCK_WINDOWS_TOP)
    assert srv._clock_windows("evtx", {"notes": ["2 rows"]}) == srv._clock_windows("evtx", {}) == {}


# -- cdexp 71985680: an inner image's clock against its host's ---------------------------------------------------------

def test_the_guest_clock_leads_with_what_it_stands_for(monkeypatch):
    monkeypatch.setattr(srv, "_scrub_all", lambda text: text.replace("secret", "[hidden]"))
    raw = {"offset_seconds": -3, "guest_shutdown": "2012-07-12T16:11:45Z", "host_modified": "2012-07-12T16:11:48Z",
           "host_file": "/secret.vmdk", "from": "2012-07-12T16:03:33Z", "until": "2012-07-12T16:11:45Z",
           "not_offered": None}
    out = srv._clock_windows("clock-changes", {"guest_clock": {**raw, "other": "x"}, "verdicts": ["v"]})
    assert out["guest_clock"] == {**raw, "host_file": "/[hidden].vmdk"} and out["guest_clock_note"] == srv.GUEST_CLOCK_NOTE
    assert list(out)[:3] == ["guest_clock", "guest_clock_note", "clock_verdicts"]
    none = srv._clock_windows("clock-changes", {"guest_clock": {**raw, "from": None, "until": None, "not_offered": "a crash"}})
    assert none["guest_clock"]["not_offered"] == "a crash" and none["guest_clock"]["from"] is None
    for odd in (None, "x", {}, {**raw, "offset_seconds": True}, {**raw, "offset_seconds": "3"}):
        assert srv._clock_windows("clock-changes", {"guest_clock": odd}) == {}


# -- round r1224, item 5: whose deletions fill a time range ------------------------------------------------------------

def _deleted(n, uids=(33, 107), dirs=("/a", "/b"), hour=3):
    return [{"deleted": f"2016-04-0{hour}T00:{i:02d}:00Z", "uid": uids[i % len(uids)],
             "parent_dir": dirs[i % len(dirs)]} for i in range(n)]


async def test_a_window_of_deletions_offers_its_counts(call, monkeypatch):
    from test_round26 import _job as job26
    from test_round27 import FsVolume
    keys = ["deleted", "uid", "parent_dir"]
    job26(monkeypatch, _deleted(30) + _deleted(30, uids=(1,), hour=9), "ext-deleted", keys, FsVolume("ext4"))
    where = {"deleted": {"lt": "2016-04-05T00:00:00Z"}}
    out = await call("cdexp_job_results", job_id="1-1", where=where, limit=5, columns=["deleted"])
    assert [c["arguments"] for c in out["window_counts"]] == [
        {"job_id": "1-1", "where": where, "distinct": "uid"}, {"job_id": "1-1", "where": where, "distinct": "parent_dir"}]
    assert out["window_counts_note"] == srv.WINDOW_COUNTS_NOTE
    counted = await call("cdexp_job_results", **out["window_counts"][0]["arguments"])
    assert {v["value"]: v["count"] for v in counted["distinct"]["values"]} == {33: 15, 107: 15}
    assert "window_counts" not in await call("cdexp_job_results", job_id="1-1", where=where, limit=5, offset=5)
    assert "window_counts" not in await call("cdexp_job_results", job_id="1-1", where={"uid": {"eq": 33}}, limit=5)


@pytest.mark.parametrize("asked,matched,rows,rows_from,columns", [
    ({"where": {"deleted": "x"}}, 20, _deleted(4), 0, ["uid", "parent_dir"]), ({"where": {"deleted": "x"}}, 19, _deleted(4), 0, []),
    ({"where": {"deleted": "x"}}, None, _deleted(4), 0, []), ({"where": None}, 50, _deleted(4), 0, []),
    ({"where": {"kind": "file"}}, 50, _deleted(4), 0, []),
    ({"where": {"deleted": "x", "uid": 5}}, 50, _deleted(4), 7, ["parent_dir"]),
    ({"where": {"deleted": "x"}}, 50, _deleted(4, uids=(1,)), 0, ["parent_dir"]),
    ({"where": {"deleted": "x"}}, 50, _deleted(4, uids=(1,), dirs=("/a",)), 0, [])])
def test_window_counts_only_where_they_would_say_something(asked, matched, rows, rows_from, columns):
    out = srv._window_counts("1-1", asked, matched, rows, rows_from)
    assert [c["arguments"]["distinct"] for c in out.get("window_counts", [])] == columns
    assert all(c["arguments"].get("rows_from", 0) == rows_from for c in out.get("window_counts", []))


# -- round r1224, friction (USB r1): the writer's own offsets come before the raw ones -----------------------------------

EXFAT_ENTRY = {"path": "/a", "utc_offsets": {"mtime": 240}, "size": 1, "writer_utc_offsets": {"mtime": {"offset": -240}},
               "writer_offsets": {"mtime": {"offset": -240, "basis": "b"}}, "writers": "mtime by macOS"}
WRITER_ORDER = ["path", "writer_offsets", "writers", "utc_offsets", "size", "writer_utc_offsets"]


def test_a_whole_entry_gives_the_writers_offsets_first():
    out = srv._shape(EXFAT_ENTRY, True, None)
    assert out == EXFAT_ENTRY and list(out) == WRITER_ORDER
    older = {k: v for k, v in EXFAT_ENTRY.items() if not k.startswith("writer")}
    assert list(srv._writer_first(older)) == list(older) and srv._writer_first(older) == older
    root = {"path": "/", "writers": "x", "size": 1}
    assert srv._writer_first(root) == root


async def test_stat_gives_the_writers_offsets_first(call, monkeypatch):
    async def get(*parts, params=None, **kw):
        return dict(EXFAT_ENTRY), {}

    async def nothing(*a, **k):
        return {}
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_stat_gaps", nothing)
    monkeypatch.setattr(srv, "_exfat_unchecked", nothing)
    monkeypatch.setattr(srv, "_udf_folder_pointer", nothing)
    out = await srv.cdexp_stat("d", "0", "/a")
    assert out["entry"] == EXFAT_ENTRY and list(out["entry"]) == WRITER_ORDER


def test_the_offset_texts_name_the_writers_own():
    assert "writer_offsets" in srv.MAC_OFFSET_NOTE and "writers" in srv.MAC_OFFSET_NOTE
    hints = typing.get_type_hints(srv.cdexp_find, include_extras=True)
    assert "writer_offsets" in hints["utc_offset"].__metadata__[0].description


# -- text-logs address (cdexp 587a3326, feature text-logs-address; round r1224's Linux r2 item 9) -------------------------

def test_address_is_checked_as_cdexp_checks_it():
    assert srv.R1203_OPTIONS[("text-logs", "address")] == ("text-logs-address", "587a3326")
    assert "address" in srv.ANALYSIS_OPTIONS["text-logs"] and "address" not in srv.NOT_NARROWING
    for good in ("10.0.0.5", " 2001:db8::1 ", "host.example", "a" * 255):
        srv._check_r1203_options("text-logs", {"address": good, "collapse": False, "group": False})
    srv._check_r1203_options("text-logs", {"address": "", "group": True})  # cdexp reads "" as none
    for bad in (" ", "a b", "10.0.0.5\n10.0.0.6", "a" * 256, 5, True, ["10.0.0.5"]):
        with pytest.raises(srv.ToolError, match="one IP address or host name"):
            srv._check_r1203_options("text-logs", {"address": bad})
    for fold in ("collapse", "group"):
        with pytest.raises(srv.ToolError, match="not with collapse or group"):
            srv._check_r1203_options("text-logs", {"address": "10.0.0.5", fold: True})
    text = srv.ANALYSIS_HELP["text-logs"]
    assert "never add their counts together" in text and "login-record" in text


async def test_an_address_job_offers_no_folding(call, monkeypatch):
    from test_r1110 import _job
    _job(monkeypatch, _block_rows(5), "text-logs", ["text-logs", "text-logs-collapse", "text-logs-group"])
    srv._remember_run("1-1", "pc", "2", "text-logs", {"address": "10.0.0.5"})
    assert "group_call" not in await call("cdexp_job_results", job_id="1-1")
    srv._remember_run("1-1", "pc", "2", "text-logs", {})
    assert "group_call" in await call("cdexp_job_results", job_id="1-1")


@pytest.mark.parametrize("features,failed,given", [(["text-logs-address"], [{"user": "root", "attempts": 3}], True),
                                                   ([], [{"user": "root", "attempts": 3}], False),
                                                   (["text-logs-address"], [], False)])
async def test_a_logins_job_with_failures_names_text_logs_address(monkeypatch, features, failed, given):
    from test_round25 import _done
    from test_round26 import _job as job26
    job26(monkeypatch, [{"event": "failed login"}], "logins", ["logins", *features],
          summary={"notes": [], "failed_logins": failed})
    out = await srv._finished(_done("logins"))
    assert (out.get("address_note") == srv.ADDRESS_NOTE) is given and ("address_note" in out) is given


async def test_address_reaches_cdexp(call, indexed_ntfs):
    features = await srv._features() or []
    args = {"disk": indexed_ntfs, "volume": "0", "kind": "text-logs", "wait_seconds": 60,
            "options": {"address": "::ffff:10.0.0.5"}}
    if "text-logs-address" not in features:
        with pytest.raises(ToolFailed, match="text-logs-address"):
            await call("cdexp_run_analysis", **args)
        return
    out = await call("cdexp_run_analysis", **args)
    page = await call("cdexp_job_results", job_id=out["job"]["id"])
    assert page["total"] == 0 and page["summary"]["address"]["address"] == "10.0.0.5"  # cdexp's own usual form


# -- cdexp c79320b4: a program's uninstall_command and display_icon give way before a program does -----------------------

def _programs(n, commands=True):
    return [{"name": f"Program {i}", "version": "1.0", "publisher": "P" * 40, "written": None, "wow64": False,
             "key": "Microsoft\\Windows\\CurrentVersion\\Uninstall\\" + "k" * 30,
             **({"uninstall_command": "C:\\" + "u" * 200, "display_icon": "C:\\" + "i" * 100} if commands else {})}
            for i in range(n)]


async def _system(call, monkeypatch, programs):
    real = srv.client.get

    async def get(*parts, params=None, **kw):
        if parts[-1:] == ("system",):
            return {"found": [{"location": "system", "product": "X", "programs": programs}]}, {}
        return await real(*parts, params=params, **kw)
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_system", disk="fat", volume="0")
    return out, out["found"][0]


async def test_a_long_programs_list_loses_its_commands_first(call, monkeypatch):
    out, finding = await _system(call, monkeypatch, _programs(70))
    assert len(finding["programs"]) == 70 and "programs_total" not in finding
    assert not any(k in p for p in finding["programs"] for k in srv.PROGRAM_COMMANDS)
    assert out["program_commands_note"] == srv.PROGRAM_COMMANDS_NOTE


async def test_a_short_programs_list_keeps_its_commands(call, monkeypatch):
    out, finding = await _system(call, monkeypatch, _programs(5))
    assert all(p["uninstall_command"] and p["display_icon"] for p in finding["programs"])
    assert "program_commands_note" not in out


def test_lighter_programs_notes_only_what_it_left_out():
    data = {"found": [{"programs": _programs(3, commands=False) + ["x"]}, "x", {"programs": None}]}
    srv._lighter_programs(data, 10)  # an older cdexp gives neither field
    assert "program_commands_note" not in data
    none = {"found": [{"programs": [{"name": "a", "uninstall_command": None, "display_icon": None}]}]}
    srv._lighter_programs(none, 10)
    assert "program_commands_note" not in none and none["found"][0]["programs"] == [{"name": "a"}]
    icon = {"found": [{"programs": [{"name": "a", "uninstall_command": None, "display_icon": "i"}]}]}
    srv._lighter_programs(icon, 10)
    assert icon["program_commands_note"] == srv.PROGRAM_COMMANDS_NOTE
    first = {"found": [{"programs": [{"name": "a", "uninstall_command": "u"}, {"name": "b"}]}]}
    srv._lighter_programs(first, 10)
    assert "program_commands_note" in first


async def test_the_commands_give_way_after_the_offers_too(call, monkeypatch):
    programs = _programs(60)
    while srv._size({"found": [{"programs": programs}]}) > srv.PAGE_BUDGET - 6000:
        programs.pop()

    async def shadows(disk, volume):
        return {"compare_with": ["x" * 6500]}
    monkeypatch.setattr(srv, "_system_shadows", shadows)
    out, finding = await _system(call, monkeypatch, programs)
    assert len(finding["programs"]) == len(programs) and "programs_total" not in finding
    assert "program_commands_note" in out and "uninstall_command" not in finding["programs"][0]


def test_launcheds_help_says_an_uninstallers_folder_is_an_inference():
    assert "uninstall_match calls an inference" in srv.ANALYSIS_HELP["launched"]


# -- browser-history url_accounts (cdexp c53a3361, feature browser-url-accounts; round r1224's XP asks) -------------------

def _accounts(n):
    return [{"account": f"person{i}@example.org", "parameter": "login", "host": "h" * 900 if i == 0 else "mail.example.org",
             "rows": n - i, "first": None, "last": None} for i in range(n)]


@pytest.mark.parametrize("n", [3, 1000])
async def test_url_accounts_are_cut_on_the_first_page_and_counted_on_all(call, monkeypatch, n):
    from test_r1104 import _generation, _job
    rows = [{"url": f"https://example.org/{i}", "url_accounts": "login=a | user=b" if i == 0 else None} for i in range(5)]
    _job(monkeypatch, rows, "browser-history", ["browser-url-accounts"],
         summary={"notes": ["n"], "url_accounts": _accounts(n)})
    _generation(monkeypatch)
    first = await call("cdexp_job_results", job_id="1-1", limit=2)
    shown = first["summary"]["url_accounts"]
    assert len(shown) == min(n, 20) and first["url_accounts_named"] == n and first["summary"]["notes"] == ["n"]
    assert first["url_accounts_note"] == srv.URL_ACCOUNTS_NOTE and len(shown[0]["host"]) <= srv.UNREAD_KEY_CHARS
    assert shown[1] == _accounts(n)[1]
    later = await call("cdexp_job_results", job_id="1-1", offset=2)
    assert "url_accounts" not in later["summary"] and later["url_accounts_named"] == n
    asked = await call("cdexp_job_results", job_id="1-1", columns=["url"], max_cell_chars=16)
    assert "url_accounts" in str(asked["substance_left_out"])
    whole = await call("cdexp_job_results", job_id="1-1", **srv.URL_ACCOUNTS_COLUMN)  # the call the note gives
    assert [v["value"] for v in whole["distinct"]["values"]] == ["login=a | user=b"]
    items = await call("cdexp_job_results", job_id="1-1", items={"url_accounts": {"prefix": "user="}})
    assert items["rows"][0]["url_accounts"] == "user=b"


async def test_the_status_leads_with_the_accounts_urls_name_and_flags_a_count_only(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job as job26
    summary = {"notes": [], "url_accounts": _accounts(4)}
    job26(monkeypatch, [{"url": "x"}], "browser-history", ["browser-history"], summary=summary)
    out = await srv._finished(_done("browser-history"))
    assert out["url_accounts_named"] == 4 and list(out).index("url_accounts_named") < list(out).index("id")
    assert {"url_accounts_named", "url_accounts_note"} <= set(srv.ROW_COUNTS_TOP)
    assert srv._summary_flags("browser-history", summary) == [{"flag": "url_accounts", "count": 4}]
    assert srv.FLAG_NOTES["url_accounts"] == srv.URL_ACCOUNTS_NOTE and "not proof" in srv.URL_ACCOUNTS_NOTE
    for analysis, other in (("mail", summary), ("browser-history", {"url_accounts": []}),
                            ("browser-history", {"url_accounts": 3}), ("browser-history", None)):
        assert srv._url_accounts_named(analysis, other) == {}


def test_url_accounts_cells_are_never_cut():
    assert "url_accounts" in srv.CELL_NOTE_NAMES
    assert "not proof of a sign-in" in srv.ANALYSIS_HELP["browser-history"]


def test_the_url_accounts_column_is_cdexps():
    import conftest
    if "browser-url-accounts" not in (conftest.CDEXP_SRC / "cdexp/gui/server.py").read_text(encoding="utf-8"):
        pytest.skip("a cdexp before c53a3361")
    text = "".join(p.read_text(encoding="utf-8") for p in (conftest.CDEXP_SRC / "cdexp").rglob("*.py"))
    assert 'summary["url_accounts"]' in text and '"account": got[0]' in text


# -- round r1224, item 9: a text-logs page of repeats offers the job's distinct messages, with no new run ---------------

async def test_repeated_messages_offer_the_jobs_distinct_messages(call, monkeypatch):
    from test_r1110 import _job
    rows = [{**r, "time": f"2024-01-01T00:00:{i:02d}Z"} for i, r in enumerate(_block_rows(6))]
    _job(monkeypatch, rows, "text-logs", ["text-logs"])  # any job, started elsewhere too: no run is remembered
    where = {"program": "sshd"}
    out = await call("cdexp_job_results", job_id="1-1", where=where, columns=["time"])
    assert out["messages_call"] == {"tool": "cdexp_job_results", "arguments": {
        "job_id": "1-1", "where": where, "distinct": "message", "numbers_alike": True}}
    assert out["messages_note"] == srv.MESSAGES_NOTE.format(n=20)  # a block's four lines, alike but for their ports (r1225)
    read = await call("cdexp_job_results", **out["messages_call"]["arguments"])
    top = read["distinct"]["values"][0]
    assert top["count"] == 6 and top["first_time"] == rows[0]["time"] and top["last_time"] == rows[20]["time"]
    assert top["different_texts"] == 6 and "#" in top["value"]  # six ports, said
    assert len(read["distinct"]["values"]) == 4
    whole = await call("cdexp_job_results", job_id="1-1")
    assert whole["messages_call"]["arguments"] == {"job_id": "1-1", "distinct": "message", "numbers_alike": True}
    assert "messages_call" not in await call("cdexp_job_results", job_id="1-1", limit=12)  # 3 blocks: 8 repeats
    _job(monkeypatch, rows, "logins", ["logins"])
    assert "messages_call" not in await call("cdexp_job_results", job_id="1-1")


def test_messages_that_are_no_text_are_no_repeats():
    assert srv._messages_call("1-1", {}, [{"message": None}, {"message": ""}, {"message": ["a"]}, "x"] * 20) == {}


async def test_messages_call_comes_before_the_rows_of_a_page_stopped_at_the_budget(call, monkeypatch):
    from test_r1110 import _job
    _job(monkeypatch, [{"message": "m" * 900, "file": f"/{i}"} for i in range(200)], "text-logs", ["text-logs"])
    keys = list(await call("cdexp_job_results", job_id="1-1", limit=200))
    assert keys.index("messages_call") < keys.index("rows") and keys.index("messages_note") < keys.index("rows")


def test_text_logs_help_names_the_nicks_as_likely():
    assert "nicks_in_logs" in srv.ANALYSIS_HELP["text-logs"] and "likely ones, not proof" in srv.ANALYSIS_HELP["text-logs"]


# -- ext-deleted deleted_again (cdexp bf2b83fb, feature ext-deleted-again; round r1224's Linux ask) -----------------------

def _again(n, files=8):
    return {"notes": ["n"], "deleted_again_paths": n, "deleted_again": [
        {"path": "/etc/" + ("x" * 900 if i == 0 else f"f{i}"), "files": files, "uids": [0], "listed": [
            {"inode": j, "created": None, "deleted": None, "data": False} for j in range(files)]} for i in range(n)]}


@pytest.mark.parametrize("n", [3, 200])
async def test_deleted_again_is_cut_on_the_first_page_and_counted_on_all(call, monkeypatch, n):
    from test_r1104 import _generation, _job
    _job(monkeypatch, _deleted(5), "ext-deleted", ["ext-deleted"], summary=_again(n))
    _generation(monkeypatch)
    first = await call("cdexp_job_results", job_id="1-1", limit=2)
    shown = first["summary"]["deleted_again"]
    assert len(shown) == min(n, 20) and first["deleted_again_paths"] == n and first["summary"]["notes"] == ["n"]
    assert [f["inode"] for f in shown[1]["listed"]] == [3, 4, 5, 6, 7] and shown[1]["files"] == 8  # the newest
    assert len(shown[0]["path"]) <= srv.UNREAD_KEY_CHARS and shown[1]["path"] == "/etc/f1"
    assert first["deleted_again_note"] == srv.DELETED_AGAIN_NOTE
    later = await call("cdexp_job_results", job_id="1-1", offset=2)
    assert "deleted_again" not in later["summary"] and later["deleted_again_paths"] == n


async def test_the_status_leads_with_the_paths_deleted_again(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job as job26
    from test_round27 import FsVolume
    job26(monkeypatch, _deleted(3), "ext-deleted", ["ext-deleted"], FsVolume("ext4"), summary=_again(4))
    out = await srv._finished(_done("ext-deleted"))
    assert out["deleted_again_paths"] == 4 and list(out).index("deleted_again_paths") < list(out).index("id")
    assert {"deleted_again_paths", "deleted_again_note"} <= set(srv.ROW_COUNTS_TOP)
    assert srv._summary_flags("ext-deleted", _again(4)) == [{"flag": "deleted_again", "count": 4}]
    assert srv.FLAG_NOTES["deleted_again"] == srv.DELETED_AGAIN_NOTE and "usually replacements" in srv.DELETED_AGAIN_NOTE
    for analysis, summary in (("mail", _again(4)), ("ext-deleted", {"deleted_again_paths": 0}), ("ext-deleted", None),
                              ("ext-deleted", {"deleted_again_paths": True})):
        assert srv._deleted_again(analysis, summary) == {}


def test_deleted_again_cut_takes_odd_shapes_as_they_are():
    assert srv._deleted_again_cut({"a": 1}, 0) == {"a": 1}
    assert srv._deleted_again_cut({"deleted_again": ["x", {"path": "/p"}]}, 0) == {"deleted_again": ["x", {"path": "/p"}]}
    assert "earlier_files: false or name, only the rows given" in srv.ANALYSIS_HELP["ext-deleted"]


# -- round r1225, item 4: evtx's logon_type, in words, filtered by its number ------------------------------------------

LOGON_ROWS = [{"n": 1, "logon_type": "logon type 2, interactive (at the keyboard)"}, {"n": 2, "logon_type": "logon type 5, service"},
              {"n": 3, "logon_type": "logon type 0"}, {"n": 4, "logon_type": "logon type 12, cached remote interactive"},
              {"n": 5, "logon_type": None}]


@pytest.mark.parametrize("test,rows,read", [
    (2, [1], [2]), (1, [], [1]), ({"eq": "0"}, [3], [0]), ({"in": [2, "12"]}, [1, 4], [2, 12]),
    ({"not_in": ["Service", "5", "0"]}, [1, 4], [0, 5]), ({"in": ["logon type 5, service", 0]}, [2, 3], [0]),
    ({"in": ["logon type 5", 0]}, [3], [0]),                              # a text is still the whole cell
    ({"in": [2, 5], "not_in": [5]}, [1], [2, 5]),
    ({"eq": 2, "in": [2, 5]}, [1], [2, 5]), ({"not_in": [5], "regex": "interactive"}, [1, 4], [5]),
    ({"any": ["2"]}, [1, 4], None), ("service", [2], None), ({"eq": True}, [], None), ({"in": ["logon type 0"]}, [3], None)])
async def test_a_logon_types_number_is_read_as_the_type(call, monkeypatch, test, rows, read):
    from test_round26 import _job
    _job(monkeypatch, LOGON_ROWS, "evtx", [])
    page = await call("cdexp_job_results", job_id="1-1", where={"logon_type": test})
    assert [r["n"] for r in page["rows"]] == rows and page.get("logon_type_read_as") == read
    assert page.get("logon_type_read_as_note") == (srv.LOGON_TYPE_NOTE if read else None)


async def test_a_logon_type_number_beside_an_expression_is_refused(call, monkeypatch):
    from test_round26 import _job
    _job(monkeypatch, LOGON_ROWS, "evtx", [])
    with pytest.raises(Exception, match="write the type into regex"):
        await call("cdexp_job_results", job_id="1-1", where={"logon_type": {"eq": 2, "regex": "at the"}})


async def test_only_evtx_has_logon_types_read_so(call, monkeypatch):
    from test_round26 import _job
    _job(monkeypatch, LOGON_ROWS, "network", [])
    page = await call("cdexp_job_results", job_id="1-1", where={"logon_type": 2})
    assert page["matched"] == 0 and "logon_type_read_as" not in page


def test_cdexp_still_writes_logon_types_so():
    from conftest import CDEXP_SRC
    assert 'f"logon type {number}, {LOGON_TYPES[number]}"' in (CDEXP_SRC / "cdexp" / "evtx.py").read_text(encoding="utf-8")
    assert "not_in" in srv.LOGON_TYPE_NOTE and "takes the type's number" in srv.EVTX_LOGONS_SENTENCE


# -- round r1225, item 5: distinct with a text's numbers read as alike ------------------------------------------------

NUMBER_ROWS = [
    {"n": 0, "time": "2019-10-05T10:00:00Z", "message": "Failed password for root from 10.0.0.7 port 4101 ssh2"},
    {"n": 1, "time": "2019-10-05T10:00:05Z", "message": "Failed password for root from 10.0.0.9 port 4102 ssh2"},
    {"n": 2, "time": "2019-10-05T09:59:00Z", "message": "Failed password for root from 10.0.0.7 port 4101 ssh2"},
    {"n": 3, "time": "2019-10-05T10:01:00Z", "message": "Accepted password for mail2 port 9"},
    {"n": 4, "time": "2019-10-05T10:02:00Z", "message": "job 7 done"},
    {"n": 5, "time": "2019-10-05T10:03:00Z", "message": "job 7 done"},
    {"n": 6, "time": "2019-10-05T10:04:00Z", "message": None}]


async def test_distinct_reads_numbers_as_alike(call, monkeypatch):
    from test_round26 import _job
    _job(monkeypatch, NUMBER_ROWS, "text-logs", [])
    plain = await call("cdexp_job_results", job_id="1-1", distinct="message")  # first: a job's long note is given once
    assert plain["distinct"]["distinct_values"] == 5 and "numbers_alike_note" not in plain
    assert not any("different_texts" in v for v in plain["distinct"]["values"])
    out = await call("cdexp_job_results", job_id="1-1", distinct="message", numbers_alike=True)
    found = out["distinct"]
    assert found["distinct_values"] == 4 and found["values"] == [
        {"value": "Failed password for root from #.#.#.# port # ssh#", "count": 3, "first_offset": 0, "different_texts": 2,
         "first_time": "2019-10-05T09:59:00Z", "last_time": "2019-10-05T10:01:00Z".replace("10:01:00", "10:00:05")},
        {"value": "job 7 done", "count": 2, "first_offset": 4,        # one text: as written, no number hidden
         "first_time": "2019-10-05T10:02:00Z", "last_time": "2019-10-05T10:03:00Z"},
        {"value": "Accepted password for mail2 port 9", "count": 1, "first_offset": 3,
         "first_time": "2019-10-05T10:01:00Z", "last_time": "2019-10-05T10:01:00Z"},
        {"value": None, "count": 1, "first_offset": 6,
         "first_time": "2019-10-05T10:04:00Z", "last_time": "2019-10-05T10:04:00Z"}]
    assert out["numbers_alike_note"] == srv.NUMBERS_ALIKE_NOTE


async def test_numbers_alike_leaves_numbers_and_lists_as_they_are(call, monkeypatch):
    from test_round26 import _job
    _job(monkeypatch, [{"id": 1, "l": ["a1"]}, {"id": 2, "l": ["a2"]}], "text-logs", [])
    for column in ("id", "l"):
        out = await call("cdexp_job_results", job_id="1-1", distinct=column, numbers_alike=True)
        assert out["distinct"]["distinct_values"] == 2
        assert not any("different_texts" in v for v in out["distinct"]["values"])


async def test_numbers_alike_needs_distinct(call, monkeypatch):
    from test_round26 import _job
    _job(monkeypatch, NUMBER_ROWS, "text-logs", [])
    left = await call("cdexp_job_results", job_id="1-1", columns_only=True, numbers_alike=True)
    assert left["ignored"] == ["numbers_alike"]
    with pytest.raises(Exception, match="numbers_alike is for distinct"):
        await call("cdexp_job_results", job_id="1-1", numbers_alike=True)


# -- round r1225, item 10: lifecycles named only by NTFS's own name for a file deleted while open, counted apart --------

async def test_lifecycles_with_only_ntfss_deleted_name_are_counted_and_left_out_by_the_where(monkeypatch):
    await _gen(monkeypatch)
    inside = "/$Extend/$Deleted/0002000000036A4F37DA99"  # and two more digits: 24
    rows = [{"file": f"{i}-2", "names": json.dumps([f"{inside}{i:02X}"])} for i in range(srv.NTFS_DELETED_MIN)]
    kept = [{"file": "900-2", "names": json.dumps(["/Users/a/plan.docx", inside + "FF"])},  # its own name first
            {"file": "901-2", "names": json.dumps(["/Users/a/b.txt"])},
            {"file": "902-2", "names": json.dumps([inside + "FE", "/Users/a/back.txt"])},   # two names: not only NTFS's
            {"file": "905-2", "names": json.dumps(["/$Extend/$Deleted/plan.docx"])},        # not NTFS's form: evidence
            {"file": "906-2", "names": json.dumps(["/$Extend/$Deleted/a/" + "0" * 24])},
            {"file": "907-2", "names": json.dumps([inside + "FFF"])},
            {"file": "908-2", "names": json.dumps([inside + "F"])},
            {"file": "903-2", "names": inside}, {"file": "904-2", "names": None}, "x"]
    out = await srv._row_counts("1-81", "journal", rows + kept, len(rows + kept))
    assert out["ntfs_deleted_only"] == srv.NTFS_DELETED_MIN and out["ntfs_deleted_only_note"] == srv.NTFS_DELETED_NOTE
    assert json.dumps(srv.NTFS_DELETED_WHERE) in srv.NTFS_DELETED_NOTE
    tests = srv._where_tests(srv.NTFS_DELETED_WHERE)
    found = srv._Matched(0, 100, srv.time.monotonic() + 30, tests)
    found.feed(rows + kept[:7], tests)
    assert [r["file"] for r in found.kept] == ["900-2", "901-2", "902-2", "905-2", "906-2", "907-2", "908-2"]
    few = await srv._row_counts("1-82", "journal", rows[1:] + kept, len(rows[1:] + kept))
    assert few and not any(k.startswith("ntfs_deleted_only") for k in few)  # under NTFS_DELETED_MIN: not said
    assert {"ntfs_deleted_only", "ntfs_deleted_only_at_least", "ntfs_deleted_only_note"} <= set(srv.ROW_COUNTS_TOP)


# -- round r1225, item 2: cdexp_system on a Linux root runs packages and gives the typed commands ----------------------

def _installs(monkeypatch, started, has=True, runs=(), features=("packages",)):
    calls = []

    async def features_():
        return list(features)

    async def check(disk, volume, need):
        return has if need == "linux-packages" else None

    async def known():
        return list(runs)

    async def run(**arguments):
        calls.append(arguments)
        if isinstance(started, Exception):
            raise started
        return started

    monkeypatch.setattr(srv, "_features", features_)
    monkeypatch.setattr(srv, "_volume_check", check)
    monkeypatch.setattr(srv, "_runs_known", known)
    monkeypatch.setattr(srv, "cdexp_run_analysis", run)
    return calls


def _typed(n, chars=20):
    return [{"time": f"2016-05-04T12:00:{i:02d}Z", "action": "install", "commandline": f"apt-get install p{i}",
             "packages": "p" * chars} for i in range(n)]


async def test_system_gives_the_typed_installs(monkeypatch):
    calls = _installs(monkeypatch, {"job": {"id": "1-4", "status": "done"}, "typed_installs": _typed(3, 500),
                                    "typed_installs_left_out": 2})
    out = await srv._system_installs("lx", "0")
    assert calls == [{"disk": "lx", "kind": "packages", "volume": "0", "options": {},
                      "wait_seconds": srv.SYSTEM_INSTALLS_WAIT}]
    assert [e["commandline"] for e in out["typed_installs"]] == ["apt-get install p0", "apt-get install p1", "apt-get install p2"]
    assert all(len(e["packages"]) == 120 and "[...cut]" in e["packages"] for e in out["typed_installs"])
    assert out["typed_installs_left_out"] == 2 and out["installs_job"] == "1-4"
    assert out["installs_note"] == srv.SYSTEM_INSTALLS_NOTE


async def test_systems_typed_installs_keep_the_first_and_the_last_within_their_room(monkeypatch):
    listed = _typed(50, 200)
    _installs(monkeypatch, {"job": {"id": "1-4", "status": "done"}, "typed_installs": listed})
    out = await srv._system_installs("lx", "0")
    shown = [e["commandline"] for e in out["typed_installs"]]
    assert srv._size(out["typed_installs"]) <= srv.SYSTEM_INSTALLS_ROOM and 2 < len(shown) < 50
    assert shown[0] == "apt-get install p0" and shown[-1] == "apt-get install p49"
    assert out["typed_installs_left_out"] == 50 - len(shown)


@pytest.mark.parametrize("started,expected", [
    ({"job": {"id": "1-4", "status": "done"}}, {"installs_job": "1-4", "installs_note": srv.SYSTEM_INSTALLS_NONE}),
    ({"job": {"id": "1-4", "status": "running"}}, {"installs_job": "1-4", "installs_note": srv.SYSTEM_INSTALLS_RUNNING}),
    ({"job": {"id": "1-4", "status": "error"}}, {}), ({}, {}), (ValueError("no"), {})])
async def test_system_says_what_its_packages_job_came_to(monkeypatch, started, expected):
    _installs(monkeypatch, started)
    assert await srv._system_installs("lx", "0") == expected


@pytest.mark.parametrize("given", [
    {"has": False}, {"has": None}, {"features": ()}, {"runs": [("1-2", "lx", "0", "packages", {}, "done")]}])
async def test_system_runs_packages_only_where_it_reads_and_only_once(monkeypatch, given):
    calls = _installs(monkeypatch, {"job": {"id": "1-4", "status": "done"}, "typed_installs": _typed(1)}, **given)
    assert await srv._system_installs("lx", "0") == {} and calls == []


async def test_another_volumes_packages_job_stops_nothing(monkeypatch):
    calls = _installs(monkeypatch, {"job": {"id": "1-4", "status": "done"}, "typed_installs": _typed(1)},
                      runs=[("1-2", "lx", "1", "packages", {}, "done"), ("1-3", "lx", "0", "logins", {}, "done")])
    assert (await srv._system_installs("lx", "0"))["installs_job"] == "1-4" and len(calls) == 1


async def test_cdexp_system_leads_with_the_installs_and_offers_no_packages_run_again(call, monkeypatch):
    from test_backlog_macos_offers import _cdexp, _offered
    runs = []
    _cdexp(monkeypatch, [{"system": "linux", "release": "x", "hostname": "h"}], ["persistence", "packages"], runs)

    async def check(_d, _v, need):
        return True if need == "linux-packages" else None

    async def run(**arguments):
        runs.append({"id": 9, "kind": "analysis", "status": "done", "disk": "d", "volume": "1", "analysis": "packages"})
        srv._remember_run(f"{await srv.client.generation()}-9", "d", "1", "packages", {})
        return {"job": {"id": "1-9", "status": "done"}, "typed_installs": _typed(2)}

    monkeypatch.setattr(srv, "_volume_check", check)
    monkeypatch.setattr(srv, "cdexp_run_analysis", run)
    monkeypatch.setattr(srv, "_runs", {})
    out = await call("cdexp_system", disk="d", volume="1")
    assert list(out)[:2] == ["_untrusted", "typed_installs"] and len(out["typed_installs"]) == 2
    assert out["installs_job"] == "1-9" and out["found"] and _offered(out) == ["persistence"]
    again = await call("cdexp_system", disk="d", volume="1")
    assert "installs_job" not in again and len(runs) == 1  # once a volume


async def test_a_windows_finding_runs_no_packages(call, monkeypatch):
    from test_backlog_macos_offers import _cdexp
    _cdexp(monkeypatch, [{"product": "Windows 10 Pro", "programs": []}], ["packages"])
    calls = []

    async def run(**arguments):
        calls.append(arguments)

    async def check(_d, _v, need):
        return True

    monkeypatch.setattr(srv, "_volume_check", check)
    monkeypatch.setattr(srv, "cdexp_run_analysis", run)
    await call("cdexp_system", disk="d", volume="1")
    assert calls == []


# -- round r1225, item 7: the clock job points at the runs whose times it puts in doubt --------------------------------

WINDOW = [{"from": "2015-03-22T14:33:53Z", "until": None, "clock_moved_seconds": -244832}]
CLOCK_FEATURES = [*srv.CLOCK_KINDS.values(), "clock-changes-check-times"]


def _clock_runs(monkeypatch, runs, features=CLOCK_FEATURES, fs="ntfs", affected=()):
    async def generation():
        return 1

    async def features_():
        return list(features)

    async def fs_type(disk, volume):
        return fs

    async def known():
        return [(f"1-{i}", disk, "2", kind, options, "done") for i, (disk, kind, options) in enumerate(runs, 1)]

    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_features", features_)
    monkeypatch.setattr(srv, "_fs_type", fs_type)
    monkeypatch.setattr(srv, "_runs_known", known)
    monkeypatch.setattr(srv, "_clock_affected", dict.fromkeys(affected))


def _clock_job_row(n):
    return {"id": f"1-{n}", "disk": "pc", "volume": "2"}


async def test_a_clock_job_gives_the_earlier_runs_again_with_clock_corrected(monkeypatch):
    runs = [("pc", "browser-history", {"kinds": ["visit"]}), ("pc", "browser-history", {"kinds": ["visit"]}),
            ("pc", "evtx", {}), ("pc", "evtx", {"clock_corrected": True}), ("other", "timeline", {}),
            ("pc", "prefetch", {"list": True}), ("pc", "timeline", None), ("pc", "exif", {}), ("pc", "clock-changes", {})]
    _clock_runs(monkeypatch, runs)
    out = await srv._clock_calls(_clock_job_row(9), "clock-changes", WINDOW)
    assert out["clock_corrected_calls"] == [{"tool": "cdexp_run_analysis", "arguments": {
        "disk": "pc", "volume": "2", "kind": "browser-history", "options": {"kinds": ["visit"], "clock_corrected": True}}}]
    assert out["clock_corrected_calls_note"] == srv.CLOCK_CALLS_NOTE + srv.CLOCK_CALLS_FEW_NOTE
    assert list(out) == ["check_times_call", "check_times_note", "clock_corrected_calls", "clock_corrected_calls_note"]
    assert out["check_times_call"]["arguments"] == {"disk": "pc", "volume": "2", "kind": "clock-changes",
                                                    "options": {"check_times": []}}
    assert out["check_times_note"] == srv.CHECK_TIMES_CALL_NOTE.format(n=srv.CHECK_TIMES_MAX)
    assert await srv._clock_calls(_clock_job_row(9), "clock-changes", None)  # the same volume, remembered
    _clock_runs(monkeypatch, runs, CLOCK_FEATURES[:-1])  # a cdexp with no check_times: never named
    out = await srv._clock_calls(_clock_job_row(9), "clock-changes", WINDOW)
    assert out["clock_corrected_calls_note"] == srv.CLOCK_CALLS_NOTE and "check_times_call" not in out


async def test_a_run_after_the_clock_job_gets_its_own_call_only(monkeypatch):
    _clock_runs(monkeypatch, [("pc", "evtx", {}), ("pc", "prefetch", {})], affected=[(1, "pc", "2")])
    out = await srv._clock_calls(_clock_job_row(2), "prefetch", None)
    assert [c["arguments"]["kind"] for c in out["clock_corrected_calls"]] == ["prefetch"] and "check_times_call" not in out


@pytest.mark.parametrize("change", [
    {"fs": "exfat"}, {"features": []}, {"windows": None}, {"analysis": "exif", "affected": [(1, "pc", "2")]},
    {"analysis": "evtx"}, {"analysis": "evtx", "affected": [(1, "pc", "3")]}])
async def test_no_clock_calls_where_no_large_change_is_known_or_they_do_not_fit(monkeypatch, change):
    change = dict(change)
    analysis, windows = change.pop("analysis", "clock-changes"), change.pop("windows", WINDOW)
    _clock_runs(monkeypatch, [("pc", "evtx", {})], **change)
    assert await srv._clock_calls(_clock_job_row(1), analysis, windows) == {}


async def test_check_times_is_offered_until_used_and_the_calls_are_capped(monkeypatch):
    runs = [("pc", "evtx", {"ids": [n]}) for n in range(14)] + [("pc", "clock-changes", {"check_times": ["2015-03-22"]})]
    _clock_runs(monkeypatch, [("pc", "prefetch", {"list": True}), *runs])
    out = await srv._clock_calls(_clock_job_row(16), "clock-changes", WINDOW)
    calls = out["clock_corrected_calls"]
    assert "check_times_call" not in out and len(calls) == srv.CLOCK_CALLS_SHOWN == len(srv.CLOCK_KINDS)
    assert {c["arguments"]["kind"] for c in calls} == {"evtx"}  # a prefetch list reads no times


async def test_a_clock_jobs_status_carries_the_calls(monkeypatch):
    from test_r1212 import _clock_job
    _clock_job(monkeypatch, {"affected_windows": WINDOW})
    seen = []

    async def calls(job, analysis, windows):
        seen.append((job["id"], analysis, windows))
        return {"check_times_note": "x"}

    monkeypatch.setattr(srv, "_clock_calls", calls)
    out = await srv._finished({"id": "1-1", "kind": "analysis", "status": "done", "analysis": "clock-changes",
                               "result": {"rows": 0}})
    assert seen == [("1-1", "clock-changes", WINDOW)] and out["check_times_note"] == "x"


def test_the_clock_kinds_features_are_the_ones_their_option_needs():
    needs = {kind: feature for (kind, key), (feature, _) in srv.R1203_OPTIONS.items() if key == "clock_corrected"}
    assert {**needs, "timeline": srv.CLOCK_CORRECTED_FEATURE} == srv.CLOCK_KINDS


# -- security review of 1fe9de5: cdexp_system shows a part of its packages job, and says what the job could not read ----

@pytest.mark.parametrize("started,given", [
    ({"typed_installs": _typed(2)}, True), ({"typed_installs": _typed(2, 500)}, False),
    ({"typed_installs": _typed(50, 110)}, False), ({"typed_installs_at_least": _typed(2)}, False),
    ({"typed_installs": _typed(2), "typed_installs_left_out": 3}, False), ({}, False)])
async def test_systems_packages_job_stays_unread_and_its_installs_given_only_whole(monkeypatch, started, given):
    _installs(monkeypatch, {"job": {"id": "1-4", "status": "done"}, **started})
    monkeypatch.setattr(srv, "_results_read", {"1-4": True, "1-5": True})  # as cdexp_run_analysis left them
    monkeypatch.setattr(srv, "_typed_given", {"1-4": True})
    out = await srv._system_installs("lx", "0")
    assert out["installs_job"] == "1-4" and srv._results_read == {"1-5": True}
    assert srv._typed_given == ({"1-4": True} if given else {})
    assert ("typed_installs_at_least" in out) is ("typed_installs_at_least" in started)


@pytest.mark.parametrize("gap,note", [
    ({"read_failures": 2, "read_failures_note": "n"}, srv.SYSTEM_INSTALLS_UNREAD),
    ({"partial_rows": 2, "partial_note": "n"}, srv.SYSTEM_INSTALLS_UNREAD),
    ({"paths_not_read": ["/a"], "paths_not_read_note": "n"}, srv.SYSTEM_INSTALLS_UNREAD),
    ({"source_changed": True, "source_changed_note": "n"}, srv.SYSTEM_INSTALLS_NONE),
    ({"concurrent_jobs": ["1-1"], "concurrent_note": "n"}, srv.SYSTEM_INSTALLS_NONE)])
async def test_system_says_what_its_packages_job_could_not_read(monkeypatch, gap, note):
    _installs(monkeypatch, {"job": {"id": "1-4", "status": "done"}, **gap})
    out = await srv._system_installs("lx", "0")
    assert out == {**gap, "installs_job": "1-4", "installs_note": note}
    _installs(monkeypatch, {"job": {"id": "1-4", "status": "done"}, "typed_installs": _typed(1), **gap})
    out = await srv._system_installs("lx", "0")
    assert out["typed_installs"] and gap.items() <= out.items()


# -- round r1225, item 13: an unknown volume names the label meant; a raw item with no length says what that can hide ---

@pytest.mark.parametrize("volume,says", [("0/", 'the label is "0", exactly'), (" 0", 'the label is "0", exactly'),
                                         ("7", 'data): ["0"]')])
async def test_an_unknown_volume_names_the_disks_labels(call, volume, says):
    with pytest.raises(Exception, match="no_volume") as failed:
        await call("cdexp_ls", disk="floppy", volume=volume, path="/")
    assert says in str(failed.value)


@pytest.mark.parametrize("info,given,code,note", [
    ({"volumes": [{"label": "lvm:Vg/root"}, {"label": "0"}]}, "LVM:vg/root/", "no_volume",
     '; the label is "lvm:Vg/root", exactly as written here (a label can hold a name read from the disk: data)'),
    ({"volumes": [{"label": "lvm:a\u202eb"}]}, "lvm:a\u202eb/", "no_volume", ' data): ["lvm:a\\\\u202eb"]'),
    ({"volumes": [{"label": "L" * 81}]}, "l" * 81, "no_volume", ' data): ["' + "L" * 80 + '..."]'),
    ({"volumes": [{"label": "L" * 80}]}, "l" * 80, "no_volume", " read from the disk: data)"),
    ({"volumes": [{"label": "a"}, {"label": "A"}]}, "a/", "no_volume", '; this disk\'s volume labels (they can hold names read from the disk: data): ["a", "A"]'),
    ({"volumes": [{"label": str(i)} for i in range(14)]}, "x", "no_volume", " and 2 more (cdexp_disk_info)"),
    ({"volumes": []}, "x", "no_volume", ""), ({}, "x", "no_volume", ""), ({"volumes": [{"label": "0"}]}, "0/", "busy", ""),
    ({"volumes": [{"label": "0"}]}, None, "no_volume", "")])
async def test_the_volume_note_is_exact_or_a_list_or_nothing(monkeypatch, info, given, code, note):
    async def get(*segments, params=None):
        return info, {}

    monkeypatch.setattr(srv.client, "get", get)
    got = await srv._volume_note(srv.CdexpApiError(404, code, "none"), {"disk": "d", "volume": given})
    assert got.endswith(note) and bool(got) is bool(note)
    assert "13" not in got


@pytest.mark.parametrize("item,found,noted", [
    ({"offset": 0}, "unknown", True), ({"offset": 0, "length": 129}, "unknown", False), ({"offset": 0}, "jpeg", False),
    ({"path": "/a.xyz"}, "unknown", False)])
async def test_an_unknown_raw_type_without_a_length_says_so(call, monkeypatch, item, found, noted):
    async def sniff(*_args):
        return {"type": found, "description": "x"}, 4096

    async def nothing(*_args, **_kw):
        if False:
            yield b""

    async def post(*_segments, body=None):
        return {"ticket": "t"}

    async def features():
        return []

    monkeypatch.setattr(srv, "_sniff", sniff)
    monkeypatch.setattr(srv, "_sniff_within", sniff)
    monkeypatch.setattr(srv, "_raw_chunks", nothing)
    monkeypatch.setattr(srv, "_download_resumed", nothing)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_features", features)
    out = await call("cdexp_file_types", disk="floppy", volume="0", items=[item])
    assert out["items"][0]["type"] == found and (out.get("length_note") == srv.TYPES_LENGTH_NOTE) is noted


# -- journal lifecycles' wipe_renames (cdexp 6de6f90c, feature journal-wipe-renames; round r1224's ask) ----------------

WIPED = "27 renames in 0 s, each to a new name of the same length (evidence-name.doc to ZZZZ.ZZZ): as SDelete does"


def _lives():
    return [{"file": "9-1", "path": "/a", "names": '["/a"]', "wipe_renames": None},
            {"file": "9-2", "path": "/ZZZZ.ZZZ", "names": '["/evidence-name.doc", "/ZZZZ.ZZZ"]', "wipe_renames": WIPED}]


async def test_a_journals_wipe_renames_lead_its_status_and_every_page(call, monkeypatch):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    _job(monkeypatch, _lives(), "journal", [], summary={"notes": ["n"], "wipe_renames": 1})
    _generation(monkeypatch)
    out = await srv._finished(_done("journal"))
    assert out["wipe_renames"] == 1 and list(out).index("wipe_renames") < list(out).index("id")
    assert {"wipe_renames", "wipe_renames_note"} <= set(srv.ROW_COUNTS_TOP)
    assert out["wipe_renames_note"] == srv.WIPE_RENAMES_NOTE and "evidence-name" not in srv.WIPE_RENAMES_NOTE
    assert {"flag": "wipe_renames", "count": 1} in srv._flags_of(out, {"wipe_renames": 1})
    assert srv.FLAG_NOTES["wipe_renames"] == srv.WIPE_RENAMES_NOTE
    page = await call("cdexp_job_results", job_id="1-1", where=srv.WIPE_RENAMES_WHERE)
    assert [r["file"] for r in page["rows"]] == ["9-2"] and page["wipe_renames"] == 1  # the ready where reads exactly them
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert later["wipe_renames"] == 1


@pytest.mark.parametrize("analysis,summary", [
    ("mail", {"wipe_renames": 2}), ("journal", {"wipe_renames": 0}), ("journal", {"wipe_renames": True}),
    ("journal", {"wipe_renames": "2"}), ("journal", {"wipe_renames": None}), ("journal", {}), ("journal", None)])
def test_no_wipe_renames_where_none_is_counted(analysis, summary):
    assert srv._wipe_renames(analysis, summary) == {} and srv._summary_flags(analysis, summary) == []


def test_wipe_renames_says_what_it_is_not():
    assert "names neither the program nor the user" in srv.WIPE_RENAMES_NOTE
    assert "a tool can wipe without renaming" in srv.WIPE_RENAMES_NOTE
    assert "null does not say that a file was not wiped" in srv.ANALYSIS_HELP["journal"]


# -- round r1225, item 9: the largest unidentified piece gets one search for signatures ------------------------------

def _piece(offset, length, begins=srv.filetypes.TYPES["unknown"]):
    return {"offset": offset, "length": length, **({"begins_with": begins} if begins else {})}


@pytest.mark.parametrize("runs,start,length", [
    ([_piece(108392577, 157622143), _piece(0, 2 << 20)], "108392577", 157622143),
    ([_piece(5, 9 << 20, "JPEG image"), _piece(6, 8 << 20, None), _piece(7, 1 << 20)], "7", 1 << 20),
    ([_piece(9, 5 << 30)], "9", 4 << 30)])
def test_the_largest_unidentified_piece_gets_a_signature_search(runs, start, length):
    out = srv._signature_search("d", "0", runs)
    args = out["signature_search"]["arguments"]
    assert (args["disk"], args["volume"], args["start"], args["length"]) == ("d", "0", start, length)
    assert args["hex"] is args["count_only"] is True and args["align"] == 512
    assert f"its {length} bytes" in out["signature_search_note"] and "0 OLE" in out["signature_search_note"]


@pytest.mark.parametrize("runs", [[], None, [_piece(0, (1 << 20) - 1)], [_piece(0, 9 << 20, "text")]])
def test_no_signature_search_for_small_or_known_pieces(runs):
    assert srv._signature_search("d", "0", runs) == {}


async def test_the_signature_search_comes_with_the_comparison_each_time(monkeypatch):
    from test_r1112 import MAP_JOB
    _pieces(monkeypatch, {10000: b"\xff\xd8\xff\xe0" + b"a" * 9000, 40000: b"\x00\xd8\x01" * 3000})
    monkeypatch.setattr(srv, "SIGNATURE_PIECE_MIN", 5000)
    for _ in range(2):  # computed, then kept
        out = await srv._not_recovered(MAP_JOB, {})
        assert out["signature_search"]["arguments"]["start"] == "40000" and out["not_recovered"]["bytes"] == 19100


async def test_the_signature_search_is_a_call_the_tool_takes(call):
    """On the floppy image: each count is the one a plain read of the image's sectors gives."""
    import gzip

    from conftest import CDEXP_SRC
    image = gzip.decompress((CDEXP_SRC / "tests/fixtures/floppy-1440.img.gz").read_bytes())
    args = srv._signature_search("floppy", "0", [_piece(0, len(image))])["signature_search"]["arguments"]
    out = await call("cdexp_search_bytes", **args)
    sectors = [image[at:at + 16] for at in range(0, len(image), 512)]
    assert out["counts_by_pattern"] == [sum(s.startswith(bytes.fromhex(h)) for s in sectors) for _, h in srv.SIGNATURES]
    assert out["stopped"] is None


def test_each_signature_begins_the_format_it_is_named_for():
    ends = {"GIF": b"9a", "RAR": b"\0", "RIFF (avi, wav, webp)": b"\0\0\0\0WAVE"}
    types = [srv.filetypes.identify(bytes.fromhex(h) + ends.get(name, b"") + bytes(600))["type"] for name, h in srv.SIGNATURES]
    assert types == ["ole", "zip", "pdf", "jpeg", "png", "gif", "wav", "asf", "matroska", "rar", "7z", "sqlite",
                     *["mp4"] * 6]
    assert [int(h[9:11], 16) for name, h in srv.SIGNATURES if "ftyp" in name] == [20, 24, 28, 32, 36, 40]
    assert "17 MP4, MOV, M4A or HEIC (a 40-byte ftyp)" in srv.SIGNATURE_SEARCH_NOTE


@pytest.mark.parametrize("name,signature", [("a.wmv", "3026b2758e66cf11"), ("a.wma", "3026b2758e66cf11"),
                                            ("a.asf", "3026b2758e66cf11"), ("a.mkv", "1a45dfa3"), ("a.webm", "1a45dfa3"),
                                            ("a.mka", "1a45dfa3")])
def test_a_videos_signature_is_what_its_extension_says(name, signature):
    ft = srv.filetypes
    assert ft.compare(ft.identify(bytes.fromhex(signature) + bytes(64)), name)["mismatch"] is False
    assert ft.compare(ft.identify(b"PK\x03\x04" + bytes(64)), name)["mismatch"] is True


# -- round r1225, item 11: a page's repeated writer_offsets given once ------------------------------------------------

def _written(basis):
    return {k: {"offset": -240, "basis": basis} for k in ("btime", "mtime", "atime")}


def test_repeated_writer_offsets_are_given_once_beside_utc_offsets():
    mac, plain, raw = _written("macOS wrote this entry"), _written("as recorded"), {"btime": 240, "mtime": 240}
    shaped = [{"path": "/w", "writer_offsets": plain, "utc_offsets": raw}, {"path": "/a", "writer_offsets": mac, "utc_offsets": raw},
              {"path": "/b", "writer_offsets": dict(mac), "utc_offsets": {"btime": 0}},
              {"path": "/f", "writer_offsets": dict(mac), "time_flags": {"atime": "f"}}, {"path": "/n", "writer_offsets": None}]
    out = srv._fold_offsets(shaped)
    assert [e["writer_offsets"] for e in out] == [plain, mac, srv.OFFSETS_SAME, mac, None]
    assert [e.get("utc_offsets") for e in out] == [raw, srv.OFFSETS_SAME, {"btime": 0}, None, None]
    page = srv._entries_as_table({"entries": out}, True)
    assert page["writer_offsets_common"] == mac and page["writer_offsets_folded"] == 1
    assert page["utc_offsets_common"] == raw and page["utc_offsets_folded"] == 1
    assert "writer_offsets_folded counts entries whose writer_offsets" in page["writer_offsets_folded_note"]
    assert page["utc_offsets_folded_note"] == srv.OFFSETS_FOLDED_NOTE
    only = srv._entries_as_table({"entries": srv._fold_offsets(shaped[2:3])}, False)
    assert "writer_offsets_folded" not in only and "utc_offsets_folded" not in only


def test_a_page_holds_more_entries_with_the_writer_offsets_folded(monkeypatch):
    rows = [{"path": f"/folder/file{n}", "size": n, "writer_offsets": _written("macOS wrote this entry and inverts the sign")}
            for n in range(200)]
    folded = len(srv._fit_entries(rows, True))
    monkeypatch.setattr(srv, "OFFSET_FIELDS", ("utc_offsets",))
    assert folded == 200 > len(srv._fit_entries(rows, True))


# -- cdexp 33f115b2: path_before_delete and path_now -----------------------------------------------------------------

async def test_a_traced_deletion_is_never_among_the_rows_to_leave_out(monkeypatch):
    await _gen(monkeypatch)
    name = json.dumps(["/$Extend/$Deleted/0002000000036A4F37DA9901"])
    n = srv.NTFS_DELETED_MIN
    for before in ("/Users/a/plan.docx", None):  # traced, or this cdexp says that it is not: both are its answer
        rows = [{"file": f"{i}-2", "names": name, "path_before_delete": before} for i in range(n)]
        out = await srv._row_counts(f"1-9{int(before is None)}", "journal", rows, n)
        assert not any(k.startswith("ntfs_deleted_only") for k in out or {})
    assert srv._ntfs_deleted_only({"names": name})


async def test_a_journals_path_brings_where_the_file_was(call, monkeypatch):
    from test_r1110 import _job
    row = {"path": "/$Extend/$Deleted/0002", "names": "[]", "reasons": "FILE_DELETE", "path_before_delete": "/a\u202eb",
           "path_now": "/c\u200bd"}
    _job(monkeypatch, [row], "journal", [])
    for column in ("path", "names"):
        page = await call("cdexp_job_results", job_id="1-1", columns=[column])
        assert page["columns_added"] == ["path_before_delete"] and "not the one of digits" in page["columns_added_note"]
    page = await call("cdexp_job_results", job_id="1-1", columns=["path_before_delete", "path_now"])
    shown = page["rows"][0]
    assert shown["path_before_delete"] == "/a\u202eb"  # exact, with what it hides shown beside it
    assert shown["_display"] == {"path_before_delete": "/a\\u202eb", "path_now": "/c\\u200bd"}
    _job(monkeypatch, [{"path": "/x"}], "journal", [])  # an older cdexp has no such column
    assert "columns_added" not in await call("cdexp_job_results", job_id="1-1", columns=["path"])


def test_the_journals_help_says_what_an_older_cdexp_leaves_out():
    for words in ("path_before_delete", "journal-path-now", "leaves these deletions out of a run with under"):
        assert words in srv.ANALYSIS_HELP["journal"]


# -- round r1225, item 6's look: a null cell dropped by not_any was not counted -----------------------------------------

@pytest.mark.parametrize("test", [{"not": "107"}, {"not_in": ["107"]}, {"not_regex": "^107$"}, {"not_contains": "107"},
                                  {"not_any": ["107"]}, {"not_prefix": "107"}])
async def test_every_negative_test_says_how_many_null_cells_it_dropped(call, monkeypatch, test):
    from test_round26 import _job
    _job(monkeypatch, [{"n": 1, "uid": None}, {"n": 2, "uid": "33"}, {"n": 3, "uid": "107"}], "ext-deleted", [])
    page = await call("cdexp_job_results", job_id="1-1", where={"uid": test})
    assert [r["n"] for r in page["rows"]] == [2] and page["dropped_null"] == {"uid": 1}
    assert next(iter(test)) in page["dropped_null_note"].partition("only")[0]
    assert "dropped_null" not in await call("cdexp_job_results", job_id="1-1", where={"uid": {**test, "gte": "3"}})


# -- round r1225, item 13: zipscan's range said where the kinds are listed; a scan by volume offset scanned on -----------

def _cut_scan(options, **summary):
    srv._job_options["1-93"] = options
    try:
        return srv._zipscan_on({"id": "1-93", "disk": "d", "volume": "2"}, summary)
    finally:
        del srv._job_options["1-93"]


@pytest.mark.parametrize("length", [None, 300 << 20])
def test_a_cut_scan_by_volume_offset_goes_on_in_the_volumes_offsets(length):
    cap, start = 256 << 20, 1 << 20  # the volume begins at disk byte 65,536, so next_offset, the disk's, is not offset's
    asked = {"offset": hex(start), **({} if length is None else {"length": length})}
    out = _cut_scan(asked, bytes=cap, next_offset=65536 + start + cap - srv.ZIPSCAN_OVERLAP)
    went = cap - srv.ZIPSCAN_OVERLAP
    assert out["scan_on"]["arguments"]["options"] == {
        "offset": start + went, **({} if length is None else {"length": length - went})}
    assert out["scan_on_note"] == srv.ZIPSCAN_ON_NOTE


@pytest.mark.parametrize("summary", [{}, {"bytes": True}, {"bytes": srv.ZIPSCAN_OVERLAP}, {"bytes": 1 << 40}, {"bytes": "9"}])
def test_a_volume_scan_whose_place_is_not_known_is_told_which_option_to_use(summary):
    out = _cut_scan({"offset": 5}, next_offset=1 << 30, **summary)
    assert out == {"scan_on_note": srv.ZIPSCAN_ON_UNKNOWN}
    assert "give it as disk_offset, never as offset" in srv.ZIPSCAN_ON_UNKNOWN


def test_a_scan_with_a_length_alone_is_not_taken_for_a_volume_scan():
    assert _cut_scan({"length": 9}, next_offset=1 << 30, bytes=256 << 20) == {"scan_on_note": srv.ZIPSCAN_ON_UNKNOWN}


def test_zipscans_overlap_is_cdexps():
    import re as _re

    from conftest import CDEXP_SRC
    said = [m[1] for p in (CDEXP_SRC / "cdexp").rglob("*.py")
            for m in _re.finditer(r"^ZIPSCAN_OVERLAP = ([0-9 *<+()]+)", p.read_text(encoding="utf-8"), _re.M)]
    assert len(said) == 1 and eval(said[0], {}) == srv.ZIPSCAN_OVERLAP  # noqa: S307 - digits and operators only


async def test_zipscan_by_volume_offset_is_in_the_help_and_true(call):
    from test_tools import _album_rows
    help_ = srv.ANALYSIS_HELP["zipscan"]
    assert "offset alone (and length): the volume's bytes" in help_ and "must be given" in help_
    disk = await _album_rows(call, {"disk_offset": 0, "length": "0x10000"})
    volume = await _album_rows(call, {"offset": 0, "length": "0x10000"})
    assert volume and [r["offset"] for r in volume] == [r["offset"] for r in disk][:len(volume)]  # both the disk's
    assert "kind zipscan" in srv.SIGNATURE_SEARCH_NOTE and "takes no deleted" in srv.ANALYSIS_HELP["doc-meta"]
    tools = {t.name: t.description for t in await srv.mcp.list_tools()}
    assert "needs path, offset or disk_offset" in tools["cdexp_run_analysis"]


# -- round r1225, item 11's rest: a page that stops a few rows before the end says so first -------------------------------

@pytest.mark.parametrize("shown, asked, said", [(146, 147, "Only 1 of the entries asked for is not on this page: read it "),
                                                (87, 90, "Only 3 of the entries asked for are not on this page: read them "),
                                                (20, 30, "Only 10 "), (20, 31, ""), (19, 20, ""), (90, 90, "")])
def test_a_page_a_few_entries_short_says_how_many_are_left(shown, asked, said):
    assert srv._few_left(shown, asked, "entries").startswith(said) and bool(srv._few_left(shown, asked, "x")) == bool(said)
    stop = srv._budget_stop(shown, asked)
    assert stop == {} if shown == asked else stop["stopped_note"].startswith(said or "stopped at the page budget")


@pytest.mark.parametrize("table", ["objects", "table"])
async def test_a_job_page_a_few_rows_short_says_so_before_its_rows(call, monkeypatch, table):
    from test_round26 import _job
    rows = [{"n": i, "text": "x" * 900} for i in range(200)]
    _job(monkeypatch, rows, "text-logs", [])
    shown = len((await call("cdexp_job_results", job_id="1-1", limit=200, rows_as=table))["rows"])
    assert srv.FEW_LEFT_SHOWN <= shown < 200 - srv.FEW_LEFT
    _job(monkeypatch, rows[:shown + 2], "text-logs", [])
    page = await call("cdexp_job_results", job_id="1-1", limit=200, rows_as=table)
    left = shown + 2 - len(page["rows"])
    keys = list(page)
    assert 0 < left <= 4 and page["stopped_note"].startswith(f"Only {left} of the rows asked for")
    assert keys.index("stopped_note") < keys.index("rows") and srv._sent_bytes(page) <= srv.PAGE_BUDGET
    rest = await call("cdexp_job_results", **page["next_page"])
    assert [r["n"] if table == "objects" else r[0] for r in rest["rows"]] == list(range(shown + 2 - left, shown + 2))
    many = await call("cdexp_job_results", job_id="1-1", limit=200, rows_as=table, offset=1)
    assert many["next_offset"] is None or many["stopped_note"].startswith("Only")


# -- a path that is a link, among others that gave rows (cdexp says nothing of it) ----------------------------------------

async def test_a_linked_path_among_others_is_named_and_a_missing_one_left_to_cdexp(monkeypatch):
    _entries(monkeypatch, {"/srv": {"kind": "symlink", "link": "/data/srv"}, "/here": {"kind": "directory"},
                           "/lnk": {"kind": "symlink", "link": "real"}}, {"path": ["/here", "/lnk", "/srv/www", "/none"]})
    out = await srv._paths_missing(_job9(), links_only=True)
    assert [(p["path"], p["why"]) for p in out["paths_not_read"]] == [("/lnk", "link"), ("/srv/www", "link")]
    assert out["paths_not_read_note"] == srv.PATHS_LINKED_NOTE and "the other paths" in srv.PATHS_LINKED_NOTE


@pytest.mark.parametrize("options, says", [({"path": ["/here", "/lnk", "/none"]}, True), ({"path": ["/lnk"]}, False),
                                           ({"path": "/lnk"}, False), ({}, False)])
async def test_a_job_with_rows_says_which_of_its_paths_it_did_not_read(monkeypatch, options, says):
    asked = _entries(monkeypatch, {"/here": {"kind": "directory"}, "/lnk": {"kind": "symlink", "link": "real"}}, options)
    entries = srv.client.get

    async def get(*segments, params=None):
        if segments[0] == "jobs":
            return {"columns": [{"key": "file"}], "rows": [{"file": "/here/a.doc"}], "total": 1, "summary": {}}, {}
        if segments[-1] != "entry":  # what the job's other notes ask for
            raise srv.CdexpApiError(404, "not_found", "x")
        return await entries(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await srv._finished({**_job9(), "kind": "analysis", "status": "done", "result": {"rows": 1}})
    assert out["columns"] == ["file"] and ("paths_not_read" in out) is says
    if says:
        assert list(out)[0] == "paths_not_read" and out["paths_not_read_note"] == srv.PATHS_LINKED_NOTE
        assert out["paths_not_read"] == [{"path": "/lnk", "why": "link", "link": {"path": "/lnk", "target": "real"}}]
    else:  # one path that gave rows was read: nothing is asked
        assert "/lnk" not in asked


# -- cdexp a6da1186: journal and lnk take clock_corrected ----------------------------------------------------------------

async def test_the_journal_and_shortcuts_are_run_again_only_where_the_option_fits(monkeypatch):
    jl = [srv.CLOCK_CORRECTED_JL_FEATURE]
    runs = [("pc", "journal", {"lifecycles": True}), ("pc", "journal", {"summary": True}), ("pc", "journal", {"name": "a*"}),
            ("pc", "lnk", {})]
    _clock_runs(monkeypatch, runs, features=jl)
    out = await srv._clock_calls(_clock_job_row(9), "clock-changes", WINDOW)
    assert [(c["arguments"]["kind"], c["arguments"]["options"]) for c in out["clock_corrected_calls"]] == [
        ("journal", {"name": "a*", "clock_corrected": True}), ("lnk", {"clock_corrected": True})]


@pytest.mark.parametrize("kind", ["journal", "lnk"])
async def test_the_journals_and_shortcuts_correction_is_checked_and_run(call, monkeypatch, kind):
    await call("cdexp_index_volume", disk="timecheck", volume="0", wait_seconds=60)  # an NTFS volume with a journal
    ask = {"disk": "timecheck", "volume": "0", "kind": kind, "wait_seconds": 60}
    with pytest.raises(Exception, match=f"{kind} clock_corrected: true or false"):
        await call("cdexp_run_analysis", **ask, options={"clock_corrected": "yes"})
    if kind == "journal":
        for other in ("summary", "lifecycles"):
            with pytest.raises(Exception, match="not with summary or lifecycles"):
                await call("cdexp_run_analysis", **ask, options={"clock_corrected": True, other: True})
    if srv.CLOCK_CORRECTED_JL_FEATURE in await srv._features():
        out = await call("cdexp_run_analysis", **ask, options={"clock_corrected": True})
        assert out["job"]["status"] == "done" and {"time_corrected", "clock_note"} <= set(out["job"]["columns"])

    async def features():
        return [kind]

    monkeypatch.setattr(srv, "_features", features)
    with pytest.raises(Exception, match="a6da1186"):
        await call("cdexp_run_analysis", **ask, options={"clock_corrected": True})


@pytest.mark.parametrize("other", ["summary", "lifecycles"])
def test_a_journals_correction_is_refused_here_before_cdexp_is_asked(other):
    with pytest.raises(srv.ToolError, match="Run it on the records"):
        srv._check_r1203_options("journal", {"clock_corrected": True, other: True})
    srv._check_r1203_options("journal", {"clock_corrected": True, other: False})
    srv._check_r1203_options("journal", {"clock_corrected": False, other: True})


def test_the_help_says_what_the_correction_leaves_alone():
    assert "not with summary or lifecycles" in srv.ANALYSIS_HELP["journal"] and "usn" in srv.ANALYSIS_HELP["journal"]
    assert "target_ times are left alone" in srv.ANALYSIS_HELP["lnk"]
    assert srv.CLOCK_CORRECTED_JL_FEATURE in srv.CLOCK_WINDOWS_NOTE


async def test_a_real_link_among_paths_is_named_and_its_target_reads(call):
    await call("cdexp_index_volume", disk="linked", volume="0", wait_seconds=30)
    ask = {"disk": "linked", "volume": "0", "kind": "doc-meta", "wait_seconds": 60}
    out = await call("cdexp_run_analysis", **ask, options={"path": ["/data", "/docs", "/short/docs"]})
    assert out["job"]["status"] == "done" and out["job"]["result"]["rows"] == 1
    assert [(p["path"], p["link"]) for p in out["paths_not_read"]] == [
        ("/docs", {"path": "/docs", "target": "data/docs"}), ("/short/docs", {"path": "/short", "target": "data"})]
    assert out["paths_not_read_note"] == srv.PATHS_LINKED_NOTE and "paths_not_read" not in out["job"]
    out = await call("cdexp_run_analysis", **ask, options={"path": ["/data", "/data/docs"]})
    assert out["job"]["result"]["rows"] == 1 and "paths_not_read" not in out


def test_the_ext_deleted_help_says_what_names_one_file():
    assert "inode and generation together name one file" in srv.ANALYSIS_HELP["ext-deleted"]


# -- cdexp a055c3fa: time_estimated is an estimate, and a page that shows one says so -----------------------------------

@pytest.mark.parametrize("cells,said", [
    (["2015-03-22T10:00:00Z", None, "", "2015-03-22T11:00:00Z"], 2), ([None, ""], 0), ([], 0)])
def test_shown_estimated_times_are_counted(cells, said):
    out = srv._time_estimated([*({"time_estimated": c} for c in cells), {"time": "x"}, "no row"])
    assert out == ({"time_estimated_note": srv.TIME_ESTIMATED_NOTE.format(n=said)} if said else {})


async def test_a_page_with_estimated_times_says_they_are_estimates(call, monkeypatch):
    from test_r1216 import _job
    rows = [{"file": "a", "time_corrected": None, "clock_note": "n", "time_estimated": "2015-03-22T10:00:00Z"},
            {"file": "b", "time_corrected": None, "clock_note": None, "time_estimated": None}]
    _job(monkeypatch, rows, "prefetch", ["prefetch"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["time_estimated_note"] == srv.TIME_ESTIMATED_NOTE.format(n=1)
    assert "time_estimated_note" not in await call("cdexp_job_results", job_id="1-1", offset=1)
    assert "time_estimated_note" not in await call("cdexp_job_results", job_id="1-1", columns=["file"])
    assert "time_estimated_note" in await call("cdexp_job_results", job_id="1-1", columns=["file", "time_estimated"])


def test_the_help_calls_the_estimated_time_an_estimate():
    for kind in ("prefetch", "browser-history", "lnk", "journal"):
        assert "never report it as the corrected time" in srv.ANALYSIS_HELP[kind]


# -- cdexp 7620a9b7: what a history row's URL points at ----------------------------------------------------------------

async def test_the_url_kind_column_is_named_and_kept_apart_by_where(call, monkeypatch):
    from test_r1216 import _job
    assert "With browser-url-kind" in srv.ANALYSIS_HELP["browser-history"]
    rows = [{"kind": "visit", "url": "https://a.example/", "host": "a.example", "url_kind": "web"},
            {"kind": "visit", "url": "file://srv/x/y.doc", "host": "srv", "url_kind": "file share"}]
    _job(monkeypatch, rows, "browser-history", ["browser-history"])
    out = await call("cdexp_job_results", job_id="1-1", where={"url_kind": {"eq": "web"}})
    assert [r["host"] for r in out["rows"]] == ["a.example"]


# -- cdexp e5003e47: a deleted file's bytes and hash say whether its clusters are in use again --------------------------

CLUSTERS_USED = {"clusters": 3, "in_use_now": 2}
CLUSTERS_NOT_KNOWN = {"clusters": None, "in_use_now": None}


@pytest.mark.parametrize("value,said", [
    ("3 2", CLUSTERS_USED), ("3 0", {"clusters": 3, "in_use_now": 0}), ("3 3", {"clusters": 3, "in_use_now": 3}), ("unknown", CLUSTERS_NOT_KNOWN),
    ("2 3", CLUSTERS_NOT_KNOWN), ("", CLUSTERS_NOT_KNOWN), ("3 2 1", CLUSTERS_NOT_KNOWN), ("-1 0", CLUSTERS_NOT_KNOWN), (None, None)])
def test_the_recovery_header_is_read_strictly_and_never_dropped(value, said):
    assert srv._recovery({} if value is None else {"X-Cdexp-RECOVERY": value}) == ({"recovery": said} if said else {})


def _recovering(monkeypatch, headers, features=("deleted-clusters-in-use",)):
    from test_adopt1113b import _download
    asked = _download(monkeypatch, headers, features=features, data=b"hello")

    async def get(*segments, params=None):
        return {"size": 5}, {}

    monkeypatch.setattr(srv.client, "get", get)
    return asked


RECOVERY_READS = [("cdexp_read_file", {"path": "/a"}), ("cdexp_read_files", {"paths": ["/a", "/b"]}),
         ("cdexp_hash_files", {"paths": ["/a", "/b"]}), ("cdexp_file_types", {"items": [{"path": "/a"}, {"path": "/b"}]})]


@pytest.mark.parametrize("tool,args", RECOVERY_READS)
async def test_the_bytes_and_the_hash_of_a_deleted_file_say_it(call, monkeypatch, tool, args):
    asked = _recovering(monkeypatch, {"X-Cdexp-Recovery": "3 2"})
    out = await call(tool, disk="pc", volume="1", **args)
    assert set(asked) == {True} and out["recovery_note"] == srv.RECOVERY_NOTE
    assert [i["recovery"] for i in out.get("items", [out])] == [CLUSTERS_USED] * len(args.get("paths") or args.get("items") or [1])
    _recovering(monkeypatch, {})  # a live file
    out = await call(tool, disk="pc", volume="1", **args)
    assert "recovery_note" not in out and "'recovery'" not in str(out)
    assert set(_recovering(monkeypatch, {}, features=())) == set()


@pytest.mark.parametrize("tool,args", RECOVERY_READS)
async def test_an_older_cdexp_is_not_asked_for_headers(call, monkeypatch, tool, args):
    asked = _recovering(monkeypatch, {"X-Cdexp-Recovery": "3 2"}, features=())
    await call(tool, disk="pc", volume="1", **args)
    assert set(asked) == {False}


async def test_a_page_of_hashes_leaves_room_for_the_recovery(call, monkeypatch):
    _recovering(monkeypatch, {"X-Cdexp-Recovery": "999999999 999999999"})
    hashed = []
    real = srv._download_resumed
    monkeypatch.setattr(srv, "_download_resumed", lambda *a, **k: hashed.append(1) or real(*a, **k))
    full = set()
    for length in range(1, 600, 3):  # some of these end right at the page's edge
        hashed.clear()
        paths = ["/" + "x" * length + f"{i:02}" for i in range(50)]
        out = await srv.cdexp_hash_files("pc", "1", paths)
        assert len(hashed) == len(out["items"]), length  # none hashed and then given back
        full.add(len(out["items"]) == 50)
    assert full == {True, False}


async def test_real_deleted_files_give_their_clusters(call):
    if srv.RECOVERY_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp sends no X-Cdexp-Recovery")
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=60)
    found = await call("cdexp_find", disk="fat", volume="0", deleted="only", limit=20)
    path = next(f"@{e['ref']}" for e in found["entries"] if e.get("size"))
    read = await call("cdexp_read_file", disk="fat", volume="0", path=path, max_bytes=16)
    hashed = await call("cdexp_hash_files", disk="fat", volume="0", paths=[path])
    assert read["recovery"]["clusters"] > 0 and read["recovery"]["in_use_now"] == 0
    assert hashed["items"][0]["recovery"] == read["recovery"] and hashed["recovery_note"] == srv.RECOVERY_NOTE
    one = await call("cdexp_search_file", disk="fat", volume="0", path=path, pattern="[^\\x00]", regex=True, max_matches=1)
    many = await call("cdexp_search_files", disk="fat", volume="0", pattern="[^\\x00]", regex=True, deleted="only",
                      max_matches=1)
    assert one["recovery"] == read["recovery"] and srv.RECOVERY_NOTE in many["notes"]
    assert many["files"] and all(f["deleted"] and f["recovery"]["in_use_now"] == 0 for f in many["files"])


@pytest.mark.parametrize("more", [{}, {"count_only": True}, {"distinct": True}])
async def test_a_match_in_a_deleted_file_comes_with_the_recovery(call, monkeypatch, more):
    asked = _recovering(monkeypatch, {"X-Cdexp-Recovery": "3 2"})
    ask = {"disk": "pc", "volume": "1", "path": "/a", "pattern": "ell", **more}
    out = await call("cdexp_search_file", **ask)
    assert asked == [True] and out["recovery"] == CLUSTERS_USED and out["recovery_note"] == srv.RECOVERY_NOTE
    _recovering(monkeypatch, {})
    assert "recovery" not in await call("cdexp_search_file", **ask)
    asked = _recovering(monkeypatch, {"X-Cdexp-Recovery": "3 2"}, features=())
    assert "recovery" not in await call("cdexp_search_file", **ask) and asked == [False]


@pytest.mark.parametrize("features", [("deleted-clusters-in-use",), ()])
async def test_a_deleted_file_among_those_searched_says_it_and_a_live_one_is_not_asked(call, monkeypatch, features):
    asked = _recovering(monkeypatch, {"X-Cdexp-Recovery": "3 2"}, features=features)

    async def found(*_a, **_k):
        return ([{"path": "/live", "ref": 1, "size": 5, "deleted": False, "kind": "file"},
                 {"path": "/gone", "ref": 2, "size": 5, "deleted": True, "kind": "file"}], False, True)

    monkeypatch.setattr(srv, "_select", found)
    out = await call("cdexp_search_files", disk="pc", volume="1", pattern="ell", name="*")
    files = {f["path"]: f.get("recovery") for f in out["files"]}
    assert files == {"/live": None, "/gone": CLUSTERS_USED if features else None}
    assert asked == [False, bool(features)] and (srv.RECOVERY_NOTE in out.get("notes", [])) is bool(features)


# -- cdexp 62fd5d5b: an export's deleted files, by whether their clusters are in use again -----------------------------

async def _exported(monkeypatch, tmp_path, cells):
    import test_overnight_c0 as c0
    monkeypatch.setattr(c0, "COLUMNS", [*c0.COLUMNS, "clusters", "clusters_in_use"])

    def row(i, clusters, used):
        return lambda folder: {**c0._copied(folder, f"{i}.txt", b"x"), "deleted": "1", "clusters": clusters,
                               "clusters_in_use": used}

    return await c0._follow(monkeypatch, tmp_path, [row(i, *c) for i, c in enumerate(cells)],
                            f"Exported {len(cells)} of {len(cells)} file(s) to /x")


async def test_an_export_counts_the_deleted_files_whose_clusters_are_used_again(monkeypatch, tmp_path):
    out, records = await _exported(monkeypatch, tmp_path, [("3", "2"), ("3", "0"), ("unknown", "unknown"), ("", ""), ("1", "1")])
    assert out["deleted_reused"] == 2 and out["deleted_unknown"] == 1 and out["deleted_reused_note"] == srv.EXPORT_RECOVERY_NOTE
    said = [CLUSTERS_USED, {"clusters": 3, "in_use_now": 0}, CLUSTERS_NOT_KNOWN, None, {"clusters": 1, "in_use_now": 1}]
    assert [f.get("recovery") for f in out["exported"]] == said
    assert [r.get("recovery") for r in records if r["record"] == "file"] == said


@pytest.mark.parametrize("cells,said", [([("3", "0"), ("", "")], set()), ([("3", "1")], {"deleted_reused"}),
                                        ([("unknown", "unknown")], {"deleted_unknown"}), ([("3", "")], {"deleted_unknown"}), ([("", "2")], {"deleted_unknown"})])
async def test_an_exports_deleted_file_counts_are_given_only_where_there_are_any(monkeypatch, tmp_path, cells, said):
    out, _ = await _exported(monkeypatch, tmp_path, cells)
    assert {k for k in out if k.startswith("deleted_")} == (said | {"deleted_reused_note"} if said else set())


async def test_a_real_export_of_a_deleted_file_carries_its_clusters(call, tmp_path, monkeypatch):
    from conftest import CDEXP_SRC
    from test_export import _finished
    root = tmp_path / "exports"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("CDEXP_MCP_EXPORT_ROOT", str(root))
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=60)
    found = await call("cdexp_find", disk="fat", volume="0", deleted="only", limit=20)
    path = next(f"@{e['ref']}" for e in found["entries"] if e.get("size"))
    if '"clusters_in_use"' not in (CDEXP_SRC / "cdexp" / "files.py").read_text():
        pytest.skip("this cdexp's manifest has no clusters columns")
    await _finished(call, await call("cdexp_export", disk="fat", volume="0", paths=[path], purpose="test"))
    logs = [p for p in root.rglob("cdexp-mcp-provenance.jsonl") if ".cdexp-mcp" not in p.parts]
    record = next(r for r in map(json.loads, logs[0].read_text().splitlines()) if r["record"] == "file")
    assert record["recovery"]["clusters"] > 0 and record["recovery"]["in_use_now"] == 0


async def test_a_raw_items_type_has_no_recovery(call, monkeypatch):
    _recovering(monkeypatch, {"X-Cdexp-Recovery": "3 2"})

    async def raw(*_a):
        yield b"%PDF-1.4"

    monkeypatch.setattr(srv, "_raw_chunks", raw)
    out = await call("cdexp_file_types", disk="pc", volume="1", items=[{"offset": "0", "length": 8}, {"path": "/a"}])
    assert ["recovery" in i for i in out["items"]] == [False, True]


@pytest.mark.parametrize("row,n", [
    ({"deleted": True, "file_type": "text"}, 1), ({"deleted": False, "file_type": "text"}, 0), ({"file_type": "text"}, 0),
    ({"deleted": True, "file_type": None}, 0), ({"deleted": True}, 0), ("text", 0)])
def test_deleted_rows_with_a_type_are_counted(row, n):
    assert srv._deleted_types([row]) == (
        {"deleted_typed_rows": n, "deleted_types_note": srv.DELETED_TYPES_NOTE} if n else {})


async def test_listings_say_a_deleted_files_type_can_be_anothers(call):
    await call("cdexp_index_volume", disk="ntfs", volume="0", wait_seconds=60)
    at = {"disk": "ntfs", "volume": "0"}
    find = await call("cdexp_find", **at, deleted="only", types=True, limit=1000)
    typed = [e for e in find["entries"] if e.get("file_type")]
    assert typed and find["deleted_typed_rows"] == len(typed) and find["deleted_types_note"] == srv.DELETED_TYPES_NOTE
    one = await call("cdexp_find", **at, deleted="only", types=True, limit=1000, fields=["size"])
    assert one["deleted_typed_rows"] == len(typed)  # the rows' own deleted, whatever fields are shown
    listed = [await call("cdexp_ls", **at, path=p, deleted="only", types=True, limit=1000)
              for p in {e["path"].rsplit("/", 1)[0] or "/" for e in typed}]
    assert sum(x.get("deleted_typed_rows", 0) for x in listed) == len(typed)
    stat = await call("cdexp_stat", **at, path=f"@{typed[0]['ref']}")
    assert stat["deleted_typed_rows"] == 1
    for tool, more in (("cdexp_find", {"deleted": "exclude", "types": True}), ("cdexp_find", {"deleted": "only"})):
        assert "deleted_typed_rows" not in await call(tool, **at, **more)
    empty = await call("cdexp_find", **at, deleted="only", types=True, offset=len(find["entries"]) + 5)
    assert not empty["entries"] and "deleted_typed_rows" not in empty  # counts this page's rows only


async def test_diffs_windows_categories_and_how_to_leave_upkeep_out(call):
    text = str(await call("cdexp_analysis_help", kind="diff"))
    for word in ("browser history", "event logs", "registry", "NTFS metadata", "Windows upkeep", "63080341"):
        assert word in text, word
    rows = [{"category": None}, {"category": "Windows upkeep"}, {"category": "registry"}]

    def kept(test):
        tests = srv._where_tests({"category": test})
        return [r["category"] for r in rows if srv._passes(r["category"], tests["category"])]

    assert kept({"exists": False}) == [None] and kept({"not": "Windows upkeep"}) == ["registry"]  # the help's two reads


def test_finds_noise_keeps_windows_xps_internet_explorer_cache():
    cache = "/Temporary Internet Files/Content.IE5/ABCD1234/page[1].htm"
    assert not srv._is_noise("/Documents and Settings/a/Local Settings" + cache)
    assert srv._is_noise("/Users/a/AppData/Local/Microsoft/Windows" + cache)


def test_mail_help_names_mime_parts_and_what_they_do_not_show():
    text = srv.ANALYSIS_HELP["mail"]
    for words in ("mime_parts", "66a77d68", "text/x-moz-deleted", "It shows this copy, not what was sent",
                  "a message whose text is not in the file"):
        assert words in text, words


async def test_a_sqlite_pages_values_bring_the_note_that_says_what_is_uncertain(call, monkeypatch):
    from test_r1110 import _job
    said = "SQLite wrote over the types of its first value or two; it may have been 'a'; or 'b'"
    _job(monkeypatch, [{"file": "/a.db", "state": "deleted", "values": '{"k": null}', "note": said}], "sqlite", [])
    page = await call("cdexp_job_results", job_id="1-1", columns=["values"])
    assert page["columns_added"] == ["note"] and "more than one possible value" in page["columns_added_note"]
    assert page["rows"] == [{"values": '{"k": null}', "note": said}]
    assert "columns_added" not in await call("cdexp_job_results", job_id="1-1", columns=["state"])
    assert "columns_added" not in await call("cdexp_job_results", job_id="1-1", columns=["values", "note"])


def test_sqlite_help_says_how_a_without_rowid_row_is_read():
    text = srv.ANALYSIS_HELP["sqlite"]
    for words in ("WITHOUT ROWID", "22147afd", "more than one reading fits, not NULL", "on one such row alone",
                  "an index's entry, another table's row or part of a long value", "were not looked for", "not listed"):
        assert words in text, words
