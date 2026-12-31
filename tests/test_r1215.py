"""Round r1215's server items (scores/r1215, section 4a), one block each."""
from __future__ import annotations

import json
import re

import pytest

import clouddiskexplorer_mcp.server as srv
from test_r1109 import JUMPS, _clock_job

# -- item 1: a clock-changes job's large changes listed whole once, then counted ------------------------------------------


async def test_the_status_lists_them_once_then_counts_them(call, monkeypatch):
    first = await _clock_job(call, monkeypatch, JUMPS)
    assert first["large_jumps"] and first["large_jumps_note"] == srv.LARGE_JUMPS_NOTE
    again = await call("cdexp_job_status", job_id="1-1")
    assert "large_jumps" not in again and "large_jumps_note" not in again
    assert again["large_jumps_given"] == len(first["large_jumps"])
    assert again["large_jumps_given_note"] == srv.LARGE_JUMPS_GIVEN_NOTE
    assert again["clock_jumps"] == first["clock_jumps"]  # the counts stay


async def test_a_plain_first_page_always_lists_them_and_a_where_page_counts_them(call, monkeypatch):
    first = await _clock_job(call, monkeypatch, JUMPS)
    plain = await call("cdexp_job_results", job_id="1-1")
    assert plain["large_jumps"] == first["large_jumps"]
    where = await call("cdexp_job_results", job_id="1-1", where={"large": True})
    assert "large_jumps" not in where and where["large_jumps_given"] == len(first["large_jumps"])
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert "large_jumps" not in later  # a later page gives no counts


async def test_another_job_is_its_own(call, monkeypatch):
    first = await _clock_job(call, monkeypatch, JUMPS)
    srv._jumps_given["1-2"] = set()
    assert srv._jumps_once("1-2", {"large_jumps": first["large_jumps"]})["large_jumps"] == first["large_jumps"]


def test_the_started_results_own_copy_is_counted_after_the_hoisted_list():
    jumps = [{"logged": "2021-04-25T10:00:01Z", "from": "a", "to": "b", "seconds": 60.0, "direction": "forward",
              "process": "x.exe"}]
    out = srv._jumps_once("1-9", {"large_jumps": jumps, "large_jumps_note": srv.LARGE_JUMPS_NOTE,
                                  "job": {"id": "1-9", "large_jumps": jumps, "large_jumps_note": srv.LARGE_JUMPS_NOTE}})
    assert out["large_jumps"] == jumps and out["large_jumps_note"] == srv.LARGE_JUMPS_NOTE
    assert "large_jumps" not in out["job"] and "large_jumps_note" not in out["job"]
    assert out["job"]["large_jumps_given"] == 1


async def test_run_analysis_counts_its_jobs_copy(call, monkeypatch):
    from test_round22 import _runs
    _runs(monkeypatch, 1 << 30, ["clock-changes"])
    jumps = [{"logged": "2021-04-25T10:00:01Z", "from": "a", "to": "b", "seconds": 60.0, "direction": "forward"}]

    async def waited(job, *_a):
        return {**job, "status": "done"}, 0.0

    async def finished(job, shown=True):
        return {**job, "large_jumps": jumps, "large_jumps_note": srv.LARGE_JUMPS_NOTE, **srv._jump_programs(jumps)}

    async def nothing(*_a, **_k):
        return {}

    monkeypatch.setattr(srv, "_waited", waited)
    monkeypatch.setattr(srv, "_finished", finished)
    monkeypatch.setattr(srv, "_unread_jobs", nothing)
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="clock-changes")
    assert out["large_jumps"] == jumps
    # Round r1217, item 1: a hoisted finding is taken out of the job, so the job carries neither it nor a count of it.
    assert "large_jumps" not in out["job"] and "large_jumps_given" not in out["job"]
    keys = list(out)
    assert keys.index("jump_programs") < keys.index("large_jumps") < keys.index("job")  # hoisted, leading


async def test_a_flag_after_the_status_counts_them(call, monkeypatch):
    first = await _clock_job(call, monkeypatch, JUMPS)
    flag = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "clock_large_jumps"][0]
    assert "large_jumps" not in flag and flag["large_jumps_given"] == len(first["large_jumps"])


def test_a_copy_with_no_program_names_is_the_same_changes():
    jumps = [{"logged": "t", "from": "a", "to": "b", "seconds": 1.0, "direction": "forward", "process": "x.exe"}]
    srv._jumps_once("1-7", {"large_jumps": jumps})
    out = srv._jumps_once("1-7", {"large_jumps": srv._flag_jumps(jumps)})
    assert "large_jumps" not in out and out["large_jumps_given"] == 1
    other = srv._jumps_once("1-7", {"large_jumps": [{**jumps[0], "seconds": 2.0}]})
    assert "large_jumps" in other  # other changes are listed


async def test_jump_programs_lead_the_status(call, monkeypatch):
    status = await _clock_job(call, monkeypatch, JUMPS)
    assert status["jump_programs"] == {"svchost.exe": 1, "another program": 1, "none named": 1}
    assert status["jump_programs_note"] == srv.JUMP_PROGRAMS_NOTE
    keys = list(status)
    assert keys.index("jump_programs") < keys.index("large_jumps")


@pytest.mark.parametrize("jump, kind", [({"process": "svchost.exe"}, "svchost.exe"), ({"process": "a.exe"}, "another program"),
                                        ({"processes": ["svchost.exe", "a.exe"]}, "another program"),
                                        ({"processes": ["svchost.exe"]}, "svchost.exe"), ({}, "none named")])
def test_jump_programs_counts_each_change_once(jump, kind):
    assert srv._jump_programs([jump])["jump_programs"][kind] == 1
    assert srv._jump_programs([]) == {}


# -- item 2: notes given before listed once; a mail job's notes said of several stores folded -----------------------------

def test_notes_given_before_are_listed_once_by_key():
    note, other = "n" * srv.ONCE_MIN, "m" * srv.ONCE_MIN
    page = {"narrow_note": note, "by_folder_note": other, "short_note": "s", "rows": [1]}
    assert srv._job_notes_once("1-1", 0, page) == page  # first sight: whole
    later = srv._job_notes_once("1-1", 50, page)
    assert later == {"short_note": "s", "rows": [1], "notes_given_on_job": ["narrow_note", "by_folder_note"],
                     "notes_given_on_job_note": srv.NOTE_GIVEN_ON_JOB}
    assert srv._job_notes_once("1-1", 0, page) == page  # a plain first page: whole again


STORE_NOTES = ["/u/Inbox.dbx: me@x.net, from Outlook Express's accounts in /u/NTUSER.DAT",
               "/u/Sent Items.dbx: me@x.net, from Outlook Express's accounts in /u/NTUSER.DAT",
               "/u/Inbox.dbx: 3 message(s) deleted or moved from this folder",
               "a general note", "/u/a.pst: None", "/u/b.pst: None"]


def test_store_notes_saying_the_same_are_folded_in_order():
    out, saved = srv._fold_store_notes(STORE_NOTES)
    assert saved == 1
    assert out == ["me@x.net, from Outlook Express's accounts in /u/NTUSER.DAT"
                   + srv.STORE_FOLD_MARK.format(n=2, stores="/u/Inbox.dbx; /u/Sent Items.dbx"),
                   STORE_NOTES[2], "a general note", "/u/a.pst: None", "/u/b.pst: None"]
    assert srv._fold_store_notes(["x: y", "x: y"]) == (["x: y", "x: y"], 0)  # not a path: not a store's note


async def test_a_mail_first_page_folds_its_store_notes(call, monkeypatch):
    from test_round26 import _job
    _job(monkeypatch, [{"subject": "a", "folder": "Inbox"}], "mail", ["mail"], summary={"notes": STORE_NOTES[:4]})
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["store_notes_folded"] == 1 and len(out["summary"]["notes"]) == 3
    _job(monkeypatch, [{"subject": "a"}], "evtx", ["evtx"], summary={"notes": STORE_NOTES[:2]})
    assert "store_notes_folded" not in await call("cdexp_job_results", job_id="1-1")  # mail only


# -- item 3: STORE#IDENTIFIER past 64 characters ------------------------------------------------------------------------

LONG_STORE = "/home/u/.thunderbird/abcdefgh.default-release/Mail/Local Folders/Sent"  # with "#3": 72 characters
LONG_ROWS = [{"subject": "a", "identifier": 3, "store": LONG_STORE, "body": None},
             {"subject": "b", "identifier": 3, "store": "/home/u/Mail/Drafts", "body": None}]


@pytest.mark.parametrize("features, form", [
    (["mail", "mail-message", "mail-message-store"], srv.BODIES_STORES_PATH_FORM),  # cdexp caps the whole value
    (["mail", "mail-message", "mail-message-store", "mail-message-store-path"], srv.BODIES_STORES_FORM),
])
async def test_the_stores_note_names_a_form_cdexp_takes(call, monkeypatch, features, form):
    from test_mail_message import FsVolume, _job
    _job(monkeypatch, LONG_ROWS, "mail", features, FsVolume("ext4"))
    srv._remember_run("1-1", "pc", "2", "mail", {})
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject", "body"])
    assert out["read_bodies_stores_note"] == srv.BODIES_STORES_NOTE.format(stores=2, repeated=1) + form


@pytest.mark.parametrize("value, needs", [
    ("3", None), ("x" * 64, None), ("x" * 65, "mail-maildir"), (LONG_STORE + "#3", "mail-message-store-path"),
    (LONG_STORE + "#" + "9" * 64, "mail-message-store-path"), (LONG_STORE + "#" + "9" * 65, "mail-maildir"),
    ("/" + "s" * 4095 + "#3", "mail-message-store-path"), ("/" + "s" * 4096 + "#3", "mail-maildir"),
    (" " * 70 + "#3", "mail-maildir"), ("y" * 70 + "#", "mail-maildir"),
    ("@12", "mail-maildir"), ("2#@12", "mail-maildir"), ("/a#b#@12", "mail-maildir"), ("@x", None), ("unused@12", None), ("#@12", None)])
def test_a_message_value_names_the_feature_it_needs(value, needs):
    assert srv._mail_message_ok(value) is True  # cdexp refuses what it does not take: a "#" is anywhere in some names
    found = srv._mail_message_feature(value)
    assert (found and found[0]) == needs


@pytest.mark.parametrize("value", [" ", "", 3, None, "x" * (4096 + 1 + 801)])
def test_a_message_value_that_no_cdexp_takes_is_refused(value):
    assert srv._mail_message_ok(value) is False


async def test_a_long_store_value_needs_the_feature(call, monkeypatch):
    from test_round22 import _runs
    _runs(monkeypatch, 1 << 30, ["mail", "mail-message", "mail-message-store"])
    with pytest.raises(Exception, match="mail-message-store-path"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="mail", options={"message": LONG_STORE + "#3"})
    started = _runs(monkeypatch, 1 << 30, ["mail", "mail-message", "mail-message-store", "mail-message-store-path"])
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="mail", options={"message": LONG_STORE + "#3"})
    assert started == [{"message": LONG_STORE + "#3"}]  # sent as given


@pytest.mark.parametrize("key", ["concurrent_note", "concurrent_reads_note", "partial_note", "read_failures_note",
                                 "reads_recovered_note"])
def test_notes_that_lead_every_page_stay_whole(key):
    note = "n" * srv.ONCE_MIN
    for offset in (0, 50, 100):
        assert srv._job_notes_once("1-3", offset, {key: note})[key] == note


# -- item 4: the installs typed by hand as one ready call ---------------------------------------------------------------

PACKAGE_ROWS = [{"time": "2021-01-01T00:00:00Z", "action": "install", "package": "irc-bot", "version": "1",
                 "commandline": "apt-get install irc-bot", "requested_by": "root",
                 "note": "by a command run outside the installer (apt's command line: typed by hand, or run by a "
                         "script)"},
                {"time": "2020-01-01T00:00:00Z", "action": "install", "package": "libc6", "version": "2",
                 "commandline": None, "requested_by": None, "note": None}]


def test_the_mark_is_cdexps_own_words():
    import conftest
    source = conftest.cdexp_ops_text()
    assert f'"{srv.TYPED_INSTALLS_MARK} (apt' in source.replace("\n", "")


async def test_packages_status_first_page_and_flag_carry_the_call(call, monkeypatch):
    from test_round36 import _flag_job
    _flag_job(monkeypatch, PACKAGE_ROWS, "packages", summary={"installs_by_hand": 1})
    status = await call("cdexp_job_status", job_id="1-1")
    assert status["read_with"]["arguments"]["where"] == {"note": {"contains": srv.TYPED_INSTALLS_MARK}}
    assert status["read_with"]["why"] == srv.TYPED_INSTALLS_WHY
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["read_with"] == status["read_with"]
    rows = await call("cdexp_job_results", **status["read_with"]["arguments"])
    assert [r["package"] for r in rows["rows"]] == ["irc-bot"]  # the call reads exactly the typed ones
    flag = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "installs_by_hand"][0]
    assert flag["read_with"] == status["read_with"] and flag["count"] == 1


async def test_no_call_without_installs_by_hand(call, monkeypatch):
    from test_round36 import _flag_job
    _flag_job(monkeypatch, PACKAGE_ROWS[1:], "packages", summary={"installs_by_hand": 0})
    assert "read_with" not in await call("cdexp_job_status", job_id="1-1")
    assert "read_with" not in await call("cdexp_job_results", job_id="1-1")


# -- item 5: grep after a cost refusal costs the same, and is gated alike -----------------------------------------------

async def _cost_refused(call, monkeypatch):
    from conftest import ToolFailed
    from test_round26 import _features

    async def select(*args, **kwargs):
        return [{"path": "/a.txt", "kind": "file", "size": 10}], False, True

    async def costly(*args, **kwargs):
        return "not started: this call would read 1 file, about 40 minutes"

    monkeypatch.setattr(srv, "_select", select)
    monkeypatch.setattr(srv, "_search_files_too_costly", costly)
    _features(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="secret")
    text = str(refused.value)
    return text, json.loads(text.split(srv.GREP_POINTER_COST, 1)[1])


async def test_a_cost_refusals_pointer_says_grep_is_no_faster(call, monkeypatch):
    text, pointed = await _cost_refused(call, monkeypatch)
    assert srv.GREP_POINTER + srv.GREP_POINTER_COST in text
    assert pointed["arguments"]["kind"] == "grep"


async def test_the_pointed_grep_is_refused_until_confirmed(call, monkeypatch):
    from conftest import ToolFailed
    from test_parity import _fs
    from test_round26 import _features, _post
    from test_round28 import _real_features
    _text, pointed = await _cost_refused(call, monkeypatch)
    sent = _post(monkeypatch)
    _features(monkeypatch, _real_features())
    await _fs(monkeypatch, "ntfs")
    with pytest.raises(ToolFailed) as refused:
        await call(pointed["tool"], **pointed["arguments"])
    assert srv.GREP_SAME_COST in str(refused.value) and not sent
    token = re.search(r'confirm_cost: "(cost-[0-9a-f]+)"', str(refused.value)).group(1)
    await call(pointed["tool"], **pointed["arguments"], confirm_cost=token)
    assert sent and sent[-1][1]["text"] == ["secret"]
    other = {**pointed["arguments"], "options": {**pointed["arguments"]["options"], "text": ["other"]}}
    await call(other["tool"] if "tool" in other else "cdexp_run_analysis", **other)  # another grep is not gated


async def test_a_capped_selections_pointer_is_not_gated(call, monkeypatch):
    from conftest import ToolFailed
    from test_grep import _capped
    _capped(monkeypatch, ["find-filters", "grep"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_search_files", disk="meta", volume="0", pattern="secret")
    assert srv.GREP_POINTER_COST not in str(refused.value) and not srv._grep_costly


# -- item 7: the XP DHCP offer says how to read its address rows --------------------------------------------------------

def test_the_xp_dhcp_offer_names_the_address_where():
    why = srv.NEXT_WHY["evtx-dhcp"]
    assert json.dumps(srv.ADDRESS_WHERE) in why and srv.XP_ADDRESS_WHERE in why
    assert why.index(json.dumps(srv.ADDRESS_WHERE)) < why.index(srv.XP_ADDRESS_WHERE)  # the decoded rows first
    assert srv.ADDRESS_WHERE == {"provider": {"in": ["Dhcp", "W32Time"]}, "event_id": {"in": [1007, 35]},
                                 "decoded": {"exists": True}}


async def test_the_gate_is_bound_to_the_disk_and_volume(call, monkeypatch):
    _text, pointed = await _cost_refused(call, monkeypatch)
    options = pointed["arguments"]["options"]
    assert srv._grep_binding("meta", "0", options) in srv._grep_costly
    assert srv._grep_binding("meta", "1", options) not in srv._grep_costly  # another volume's grep is not this one


# -- item 6: the unread list names a read job of another kind that read the same source; large rows read ----------------

def _clock(total, large, records, key="clock_jumps"):
    return {"analysis": "clock-changes", "result": {"rows": total}, key: {"large_records": large},
            "large_jumps": [{"records": [{"source": "s", "record": i} for i in range(records)]}]}


@pytest.mark.parametrize("job, read", [
    (_clock(27, 3, 3), True),  # every large row's record named, small rows aside
    (_clock(27, 4, 3), False),  # one large record not named
    (_clock(27, 3, 3, key="clock_jumps_at_least"), False),  # not every row counted
    (_clock(3, 0, 3), True),  # r1214's rule: every row named
    (_clock(27, 0, 0), False),  # no large row at all: nothing named, nothing read
    ({**_clock(27, 3, 3), "large_jumps_left_out": 1}, False),
    ({**_clock(27, 3, 3), "analysis": "evtx"}, False),
])
def test_large_rows_named_count_as_read(job, read):
    assert srv._jumps_cover_rows(job) is read


def _listed(*jobs):
    return [{"id": n, "kind": "analysis", "status": "done", "analysis": kind, "result": {"rows": 5}}
            for n, kind in jobs]


def test_an_unread_prefetch_names_the_read_launched_job(monkeypatch):
    monkeypatch.setattr(srv, "_runs", {"7-1": ("pc", "2", "prefetch", {}), "7-2": ("pc", "2", "launched", {}),
                                       "7-3": ("pc", "3", "launched", {})})
    monkeypatch.setattr(srv, "_results_read", {"7-2": True, "7-3": True})
    unread, _ = srv._unread_split(_listed((1, "prefetch"), (2, "launched"), (3, "launched")), 7)
    assert unread[0]["job_id"] == "7-1" and unread[0]["read_in_part_by"] == ["7-2"]  # 7-3 is another volume
    monkeypatch.setattr(srv, "_results_read", {"7-3": True})
    unread, _ = srv._unread_split(_listed((1, "prefetch"), (2, "launched"), (3, "launched")), 7)
    assert [u for u in unread if u["job_id"] == "7-1"][0].get("read_in_part_by") is None  # 7-2 not read


def test_read_in_part_note_says_the_job_stays_unread():
    assert "were not read" in srv.READ_IN_PART_NOTE and set(srv.READ_IN_PART_KINDS) == {"prefetch", "execution",
                                                                                         "jumplists"}


async def test_cdexp_flagged_gives_the_note(call, monkeypatch):
    from test_round36 import _flag_job
    _flag_job(monkeypatch, [{"program": "a.exe"}], "prefetch", n=2)
    srv._runs["1-2"] = ("pc", "2", "launched", {})
    srv._results_read["1-2"] = True
    out = await call("cdexp_flagged")
    entry = [u for u in out["unread"] if u["job_id"] == "1-1"][0]
    assert entry["read_in_part_by"] == ["1-2"] and out["read_in_part_by_note"] == srv.READ_IN_PART_NOTE


# -- item 8: a table page stopped by the budget names its heaviest field ------------------------------------------------

def test_a_stopped_table_names_the_heaviest_field():
    page = [{"path": f"/p{i}", "size": i, "carved": "x" * 300, "_display": {"path": "y" * 900}} for i in range(10)]
    out = srv._budget_stop(10, 40, True, page)
    heavy = srv._heaviest_field(page)
    assert heavy[0] == "carved"  # never path, never the server's own _display
    assert out["stopped_note"].endswith(srv.ENTRIES_FIELD_SENTENCE.format(field="carved", share=heavy[1],
                                                                          fit=min(heavy[2], 40)))
    assert srv.ENTRIES_TABLE_SENTENCE not in out["stopped_note"]
    assert "takes the most bytes" not in srv._budget_stop(10, 40, False, page)["stopped_note"]  # objects: table first
    assert srv._budget_stop(40, 40, True, page) == {}
    assert srv._budget_stop(10, 12, True, page)["stopped_note"].endswith(f"would hold about {min(heavy[2], 12)}")
    assert heavy[2] > 12  # so the cap at what was asked shows
    assert srv._heaviest_field([{"path": "/a"}]) is None


async def test_find_as_a_table_says_it(call, monkeypatch):
    rows = [{"path": f"/f{i}", "name": f"f{i}", "kind": "file", "ref": i, "deleted": False, "size": i,
             "mtime": "2021-01-01T00:00:00Z", "btime": "2021-01-01T00:00:00Z", "carved": "c" * 400}
            for i in range(300)]
    from test_unread_slack import _ls
    _ls(monkeypatch, {}, [], rows=rows)
    out = await call("cdexp_ls", disk="ntfs", volume="0", path="/", limit=300, rows_as="table")
    assert out["stopped"] == "page_budget" and "carved takes the most bytes here" in out["stopped_note"]
    _ls(monkeypatch, {}, [], rows=[{**r, "deleted": True} for r in rows])
    gone = await call("cdexp_ls", disk="ntfs", volume="0", path="/", limit=300, rows_as="table", deleted="only")
    assert gone["stopped"] == "page_budget" and "carved takes the most bytes here" in gone["stopped_note"]


# -- item 10: a wholly wide exif gives a find of its pictures -----------------------------------------------------------

async def test_a_wide_exif_alone_gives_a_find_of_its_pictures(monkeypatch):
    async def size(_d, _v):
        return 10 << 30

    async def waits(_d):
        return False

    monkeypatch.setattr(srv, "_volume_size", size)
    monkeypatch.setattr(srv, "_source_waits", waits)
    text = await srv._too_costly("pc", "2", "exif", {"path": "/Users/u"})
    call = json.loads(text.split("or files: ", 1)[1].rsplit(". To run it anyway", 1)[0])
    assert call == {"tool": "cdexp_find", "arguments": {"disk": "pc", "volume": "2", "pattern": "*.jpg",
                                                       "under": "/Users/u", "deleted": "exclude", "limit": 1000,
                                                       "fields": ["path", "size", "mtime"]}}
    mixed = await srv._too_costly("pc", "2", "exif", {"path": ["/Users/u", "/DCIM"]})
    assert "find_call" not in mixed  # others remain: they are the narrower call
    doc = await srv._too_costly("pc", "2", "doc-meta", {"by_content": True, "path": "/Users/u"})
    assert "find_call" not in doc


# -- item 11: results of a running job are its status, not an error -----------------------------------------------------

async def test_results_of_a_running_job_give_its_status(call, monkeypatch):
    from test_round26 import _job
    _job(monkeypatch, [{"a": 1}], "evtx", ["evtx"])

    async def get(*segments, params=None):
        raise srv.CdexpApiError(409, "not_ready", "the job has no result yet")

    async def status(job_id, wait_seconds=0, ctx=None):
        return {"id": job_id, "status": "running", "progress": 0.5}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "cdexp_job_status", status)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["not_ready"] is True and out["not_ready_note"] == srv.NOT_READY_NOTE and out["status"] == "running"

    async def ended(job_id, wait_seconds=0, ctx=None):
        return {"id": job_id, "status": "error"}

    async def job(job_id):
        return {"id": job_id, "status": "error", "message": "boom"}

    monkeypatch.setattr(srv, "cdexp_job_status", ended)
    monkeypatch.setattr(srv, "_job", job)
    from conftest import ToolFailed
    with pytest.raises(ToolFailed):
        await call("cdexp_job_results", job_id="1-1")


# -- item 12: small ones -----------------------------------------------------------------------------------------------

async def test_dropped_null_leads_a_where_page(call, monkeypatch):
    from test_round26 import _job
    _job(monkeypatch, [{"a": None, "n": i} for i in range(3)] + [{"a": "x", "n": 9}], "evtx", ["evtx"])
    out = await call("cdexp_job_results", job_id="1-1", where={"a": {"not": "y"}})
    keys = [k for k in out if k != "_untrusted"]
    assert keys[0] == "dropped_null" and out["dropped_null"] == {"a": 3}


def test_doc_meta_names_its_options_types():
    with pytest.raises(srv.ToolError, match=r"by_content \(true or false\).*preview \(characters, 1 to 65536\)"):
        srv._check_options("doc-meta", {"bogus": True}, set())  # deleted has its own refusal (r1217, item 10)
    assert set(srv.OPTION_TYPES["doc-meta"]) == set(srv.ANALYSIS_OPTIONS["doc-meta"])


def test_xp_where_reads_providers_whole():
    assert srv.XP_WHERE == {"provider": {"in": ["Dhcp", "W32Time"]}}
    tests = srv._where_tests(srv.XP_WHERE)
    keep = [r for r in ({"provider": "Dhcp"}, {"provider": "w32time"}, {"provider": "Microsoft-Windows-Dhcp-Client"})
            if all(srv._passes(srv._cell(r, k), t) for k, t in tests.items())]
    assert keep == [{"provider": "Dhcp"}, {"provider": "w32time"}]


def test_min_run_below_the_granularity_says_how():
    with pytest.raises(srv.ToolError, match="give granularity too"):
        srv._check_nonzero({"min_run": 2048})


# -- cdexp 832936f7 and d6131f1e: clock_corrected on evtx and prefetch; collapse folds "message repeated" -----------------

@pytest.mark.parametrize("kind", ["evtx", "prefetch"])
async def test_clock_corrected_on_evtx_and_prefetch_needs_its_feature(call, monkeypatch, kind):
    from conftest import ToolFailed
    from test_round22 import _runs
    _runs(monkeypatch, 1 << 30, [kind, "evtx-sort"])
    with pytest.raises(ToolFailed, match="clock-corrected-evtx-prefetch"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind=kind, options={"clock_corrected": True})
    started = _runs(monkeypatch, 1 << 30, [kind, srv.CLOCK_CORRECTED_EP_FEATURE])
    await call("cdexp_run_analysis", disk="meta", volume="0", kind=kind, options={"clock_corrected": True})
    assert started[-1] == {"clock_corrected": True}
    with pytest.raises(ToolFailed, match=f"{kind} clock_corrected: true or false"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind=kind, options={"clock_corrected": "yes"})


def test_prefetch_list_reads_no_run_time_to_correct():
    with pytest.raises(srv.ToolError, match="list reads none"):
        srv._check_r1203_options("prefetch", {"clock_corrected": True, "list": True})
    srv._check_r1203_options("prefetch", {"clock_corrected": False, "list": True})


def test_the_windows_note_and_the_help_point_at_clock_corrected():
    assert "journal and lnk, its srum-clock-corrected srum, take options clock_corrected: true" in srv.CLOCK_WINDOWS_NOTE
    assert "clock-corrected-evtx-prefetch" in srv.EVTX_IDS_NOTE and len(srv.ANALYSIS_HELP["evtx"]) < 1300
    assert "clock-corrected-evtx-prefetch" in srv.ANALYSIS_HELP["prefetch"]
    # cdexp d6131f1e's folding never fired on real logs (fixed in c24ae209, after stable-20261215): not said.
    assert "text-logs-collapse-repeated" not in srv.ANALYSIS_HELP["text-logs"]
