"""Fixes from the review of 5c4129e and a2c86ec: search_files' probe counts only the files it read whole (their bytes
and time); shadow_note and burn_note are given once only on results the agent is shown (cdexp_flagged's check is
none); noise "exclude" leaves out only Internet Explorer's own cache (INetCache's Content.* folders, and Defender's
Scans/History/Store and CacheManager, are evidence); a joined names cell starting with "[" is cut as before; a
search-index run with a path of the agent's that failed hides no offer; options_read_as comes after the hoisted
findings; run.sh checks the readers with the python beside cdexp; the search_files paces are per volume; a
continuation row is named only where neither time_from nor kind is shown; the stores_not_read flag's note names
missing_readers; a probe that gave nothing is not tried again for a while."""
from __future__ import annotations

from conftest import posix_shell_only

import asyncio
import json
import pathlib
import subprocess
import time

import pytest
from test_lists1 import BURN_ROWS, LOG_ROWS, RECYCLED, REAL_PROBE_FILES, SI, _place
from test_round22 import _runs
from test_round26 import _done, _job
from test_round29 import _files, _selection
from test_round36 import _flag_job

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_burn_seen", "_probed_pace", "_burn_files_cache", "_flag_checked", "_results_read",
                 "_prefetch_pace", "_file_seconds", "_files_run", "_files_probed", "_offers", "_job_offers",
                 "_probe_failed", "_flag_failed"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


async def _generation():
    return 1


# -- D1: the probe counts only whole files ------------------------------------------------------------------------------

def _two_files(monkeypatch, slow_second=True):
    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def chunks(_segments, _ticket, **_):
        if chunks.n == 0:  # file 0: small and quick
            chunks.n += 1
            await asyncio.sleep(0.05)
            yield b"x" * 1000
            return
        chunks.n += 1  # file 1: large and slow, cut short by the probe's time or bytes
        for _ in range(100):
            await asyncio.sleep(0.25 if slow_second else 0)
            yield b"y" * (100 << 10)
    chunks.n = 0
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)


ROWS = [{"path": "/a", "ref": 0, "size": 1000}, {"path": "/b", "ref": 1, "size": 30 << 20}]


async def test_a_file_the_probe_cut_short_by_time_is_not_counted(monkeypatch):
    _two_files(monkeypatch)
    monkeypatch.setattr(srv, "FILES_PROBE_SECONDS", 1.0)
    files, got, spent = await REAL_PROBE_FILES("d", "1", ROWS, 60)
    assert files == 1 and got == 1000 and spent < 0.5  # the whole file's bytes and time only
    assert srv._run_cost(files, got, spent)(1000) < 0.5


async def test_a_file_the_probe_cut_short_by_bytes_is_not_counted(monkeypatch):
    _two_files(monkeypatch, slow_second=False)
    monkeypatch.setattr(srv, "FILES_PROBE_BYTES", 1 << 20)
    files, got, spent = await REAL_PROBE_FILES("d", "1", ROWS, 60)
    assert files == 1 and got == 1000 and spent < 0.5


# -- D2: notes given once, only on what the agent is shown -----------------------------------------------------------

async def test_shadow_note_is_not_used_up_by_an_unseen_check(call, monkeypatch):
    _job(monkeypatch, RECYCLED * 3, "recycle-bin", ["recycle-bin"])
    for _ in range(2):
        assert (await srv._finished(_done("recycle-bin"), shown=False))["shadow_note"] == srv.SHADOW_NOTE
    assert (await call("cdexp_job_results", job_id="1-1", limit=1))["shadow_note"] == srv.SHADOW_NOTE
    assert (await srv._finished(_done("recycle-bin")))["shadow_note"] == srv.SHADOW_NOTE_AGAIN


async def test_burn_note_is_not_used_up_by_an_unseen_check(monkeypatch):
    _job(monkeypatch, BURN_ROWS, "lnk", ["lnk"])
    # (this volume's answers word it for XP: whole or short, it is one of the forms below)
    assert (await srv._finished(_done("lnk"), shown=False))["burn_note"] not in srv.BURN_NOTES_AGAIN
    assert (await srv._finished(_done("lnk")))["burn_note"] not in srv.BURN_NOTES_AGAIN
    assert (await srv._finished(_done("lnk")))["burn_note"] in srv.BURN_NOTES_AGAIN
    assert (await srv._finished(_done("lnk"), shown=False))["burn_note"] in srv.BURN_NOTES_AGAIN


async def test_cdexp_flagged_leaves_the_notes_whole_for_the_agent(call, monkeypatch):
    _flag_job(monkeypatch, RECYCLED * 3, "recycle-bin")
    await call("cdexp_flagged")
    assert "1-1" in srv._flag_checked  # it checked the job
    assert (await call("cdexp_job_status", job_id="1-1"))["shadow_note"] == srv.SHADOW_NOTE


# -- D3: only IE's own cache is noise ------------------------------------------------------------------------------------

NOT_NOISE = ["/Users/u/AppData/Local/Microsoft/Windows/INetCache/Content.Outlook/QX1/invoice.pdf",
             "/Users/u/AppData/Local/Microsoft/Windows/INetCache/Content.Word/~WRS0001.tmp",
             "/Users/u/AppData/Local/Microsoft/Windows/INetCache/Content.MSO/12AB.docx",
             "/users/u/appdata/local/microsoft/windows/inetcache/content.outlook/QX1/a.pdf",
             "/Users/u/AppData/Local/Packages/App_8wekyb3d8bbwe/AC/INetCache/Content.Outlook/Y/b.pdf",
             "/ProgramData/Microsoft/Windows Defender/Scans/History/Store/0A1B2C3D",
             "/ProgramData/Microsoft/Windows Defender/Scans/History/CacheManager/x.bin"]


def test_inetcache_content_folders_and_defenders_store_are_evidence():
    assert not any(srv._is_noise(p) for p in NOT_NOISE)
    assert srv._is_noise("/Users/u/AppData/Local/Microsoft/Windows/INetCache/IE/X/a.htm")
    assert srv._is_noise("/Users/u/AppData/Local/Packages/App_8wekyb3d8bbwe/AC/INetCache/X/a.gif")
    assert srv._is_noise("C:\\Users\\u\\AppData\\Local\\Microsoft\\Windows\\INetCache\\Low\\IE\\X\\a.htm")
    # The diff's suggested excludes, matched as cdexp matches them, leave the Content.* folders in too.
    for pattern in srv.WINDOWS_DIFF_EXCLUDE:
        rx = srv._name_pattern(pattern, ascii_case=False)
        assert not any(rx.fullmatch(p) for p in NOT_NOISE[:5]), pattern
    assert not any("Defender" in p for p in srv.WINDOWS_NOISE)


# -- D4: joined names starting with "[" ----------------------------------------------------------------------------------

def test_joined_names_starting_with_a_bracket_are_cut():
    names = " | ".join(f"[x]{i:04}.txt (committed 2020-01-01T00:00:{i % 60:02}Z)" for i in range(300))
    rows, cut = srv._cut_cells([{"names": names}], 100)
    assert len(rows[0]["names"]) < 200 and cut == 1
    lifecycle = json.dumps([f"/a/{i:04}.txt" for i in range(30)])
    assert srv._cut_cells([{"names": lifecycle}], 100) == ([{"names": lifecycle}], 0)  # kept whole to 8000
    assert not srv._names_list("[1, 2]") and not srv._names_list("[x] | [y]") and srv._names_list('["a"]')


# -- D5: search-index's failure counts only where it read the default index ---------------------------------------------

@pytest.mark.parametrize("options, ours, worth", [
    ({"path": "/Users/a/Desktop/not-an-index.edb"}, True, True),  # the agent's file: says nothing of the index
    ({}, True, False), ({"stores": ["mapi15"]}, True, False), ({"path": ""}, True, False),
    ({}, False, True),  # started elsewhere: its options are not known
])
async def test_only_a_failed_search_index_at_the_default_path_hides_the_offer(monkeypatch, options, ours, worth):
    _place(monkeypatch, [{"kind": "analysis", "status": "error", "analysis": "search-index", "disk": "pc",
                          "volume": "1@vss1", "id": 4}])
    monkeypatch.setattr(srv.client, "generation", _generation)
    if ours:
        srv._runs["1-4"] = ("pc", "1@vss1", "search-index", options)
    assert await srv._not_worth_offering(SI) is not worth


# -- D6: options_read_as after the hoisted findings -------------------------------------------------------------------

async def test_options_read_as_comes_after_read_failures(call, monkeypatch):
    _runs(monkeypatch, 1 << 30, ["evtx"])

    async def finished(job, shown=True):
        return {**job, "read_failures": 2, "read_failures_note": srv.READ_FAILURES_NOTE}

    monkeypatch.setattr(srv, "_finished", finished)
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="evtx", options={"event_ids": [4624]})
    assert list(out)[:5] == ["_untrusted", "read_failures", "read_failures_note", "options_read_as",
                             "options_read_as_note"]


# -- D7: run.sh checks the readers with cdexp's own python ---------------------------------------------------------------

ROOT = pathlib.Path(__file__).parent.parent


def _harness(tmp_path, beside: bool):
    fake = tmp_path / "bin" / "cdexp"
    fake.parent.mkdir()
    # fails at once past the check; without a python beside it, its shebang names one that has no readers
    fake.write_text("#!/bin/sh\nexit 3\n" if beside else "#!/usr/bin/python3\nimport sys; sys.exit(3)\n", newline="\n")
    fake.chmod(0o755)
    if beside:  # a python beside cdexp, as a venv has, that holds every reader
        python = tmp_path / "bin" / "python"
        python.write_text("#!/bin/sh\nexit 0\n", newline="\n")
        python.chmod(0o755)
    began = time.monotonic()
    posix_shell_only()
    run = subprocess.run(["sh", str(ROOT / "evals/realworld/run.sh"), str(tmp_path / "out")], capture_output=True,
                         text=True, timeout=60,
                         env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "CDEXP_MCP_CDEXP": str(fake),
                              "CASES": "hacking-case"})
    return run, time.monotonic() - began


def test_the_harness_checks_the_python_beside_cdexp(tmp_path):
    run, took = _harness(tmp_path, beside=True)
    assert run.returncode == 3 and "lacks an optional reader" not in run.stderr and took < 30


def test_the_harness_reads_the_shebang_without_one(tmp_path):
    run, took = _harness(tmp_path, beside=False)
    assert run.returncode == 2 and "lacks an optional reader" in run.stderr and took < 30


# -- small items --------------------------------------------------------------------------------------------------------

async def test_search_files_paces_are_kept_per_volume(monkeypatch):
    _selection(monkeypatch, [1000] * 50, "remote")
    srv._keep_files_pace("d", "1", 50, 50_000, 100.0)  # 2 s a file on volume 1
    assert ("d", "1") in srv._files_run and ("d", "2") not in srv._files_run
    with pytest.raises(srv.ToolError, match="At the pace an earlier search_files measured here"):
        await _files(max_files=50, max_seconds=30)
    _, words, measured = srv._files_cost("d", "2")
    assert not measured and "a typical time" in words
    srv._search_pace[("d", "1")] = 100e6
    srv._keep_files_pace("d", "1", 50, 50_000, 100.0)
    assert srv._file_seconds == {("d", "1"): pytest.approx(2.0, rel=0.01)} and srv._files_run == {}
    assert "s a file (a typical time" in srv._files_cost("d", "2")[1]  # volume 1's time a file is not volume 2's
    assert "s a file (measured here)" in srv._files_cost("d", "1")[1]
    assert "measured on this disk by an earlier search_files" in srv._prefetch_estimate("d", 300, "1")
    assert "typical" in srv._prefetch_estimate("d", 300, "2")


@pytest.mark.parametrize("columns, count", [(["line"], 2), (["line", "kind"], None),
                                             (["line", "time_from"], None)])
async def test_continuations_are_named_only_where_neither_column_shows(call, monkeypatch, columns, count):
    _job(monkeypatch, LOG_ROWS, "text-logs", ["text-logs"])
    assert (await call("cdexp_job_results", job_id="1-1", columns=columns)).get("continued_left_out") == count
    assert "both time_from and kind" in srv.CONTINUED_LEFT_OUT_NOTE


def test_the_stores_flag_note_names_missing_readers():
    assert srv.FLAG_NOTES["stores_not_read"] == srv.STORES_NOT_READ_NOTE + ". " + srv.MISSING_READERS_NOTE
    assert srv.FLAG_NOTES["stores_not_read"].count("missing_readers:") == 1


async def test_a_files_probe_that_gave_nothing_is_not_tried_again_for_a_while(monkeypatch):
    _selection(monkeypatch, [1_100_000] * 500, "remote")
    probes = []

    async def nothing(disk, volume, rows, seconds):
        probes.append(volume)
        return None

    monkeypatch.setattr(srv, "_probe_files", nothing)
    for _ in range(3):
        with pytest.raises(srv.ToolError, match="1.2 s a file"):
            await _files(max_files=500)
    assert probes == ["1"]
    srv._probe_failed[("files", "d", "1")] -= srv.PROBE_FAILED_SECONDS  # its while is over
    with pytest.raises(srv.ToolError):
        await _files(max_files=500)
    assert probes == ["1", "1"]


async def test_a_raw_probe_that_gave_nothing_is_not_tried_again_for_a_while(monkeypatch):
    probes = []

    async def nothing(disk, volume, begin, span, seconds):
        probes.append(volume)
        return None

    async def remote(_disk):
        return "remote"

    async def source_place(_disk):
        return ""

    async def size(_disk, _volume, _begin, _deadline=None):
        return 4 << 30

    monkeypatch.setattr(srv, "_range_size", size)
    monkeypatch.setattr(srv, "_probe_pace", nothing)
    monkeypatch.setattr(srv, "_disk_place", remote)
    monkeypatch.setattr(srv, "_source_place", source_place)
    for _ in range(3):
        assert await srv._search_too_costly("d", "1", 0, 2 << 30, 60, None) is not None
    assert probes == ["1"]
    srv._probe_failed[("raw", "d", "1")] -= srv.PROBE_FAILED_SECONDS
    await srv._search_too_costly("d", "1", 0, 2 << 30, 60, None)
    assert probes == ["1", "1"]


# -- D2's "not changed": an unseen check records no call as given by its job ------------------------------------------

async def test_an_unseen_checks_calls_are_not_given_by_its_job(monkeypatch):
    _job(monkeypatch, BURN_ROWS, "lnk", ["lnk"])
    monkeypatch.setattr(srv.client, "generation", _generation)
    call = {"tool": "cdexp_run_analysis", "arguments": {"disk": "d", "volume": "1", "kind": "evtx"}, "why": "w"}

    async def job_next_calls(job_id, *_a, **_kw):
        await srv._remember_offers([call], job_id)
        return {"next_calls": [call]}
    monkeypatch.setattr(srv, "_job_next_calls", job_next_calls)
    job = _done("lnk")
    await srv._finished(job, shown=False)
    assert srv._job_offers == {} and len(srv._offers) == 1  # still listed by cdexp_flagged itself
    assert srv._offers_unseen.get() is False  # reset after the check
    await srv._finished(job)
    assert srv._job_offers == {("1", str(job["id"])): {srv._offer_key(call["arguments"])}}


# -- the owner's backlog pick (2026-12-11): a known-bad file says nothing of the source's pace -----------------------

@pytest.mark.parametrize(("code", "measured"), [("known_bad", True), ("timeout", False)])
async def test_the_files_probe_skips_a_known_bad_file(monkeypatch, code, measured):
    from clouddiskexplorer_mcp.client import CdexpApiError

    async def post(*segments, body=None):
        if body["path"] == "/bad":
            raise CdexpApiError(409, code, "refused")
        return {"ticket": "t"}

    async def chunks(_segments, _ticket, **_):
        yield b"x" * 1000

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    rows = [{"path": "/bad", "ref": 0}, {"path": "/a", "ref": 1}, {"path": "/b", "ref": 2}]
    out = await REAL_PROBE_FILES("d", "1", rows, 60)
    if measured:
        files, got, _ = out
        assert (files, got) == (2, 2000)  # the next files read and counted
    else:
        assert out is None  # any other refusal is still a failed probe
