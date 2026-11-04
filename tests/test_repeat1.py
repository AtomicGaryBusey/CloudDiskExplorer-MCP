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
    await srv._finished({"id": "1-1", "kind": "analysis", "status": "done", "analysis": "prefetch", "disk": "pc",
                         "volume": "2", "result": {"rows": 10}, "started": 1000.0, "finished": 1042.0})
    assert srv._prefetch_pace == {"pc": pytest.approx(4.2)}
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
    (0.001, 0.5, "at 0.5 s a file (measured on this disk by an earlier search_files here)"),
])
async def test_the_prefetch_refusal_is_estimated_from_the_measured_time(call, monkeypatch, job, search, words):
    started = _runs(monkeypatch, 64 << 30, NEW, 300)
    if job is not None:
        srv._prefetch_pace["meta"] = job
    if search is not None:
        srv._file_seconds["meta"] = search
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch")
    text = str(refused.value)
    assert words in text and srv.PREFETCH_NAMES_ONLY in text and not started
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
def test_name_times_are_cut_with_names_and_stay_aligned(most):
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
