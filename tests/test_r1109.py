"""Fixes from eval round r1109 (2026-11-09, server 093dcb2): a blind image's file-name stem is hidden in row cells
only as a file name; and the harnesses name the agents' model."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest
from conftest import ToolFailed, cost_token
from test_round26 import _job
from test_round28 import _analysis, _generation, _jobs_listed

from clouddiskexplorer_mcp.client import CdexpApiError

import clouddiskexplorer_mcp.server as srv

ROOT = Path(__file__).parent.parent
STEM = "Harlowe"
LOCAL = f"/Volumes/cases/{STEM}.001"
URL_SOURCE = f"https://images.example.org/download/case/{STEM}.E01"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_job_options", "_burn_seen",
                 "_burn_files_cache", "_flag_checked", "_results_read", "_row_counts_cache", "_offers", "_job_offers",
                 "_secret_urls", "_retired_secrets", "_secret_disks", "_scrub_memo", "_cost_tokens", "_search_pace"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)


def _blind(monkeypatch, source=LOCAL):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"laptop": source})


# -- 1: the stem in row cells -------------------------------------------------------------------------------------------

EVIDENCE_URL = f"http://edit.example.com/config/id_check?.fn=Greg&.ln={STEM}&.id=someone"


@pytest.mark.parametrize("source", [LOCAL, URL_SOURCE])
def test_a_word_equal_to_the_images_stem_stays_in_evidence(monkeypatch, source):
    _blind(monkeypatch, source)
    for cell in (EVIDENCE_URL, f"{STEM} family", f"{STEM.lower()}@example.com", f"Mr {STEM.upper()}"):
        assert srv._scrub_cells([cell]) == [cell]


@pytest.mark.parametrize("source, cells", [
    (LOCAL, [f"not read: {STEM}.002 failed", f"{STEM}.0001", f"{STEM}.001", f"x {STEM}%2E003 y", f"{STEM}.vmdk"]),
    # Automated review of 9bf245f (1): EWF's later segments are spelled with letters.
    (URL_SOURCE, [f"segment {STEM.lower()}.E14 missing", f"{STEM}.EAA", f"{STEM}.ezz", f"{STEM}.FAB", f"{STEM}.E01",
                  f"{STEM}.qcow2"]),
])
def test_the_images_file_names_are_still_hidden_in_cells(monkeypatch, source, cells):
    _blind(monkeypatch, source)
    for cell in cells:
        out = srv._scrub_cells([cell])[0]
        assert STEM.casefold() not in out.casefold() and srv.HIDDEN_SOURCE in out, cell
    assert STEM not in srv._scrub_cells([json.dumps({"p": f"{STEM}.E05 copy" if source == URL_SOURCE
                                                     else f"{STEM}.005 copy"})])[0]


@pytest.mark.parametrize("name", [f"{STEM}.ad1", f"{STEM}.lx", f"{STEM}.weird"])
def test_a_stem_of_a_set_not_known_here_stays_hidden_anywhere(monkeypatch, name):
    _blind(monkeypatch, f"/Volumes/cases/{name}")
    out = srv._scrub_cells([EVIDENCE_URL])[0]
    assert out == EVIDENCE_URL.replace(STEM, srv.HIDDEN_SOURCE)  # fails closed: the stem hidden, nothing else


@pytest.mark.parametrize("name", [f"{STEM}.Ex01", f"{STEM}.E01", f"{STEM}.001", f"{STEM}.vmdk"])
def test_a_stem_of_a_set_known_here_is_evidence_elsewhere(monkeypatch, name):
    _blind(monkeypatch, f"/Volumes/cases/{name}")
    assert srv._scrub_cells([EVIDENCE_URL]) == [EVIDENCE_URL]


@pytest.mark.parametrize("column", ["note", "error", "notes", "read_error", "summary_note", "message"])
def test_cdexps_own_text_columns_hide_the_stem_anywhere(monkeypatch, column):
    # Automated review of 9bf245f (2): a per-item error or note is cdexp's text, scrubbed as its error text is.
    _blind(monkeypatch)
    rows = srv._scrub_cells([{column: f"cannot read {STEM} now", "url": EVIDENCE_URL,
                              "nested": {column: [f"{STEM} again"]}, "listed": {column: [{"detail": f"{STEM} too"}]}}])
    assert STEM not in rows[0][column] and rows[0]["url"] == EVIDENCE_URL and STEM not in rows[0]["nested"][column][0]
    assert STEM not in rows[0]["listed"][column][0]["detail"]  # inside cdexp's text, every key is its text


async def test_the_findings_errors_hide_the_stem_anywhere(monkeypatch):
    _blind(monkeypatch)

    async def get(*segments, params=None):
        return {"found": [{"error": f"hive {STEM} unreadable", "location": "system"}]}, {}

    async def ok(*_a, **_k):
        return None

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_require", ok)
    out = await srv._windows_findings("laptop", "1", "timezone", (), ())
    assert STEM not in out["found"][0]["error"]


def test_cdexps_own_error_text_still_hides_the_stem_anywhere(monkeypatch):
    _blind(monkeypatch)
    assert STEM not in srv._scrub(f"cannot open {STEM}: timed out")
    assert STEM not in srv._scrub(EVIDENCE_URL)


def test_a_url_or_host_of_a_hidden_source_is_still_hidden_in_cells(monkeypatch):
    _blind(monkeypatch, URL_SOURCE)
    for cell in (f"from https://images.example.org/…/{STEM}.E14", "images.example.org reset the connection",
                 f"see https://images.example.org/download/ca"):
        out = srv._scrub_cells([cell])[0]
        assert "images.example.org" not in out and srv.HIDDEN_SOURCE in out


def test_a_secrets_stem_is_hidden_in_cells_whatever_follows(monkeypatch):
    monkeypatch.setattr(srv, "_secret_urls", {"s": f"https://vault.example.net/x/{STEM}Token77.vhd?sig=abcdefghij"})
    monkeypatch.setattr(srv, "_secret_disks", {"s": "op://Vault/disk/url"})
    out = srv._scrub_cells([f"a {STEM}Token77 b"])[0]
    assert f"{STEM}Token77" not in out


def test_a_secrets_stem_equal_to_a_blind_one_stays_hidden_in_cells(monkeypatch):
    _blind(monkeypatch)
    monkeypatch.setattr(srv, "_secret_urls", {"s": f"https://vault.example.net/x/{STEM}.vhd?sig=abcdefghij"})
    monkeypatch.setattr(srv, "_secret_disks", {"s": "op://Vault/disk/url"})
    out = srv._scrub_cells([f"a {STEM} b"])[0]
    assert STEM not in out and "op://Vault/disk/url" in out


def test_the_error_scrub_and_the_cell_scrub_keep_their_own_patterns(monkeypatch):
    _blind(monkeypatch)
    assert STEM not in srv._scrub(f"x {STEM} y")  # builds and caches the error text's pattern
    assert srv._scrub_cells([EVIDENCE_URL]) == [EVIDENCE_URL]
    assert STEM not in srv._scrub(f"x {STEM} y")


def test_a_non_ascii_stems_json_spelling_is_hidden_as_a_file_name(monkeypatch):
    _blind(monkeypatch, "/Volumes/cases/\u00c6rlowe-disk.001")
    cell = json.dumps({"p": "\u00c6rlowe-disk.005 copy"})  # json.dumps escapes the \u00c6
    assert "\\u00c6rlowe-disk" in cell
    out = srv._scrub_cells([cell])[0]
    assert "rlowe-disk" not in out and srv.HIDDEN_SOURCE in out


async def test_job_results_and_result_text_keep_the_word(call, monkeypatch):
    _blind(monkeypatch)
    _job(monkeypatch, [{"url": EVIDENCE_URL, "note": f"{STEM}.003 not read"}], "browser-history", ["browser-history"])
    out = await call("cdexp_job_results", job_id="1-1")
    row = out["rows"][0]
    assert row["url"] == EVIDENCE_URL and STEM not in row["note"]
    distinct = await call("cdexp_job_results", job_id="1-1", distinct="url")
    assert distinct["distinct"]["values"][0]["value"] == EVIDENCE_URL


def test_the_window_scrubber_hides_the_stem_anywhere(monkeypatch):
    # Automated review of 9bf245f (2): a report's text mixes evidence with cdexp's notes, column by column unknown.
    _blind(monkeypatch)
    scrub, _ = srv._window_scrubber()
    out = scrub(b"", f"{EVIDENCE_URL} {STEM}.004\n".encode(), b"").decode()
    assert STEM not in out


@pytest.mark.parametrize("cell", [f"www.{STEM.lower()}.com", f"https://{STEM.lower()}.net/x", f"{STEM.lower()}.greg@mail.com",
                                  f"C:/Users/{STEM}.PC", f"C:/Users/{STEM}.000x", f"{STEM}.docx", f"{STEM}.js",
                                  f"{STEM}.example", f"{STEM}.co", f"{STEM}.E01x"])
def test_the_stem_before_anything_but_an_image_extension_is_evidence(monkeypatch, cell):
    # Review of the r1109 change (1): domains, e-mail addresses, USER.DOMAIN profile folders, other files.
    _blind(monkeypatch)
    assert srv._scrub_cells([cell]) == [cell]


@pytest.mark.parametrize("source, cell", [
    *((LOCAL, c) for c in (f"{STEM}.001", f"{STEM}.vmdk", f"{STEM}.qcow2", f"{STEM}.aff4", f"{STEM}%2E002",
                           f"{STEM}%2e003", f"({STEM}.002)", f"/x/{STEM}.003", f"{STEM}.12345")),
    *((URL_SOURCE, c) for c in (f"{STEM}.E14", f"{STEM}.e01", f"{STEM}.L01", f"{STEM}.S02", f"{STEM}.EAB")),
    *((URL_SOURCE.replace(".E01", ".Ex01"), c) for c in (f"{STEM}.Ex01", f"{STEM}.Ex9A", f"{STEM}.Lx02")),
])
def test_the_stem_before_an_image_or_segment_extension_is_hidden(monkeypatch, source, cell):
    _blind(monkeypatch, source)
    out = srv._scrub_cells([cell])[0]
    assert STEM.casefold() not in out.casefold() and srv.HIDDEN_SOURCE in out


def test_a_stem_that_is_another_sources_whole_name_stays_hidden(monkeypatch):
    # Review of the r1109 change (5): disk b's image file has no extension, so its name is the whole file name.
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"a": LOCAL, "b": f"/y/{STEM}"})
    assert STEM not in srv._scrub_cells([f"a {STEM} b"])[0]


# -- 2: check-image on a remote disk that does not open ---------------------------------------------------------------

def _failing_disk(monkeypatch, description: str, opens: bool = False) -> list:
    started: list = []

    async def post(*segments, body=None):
        started.append((segments[-1], body))
        return {"job": {"id": "7", "kind": "analysis", "status": "running", "analysis": segments[-1]}}

    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "w10", "description": description}], {}
        if segments == ("disks", "w10"):
            if opens:
                return {"size": 1 << 30, "image": "EnCase image (EWF-E01)", "evidence": [], "volumes": []}, {}
            raise CdexpApiError(503, "open_failed", "cannot open disk 'w10': the source did not answer in time")
        if segments == ("info",):
            return {"features": ["check-image"]}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    return started


async def test_check_image_of_a_remote_disk_that_does_not_open_is_refused(call, monkeypatch):
    started = _failing_disk(monkeypatch, "https://images.example.org/x/disk.E01")
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="w10", kind="check-image")
    text = str(refused.value)
    assert srv.CHECK_IMAGE_NOT_OPEN in text and not started
    out = await call("cdexp_run_analysis", disk="w10", kind="check-image", confirm_cost=cost_token(text))
    assert out["job"]["status"] == "running" and started == [("check-image", {})]


@pytest.mark.parametrize("description", ["/Volumes/case/disk.E01", "a saved chain"])
async def test_check_image_of_a_local_or_unplaced_disk_that_does_not_open_still_starts(call, monkeypatch, description):
    started = _failing_disk(monkeypatch, description)
    await call("cdexp_run_analysis", disk="w10", kind="check-image")
    assert started == [("check-image", {})]


async def test_check_image_of_a_small_remote_disk_that_opens_starts(call, monkeypatch):
    started = _failing_disk(monkeypatch, "https://images.example.org/x/disk.E01", opens=True)
    await call("cdexp_run_analysis", disk="w10", kind="check-image")
    assert started == [("check-image", {})]


# -- 3: each large clock change listed -----------------------------------------------------------------------------------

SECRETISH = "C:\\Users\\someone\\evil-clock.exe"
JUMPS = [
    {"logged": "2021-04-25T10:00:01.5Z", "old_time": "2021-04-25T12:00:00Z", "new_time": "2021-04-25T10:00:00Z",
     "jump_seconds": -7200.0, "large": True, "source": "System log, Kernel-General 1", "process": SECRETISH},
    {"logged": "2021-04-25T10:00:02Z", "old_time": "2021-04-25T12:00:00Z", "new_time": "2021-04-25T10:00:00Z",
     "jump_seconds": -7200.0, "large": True, "source": srv.CLOCK_4616_SOURCE, "process": SECRETISH},
    {"logged": "2021-04-29T19:00:00Z", "old_time": "2021-04-29T19:00:00Z", "new_time": "2021-04-30T00:00:02Z",
     "jump_seconds": 18002.0, "large": True, "source": srv.CLOCK_4616_SOURCE, "process": "svchost.exe"},
    {"logged": "not a time " + SECRETISH, "jump_seconds": 120.0, "large": True, "source": "x"},
    {"logged": "2021-04-29T21:00:00Z", "jump_seconds": 0.5, "large": False, "source": srv.CLOCK_4616_SOURCE},
]


async def _clock_job(call, monkeypatch, rows):
    _job(monkeypatch, rows, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "clock-changes", {})
    _jobs_listed(monkeypatch, [{**_analysis(1, "clock-changes"), "result": {"rows": len(rows)}}])
    return await call("cdexp_job_status", job_id="1-1")


async def test_each_large_change_is_listed_once_with_its_times(call, monkeypatch):
    status = await _clock_job(call, monkeypatch, JUMPS)
    assert status["large_jumps"] == [
        {"logged": "2021-04-25T10:00:01.5Z", "from": "2021-04-25T12:00:00Z", "to": "2021-04-25T10:00:00Z",
         "seconds": -7200.0, "direction": "back", "process": "evil-clock.exe"},
        {"logged": "2021-04-29T19:00:00Z", "from": "2021-04-29T19:00:00Z", "to": "2021-04-30T00:00:02Z",
         "seconds": 18002.0, "direction": "forward", "process": "svchost.exe"},
        {"logged": None, "from": None, "to": None, "seconds": 120.0, "direction": "forward"}]
    assert status["clock_jumps"]["forward"] + status["clock_jumps"]["back"] == len(status["large_jumps"])
    assert status["large_jumps_note"] == srv.LARGE_JUMPS_NOTE and "report every one" in srv.LARGE_JUMPS_NOTE
    # Round r1110b, item 2: each change's program by its file name, on the job (labelled untrusted); never its path,
    # and never on cdexp_flagged's fixed-words flag.
    assert "someone" not in json.dumps({k: v for k, v in status.items() if k != "rows_here"})
    flagged = await call("cdexp_flagged")
    flag = [f for f in flagged["flagged"] if f["flag"] == "clock_large_jumps"][0]
    # Round r1215, item 1: the status listed them, so the flag counts them.
    assert flag["large_jumps_given"] == len(status["large_jumps"]) and "large_jumps" not in flag
    assert "evil-clock" not in json.dumps(flagged) and "svchost" not in json.dumps(flagged)
    srv._jumps_given.clear()  # a flag read first lists them, with no program's name
    flag = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "clock_large_jumps"][0]
    assert flag["large_jumps"] == srv._flag_jumps(status["large_jumps"])
    assert all("process" not in j for j in flag["large_jumps"])


async def test_large_changes_read_over_several_pages_agree_with_the_counts(call, monkeypatch):
    rows = JUMPS * 2 + [{**JUMPS[2], "logged": "2021-04-29T19:00:00.5Z", "source": "System log, Kernel-General 1"}]
    monkeypatch.setattr(srv, "RESULT_MAX", 3)  # the rows are read three at a time
    status = await _clock_job(call, monkeypatch, rows)
    assert len(status["large_jumps"]) == status["clock_jumps"]["forward"] + status["clock_jumps"]["back"] == 4
    assert [j["logged"] for j in status["large_jumps"][:2]] == ["2021-04-25T10:00:01.5Z", "2021-04-29T19:00:00Z"]


def test_changes_are_ordered_by_time_not_text():
    a, b = "2021-01-01T09:00:00Z", "2021-01-01T09:01:00Z"
    jumps = {("2021-01-01T10:00:01.5Z", a, b, 60.0, (a, b)), ("2021-01-01T10:00:01Z", b, a, -60.0, (b, a))}
    assert [j["logged"] for j in srv._jump_list(jumps)] == ["2021-01-01T10:00:01Z", "2021-01-01T10:00:01.5Z"]


async def test_many_large_changes_are_cut_with_a_count(call, monkeypatch):
    rows = [{"logged": f"2021-01-{d:02}T00:00:00Z", "old_time": f"2021-01-{d:02}T00:00:00Z",
             "new_time": f"2021-01-{d:02}T01:00:00Z", "jump_seconds": 3600.0, "large": True, "source": "x"}
            for d in range(1, 26)]
    status = await _clock_job(call, monkeypatch, rows)
    assert len(status["large_jumps"]) == srv.LARGE_JUMPS_SHOWN and status["large_jumps_left_out"] == 5
    flag = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "clock_large_jumps"][0]
    assert flag["large_jumps_left_out"] == 5  # review of the r1109 change (8)
    assert status["large_jumps"][0]["logged"] == "2021-01-01T00:00:00Z"


async def test_no_large_change_lists_none(call, monkeypatch):
    status = await _clock_job(call, monkeypatch, JUMPS[-1:] + [{**JUMPS[-1], "source": srv.CLOCK_4616_SOURCE}])
    assert "large_jumps" not in status and status["clock_jumps"]["security_4616"] == 2


# -- 4: a mail subject brings its body_preview --------------------------------------------------------------------------

MAIL_ROWS = [{"folder": "Inbox", "from": "a@example.com", "subject": "plans", "body_preview": "meet at the dock",
              "body_length": 900}]


@pytest.mark.parametrize("columns, added", [(["from", "subject"], ["body_preview"]),
                                            (["subject", "body_preview"], None), (["from", "folder"], None)])
async def test_a_mail_subject_brings_its_body_preview(call, monkeypatch, columns, added):
    _job(monkeypatch, MAIL_ROWS, "mail", ["mail"])
    out = await call("cdexp_job_results", job_id="1-1", columns=columns)
    assert out.get("columns_added") == added
    if added:
        assert out["rows"][0]["body_preview"] == "meet at the dock"
        assert out["columns_added_note"] == srv.COLUMNS_ADDED_NOTES["mail"]
        assert "body_preview" not in (out.get("substance_left_out") or {})
    else:
        assert "columns_added_note" not in out


async def test_a_mail_job_without_previews_gets_nothing_added(call, monkeypatch):
    _job(monkeypatch, [{"subject": "x", "from": "y"}], "mail", ["mail"])
    out = await call("cdexp_job_results", job_id="1-1", columns=["subject"])
    assert "columns_added" not in out


# -- 5: a shadow copy's offers a live run covers ------------------------------------------------------------------------

SYSTEM_LOG = srv.VISTA_LOGS + "/System.evtx"


def _shadow_place(monkeypatch, files: dict, runs: list):
    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [], {}
        if segments[-1] == "find":
            volume = segments[3]
            if volume not in files:
                raise CdexpApiError(500, "internal", "no")
            return [r for r in files[volume] if r["path"].rsplit("/", 1)[-1].casefold()
                    == params["pattern"].casefold()], {}
        if segments == ("info",):  # 2026-12-23: search-index's rule asks which database cdexp reads
            return {"features": []}, {}
        raise AssertionError(segments)

    async def runs_known():
        return list(runs)

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_runs_known", runs_known)


def _file(path, deleted=False):
    # Backlog item 58: a size or time not known is never the same file's: these fakes give both.
    return {"path": path, "kind": "file", "deleted": deleted, "size": 1 << 20, "mtime": "2015-03-20T08:00:00Z"}


CDROM = {"disk": "pc", "volume": "1@vss1", "kind": "evtx", "options": {"providers": ["cdrom"]}}
BURNS = {"disk": "pc", "volume": "1@vss1", "kind": "burns"}
SI = {"disk": "pc", "volume": "1@vss1", "kind": "search-index", "options": {"stores": ["mapi15"]}}
LIVE_LOG = {"1": [_file(SYSTEM_LOG)], "1@vss1": [_file(SYSTEM_LOG.upper())]}


@pytest.mark.parametrize("call_, runs, files, held", [
    (CDROM, [("1-3", "pc", "1", "evtx", {"providers": ["cdrom"]}, "done")], LIVE_LOG, True),
    (CDROM, [("1-3", "pc", "1", "evtx", {}, "done")], LIVE_LOG, True),  # a whole evtx covers it
    (CDROM, [("1-3", "pc", "1", "evtx", {"providers": ["cdrom"]}, "error")], LIVE_LOG, False),
    (CDROM, [("1-3", "pc", "1", "evtx", {"ids": [1]}, "done")], LIVE_LOG, False),  # a narrower run covers nothing
    (CDROM, [("1-3", "pc", "2", "evtx", {}, "done")], LIVE_LOG, False),  # another volume
    (CDROM, [("1-3", "pc", "1", "evtx", {}, "done")], {"1": [], "1@vss1": [_file(SYSTEM_LOG)]}, False),  # live gone
    (CDROM, [("1-3", "pc", "1", "evtx", {}, "done")], {"1": [_file(SYSTEM_LOG, True)],
                                                        "1@vss1": [_file(SYSTEM_LOG)]}, False),  # deleted live
    (CDROM, [("1-3", "pc", "1", "evtx", {}, "done")], {"1": [], "1@vss1": []}, True),  # neither has one
    (CDROM, [("1-3", "pc", "1", "evtx", {}, "done")], {"1@vss1": [_file(SYSTEM_LOG)]}, False),  # not known
    (CDROM, [("1-3", "pc", "1", "evtx", {}, "done")], {"1@vss1": []}, False),  # the live answer not known
    # Review of the r1109 change (3): a live log that rolled over or was cleared is still there, but not the same file.
    (CDROM, [("1-3", "pc", "1", "evtx", {}, "done")], {"1": [{**_file(SYSTEM_LOG), "mtime": "2015-03-25T10:00:00Z"}],
                                                        "1@vss1": [{**_file(SYSTEM_LOG), "mtime": "2015-03-20T09:00:00Z"}]},
     False),
    (CDROM, [("1-3", "pc", "1", "evtx", {}, "done")], {"1": [{**_file(SYSTEM_LOG), "size": 1 << 20}],
                                                        "1@vss1": [{**_file(SYSTEM_LOG), "size": 2 << 20}]}, False),
    (CDROM, [("1-3", "pc", "1", "evtx", {}, "done")], {"1": [_file(SYSTEM_LOG)]}, False),  # the copy's not known
    # review of the 2026-11-12 backlog work: burns reads the change journal too, which System.evtx says nothing of
    (BURNS, [("1-3", "pc", "1", "burns", {}, "done")], LIVE_LOG, False),
    (SI, [("1-3", "pc", "1", "search-index", {}, "done")],
     {"1": [_file(srv.SEARCH_DB_DEFAULT)], "1@vss1": [_file(srv.SEARCH_DB_DEFAULT)]}, True),
    (SI, [("1-3", "pc", "1", "search-index", {}, "done")],
     {"1": [], "1@vss1": [_file(srv.SEARCH_DB_DEFAULT)]}, False),
])
async def test_a_shadow_copys_offer_a_live_run_covers_is_held_back(monkeypatch, call_, runs, files, held):
    _shadow_place(monkeypatch, files, runs)
    assert await srv._not_worth_offering(call_) is held
    assert await srv._not_worth_offering({**call_, "volume": "1"}) is False  # the live volume itself: as before


async def test_other_kinds_on_a_shadow_copy_are_offered_as_before(monkeypatch):
    _shadow_place(monkeypatch, LIVE_LOG, [("1-3", "pc", "1", "google-drive", {}, "done")])
    assert await srv._not_worth_offering({"disk": "pc", "volume": "1@vss1", "kind": "google-drive"}) is False


# -- 6: a where's offset that came from nothing of that where ---------------------------------------------------------

LARGE = [{"n": i, "large": i % 2 == 0} for i in range(20)]


async def test_an_unknown_offset_with_where_counts_the_matches_and_says_so(call, monkeypatch):
    _job(monkeypatch, LARGE, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=12)  # a row's place in the job
    # Review of the r1110b change (5): past the where's 10 matches, past_end_note alone says so.
    assert "skipped_matches" not in out and out["rows"] == [] and out["matched"] == 10 and "past_end_note" in out
    mid = await call("cdexp_job_results", job_id="1-1", where={"large": False}, offset=3)  # round r1110b, item 1
    assert mid["skipped_matches"] == 3 and [r["n"] for r in mid["rows"]] == [7, 9, 11, 13, 15, 17, 19]


async def test_an_offset_below_a_count_this_where_gave_is_used(call, monkeypatch):
    _job(monkeypatch, LARGE, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    counted = await call("cdexp_job_results", job_id="1-1", where={"large": True}, count_only=True)
    assert counted["matched"] == 10
    out = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=8)
    assert "skipped_matches" not in out and [r["n"] for r in out["rows"]] == [16, 18]
    past = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=10)
    # Review of the r1109 change (4): with the count known, an offset past it is paging past the end.
    assert "skipped_matches" not in past and past["rows"] == [] and "past_end_note" in past
    other = await call("cdexp_job_results", job_id="1-1", where={"large": False}, offset=8)
    assert other["skipped_matches"] == 8 and [r["n"] for r in other["rows"]] == [17, 19]  # another where's count is not this one's
    later = await call("cdexp_job_results", job_id="1-1", where={"large": True}, rows_from=4, offset=2)
    assert later["skipped_matches"] == 2  # nor one from other rows_from


async def test_an_offset_without_where_is_used_as_before(call, monkeypatch):
    _job(monkeypatch, LARGE, "clock-changes", ["clock-changes"])
    out = await call("cdexp_job_results", job_id="1-1", offset=12)
    assert "skipped_matches" not in out and out["rows"][0]["n"] == 12


# -- 7: which side of a diff is the later one ----------------------------------------------------------------------------

def _acquired_disks(monkeypatch, times: dict):
    asked: list = []

    async def get(*segments, params=None):
        if segments[0] == "disks" and len(segments) == 2:
            asked.append(segments[1])
            value = times.get(segments[1])
            if value is None:
                raise CdexpApiError(503, "open_failed", "did not answer")
            return {"evidence": [{"key": "model", "value": "x"}, {"key": "acquired", "value": value}]}, {}
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)
    return asked


@pytest.mark.parametrize("args, later, basis", [
    (("pc", "1", "pc", "1@vss1"), "a", "shadow"),
    (("pc", "1@vss2", "pc", "1"), "b", "shadow"),
    (("pc", "1@vss1", "pc", "1@vss2"), None, None),  # two copies: not told here
    (("pc", "2", "pc", "1@vss1"), None, None),  # a copy of another volume
    (("pc", "1", "pc", "2"), None, None),
])
async def test_a_shadow_copy_is_the_earlier_side(monkeypatch, args, later, basis):
    _acquired_disks(monkeypatch, {})
    out = await srv._sides_order(*args)
    assert out.get("sides_order") == ({"later": later, "basis": basis} if later else None)
    if later:
        assert out["sides_order_note"].startswith(f"sides_order: {later} is the later side")
        assert srv.SIDES_MEANING[later] in out["sides_order_note"]


@pytest.mark.parametrize("a, b, later", [
    ("2012-07-16 10:00:00 (local time)", "2012-07-03 09:00:00 UTC", "a"),
    ("2012-07-03 09:00:00", "2012-07-16 10:00:00", "b"),
    ("2012-07-03 09:00:00", "2012-07-04 20:00:00", None),  # within two days: zones could swap them
    ("unknown", "2012-07-16 10:00:00", None),
])
async def test_two_images_are_ordered_by_their_acquired_times(monkeypatch, a, b, later):
    _acquired_disks(monkeypatch, {"usb1": a, "usb2": b})
    out = await srv._sides_order("usb1", "1", "usb2", "1")
    assert out.get("sides_order", {}).get("later") == later
    if later:
        assert out["sides_order"]["basis"] == "acquired" and "two days" in out["sides_order_note"]


async def test_an_image_listing_two_acquired_times_is_not_ordered(monkeypatch):
    async def get(*segments, params=None):
        extra = [{"key": "acquired", "value": "2012-07-20 10:00:00"}] if segments[1] == "usb1" else []
        return {"evidence": [{"key": "acquired", "value": "2012-07-01 10:00:00"}, *extra]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._sides_order("usb1", "1", "usb2", "1") == {}


async def test_an_unanswered_disk_is_asked_again(monkeypatch):
    asked = _acquired_disks(monkeypatch, {"usb2": "2012-07-16 10:00:00"})
    assert await srv._sides_order("usb1", "1", "usb2", "1") == {}
    asked2 = _acquired_disks(monkeypatch, {"usb1": "2012-07-03 10:00:00", "usb2": "2012-07-16 10:00:00"})
    assert (await srv._sides_order("usb1", "1", "usb2", "1"))["sides_order"]["later"] == "b"
    assert asked and asked2
    asked3 = _acquired_disks(monkeypatch, {})
    assert (await srv._sides_order("usb1", "1", "usb2", "1"))["sides_order"]["later"] == "b" and not asked3  # cached


async def test_a_diffs_start_and_first_page_say_which_side_is_later(call, monkeypatch):
    from test_round26 import _features, _post

    async def names():
        return {"pc"}

    monkeypatch.setattr(srv, "_saved_names", names)
    _post(monkeypatch)
    _features(monkeypatch, [])
    out = await call("cdexp_run_analysis", disk="pc", volume="1", kind="diff",
                     options={"other_disk": "pc", "other_volume": "1@vss1"})
    assert out["sides_order"] == {"later": "a", "basis": "shadow"}
    srv._remember_run("1-1", "pc", "1", "diff", {"other_disk": "pc", "other_volume": "1@vss1"})
    _job(monkeypatch, [{"change": "added", "path": "/x"}], "diff", ["diff"])
    _generation(monkeypatch)
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["sides_order"]["later"] == "a"
    assert "sides_order" not in await call("cdexp_job_results", job_id="1-1", offset=1)


# -- 8: a timeout counts the other calls waiting on its disk -----------------------------------------------------------

async def test_a_timeout_says_how_many_other_calls_were_waiting_on_that_disk(call, monkeypatch):
    release = asyncio.Event()

    async def get(*segments, params=None):
        if segments[:2] == ("disks", "slow"):
            if params and params.get("path") == "/first":
                raise CdexpApiError(0, "timeout", "cdexp gui did not answer within 600 s")
            await release.wait()
            raise CdexpApiError(0, "timeout", "cdexp gui did not answer within 600 s")
        if segments[:2] == ("disks", "fast"):
            raise CdexpApiError(0, "timeout", "cdexp gui did not answer within 600 s")
        raise AssertionError(segments)

    monkeypatch.setattr(srv.client, "get", get)
    waiting = [asyncio.create_task(call("cdexp_stat", disk="slow", volume="2", path=f"/w{i}")) for i in range(3)]
    await asyncio.sleep(0.05)
    with pytest.raises(ToolFailed) as first:
        await call("cdexp_stat", disk="slow", volume="2", path="/first")
    assert "3 other calls of this server on this disk were still waiting" in str(first.value)
    with pytest.raises(ToolFailed) as other:
        await call("cdexp_stat", disk="fast", volume="2", path="/x")
    assert "other call" not in str(other.value)  # another disk's calls are not counted
    release.set()
    texts = [str(e) for e in await asyncio.gather(*waiting, return_exceptions=True)]
    assert all("[timeout]" in t for t in texts)
    assert srv._in_flight == {}


async def test_a_tool_calling_another_counts_once(call, monkeypatch):
    # Review of the r1109 change (2): an inner call on the same disk counted the outer one as another call.
    @srv.cdexp_errors
    async def inner(*, disk):
        raise CdexpApiError(0, "timeout", "cdexp gui did not answer within 600 s")

    @srv.cdexp_errors
    async def outer(*, disk):
        return await inner(disk=disk)

    with pytest.raises(srv.ToolError) as failed:
        await outer(disk="solo")
    assert "still waiting" not in str(failed.value) and srv._in_flight == {}
    srv._in_flight["solo"] = 1  # one other, outside: counted, in the singular
    with pytest.raises(srv.ToolError) as failed:
        await outer(disk="solo")
    assert "1 other call of this server on this disk was still waiting" in str(failed.value)
    srv._in_flight.clear()


async def test_other_errors_never_count_calls(call, monkeypatch):
    async def get(*segments, params=None):
        raise CdexpApiError(404, "not_found", "no such entry")

    monkeypatch.setattr(srv.client, "get", get)
    srv._in_flight["slow"] = 2
    with pytest.raises(ToolFailed) as failed:
        await call("cdexp_stat", disk="slow", volume="2", path="/x")
    assert "still waiting" not in str(failed.value) and srv._in_flight == {"slow": 2}
    srv._in_flight.clear()


# -- 9: prefetch's files note when it starts ------------------------------------------------------------------------

@pytest.mark.parametrize("options, features, noted", [
    ({"name": ["CMD.EXE"]}, ["prefetch", "prefetch-files", "prefetch-names"], True),
    ({"name": ["CMD.EXE"], "files": True}, ["prefetch", "prefetch-files", "prefetch-names"], False),
    ({"name": ["CMD.EXE"]}, ["prefetch", "prefetch-names"], False),  # an older cdexp lists files always
])
async def test_a_prefetch_without_files_says_so_when_it_starts(call, monkeypatch, options, features, noted):
    from test_round26 import _features, _post
    _post(monkeypatch)
    _features(monkeypatch, features)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="prefetch", options=options)
    assert (out.get("files_note") == srv.PREFETCH_FILES_STARTED_NOTE) is noted


# -- the harnesses name a model -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("harness", ["evals/run.sh", "evals/realworld/run.sh"])
def test_every_eval_harness_names_the_agents_model(harness):
    text = (ROOT / harness).read_text()
    assert re.search(r'^MODEL=\$\{CDEXP_EVAL_MODEL:-claude-[a-z0-9-]+\}$', text, re.M)
    assert text.count("claude -p") == text.count('--model "$MODEL"') >= 1
    assert "max-budget" not in text
