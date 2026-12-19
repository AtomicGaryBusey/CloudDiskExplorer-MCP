"""Fixes from eval round 36: cdexp_flagged lists finished jobs whose rows were never read, and flags large clock jumps,
sign-in pages visited and form POSTs; a finished XP evtx job (and the XP offer a run covers) reads with the where that
keeps W32Time; a shadow copy's google-drive rows_here is given once per job; a journal's "N of M records listed" is
said to be no cap. From the review of 92e87d8: empty google-drive jobs are no finding, a run of unknown status covers
nothing, cdexp_flagged's deadline bounds each check, and its result fits a page."""
from __future__ import annotations

import asyncio
import json
import time

import pytest
from test_round26 import EVIDENCE, STICKY, Volume, _done, _features, _job
from test_round28 import _analysis, _generation, _jobs_listed
from test_round30 import SYSEVENT

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_burn_seen", "_probed_pace", "_burn_files_cache", "_flag_checked"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


def _flag_job(monkeypatch, rows, analysis, features=(), volume="2", summary=None, n=1, files=(), entries=(),
              options=None, listed_rows=None):
    """n finished jobs (1-1 .. 1-n) of `analysis` on pc / volume that this server started, each holding rows."""
    _job(monkeypatch, rows, analysis, list(features) or [analysis],
         Volume(volumes=(volume,), files=files, entries=entries), place=("pc", volume), summary=summary)
    _generation(monkeypatch)
    listed = []
    for i in range(1, n + 1):
        srv._remember_run(f"1-{i}", "pc", volume, analysis, options or {})
        srv._remember_options(f"1-{i}", options or {})
        listed.append({**_analysis(i, analysis, "done", volume=volume),
                       "result": {"rows": len(rows) if listed_rows is None else listed_rows}})
    _jobs_listed(monkeypatch, listed)


def _place(item: dict) -> dict:
    # large_jumps (round r1109) is tested in test_r1109.py.
    # Round r1215, item 1: once the status gave them, the flag counts them (large_jumps_given), tested in test_r1215.py.
    return {k: v for k, v in item.items() if k not in ("job_id", "kind", "disk", "volume", "large_jumps",
                                                         "large_jumps_left_out", "large_jumps_given",
                                                         "large_jumps_given_note",
                                                         # Round r1221, item 1: tested in test_r1221.py.
                                                         "forward_jumps", "forward_jumps_note")}


# -- 1a: unread jobs ---------------------------------------------------------------------------------------------------

CLOCK_ROWS = [
    {"logged": "2021-04-29T19:00:00Z", "jump_seconds": 3600.0, "large": True, "source": "System log, Kernel-General 1",
     "process": EVIDENCE},
    {"logged": "2021-04-29T19:00:00Z", "jump_seconds": 3600.0, "large": True, "source": srv.CLOCK_4616_SOURCE,
     "process": EVIDENCE},
    {"logged": "2021-04-29T20:00:00Z", "jump_seconds": -7200.0, "large": True, "source": "System log, Kernel-General 1"},
    {"logged": "2021-04-29T21:00:00Z", "jump_seconds": 0.5, "large": False, "source": srv.CLOCK_4616_SOURCE},
    {"logged": "2021-04-29T22:00:00Z", "jump_seconds": None, "large": False, "source": "System log, Kernel-General 1"},
]


async def test_a_finished_job_never_read_is_listed_unread(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS * 4, "clock-changes")
    out = await call("cdexp_flagged")
    assert out["unread"] == [{"job_id": "1-1", "kind": "clock-changes", "disk": "pc", "volume": "2", "rows": 20}]
    assert out["unread_note"] == srv.UNREAD_NOTE and EVIDENCE not in json.dumps(out)
    await call("cdexp_job_status", job_id="1-1")  # a status is no read of the rows
    assert (await call("cdexp_flagged"))["unread"][0]["job_id"] == "1-1"
    await call("cdexp_job_results", job_id="1-1", columns_only=True)
    await call("cdexp_job_results", job_id="1-1", count_only=True)
    assert "unread" in await call("cdexp_flagged")  # repeated runs (2026-11-03): a distinct page is a read now
    await call("cdexp_job_results", job_id="1-1", where={"large": True}, limit=1)
    out = await call("cdexp_flagged")
    assert "unread" not in out and "unread_note" not in out


async def test_a_plain_page_counts_as_read(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")
    await call("cdexp_job_results", job_id="1-1", offset=3, limit=1)
    assert "unread" not in await call("cdexp_flagged")


async def test_result_text_counts_as_read(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def download(*args, **kwargs):
        return b"a,b\n", False

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "download", download)
    await call("cdexp_job_result_text", job_id="1-1", format="csv")
    assert "unread" not in await call("cdexp_flagged")


async def test_rows_given_on_a_shown_result_count_as_read(call, monkeypatch):
    _flag_job(monkeypatch, [{"source": STICKY, "text": "x"}], "sticky-notes")
    await call("cdexp_flagged")  # its own check of the job shows nothing: still unread
    assert (await call("cdexp_flagged"))["unread"][0]["job_id"] == "1-1"
    out = await call("cdexp_job_status", job_id="1-1")
    assert out["rows_here"]
    assert "unread" not in await call("cdexp_flagged")


async def test_an_empty_job_or_one_started_elsewhere_is_not_unread(call, monkeypatch):
    _flag_job(monkeypatch, [], "clock-changes")
    assert "unread" not in await call("cdexp_flagged")
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")
    srv._runs.clear()
    assert "unread" not in await call("cdexp_flagged")


# -- 1b: large clock jumps and 4616 ------------------------------------------------------------------------------------

async def test_clock_changes_flags_large_jumps_and_4616(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")
    status = await call("cdexp_job_status", job_id="1-1")
    assert status["clock_jumps"] == {"forward": 2, "back": 1, "large_records": 3, "security_4616": 2}
    assert status["clock_jumps_note"] == srv.CLOCK_JUMPS_NOTE
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == [{"flag": "clock_large_jumps", "forward": 2, "back": 1,
                                                    "large_records": 3, "security_4616": 2}]
    assert out["notes"] == {"clock_large_jumps": srv.CLOCK_JUMPS_NOTE} and EVIDENCE not in json.dumps(out)
    tests = srv._where_tests(srv.CLOCK_JUMPS_WHERE)
    assert [r for r in CLOCK_ROWS if all(srv._passes(srv._cell(r, k), t) for k, t in tests.items())] == CLOCK_ROWS[:3]


async def test_small_clock_changes_alone_are_no_flag(call, monkeypatch):
    _flag_job(monkeypatch, [CLOCK_ROWS[4], {**CLOCK_ROWS[3], "source": "System log, Kernel-General 1"}],
              "clock-changes")
    assert (await call("cdexp_flagged"))["flagged"] == []


async def test_a_4616_alone_is_a_flag(call, monkeypatch):
    _flag_job(monkeypatch, [CLOCK_ROWS[3]], "clock-changes")
    assert [_place(i) for i in (await call("cdexp_flagged"))["flagged"]] == [
        {"flag": "clock_large_jumps", "forward": 0, "back": 0, "large_records": 0, "security_4616": 1}]


async def test_clock_counts_read_past_the_first_rows(call, monkeypatch):
    rows = [CLOCK_ROWS[4]] * 250 + [CLOCK_ROWS[0]]  # the jump is past the 200 rows _finished reads
    _flag_job(monkeypatch, rows, "clock-changes")
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == [{"flag": "clock_large_jumps", "forward": 1, "back": 0,
                                                    "large_records": 1, "security_4616": 0}]


async def test_clock_counts_not_all_read_are_partial(call, monkeypatch):
    rows = [CLOCK_ROWS[0]] * 250
    _flag_job(monkeypatch, rows, "clock-changes")
    monkeypatch.setattr(srv, "ROW_COUNTS_SECONDS", 0)
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == [{"flag": "clock_large_jumps", "forward": 200, "back": 0,
                                                    "large_records": 200, "security_4616": 0, "partial": True}]


# -- 2: sign-in pages and form POSTs -----------------------------------------------------------------------------------

BROWSER_ROWS = [
    {"kind": "visit", "url": "http://edit.example.com/config/eval_register?.v=", "title": EVIDENCE},
    {"kind": "visit", "url": "https://login.example.org/", "title": None},
    {"kind": "visit", "url": "https://example.net/Sign-In?next=/", "title": None},
    {"kind": "visit", "url": "https://example.net/news/" + EVIDENCE, "title": "Log in"},  # title only: no
    {"kind": "search", "url": None, "title": None},
]


async def test_browser_history_counts_sign_in_pages(call, monkeypatch):
    _flag_job(monkeypatch, BROWSER_ROWS, "browser-history")
    started = await call("cdexp_job_status", job_id="1-1")
    assert started["login_names"] == 3 and started["login_names_note"] == srv.LOGIN_NAMES_NOTE
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == [{"flag": "login_names", "count": 3}]
    assert EVIDENCE not in json.dumps(out)
    tests = srv._where_tests(srv.LOGIN_WHERE)  # the where reads exactly the rows counted
    assert [r for r in BROWSER_ROWS if all(srv._passes(srv._cell(r, k), t) for k, t in tests.items())] \
        == [r for r in BROWSER_ROWS if srv._login_row(r)] == BROWSER_ROWS[:3]


async def test_browser_history_with_none_is_no_flag(call, monkeypatch):
    _flag_job(monkeypatch, BROWSER_ROWS[3:], "browser-history")
    assert (await call("cdexp_flagged"))["flagged"] == []


def _exchange(request: str, kind: str | None, size: int = 12, response: str | None = None) -> dict:
    return {"kind": "http exchange", "request": request, "detail": request + " -> HTTP/1.1 200 OK",
            "http": json.dumps({"request": {"size": size, "type": kind, "preview": EVIDENCE},
                                "response": {"size": 5, "type": response}})}


PCAP_ROWS = [
    _exchange("POST /hm/compose.aspx", "application/x-www-form-urlencoded"),
    _exchange("POST /upload", "multipart/form-data"),
    _exchange("post /lower", "application/x-www-form-urlencoded"),
    _exchange("POST /api", "application/json"),  # no form
    _exchange("GET /?q=1", None),
    _exchange("POST /empty", "application/x-www-form-urlencoded", size=0),  # no body
    {"kind": "http request", "request": "POST /x", "http": None},
    {"kind": "flow", "request": None, "http": None},
]


async def test_pcap_counts_form_posts(call, monkeypatch):
    _flag_job(monkeypatch, PCAP_ROWS, "pcap")
    status = await call("cdexp_job_status", job_id="1-1")
    assert status["form_posts"] == 3 and status["form_posts_note"] == srv.FORM_POSTS_NOTE
    out = await call("cdexp_flagged")
    assert [_place(i) for i in out["flagged"]] == [{"flag": "form_posts", "count": 3}]
    assert EVIDENCE not in json.dumps(out)
    tests = srv._where_tests(srv.FORM_POSTS_WHERE)  # the where reads every one counted
    kept = [r for r in PCAP_ROWS if all(srv._passes(srv._cell(r, k), t) for k, t in tests.items())]
    assert all(r in kept for r in PCAP_ROWS if srv._form_post_row(r))


async def test_the_counts_ride_on_the_started_result(call, monkeypatch):
    _flag_job(monkeypatch, PCAP_ROWS, "pcap")
    started_job = {"id": "1-1", "kind": "analysis", "status": "done", "analysis": "pcap", "disk": "pc",
                   "volume": "2", "result": {"rows": len(PCAP_ROWS)}}

    async def post(*segments, body=None):
        return {"job": {**started_job, "id": 1}}

    async def with_job(started):
        return {"job": started_job}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_with_job", with_job)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="pcap")
    assert out["form_posts"] == 3 and out["form_posts_note"] == srv.FORM_POSTS_NOTE


# -- 3: XP evtx reads with W32Time -------------------------------------------------------------------------------------

XP_FEATURES = ["evtx", "evtx-evt", "clock-changes"]


async def test_a_finished_xp_evtx_job_carries_the_where_with_w32time(call, monkeypatch):
    _flag_job(monkeypatch, [{"provider": "Dhcp", "data": EVIDENCE}], "evtx", XP_FEATURES, files=[SYSEVENT])
    out = await call("cdexp_job_status", job_id="1-1")
    assert out["read_with"] == {"tool": "cdexp_job_results",
                                "arguments": {"job_id": "1-1", "where": srv.XP_WHERE}, "why": srv.XP_READ_WITH_WHY}
    assert srv.XP_WHERE == {"provider": {"in": ["Dhcp", "W32Time"]}} and EVIDENCE not in json.dumps(out["read_with"])


@pytest.mark.parametrize("files, entries, options", [
    ([SYSEVENT], [srv.VISTA_LOGS], {}),  # Vista or later
    ([], [], {}),  # no .evt logs
    ([SYSEVENT], [], {"providers": ["dhcp"]}),  # already narrowed by the agent
    ([SYSEVENT], [], {"ids": [1007]}),
])
async def test_only_a_whole_xp_evtx_job_carries_it(call, monkeypatch, files, entries, options):
    _flag_job(monkeypatch, [{"provider": "Dhcp"}], "evtx", XP_FEATURES, files=files, entries=entries,
              options=options)
    assert "read_with" not in await call("cdexp_job_status", job_id="1-1")


def test_the_triage_xp_offer_names_the_where():
    assert srv.XP_ADDRESS_WHERE in srv.NEXT_WHY["evtx-evt"]
    assert srv.NEXT_WHY["evtx-evt"].index(srv.XP_ADDRESS_WHERE) < srv.NEXT_WHY["evtx-evt"].index("cost:")


@pytest.mark.parametrize("status", ["done", "running"])
async def test_a_run_covering_the_xp_offer_is_read_with_the_where(monkeypatch, status):
    _flag_job(monkeypatch, [], "evtx", XP_FEATURES, files=[SYSEVENT])
    _jobs_listed(monkeypatch, [_analysis(1, "evtx", status)])
    out = await srv._next_calls([], "pc", "2", None, also=srv.XP_WHYS)
    assert "next_calls" not in out
    assert out["read_instead"] == [{"tool": "cdexp_job_results", "arguments": {"job_id": "1-1",
                                                                               "where": srv.XP_WHERE},
                                    "why": srv.XP_READ_INSTEAD_WHY.format(job_id="1-1")
                                    + (srv.READ_INSTEAD_RUNNING if status == "running" else "")}]


async def test_a_narrower_xp_run_leaves_the_offer(monkeypatch):
    _flag_job(monkeypatch, [], "evtx", XP_FEATURES, files=[SYSEVENT], options={"providers": ["dhcp"]})
    out = await srv._next_calls([], "pc", "2", None, also=srv.XP_WHYS)
    assert [c["arguments"]["kind"] for c in out["next_calls"]] == ["evtx"] and "read_instead" not in out


async def test_an_xp_run_started_elsewhere_hides_the_offer_with_no_pointer(monkeypatch):
    _flag_job(monkeypatch, [], "evtx", XP_FEATURES, files=[SYSEVENT])
    srv._runs.clear()  # its options are not known
    assert await srv._next_calls([], "pc", "2", None, also=srv.XP_WHYS) == {}


# -- 4: a shadow copy's drive rows given once --------------------------------------------------------------------------

DRIVE_ROWS = [{"source": "snapshot.db", "path": f"/{EVIDENCE}/{i}.docx"} for i in range(48)]


async def test_drive_rows_here_are_given_once(call, monkeypatch):
    _flag_job(monkeypatch, DRIVE_ROWS, "google-drive", volume="2@vss1")
    await call("cdexp_flagged")  # its own check shows nothing to the agent: the rows are still to give
    first = await call("cdexp_job_status", job_id="1-1")
    assert first["rows_here"] == DRIVE_ROWS[:20] and "rows_here_given" not in first
    again = await call("cdexp_job_status", job_id="1-1")
    assert "rows_here" not in again and again["rows_here_given"] == 20
    assert again["rows_here_note"] == srv.DRIVE_ROWS_GIVEN_NOTE.format(n=20)
    assert again["drive_only_here"] == srv.DRIVE_ONLY_SHADOW  # the finding itself stays
    page = await call("cdexp_job_results", job_id="1-1", limit=5)
    assert page["rows_here_given_note"] == srv.DRIVE_ROWS_REPEAT_NOTE.format(last=19, n=20)
    page = await call("cdexp_job_results", job_id="1-1", offset=20, limit=5)
    assert "rows_here_given_note" not in page


async def test_few_rows_here_are_given_each_time(call, monkeypatch):
    _flag_job(monkeypatch, [{"source": STICKY, "text": "x"}], "sticky-notes")
    for _ in range(2):
        assert (await call("cdexp_job_status", job_id="1-1"))["rows_here"]


# -- 5: a journal's "N of M records listed" ----------------------------------------------------------------------------

def _journal(monkeypatch, n: int, listed: int):
    _flag_job(monkeypatch, [{"name": f"f{i}", "path": f"/{EVIDENCE}/f{i}"} for i in range(n)], "journal",
              summary={"notes": ["only CLOSE records: one row per change", f"{listed} of 326026 records listed"]})


async def test_records_listed_is_said_to_be_no_cap(call, monkeypatch):
    _journal(monkeypatch, 200, 200)
    assert (await call("cdexp_job_status", job_id="1-1"))["listed_note"] == srv.JOURNAL_LISTED_NOTE
    assert (await call("cdexp_job_results", job_id="1-1", limit=3))["listed_note"] == srv.JOURNAL_LISTED_NOTE
    assert "listed_note" not in await call("cdexp_job_results", job_id="1-1", offset=3, limit=3)


async def test_records_listed_other_than_the_rows_says_nothing(call, monkeypatch):
    _journal(monkeypatch, 200, 199)
    assert "listed_note" not in await call("cdexp_job_status", job_id="1-1")


def test_records_listed_with_rules_is_read():
    assert srv._journal_listed("journal", {"notes": ["5 of 9 records listed (2 rules)"]}, 5)
    assert not srv._journal_listed("journal", {"notes": [EVIDENCE + " 5 of 9 records listed"]}, 5)
    assert not srv._journal_listed("mlog", {"notes": ["5 of 9 records listed"]}, 5)


# -- Review of 92e87d8 ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("volume", ["2@vss1", "2"])
async def test_an_empty_drive_job_is_no_finding(call, monkeypatch, volume):
    _flag_job(monkeypatch, [], "google-drive", volume=volume)
    srv._remember_run("1-9", "pc", "2@vss1", "google-drive", {})
    _jobs_listed(monkeypatch, [{**_analysis(1, "google-drive", volume=volume), "result": {"rows": 0}},
                               {**_analysis(9, "google-drive", volume="2@vss1"), "result": {"rows": 0}}])
    out = await call("cdexp_flagged")
    assert out["flagged"] == []
    status = await call("cdexp_job_status", job_id="1-1")
    assert "drive_only_here" not in status and "drive_both_note" not in status
    page = await call("cdexp_job_results", job_id="1-1")
    assert "drive_only_here" not in page and "drive_both_note" not in page


async def test_a_drive_job_with_rows_is_still_one(call, monkeypatch):
    _flag_job(monkeypatch, DRIVE_ROWS[:3], "google-drive", volume="2@vss1")
    assert [_place(i) for i in (await call("cdexp_flagged"))["flagged"]] == [{"flag": "drive_only_shadow"}]
    assert (await call("cdexp_job_results", job_id="1-1"))["drive_only_here"] == srv.DRIVE_ONLY_SHADOW


async def test_runs_of_unknown_status_cover_nothing(monkeypatch):
    from test_round26 import BURN
    from test_round27 import FsVolume
    _job(monkeypatch, [{"path": BURN}], "lnk", ["evtx"], FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    srv._remember_run("1-5", "pc", "2", "evtx", {})  # it may have failed: cdexp's job list does not answer
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments == ("jobs",):
            raise srv.CdexpApiError(0, "timeout", "x")
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")
    assert "read_instead" not in out and [c["arguments"]["kind"] for c in out["next_calls"]] == ["evtx"]
    srv._remember_run("1-6", "pc", "2", "evtx", {"providers": ["cdrom"]})  # the exact call: still offered
    out = await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")
    assert [c["arguments"]["kind"] for c in out["next_calls"]] == ["evtx"]


@pytest.mark.parametrize("status, found", [(None, False), ("error", False), ("cancelled", False), ("done", True),
                                           ("running", True)])
def test_wider_run_needs_a_covering_status(status, found):
    run = ("1-5", "pc", "2", "evtx", {}, status)
    offer = {"disk": "pc", "volume": "2", "kind": "evtx", "options": {"providers": ["cdrom"]}}
    assert (srv._wider_run(offer, [run]) is not None) is found
    assert (srv._xp_read_instead({"disk": "pc", "volume": "2", "kind": "evtx"}, [run]) is not None) is found


async def test_the_flagged_deadline_bounds_each_check(call, monkeypatch):
    _flag_job(monkeypatch, [{"source": STICKY, "text": "x"}], "sticky-notes", n=3)

    async def slow(job, shown=True):
        await asyncio.sleep(30)
        return job

    monkeypatch.setattr(srv, "_finished", slow)
    monkeypatch.setattr(srv, "FLAGGED_SECONDS", 0.3)
    started = time.monotonic()
    out = await call("cdexp_flagged")
    assert time.monotonic() - started < 5
    # Review of c035a91 (D3): the check that ran out of time lists its job as unreadable; the rest were not reached.
    assert out["unreadable"] == ["1-1"] and out["not_checked"] == ["1-2", "1-3"] and out["jobs_checked"] == 0


async def test_flagged_fits_a_page(call, monkeypatch):
    _flag_job(monkeypatch, [{"source": STICKY, "text": "x"}], "sticky-notes", n=400)
    out = await call("cdexp_flagged")
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET
    assert out["unread_left_out"] + len(out.get("unread", [])) == 400
    assert out["flagged_left_out"] + len(out["flagged"]) == 400 and out["flagged"]
    assert out["left_out_note"] == srv.FLAGGED_LEFT_OUT_NOTE
    assert [i["job_id"] for i in out["flagged"]] == [f"1-{i}" for i in range(1, len(out["flagged"]) + 1)]


async def test_a_small_flagged_page_is_whole(call, monkeypatch):
    _flag_job(monkeypatch, [{"source": STICKY, "text": "x"}], "sticky-notes", n=3)
    out = await call("cdexp_flagged")
    assert len(out["flagged"]) == 3 and len(out["unread"]) == 3
    assert not any(k.endswith("left_out") or k == "left_out_note" for k in out)


def test_flagged_cuts_the_least_needed_list_first():
    flag = {"job_id": "1-1", "kind": "k", "disk": "d", "volume": "v", "flag": "cdrom_records"}
    out = {"flagged": [flag] * 5, "notes": {"cdrom_records": srv.CDROM_TYPE_NOTE},
           "not_checked": ["1-" + "9" * 30] * 3000}
    fitted = srv._flagged_fitted(out)
    assert fitted["flagged"] == [flag] * 5 and "flagged_left_out" not in fitted
    assert fitted["not_checked_left_out"] + len(fitted["not_checked"]) == 3000
    assert srv._sent_bytes(fitted) <= srv.PAGE_BUDGET


# -- Added by the mutation checks --------------------------------------------------------------------------------------

async def test_rows_given_on_the_started_result_count_as_read(call, monkeypatch):
    _flag_job(monkeypatch, [{"source": STICKY, "text": "x"}], "sticky-notes")
    started_job = {"id": "1-1", "kind": "analysis", "status": "done", "analysis": "sticky-notes", "disk": "pc",
                   "volume": "2", "result": {"rows": 1}}

    async def post(*segments, body=None):
        return {"job": started_job}

    async def with_job(started):
        return {"job": started_job}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_with_job", with_job)
    assert (await call("cdexp_run_analysis", disk="pc", volume="2", kind="sticky-notes"))["job"]["rows_here"]
    assert "unread" not in await call("cdexp_flagged")


def test_a_form_post_needs_post_and_an_exchange():
    form = "application/x-www-form-urlencoded"
    assert not srv._form_post_row(_exchange("GET /form", form))
    assert not srv._form_post_row({**_exchange("POST /form", form), "kind": "http request"})
    assert srv._form_post_row(_exchange("POST /form", form))


def test_a_narrower_run_gives_no_xp_read_instead():
    run = ("1-5", "pc", "2", "evtx", {"providers": ["dhcp"]}, "done")
    assert srv._xp_read_instead({"disk": "pc", "volume": "2", "kind": "evtx"}, [run]) is None


def test_notes_keep_only_the_flags_kept():
    place = {"job_id": "1-1", "kind": "k", "disk": "d", "volume": "v"}
    out = {"flagged": [{**place, "flag": "cdrom_records", "pad": "x" * 300}] * 200
           + [{**place, "flag": "burn_working_files", "count": 1}],
           "notes": {"cdrom_records": srv.CDROM_TYPE_NOTE, "burn_working_files": srv.BURN_FILES_NOTE}}
    fitted = srv._flagged_fitted(out)
    assert fitted["flagged_left_out"] >= 1 and fitted["notes"] == {"cdrom_records": srv.CDROM_TYPE_NOTE}


# -- complete-lists runs, section 6, item 12: a read under way ---------------------------------------------------------
async def test_an_unread_job_being_read_now_says_so_and_stays_listed(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS * 4, "clock-changes")
    seen = {}
    real = srv._job_in

    async def job_in(job_id):  # inside cdexp_job_results, before it reads a row: what cdexp_flagged says then
        seen["flagged"] = await call("cdexp_flagged")
        return await real(job_id)

    monkeypatch.setattr(srv, "_job_in", job_in)
    await call("cdexp_job_results", job_id="1-1", limit=1)
    during = seen["flagged"]
    assert during["unread"][0]["being_read"] is True and during["being_read_note"] == srv.BEING_READ_NOTE
    assert srv._reading == {}  # the count ends with the call
    monkeypatch.setattr(srv, "_job_in", real)
    after = await call("cdexp_flagged")
    assert "unread" not in after and "being_read_note" not in after


async def test_a_read_that_gives_no_rows_leaves_the_job_unread_and_not_being_read(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS * 4, "clock-changes")
    await call("cdexp_job_results", job_id="1-1", offset=999)  # past the end: no rows, no read
    out = await call("cdexp_flagged")
    assert out["unread"][0]["job_id"] == "1-1" and "being_read" not in out["unread"][0]
    assert "being_read_note" not in out


async def test_a_failed_read_ends_its_count(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")

    async def fails(job_id):
        raise srv.ToolError("no")

    monkeypatch.setattr(srv, "_job_in", fails)
    with pytest.raises(Exception):
        await call("cdexp_job_results", job_id="1-1")
    assert srv._reading == {}


def test_the_reading_key_is_the_unread_lists_form():
    assert srv._reading_key("1-3") == "1-3" and srv._reading_key(" 01-03 ") == "1-3"
    for bad in ("1-x", "x-1", "13", None, "1-"):
        assert srv._reading_key(bad) is None, bad
    assert "cdexp_job_result_text" in srv.READING_TOOLS and "cdexp_job_results" in srv.READING_TOOLS


async def test_only_the_job_being_read_says_so(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes", n=2)
    seen = {}
    real = srv._job_in

    async def job_in(job_id):
        seen["flagged"] = await call("cdexp_flagged")
        return await real(job_id)

    monkeypatch.setattr(srv, "_job_in", job_in)
    await call("cdexp_job_results", job_id="1-1", limit=1)
    flags = {item["job_id"]: item.get("being_read") for item in seen["flagged"]["unread"]}
    assert flags == {"1-1": True, "1-2": None}
