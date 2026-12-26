"""Fixes from eval round 37: cdexp_flagged flags failed logins, packages installed by hand, recovered documents,
recovered files whose type does not fit their name, Linux accounts with sudo rules and hashes found in two jobs;
unread_jobs rides on cdexp_list_jobs and each finished job's status; a capped where says first that rows were left
unread; a where that leaves out nothing says so; protected registry values say their text view is no password. From
the review of 16db817: a page with no rows reads no job, one clock change logged twice counts once, the sign-in and
form POST notes say what they count, a few drive rows given whole point at no rest, cdexp_flagged pages its flags,
and the journal's "N of M" names M's records."""
from __future__ import annotations

import json

import pytest
from test_round26 import EVIDENCE, STICKY
from test_round28 import _analysis, _generation, _jobs_listed
from test_round36 import CLOCK_ROWS, _exchange, _flag_job, _fresh, _place  # noqa: F401

import clouddiskexplorer_mcp.server as srv


# -- Review of 16db817 (1): a page with no rows reads no job -----------------------------------------------------------

async def test_a_where_matching_nothing_leaves_the_job_unread(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS * 4, "clock-changes")
    page = await call("cdexp_job_results", job_id="1-1", where={"source": "no such source"})
    assert page["rows"] == [] and page["matched"] == 0
    assert [u["job_id"] for u in (await call("cdexp_flagged"))["unread"]] == ["1-1"]


async def test_an_offset_past_the_end_leaves_the_job_unread(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS * 4, "clock-changes")
    assert (await call("cdexp_job_results", job_id="1-1", offset=500))["rows"] == []
    assert [u["job_id"] for u in (await call("cdexp_flagged"))["unread"]] == ["1-1"]
    await call("cdexp_job_results", job_id="1-1", offset=19)
    assert "unread" not in await call("cdexp_flagged")


# -- Review of 16db817 (2): one change logged by Kernel-General 1 and 4616 is one --------------------------------------

def _change(source: str, old: str, new: str, jump: float) -> dict:
    return {"logged": new, "old_time": old, "new_time": new, "jump_seconds": jump, "large": abs(jump) > 60,
            "source": source, "process": EVIDENCE}


TWICE = [_change("System log, Kernel-General 1", "2021-04-29T19:58:39Z", "2021-04-30T00:58:41Z", 18002.0),
         _change(srv.CLOCK_4616_SOURCE, "2021-04-29T19:58:39Z", "2021-04-30T00:58:41Z", 18002.0),
         _change("System log, Kernel-General 1", "2021-04-30T01:00:00Z", "2021-04-29T20:00:00Z", -18000.0)]


async def test_one_change_in_two_logs_counts_once(call, monkeypatch):
    _flag_job(monkeypatch, TWICE, "clock-changes")
    status = await call("cdexp_job_status", job_id="1-1")
    assert status["clock_jumps"] == {"forward": 1, "back": 1, "large_records": 3, "security_4616": 1}
    assert "each logged change once" in srv.CLOCK_JUMPS_NOTE and "large_records" in srv.CLOCK_JUMPS_NOTE


async def test_a_change_seen_again_past_the_first_rows_is_still_one(call, monkeypatch):
    small = {"logged": "x", "jump_seconds": 0.5, "large": False, "source": "System log, Kernel-General 1"}
    later = _change("System log, Kernel-General 1", "2021-05-01T00:00:00Z", "2021-05-01T02:00:00Z", 7200.0)
    _flag_job(monkeypatch, [TWICE[0]] + [small] * 250 + [TWICE[1], later], "clock-changes")
    out = await call("cdexp_flagged")  # the same change on two pages is one; another past the first page counts
    assert [_place(i) for i in out["flagged"]] == [{"flag": "clock_large_jumps", "forward": 2, "back": 0,
                                                    "large_records": 3, "security_4616": 1}]


# -- Review of 16db817 (3, 4, 7): the notes say what they count --------------------------------------------------------

def test_the_sign_in_note_says_what_it_matches():
    assert "names a sign-in" not in srv.LOGIN_NAMES_NOTE
    assert "contains one of login, logon" in srv.LOGIN_NAMES_NOTE
    assert "often a sign-in or sign-up page, or a link to one" in srv.LOGIN_NAMES_NOTE


def test_the_form_posts_note_says_what_cdexp_previews_and_what_the_where_also_gives():
    note = srv.FORM_POSTS_NOTE
    assert "only an urlencoded body" in note and "a multipart body has no preview" in note
    assert "POST whose form body is empty" in note and "(its response's)" in note
    tests = srv._where_tests(srv.FORM_POSTS_WHERE)
    others = [_exchange("POST /empty", "application/x-www-form-urlencoded", size=0),
              _exchange("POST /api", "application/json", response="application/x-www-form-urlencoded")]
    for row in others:  # the where gives them, and they are not counted: as the note now says
        assert all(srv._passes(srv._cell(row, k), t) for k, t in tests.items()) and not srv._form_post_row(row)


def test_the_journal_note_names_ms_records():
    assert "version 2 and 3 records" in srv.JOURNAL_LISTED_NOTE and "version 4" in srv.JOURNAL_LISTED_NOTE
    assert "every record in the volume's change journal" not in srv.JOURNAL_LISTED_NOTE


# -- Review of 16db817 (5): a few shadow-copy drive rows given whole point at no rest ----------------------------------

async def test_a_few_drive_rows_given_whole_point_at_no_rest(call, monkeypatch):
    rows = [{"source": "snapshot.db", "path": f"/{EVIDENCE}/{i}.docx"} for i in range(3)]
    _flag_job(monkeypatch, rows, "google-drive", volume="2@vss1")
    assert len((await call("cdexp_job_status", job_id="1-1"))["rows_here"]) == 3
    again = await call("cdexp_job_status", job_id="1-1")
    assert "rows_here" not in again and again["rows_here_note"] == srv.DRIVE_ROWS_GIVEN_ALL_NOTE.format(n=3)
    assert "offset" not in again["rows_here_note"]
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["rows_here_given_note"] == srv.DRIVE_ROWS_REPEAT_ALL_NOTE.format(n=3)


async def test_many_drive_rows_still_point_at_the_rest(call, monkeypatch):
    rows = [{"source": "snapshot.db", "path": f"/{EVIDENCE}/{i}.docx"} for i in range(48)]
    _flag_job(monkeypatch, rows, "google-drive", volume="2@vss1")
    await call("cdexp_job_status", job_id="1-1")
    again = await call("cdexp_job_status", job_id="1-1")
    assert again["rows_here_note"] == srv.DRIVE_ROWS_GIVEN_NOTE.format(n=20)


# -- Review of 16db817 (6): cdexp_flagged pages its flags ---------------------------------------------------------------

async def test_flagged_pages_its_flags_by_offset(call, monkeypatch):
    _flag_job(monkeypatch, [{"source": STICKY, "text": "x"}], "sticky-notes", n=400)
    seen, offset = [], 0
    for _ in range(20):
        out = await call("cdexp_flagged", offset=offset)
        assert srv._sent_bytes(out) <= srv.PAGE_BUDGET
        seen += [i["job_id"] for i in out["flagged"]]
        if "next_offset" not in out:
            break
        assert out["next_offset"] == offset + len(out["flagged"]) and out["flagged"]
        offset = out["next_offset"]
    assert seen == [f"1-{i}" for i in range(1, 401)]
    assert "offset: next_offset" in srv.FLAGGED_LEFT_OUT_NOTE


async def test_a_flagged_page_that_fits_has_no_next_offset(call, monkeypatch):
    _flag_job(monkeypatch, [{"source": STICKY, "text": "x"}], "sticky-notes", n=3)
    out = await call("cdexp_flagged", offset=1)
    assert [i["job_id"] for i in out["flagged"]] == ["1-2", "1-3"] and out["flagged_total"] == 3
    assert "next_offset" not in out


# -- Round 37, item 1: flags on the Linux server and the removable media ------------------------------------------------

async def test_failed_logins_are_flagged_from_the_summary(call, monkeypatch):
    summary = {"notes": [], "failed_logins": [{"user": EVIDENCE, "from": "10.0.0.1", "attempts": 1298},
                                              {"user": "root", "from": EVIDENCE, "attempts": 3}]}
    _flag_job(monkeypatch, [{"kind": "login", "user": EVIDENCE}], "logins", summary=summary)
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == [{"flag": "failed_logins", "most_attempts": 1298,
                                                    "attempts_listed": 1301, "pairs_listed": 2}]
    assert out["notes"] == {"failed_logins": srv.FLAG_NOTES["failed_logins"]} and EVIDENCE not in json.dumps(out)


async def test_logins_without_failures_are_no_flag(call, monkeypatch):
    _flag_job(monkeypatch, [{"kind": "login"}], "logins", summary={"notes": [], "failed_logins": []})
    assert (await call("cdexp_flagged"))["flagged"] == []


@pytest.mark.parametrize("analysis, summary, flag", [
    ("packages", {"installs_by_hand": 2}, {"flag": "installs_by_hand", "count": 2,  # round r1215, item 4: and its call
                                           **srv._typed_installs_read("1-1", {"installs_by_hand": 2})}),
    ("doc-meta", {"recovered": 17, "recovered_read": 17}, {"flag": "recovered_documents", "count": 17}),
])
async def test_summary_counts_are_flagged(call, monkeypatch, analysis, summary, flag):
    _flag_job(monkeypatch, [{"package": EVIDENCE}], analysis, summary={"notes": [], **summary})
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == [flag] and flag["flag"] in out["notes"]


@pytest.mark.parametrize("analysis, summary", [("packages", {"installs_by_hand": 0}),
                                               ("doc-meta", {"recovered": 0}), ("logins", {"installs_by_hand": 2}),
                                               ("doc-meta", {"recovered": True})])
async def test_nothing_in_the_summary_is_no_flag(call, monkeypatch, analysis, summary):
    _flag_job(monkeypatch, [{"x": 1}], analysis, summary={"notes": [], **summary})
    assert (await call("cdexp_flagged"))["flagged"] == []


ORPHANS = [{"name": EVIDENCE + ".amr", "kind": "file", "file_type": "doc", "type_mismatch": "a Word document, not .amr"},
           {"name": "b.txt", "kind": "file", "file_type": "text", "type_mismatch": None},
           {"name": "c.db", "kind": "file", "file_type": "xls", "type_mismatch": "an Excel workbook, not .db"},
           {"name": "D", "kind": "dir", "file_type": None, "type_mismatch": "x"},
           {"name": "e", "kind": "file", "file_type": None, "type_mismatch": " "}]


@pytest.mark.parametrize("analysis", ["fat-orphans", "udf-history", "ext-deleted"])  # review of 349f274 (D1)
async def test_recovered_type_mismatches_are_flagged(call, monkeypatch, analysis):
    _flag_job(monkeypatch, ORPHANS, analysis)
    status = await call("cdexp_job_status", job_id="1-1")
    assert status["type_mismatches"] == 2 and status["type_mismatches_note"] == srv.TYPE_MISMATCHES_NOTE
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == [{"flag": "recovered_type_mismatches", "count": 2}]
    assert EVIDENCE not in json.dumps(out)
    tests = srv._where_tests(srv.TYPE_MISMATCH_WHERE)  # the where reads every one counted
    kept = [r for r in ORPHANS if all(srv._passes(srv._cell(r, k), t) for k, t in tests.items())]
    assert all(r in kept for r in ORPHANS if srv._mismatch_row(r))


async def test_recovered_files_that_fit_their_names_are_no_flag(call, monkeypatch):
    _flag_job(monkeypatch, ORPHANS[1:2], "fat-orphans")
    assert (await call("cdexp_flagged"))["flagged"] == []


LINUX = {"system": "linux", "users": [{"name": "root", "sudo": [{"rule": EVIDENCE}]},
                                      {"name": EVIDENCE, "sudo": [{"rule": "x"}]}, {"name": "www-data", "sudo": []},
                                      {"name": "nobody"}]}


async def test_linux_accounts_with_sudo_are_flagged(call, monkeypatch):
    found = {"found": [LINUX]}

    async def findings(*args, before_trim=None, **kwargs):
        data = json.loads(json.dumps(found))
        if before_trim is not None:  # the flags are counted before the page's cut (review of the 2026-11-12 work)
            before_trim(data)
        return data

    monkeypatch.setattr(srv, "_windows_findings", findings)
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])
    await call("cdexp_accounts", disk="srv", volume="1")
    out = await call("cdexp_flagged")
    assert out["flagged"] == [{"tool": "cdexp_accounts", "disk": "srv", "volume": "1", "flag": "sudo_accounts",
                               "count": 1}]  # review of 349f274 (D2): root is not counted
    assert out["notes"] == {"sudo_accounts": srv.FLAG_NOTES["sudo_accounts"]} and EVIDENCE not in json.dumps(out)
    found["found"] = [{**LINUX, "users": LINUX["users"][2:]}]  # the place read again, with none: the flag goes
    await call("cdexp_accounts", disk="srv", volume="1")
    assert (await call("cdexp_flagged"))["flagged"] == []


async def _match(call, monkeypatch, remembered: tuple[str, ...]):
    rows = {"1": [{"path": "/a/" + EVIDENCE, "size": 9, "sha256": "a" * 64}],
            "2": [{"path": "/b/x.amr", "size": 9, "sha256": "a" * 64}, {"path": "/c", "size": 1, "sha256": "b" * 64}]}

    async def job_in(job_id):
        return job_id.split("-")[1]

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [], {}
        page = rows[segments[1]][params["offset"]:]
        return {"rows": page, "total": len(rows[segments[1]])}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    for job_id in remembered:
        srv._remember_run(job_id, "rm2", "0", "fat-orphans", {})
    assert (await call("cdexp_match_hashes", job_ids=["1-1", "1-2"]))["groups_across_jobs"] == 1
    return await call("cdexp_flagged")


async def test_hashes_across_jobs_are_flagged(call, monkeypatch):
    out = await _match(call, monkeypatch, ("1-1", "1-2"))
    assert out["flagged"] == [{"tool": "cdexp_match_hashes", "job_ids": ["1-1", "1-2"], "flag": "hashes_across_jobs",
                               "count": 1}]
    assert EVIDENCE not in json.dumps(out)
    _generation(monkeypatch, 2)  # another cdexp gui: those job IDs name other jobs now
    assert (await call("cdexp_flagged"))["flagged"] == []


async def test_hashes_across_jobs_this_server_did_not_start_are_no_flag(call, monkeypatch):
    assert (await _match(call, monkeypatch, ("1-1",)))["flagged"] == []


# -- Round 37, item 2: unread_jobs on cdexp_list_jobs and each finished status -----------------------------------------

async def test_unread_jobs_ride_on_list_jobs_and_finished_statuses(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS * 2, "clock-changes", n=3)  # more than rows_here gives: a status reads none
    listed = await call("cdexp_list_jobs")
    assert listed["unread_jobs"] == 3 and listed["unread_jobs_note"] == srv.UNREAD_JOBS_NOTE
    status = await call("cdexp_job_status", job_id="1-1")  # (the fake client shows every job as 1-1)
    assert status["unread_jobs"] == 2  # the others: never the job shown
    srv._mark_read("1-2")
    assert (await call("cdexp_job_status", job_id="1-1"))["unread_jobs"] == 1
    assert EVIDENCE not in json.dumps({k: v for k, v in status.items() if k.startswith("unread")})


async def test_unread_jobs_ride_on_a_finished_run(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS * 2, "clock-changes", n=2)
    started_job = {"id": "1-2", "kind": "analysis", "status": "done", "analysis": "clock-changes", "disk": "pc",
                   "volume": "2", "result": {"rows": 10}}

    async def post(*segments, body=None):
        return {"job": started_job}

    async def with_job(started):
        return {"job": started_job}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_with_job", with_job)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="clock-changes")
    assert out["unread_jobs"] == 1 and out["unread_jobs_note"] == srv.UNREAD_JOBS_NOTE  # 1-1, not the run itself


async def test_no_unread_jobs_no_pointer(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")
    assert "unread_jobs" not in await call("cdexp_job_status", job_id="1-1")  # only itself unread
    await call("cdexp_job_results", job_id="1-1")
    assert "unread_jobs" not in await call("cdexp_list_jobs")


async def test_a_running_job_status_carries_no_unread_count(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes", n=2)
    _jobs_listed(monkeypatch, [{**_analysis(1, "clock-changes", "running")},
                               {**_analysis(2, "clock-changes"), "result": {"rows": 5}}])
    assert "unread_jobs" not in await call("cdexp_job_status", job_id="1-1")


# -- Round 37, item 3: a capped where says first that rows were left unread --------------------------------------------

async def test_a_capped_where_says_first_that_rows_were_not_read(call, monkeypatch):
    rows = [{"n": i, "path": "/tmp/a" if i < 45 else "/Users/x/" + EVIDENCE} for i in range(50)]
    _flag_job(monkeypatch, rows, "journal")
    monkeypatch.setattr(srv, "RESULT_MAX", 10)
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 20)
    out = await call("cdexp_job_results", job_id="1-1", where={"path": "/"})
    assert out["capped"] and out["next_rows_from"] == 20 and out["rows_not_read"] == 30
    assert out["rows_not_read_note"] == srv.ROWS_NOT_READ_NOTE.format(first=0, last=19, total=50, next=20)
    assert list(out)[1:3] == ["rows_not_read", "rows_not_read_note"]  # first, after _untrusted
    count = await call("cdexp_job_results", job_id="1-1", where={"path": "/"}, count_only=True)
    assert list(count)[0] == "rows_not_read"
    rest = await call("cdexp_job_results", job_id="1-1", where={"path": "/"}, rows_from=40)
    assert "rows_not_read" not in rest and not rest["capped"]


async def test_a_where_over_every_row_has_no_rows_not_read(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")
    assert "rows_not_read" not in await call("cdexp_job_results", job_id="1-1", where={"large": True})


# -- Round 37, item 4: a where that leaves out nothing -----------------------------------------------------------------

async def test_a_where_that_leaves_out_nothing_says_so(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")
    out = await call("cdexp_job_results", job_id="1-1", where={"source": {"not": "no such source"}})
    assert out["matched"] == out["rows_read"] == 5 and out["where_kept_all_note"] == srv.WHERE_KEPT_ALL_NOTE
    some = await call("cdexp_job_results", job_id="1-1", where={"large": True})
    assert some["matched"] == 3 and "where_kept_all_note" not in some
    assert "where_kept_all_note" not in await call("cdexp_job_results", job_id="1-1")  # no where


# -- Round 37, item 5: protected registry values -----------------------------------------------------------------------

def _hive(monkeypatch, values_at):
    real_get = srv.client.get

    async def stub(*segments, params=None):
        if segments[-1] == "registry":
            at = params.get("key") or "/".join(json.loads(params.get("segments") or "[]"))
            return {"key": at, "written": None, "subkeys": [{"name": "Storage2", "written": None}]
                    if at.endswith("IntelliForms") else [], "values": values_at(at)}, {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", stub)


PASSWORD2 = (b"\x01\x02" + "pop.sbcglobal.net".encode("utf-16-le") + b"\x00\x00\xbf\xed").hex()


async def test_an_outlook_express_password2_says_it_is_protected(call, monkeypatch):
    _hive(monkeypatch, lambda at: [{"name": "POP3 Password2", "type": "REG_BINARY", "data": PASSWORD2},
                                   {"name": "SMTP Password2", "type": "REG_BINARY", "data": "00"},
                                   {"name": "POP3 Server", "type": "REG_SZ", "data": "x"},
                                   {"name": "Password", "type": "REG_BINARY", "data": PASSWORD2}])
    values = (await call("cdexp_registry", disk="ntfs", volume="0", hive="/NTUSER.DAT",
                         key="Software/Microsoft/Internet Account Manager/Accounts/00000001"))["values"]
    assert values[0]["utf16_text"] == "pop.sbcglobal.net" and values[0]["protected_note"] == srv.PROTECTED_NOTE
    assert values[1]["protected_note"] == "the same note as values[0].protected_note"  # the page's own dedup
    assert "protected_note" not in values[2] and "protected_note" not in values[3]
    assert "not a decoded password" in srv.PROTECTED_NOTE


async def test_intelliforms_and_protected_storage_values_say_so(call, monkeypatch):
    _hive(monkeypatch, lambda at: [{"name": "A1B2", "type": "REG_BINARY", "data": "0102"}])
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/NTUSER.DAT",
                     key="Software\\Microsoft\\Internet Explorer\\IntelliForms\\Storage2")
    assert out["values"][0]["protected_note"] == srv.PROTECTED_NOTE
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/NTUSER.DAT",
                     key="Software/Microsoft/Protected Storage System Provider/S-1-5-21-1/Data")
    assert out["values"][0]["protected_note"] == srv.PROTECTED_NOTE
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/NTUSER.DAT",
                     key="Software/Microsoft/Internet Explorer/IntelliForms", subkey_values=True)
    assert "protected_note" not in out["values"][0]  # the key above the stores
    assert out["subkeys"][0]["values"][0]["protected_note"] == srv.PROTECTED_NOTE  # its Storage2 subkey's
    out = await call("cdexp_registry", disk="ntfs", volume="0", hive="/NTUSER.DAT",
                     key="Software/Microsoft/Storage2")
    assert "protected_note" not in out["values"][0]
