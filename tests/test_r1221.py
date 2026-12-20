"""Round r1221's server fixes (the owner's picks by pop-up, 2026-12-19)."""
import pytest

import clouddiskexplorer_mcp.server as srv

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
    assert mostly["uid"] == {"value": "113", "rows": 45, "of": 60, "newest": {"rows": 0, "of": 10}}  # root not counted
    assert mostly["parent_dir"] == {"value": "/var/lib/db", "rows": 85, "of": 100, "newest": {"rows": 0, "of": 10}}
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
    when = srv._prefetch_when("meta", 300, "0")
    assert srv.PREFETCH_LAUNCHED_COST.format(when=when) in text and "without this cost" not in text
    assert when == "15 minutes"  # 300 files at the network's 3 s a file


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

    async def refused(disk, volume, kind, options):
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
        await call("cdexp_run_analysis", disk="ntfs", volume="0", kind="doc-meta", options={"deleted": True})
    text = str(refused.value)
    assert srv.DOC_META_DELETED in text and "doc-meta's options: by_content, path, preview, recovered" in text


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
