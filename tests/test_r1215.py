"""Round r1215's server items (scores/r1215, section 4a), one block each."""
from __future__ import annotations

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
    assert "large_jumps" not in out["job"] and out["job"]["large_jumps_given"] == 1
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


@pytest.mark.parametrize("value, ok", [
    ("3", True), ("x" * 64, True), ("x" * 65, False), (LONG_STORE + "#3", True), (LONG_STORE + "#" + "9" * 64, True),
    (LONG_STORE + "#" + "9" * 65, False), ("/" + "s" * 4095 + "#3", True), ("/" + "s" * 4096 + "#3", False),
    (" " * 70 + "#3", False), ("y" * 70 + "#", False), (" ", False), (3, False)])
def test_a_message_value_is_checked_as_cdexp_checks_it(value, ok):
    assert srv._mail_message_ok(value) is ok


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
