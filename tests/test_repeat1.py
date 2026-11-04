"""Fixes from the repeated eval runs of 2026-11-03 (18 runs on 9bda840): a distinct page counts as a read for
cdexp_flagged's unread; prefetch's estimate uses a measured time a file (a finished prefetch job's first) or 3 s a file,
and points at the names-only listing; cdexp's read_failures (d50c6fc) leads a finished job and its pages and is a flag;
lifecycles' name_times (cbd52a4) is cut as names is; a mail body_preview ending in … (bb1fbde) is cut like any text."""
from __future__ import annotations

import json

import pytest
from conftest import ToolFailed
from test_round26 import EVIDENCE, Volume, _job
from test_round28 import _analysis, _generation, _jobs_listed
from test_round22 import NEW, _runs
from test_round36 import CLOCK_ROWS, _flag_job

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_burn_seen", "_probed_pace", "_burn_files_cache", "_flag_checked", "_results_read",
                 "_prefetch_pace", "_file_seconds", "_files_run"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: a distinct page that gave values is a read ---------------------------------------------------------------------

async def test_a_distinct_page_with_values_counts_as_read(call, monkeypatch):
    _flag_job(monkeypatch, CLOCK_ROWS, "clock-changes")
    await call("cdexp_job_results", job_id="1-1", count_only=True, where={"large": True})
    assert (await call("cdexp_flagged"))["unread"][0]["job_id"] == "1-1"  # a count reads no row's text
    out = await call("cdexp_job_results", job_id="1-1", distinct="source", where={"large": {"eq": "nothing"}})
    assert out["distinct"]["listed"] == 0
    assert (await call("cdexp_flagged"))["unread"][0]["job_id"] == "1-1"  # no value given: still unread
    out = await call("cdexp_job_results", job_id="1-1", distinct="source")
    assert out["distinct"]["listed"] == 2
    out = await call("cdexp_flagged")
    assert "unread" not in out and "unread_note" not in out


# -- 2 and 3: prefetch's estimate, from a measured time a file; the names-only listing ---------------------------------

async def test_a_finished_prefetch_job_sets_the_time_a_file(monkeypatch):
    rows = [{"executable": f"A{i}.EXE", "file": f"/Windows/Prefetch/A{i}.EXE-1.pf"} for i in range(10)]
    _job(monkeypatch, rows, "prefetch", ["prefetch"])
    srv._remember_options("1-1", {})
    await srv._finished({"id": "1-1", "kind": "analysis", "status": "done", "analysis": "prefetch", "disk": "pc",
                         "volume": "2", "result": {"rows": 10}, "started": 1000.0, "finished": 1042.0})
    assert srv._prefetch_pace == {"pc": (pytest.approx(4.2), 1042.0)}
    srv._prefetch_pace.clear()
    _job(monkeypatch, rows[:4], "prefetch", ["prefetch"])  # too few files to measure by
    await srv._finished({"id": "1-1", "kind": "analysis", "status": "done", "analysis": "prefetch", "disk": "pc",
                         "volume": "2", "result": {"rows": 4}, "started": 1000.0, "finished": 1042.0})
    assert srv._prefetch_pace == {}


@pytest.mark.parametrize("job, search, words", [
    (None, None, "at 3.0 s a file (a typical time over a network, an E01 or a cloud disk; it varies with the "
                 "source's pace), an estimated 15 minutes"),
    (4.2, None, "at 4.2 s a file (measured on this disk by an earlier prefetch job here), an estimated 21 minutes"),
    (4.2, 0.5, "at 4.2 s a file (measured on this disk by an earlier prefetch job here)"),  # the job's time first
    (None, 0.5, "at 0.5 s a file (measured on this disk by an earlier search_files here), an estimated 2 minutes"),
    (0.001, 0.5, "at under 0.1 s a file (measured on this disk by an earlier prefetch job here), an estimated "
                 "under a minute"),  # review of 1085ac1 (D1): kept however small
    (None, 0.0, "at under 0.1 s a file (measured on this disk by an earlier search_files here), an estimated under "
                "a minute"),
    (0.09, None, "at under 0.1 s a file (measured on this disk by an earlier prefetch job here), an estimated under "
                 "a minute"),
    (0.1, None, "at 0.1 s a file (measured on this disk by an earlier prefetch job here), an estimated under a "
                "minute"),
])
async def test_the_prefetch_refusal_is_estimated_from_the_measured_time(call, monkeypatch, job, search, words):
    started = _runs(monkeypatch, 64 << 30, NEW, 300)
    if job is not None:
        srv._prefetch_pace["meta"] = (job, 1.0)
    if search is not None:
        srv._file_seconds[("meta", "0")] = search
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch")
    text = str(refused.value)
    assert words in text and srv.PREFETCH_NAMES_ONLY in text and not started
    assert ("typical" in text) == (job is None and search is None)  # review of 1085ac1 (D1)
    assert text.index(srv.PREFETCH_NAMES_ONLY) < text.index(srv.PREFETCH_ANYWAY)


def test_prefetch_help_and_cost_note_name_the_listing():
    for text in (srv.ANALYSIS_HELP["prefetch"], srv.COST_NOTES["prefetch"], srv.PREFETCH_NAMES_ONLY):
        assert 'cdexp_find with pattern "*.pf"' in text and "/Windows/Prefetch" in text
    assert "1.2" not in srv.PREFETCH_NAMES_ONLY and srv.PREFETCH_FILE_SECONDS == 3.0


# -- 4: read_failures ---------------------------------------------------------------------------------------------------

def _failed_job(monkeypatch, failures=3, on_job=True):
    rows = [{"source": "userassist", "path": EVIDENCE}]
    summary = {"notes": ["n"], **({"read_failures": failures} if failures is not None else {})}
    _flag_job(monkeypatch, rows, "execution", summary=summary)
    listed = [{**_analysis(1, "execution", "done"), "result": {"rows": 1},
               **({"read_failures": failures} if on_job and failures is not None else {})}]
    _jobs_listed(monkeypatch, listed)


@pytest.mark.parametrize("on_job", [True, False])
async def test_read_failures_lead_the_status_and_every_page(call, monkeypatch, on_job):
    _failed_job(monkeypatch, on_job=on_job)
    status = await call("cdexp_job_status", job_id="1-1")
    assert list(status)[1:3] == ["read_failures", "read_failures_note"]
    assert status["read_failures"] == 3 and status["read_failures_note"] == srv.READ_FAILURES_NOTE
    for kwargs in ({}, {"offset": 1}, {"where": {"source": "userassist"}}, {"distinct": "source"},
                   {"count_only": True}, {"count_only": True, "where": {"source": "userassist"}}):
        page = await call("cdexp_job_results", job_id="1-1", **kwargs)
        keys = [k for k in page if k != "_untrusted"]
        assert keys[:2] == ["read_failures", "read_failures_note"], kwargs
    assert EVIDENCE not in srv.READ_FAILURES_NOTE and "another job" in srv.READ_FAILURES_NOTE


async def test_read_failures_are_a_flag(call, monkeypatch):
    _failed_job(monkeypatch, failures=2)
    out = await call("cdexp_flagged")
    flag = next(f for f in out["flagged"] if f["flag"] == "read_failures")
    assert flag["count"] == 2 and out["notes"]["read_failures"] == srv.READ_FAILURES_NOTE
    assert EVIDENCE not in json.dumps(out["flagged"])


@pytest.mark.parametrize("failures", [None, 0, True, "3"])
async def test_no_read_failures_no_note(call, monkeypatch, failures):
    _failed_job(monkeypatch, failures=failures)
    status = await call("cdexp_job_status", job_id="1-1")
    assert "read_failures_note" not in status
    assert "read_failures_note" not in await call("cdexp_job_results", job_id="1-1")
    assert not any(f["flag"] == "read_failures" for f in (await call("cdexp_flagged")).get("flagged", []))


async def test_read_failures_on_the_started_result(call, monkeypatch):
    _failed_job(monkeypatch)

    async def post(*segments, body=None):
        return {"job": {**_analysis(1, "execution", "done"), "result": {"rows": 1}, "read_failures": 3}}

    monkeypatch.setattr(srv.client, "post", post)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="execution")
    assert [k for k in out if k != "_untrusted"][:2] == ["read_failures", "read_failures_note"]


# -- 5: name_times cut as names is ---------------------------------------------------------------------------------------

NAMES = [f"/Users/a/Desktop/{EVIDENCE}-{i:02}-{'x' * 30}.docx" for i in range(12)]
TIMES = [f"2015-03-23T20:{i:02}:44Z" for i in range(12)]


@pytest.mark.parametrize("most", [200, 400, 700])
def test_name_times_are_cut_with_names_and_stay_aligned(most, monkeypatch):
    monkeypatch.setattr(srv, "NAMES_KEEP_CHARS", 0)  # the cut itself (complete-lists runs, item 2: past 8000 only)
    row = {"file": "1-1", "names": json.dumps(NAMES), "name_times": json.dumps(TIMES)}
    (cut,), count = srv._cut_cells([row], most)
    names, times = json.loads(cut["names"]), json.loads(cut["name_times"])
    assert count == 1 and len(names) == len(times) and len(names) < len(NAMES)
    assert names[1].startswith("[") and times[1].startswith("[the times of the")
    left = len(NAMES) - len(names) + 1
    assert str(left) in times[1] and str(left) in names[1]
    for name, time_ in zip(names[2:], times[2:]):
        assert TIMES[NAMES.index(name)] == time_
    assert (names[0], times[0], names[-1], times[-1]) == (NAMES[0], TIMES[0], NAMES[-1], TIMES[-1])


def test_name_times_are_never_cut_on_their_own():
    short = [f"/{i}" for i in range(30)]
    times = json.dumps([f"2015-03-23T20:00:{i:02}Z" for i in range(30)])
    row = {"names": json.dumps(short), "name_times": times}
    assert len(times) > 300 and len(row["names"]) < 300
    (cut,), _ = srv._cut_cells([row], 300)
    assert cut["name_times"] == times  # names were not cut: neither are their times
    (cut,), _ = srv._cut_cells([{"name_times": times}], 300)  # names not shown: kept whole, still JSON
    assert cut["name_times"] == times
    whole = {"names": json.dumps(NAMES[:2] * 20), "name_times": json.dumps(TIMES[:3])}  # lengths differ: whole
    (cut,), _ = srv._cut_cells([whole], 200)
    assert cut["name_times"] == whole["name_times"]


def test_journal_help_names_name_times():
    assert "name_times" in srv.ANALYSIS_HELP["journal"] and "cbd52a4" in srv.ANALYSIS_HELP["journal"]


# -- 6: a body_preview ending in … ------------------------------------------------------------------------------------

def test_a_preview_ending_in_an_ellipsis_is_text_like_any_other():
    preview = ("word " * 59 + "word…")[:300]
    assert len(preview) == 300 and preview.endswith("…")
    (kept,), count = srv._cut_cells([{"body_preview": preview}], 300)
    assert kept["body_preview"] == preview and count == 0
    (cut,), count = srv._cut_cells([{"body_preview": preview}], 120)
    assert cut["body_preview"] == preview[:120] + srv.CELL_CUT_MARK and count == 1
    assert not srv._keep_cell("body_preview", preview)
    assert "bb1fbde" in srv.ANALYSIS_HELP["mail"] and "300 characters" in srv.ANALYSIS_HELP["mail"]


# -- From the mutation check -------------------------------------------------------------------------------------------

async def test_read_failures_on_the_job_alone_when_its_rows_cannot_be_read(monkeypatch):
    _failed_job(monkeypatch, failures=None)

    async def get(*segments, params=None):
        raise srv.CdexpApiError(500, "internal", "no")

    monkeypatch.setattr(srv.client, "get", get)
    job = {**_analysis(1, "execution", "done"), "id": "1-1", "result": {"rows": 1}, "read_failures": 4}
    out = await srv._finished(job)  # its result page failed: the job's own count still leads
    assert list(out)[:2] == ["read_failures", "read_failures_note"] and out["read_failures"] == 4


async def test_read_failures_on_the_job_without_the_summary(monkeypatch):
    _failed_job(monkeypatch, failures=None)  # the summary has none
    job = {**_analysis(1, "execution", "done"), "id": "1-1", "result": {"rows": 1}, "read_failures": 4}
    out = await srv._finished(job)
    assert list(out)[:2] == ["read_failures", "read_failures_note"]
    assert srv._flag_checked["1-1"][-1] == {"flag": "read_failures", "count": 4}


async def test_read_failures_come_before_unread_jobs_on_the_status(call, monkeypatch):
    _failed_job(monkeypatch)
    srv._remember_run("1-2", "pc", "2", "execution", {})
    _jobs_listed(monkeypatch, [{**_analysis(1, "execution", "done"), "result": {"rows": 1}, "read_failures": 3},
                               {**_analysis(2, "execution", "done"), "result": {"rows": 1}}])
    status = await call("cdexp_job_status", job_id="1-1")
    assert list(status)[1:4] == ["read_failures", "read_failures_note", "unread_jobs"]


def test_name_times_as_cdexp_wrote_them_when_names_fit():
    compact = json.dumps(TIMES[:3], separators=(",", ":"))
    row = {"names": json.dumps(NAMES[:3]), "name_times": compact}
    (cut,), _ = srv._cut_cells([row], 1000)
    assert cut["name_times"] == compact  # names fit: their times are not rewritten either


# -- Review of 1085ac1 ---------------------------------------------------------------------------------------------------

PF_ROWS = [{"executable": f"A{i}.EXE", "file": f"/Windows/Prefetch/A{i}.EXE-1.pf"} for i in range(12)]


async def _prefetch_done(monkeypatch, summary, options, job_id="1-1", started=1000.0, finished=1980.0, **job):
    _job(monkeypatch, PF_ROWS, "prefetch", ["prefetch"], summary={"notes": ["n"], **summary})
    if options is not None:
        srv._remember_options(job_id, options)
    await srv._finished({"id": job_id, "kind": "analysis", "status": "done", "analysis": "prefetch", "disk": "pc",
                         "volume": "2", "result": {"rows": len(PF_ROWS)}, "started": started, "finished": finished,
                         **job})


async def test_the_time_a_file_is_over_the_files_attempted(monkeypatch):
    # D2: 232 .pf files attempted, 12 parsed (an unreadable file adds no row): 980 s is 4.2 s a file, not 81.7.
    await _prefetch_done(monkeypatch, {"files": 232, "unreadable": 220}, {})
    assert srv._prefetch_pace["pc"][0] == pytest.approx(980 / 232)


@pytest.mark.parametrize("files", [True, "232", None])
async def test_a_summary_without_a_file_count_falls_back_to_rows(monkeypatch, files):
    await _prefetch_done(monkeypatch, {"files": files} if files is not None else {}, {})
    assert srv._prefetch_pace["pc"][0] == pytest.approx(980 / 12)


async def test_few_files_attempted_are_no_pace_even_with_more_rows(monkeypatch):
    await _prefetch_done(monkeypatch, {"files": srv.FILES_PACE_MIN - 1}, {})
    assert srv._prefetch_pace == {}
    await _prefetch_done(monkeypatch, {"files": srv.FILES_PACE_MIN}, {})
    assert srv._prefetch_pace["pc"][0] == pytest.approx(980 / srv.FILES_PACE_MIN)


@pytest.mark.parametrize("options, job, summary", [
    ({"name": ["cmd*"]}, {}, {}),  # name: its overhead weighs on few files
    (None, {}, {}),  # a job started elsewhere: its options are not known
    ({}, {"read_failures": 3}, {}),  # reads failed: its time is not the disk's
    ({}, {}, {"read_failures": 2}),
])
async def test_no_pace_from_a_name_run_an_unknown_one_or_one_with_read_failures(monkeypatch, options, job, summary):
    await _prefetch_done(monkeypatch, {"files": 232, **summary}, options, **job)
    assert srv._prefetch_pace == {}


async def test_only_a_newer_job_replaces_the_pace(monkeypatch):
    await _prefetch_done(monkeypatch, {"files": 200}, {}, job_id="1-2", started=5000.0, finished=5400.0)
    assert srv._prefetch_pace["pc"] == (pytest.approx(2.0), 5400.0)
    # Reading an older job's status again leaves the newer measurement.
    await _prefetch_done(monkeypatch, {"files": 200}, {}, job_id="1-1", started=1000.0, finished=1800.0)
    assert srv._prefetch_pace["pc"] == (pytest.approx(2.0), 5400.0)
    await _prefetch_done(monkeypatch, {"files": 200}, {}, job_id="1-3", started=6000.0, finished=6200.0)
    assert srv._prefetch_pace["pc"] == (pytest.approx(1.0), 6200.0)


def test_a_tiny_measured_pace_is_kept_and_worded_so():
    srv._prefetch_pace["d"] = (0.01, 1.0)
    text = srv._prefetch_estimate("d", 232)
    assert "under 0.1 s a file (measured on this disk by an earlier prefetch job here)" in text
    assert "an estimated under a minute" in text and "typical" not in text and "0.0 s" not in text
    srv._prefetch_pace["d"] = (0.09, 1.0)  # 2,000 files at 0.09 s: 3 minutes, not "under a minute"
    text = srv._prefetch_estimate("d", 2000)
    assert "under 0.1 s a file" in text and "an estimated 3 minutes" in text
    srv._prefetch_pace.clear()
    srv._file_seconds[("d", "1")] = 0.02
    text = srv._prefetch_estimate("d", 232, "1")
    assert "under 0.1 s a file (measured on this disk by an earlier search_files here)" in text
    assert "typical" not in text


def test_the_listing_pointer_gives_arguments_that_list_every_live_pf_file():
    # D3: the refusal fires above PREFETCH_MANY files, more than find's default limit; deleted defaults to include.
    import inspect
    params = inspect.signature(srv.cdexp_find).parameters
    assert {"limit", "deleted", "streams", "under", "pattern"} <= set(params)
    assert params["limit"].default < 232 and params["deleted"].default == "include"
    for text in (srv.PREFETCH_NAMES_ONLY, srv.ANALYSIS_HELP["prefetch"], srv.COST_NOTES["prefetch"]):
        assert "limit 1000" in text and 'deleted "exclude"' in text and "streams false" in text, text
        assert "at once" not in text


def test_the_mail_preview_help_says_when_it_is_cut_at_a_word():
    assert "cut at a word when one falls in its second half, with … when the text goes on" in srv.ANALYSIS_HELP["mail"]


def test_name_times_follow_names_only_where_names_reads_as_a_list():
    # _cut_names_list cuts names as a list only when it starts with "["; else names is cut as text, and name_times,
    # cut by the plan, would no longer line up with it.
    names = " " + json.dumps(NAMES)
    row = {"names": names, "name_times": json.dumps(TIMES)}
    (cut,), _ = srv._cut_cells([row], 300)
    assert cut["name_times"] == row["name_times"]


async def test_unreadable_jobs_carry_their_read_failures(call, monkeypatch):
    _failed_job(monkeypatch, failures=5)
    srv._flag_failed["1-1"] = None
    out = await call("cdexp_flagged")
    assert out["unreadable"] == ["1-1"]
    assert out["unreadable_read_failures"] == {"1-1": 5} and out["read_failures_note"] == srv.READ_FAILURES_NOTE


async def test_unreadable_jobs_without_read_failures_carry_none(call, monkeypatch):
    _failed_job(monkeypatch, failures=None)
    srv._flag_failed["1-1"] = None
    out = await call("cdexp_flagged")
    assert out["unreadable"] == ["1-1"] and "unreadable_read_failures" not in out and "read_failures_note" not in out
