"""Fixes from eval round r1104 (2026-11-04, server a5c3cad): row cells scrubbed of a hidden or secret source; the noise
text no longer says Defender's scan store is left out, and a page mostly of it says how to drop it; ext-deleted's
likely_name brings likely_basis and likely_from; clock-changes counts the processes of its large jumps; a where with an
offset its own paging did not give says first what it skipped; a run with the offered file's path covers a per-file
offer; a mail job's long summary notes given once per job; prefetch's null files explained; a pcap page hiding http
points at the form posts. And cdexp's analysis-partial (2f07dd5), recycle-bin-removed (979739e) and diff-by-folder
(5fbcffc)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import ToolFailed
from test_round26 import EVIDENCE, Volume, _features, _job
from test_round28 import PCAP, _analysis, _generation, _jobs_listed, _real_features

import clouddiskexplorer_mcp.server as srv

NEW_FEATURES = ("analysis-partial", "recycle-bin-removed", "diff-by-folder")
HOST = "archive.org"
URL = f"https://{HOST}/download/case-image/001Win10.E01"
NOTE = f"not read: HTTP 500 Internal Server Error from https://{HOST}/…/001Win10.E14"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_job_options", "_burn_seen",
                 "_burn_files_cache", "_flag_checked", "_results_read", "_row_counts_cache", "_offers", "_job_offers",
                 "_secret_urls", "_retired_secrets", "_secret_disks", "_scrub_memo"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)


def _blind(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"w10": URL})


def test_cdexp_declares_every_feature_adopted_and_the_readme_names_each():
    real = _real_features(burns=True)
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    for feature in NEW_FEATURES:
        assert feature in real
        assert f"feature `{feature}`" in readme


# -- 1: row cells scrubbed ----------------------------------------------------------------------------------------------

EXIF_ROWS = [{"path": "/Users/a/Pictures/x.jpg", "ref": "123456789012345678", "note": NOTE, "size": 5},
             {"path": "/Users/a/Pictures/y.jpg", "ref": "42", "note": None, "size": 6, "tags": [NOTE, 7]}]


async def test_a_blind_examinations_row_cells_never_name_the_source(call, monkeypatch):
    _blind(monkeypatch)
    _job(monkeypatch, EXIF_ROWS, "exif", ["exif"])
    out = await call("cdexp_job_results", job_id="1-1")
    text = json.dumps(out)
    assert HOST not in text and "001Win10" not in text
    assert out["rows"][0]["note"].startswith("not read: HTTP 500 Internal Server Error from ")
    assert srv.HIDDEN_SOURCE in out["rows"][0]["note"]
    assert out["rows"][1]["tags"] == [out["rows"][0]["note"], 7]
    assert out["rows"][0]["ref"] == "123456789012345678" and out["rows"][0]["path"] == EXIF_ROWS[0]["path"]
    assert isinstance(out["rows"][0]["note"], str)


async def test_without_hiding_a_row_keeps_its_text(call, monkeypatch):
    _job(monkeypatch, EXIF_ROWS, "exif", ["exif"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["rows"][0]["note"] == NOTE


async def test_a_secret_disks_url_is_scrubbed_from_cells_always(call, monkeypatch):
    secret = "https://store.example.net/share/tok3nABCDEFGHIJ/disk.vhd?sig=SECRETSIG123456"
    monkeypatch.setattr(srv, "_secret_urls", {"vault": secret})
    monkeypatch.setattr(srv, "_secret_disks", {"vault": "op://Vault/disk/url"})
    _job(monkeypatch, [{"note": f"request to {secret} failed", "ref": "1"}], "exif", ["exif"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert "SECRETSIG" not in json.dumps(out) and "tok3n" not in json.dumps(out)


async def test_distinct_values_and_rows_here_are_scrubbed(call, monkeypatch):
    _blind(monkeypatch)
    _job(monkeypatch, EXIF_ROWS, "exif", ["exif"])
    out = await call("cdexp_job_results", job_id="1-1", distinct="note")
    assert HOST not in json.dumps(out) and out["distinct"]["values"]
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [{**_analysis(1, "exif"), "result": {"rows": 2}}])
    status = await call("cdexp_job_status", job_id="1-1")
    assert status["rows_here"] and HOST not in json.dumps(status)


async def test_job_result_text_is_scrubbed(call, monkeypatch):
    _blind(monkeypatch)
    data = f"path,note\n/a.jpg,{NOTE}\n".encode()

    async def job_in(job_id):
        return "1"

    async def job(job_id):
        return {"id": job_id, "analysis": "exif", "status": "done", "kind": "analysis"}

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def download(segments, ticket, offset, max_bytes):
        return data[offset:offset + max_bytes], offset + max_bytes < len(data)

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "download", download)
    out = await call("cdexp_job_result_text", job_id="1-1", format="csv")
    assert HOST not in json.dumps(out) and srv.HIDDEN_SOURCE in json.dumps(out) and out["bytes"] == len(data)


async def test_a_stat_entrys_dedup_error_is_scrubbed(call, monkeypatch):
    _blind(monkeypatch)

    async def get(*segments, params=None):
        return {"path": "/f", "kind": "file", "dedup": {"error": f"chunk store read failed: {URL}"}}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_stat", disk="w10", volume="2", path="/f")
    assert HOST not in json.dumps(out) and srv.HIDDEN_SOURCE in out["entry"]["dedup"]["error"]


def test_a_decimal_or_hex_cell_is_never_scrubbed(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"d": "https://h.example.net/x/0123456789abcdef.E01"})
    rows = srv._scrub_cells([{"sha": "0123456789abcdef", "note": "0123456789abcdef.E02 failed"}])
    assert rows[0]["sha"] == "0123456789abcdef" and "0123456789abcdef" not in rows[0]["note"]


def test_with_nothing_hidden_rows_go_back_as_they_are():
    assert srv._cell_scrubber() is None
    assert srv._scrub_cells(EXIF_ROWS) is EXIF_ROWS


def test_a_failed_check_gives_its_placeholder_and_a_string(monkeypatch):
    _blind(monkeypatch)

    def broken(_secrets, **_kw):
        raise RuntimeError("no")

    monkeypatch.setattr(srv, "_scrubber_full", broken)
    assert srv._scrub_cells([{"note": NOTE, "n": 1}]) == [{"note": srv.SCRUB_FAILED, "n": 1}]


async def test_a_findings_error_is_scrubbed(call, monkeypatch):
    _blind(monkeypatch)

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["accounts"]}, {}
        return {"found": [{"system": "windows", "error": f"SAM not read: {URL}"}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_accounts", disk="w10", volume="2")
    assert HOST not in json.dumps(out)


# -- 2: Defender's scan store is kept, and said so ------------------------------------------------------------------------

STORE = "/ProgramData/Microsoft/Windows Defender/Scans/History/Store/"


def test_the_noise_text_no_longer_says_defenders_store_is_left_out():
    text = srv.Noise.__metadata__[0].description
    assert "nor Windows Defender's scan store" in text and "kept as evidence" in text
    assert srv._is_noise(STORE + "ABC") is False


def _found(monkeypatch, paths):
    async def select(*args, **kwargs):
        return [{"path": p, "name": p.rsplit("/", 1)[-1], "kind": "file", "deleted": True} for p in paths], False, True

    monkeypatch.setattr(srv, "_select", select)
    _features(monkeypatch, [])


@pytest.mark.parametrize("store, other, noise, noted", [(3, 2, "exclude", True), (2, 2, "exclude", False),
                                                         (3, 0, "include", True), (0, 3, "exclude", False),
                                                         (2, 1, None, True), (1, 2, "include", False)])
async def test_a_page_mostly_of_defenders_store_says_how_to_drop_it(call, monkeypatch, store, other, noise, noted):
    _found(monkeypatch, [f"{STORE}{i:04X}" for i in range(store)] + [f"/Users/a/{i}.txt" for i in range(other)])
    out = await call("cdexp_find", disk="pc", volume="2", pattern="*", **({"noise": noise} if noise else {}))
    assert ("defender_store_note" in out) is noted
    if noted:
        assert out["defender_store_entries"] == store
        assert srv.DEFENDER_STORE_EXCLUDE in out["defender_store_note"]
        assert srv._name_pattern(srv.DEFENDER_STORE_EXCLUDE, ascii_case=False).fullmatch(STORE.lower() + "x")


# -- 3: likely_name brings likely_basis and likely_from ---------------------------------------------------------------

EXT_ROWS = [{"inode": 12, "likely_name": "a.txt", "likely_basis": "live-before-deletion", "likely_from": "why",
             "names": "a.txt"}]


@pytest.mark.parametrize("columns, added", [(["inode", "likely_name"], ["likely_basis", "likely_from"]),
                                            (["likely_name", "likely_from"], ["likely_basis"]),
                                            (["inode", "names"], None),
                                            (["likely_name", "likely_basis", "likely_from"], None)])
async def test_likely_name_brings_the_columns_that_say_how_to_read_it(call, monkeypatch, columns, added):
    _job(monkeypatch, EXT_ROWS, "ext-deleted", ["ext-deleted"])
    out = await call("cdexp_job_results", job_id="1-1", columns=columns)
    assert out.get("columns_added") == added
    if added:
        assert list(out["rows"][0]) == [*columns, *added] and out["columns_added_note"] == srv.COLUMNS_ADDED_NOTES["ext-deleted"]


async def test_a_job_without_likely_basis_gets_nothing_added(call, monkeypatch):
    _job(monkeypatch, [{"inode": 1, "likely_name": "a"}], "ext-deleted", ["ext-deleted"])
    out = await call("cdexp_job_results", job_id="1-1", columns=["likely_name"])
    assert "columns_added" not in out


# -- 4: clock-changes' processes ---------------------------------------------------------------------------------------

def _clock(process_a, process_b):
    return [{"jump_seconds": -7200.0, "large": True, "source": "System log, Kernel-General 1", "process": process_a,
             "old_time": "t1", "new_time": "t2"},
            {"jump_seconds": 18002.0, "large": True, "source": srv.CLOCK_4616_SOURCE, "process": process_b,
             "old_time": "t3", "new_time": "t4"},
            {"jump_seconds": 1.0, "large": False, "source": srv.CLOCK_4616_SOURCE, "process": "c:\\other.exe"}]


@pytest.mark.parametrize("a, b, many", [("C:\\Windows\\System32\\svchost.exe", "C:\\Program Files\\x\\" + EVIDENCE,
                                         2), ("svchost.exe", "SVCHOST.EXE", None), ("svchost.exe", None, None)])
async def test_the_large_jumps_processes_are_counted_never_named(call, monkeypatch, a, b, many):
    _job(monkeypatch, _clock(a, b), "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "clock-changes", {})
    _jobs_listed(monkeypatch, [{**_analysis(1, "clock-changes"), "result": {"rows": 3}}])
    status = await call("cdexp_job_status", job_id="1-1")
    assert status.get("jump_processes") == many
    assert "never from another jump's" in srv.CLOCK_JUMPS_NOTE
    flagged = await call("cdexp_flagged")
    flag = [f for f in flagged["flagged"] if f["flag"] == "clock_large_jumps"][0]
    assert flag.get("jump_processes") == many
    assert EVIDENCE not in json.dumps({k: v for k, v in status.items() if k != "rows_here"})
    if many:
        assert status["jump_processes_note"] == srv.JUMP_PROCESSES_NOTE and EVIDENCE not in json.dumps(flagged)


# -- 5: an offset with where, said first --------------------------------------------------------------------------------

ROWS = [{"n": i, "large": i % 2 == 0} for i in range(10)]


async def test_an_offset_not_from_this_wheres_paging_says_first_what_it_skipped(call, monkeypatch):
    # Round r1110b, item 1: such an offset counts the matches, and the page says first what it skipped.
    _job(monkeypatch, ROWS, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=3)
    assert list(out)[:3] == ["_untrusted", "skipped_matches", "offset_where_note"]
    assert out["skipped_matches"] == 3 and "rows_from, not offset" in out["offset_where_note"]
    assert [r["n"] for r in out["rows"]] == [6, 8]
    page = await call("cdexp_job_results", job_id="1-1", where={"large": True}, limit=2)
    assert page["next_offset"] == 2 and "skipped_matches" not in page
    following = await call("cdexp_job_results", job_id="1-1", where={"large": True}, offset=2, limit=2)
    assert "skipped_matches" not in following and "offset_where_note" not in following
    assert [r["n"] for r in following["rows"]] == [4, 6]
    other = await call("cdexp_job_results", job_id="1-1", where={"large": False}, offset=2)
    assert other["skipped_matches"] == 2  # another where's paging is not this one's


# -- 6: a run with the offered file's path covers the offer -----------------------------------------------------------

CAPTURE = "/Documents and Settings/Mr. X/interception"


def _known(path, status="done", kind="pcap", volume="2"):
    return [("1-5", "pc", volume, kind, {"path": path} if path is not None else {}, status)]


@pytest.mark.parametrize("path, status, covered", [(CAPTURE, "done", True), (CAPTURE.upper(), "running", True),
                                                   ("/Documents and Settings", "done", True),
                                                   ([CAPTURE, "/x"], "done", True), ("/other", "done", False),
                                                   ("/Documents and Settings/Mr", "done", False),
                                                   (CAPTURE, "error", False)])
def test_a_path_run_covers_a_per_file_offer_naming_its_file(path, status, covered):
    srv._note_offer_files("pc", "2", "pcap", [CAPTURE.casefold()])
    offer = {"disk": "pc", "volume": "2", "kind": "pcap"}
    assert srv._run_covers(offer, _known(path, status)) is covered


def test_no_file_remembered_or_an_offer_with_options_is_not_covered_by_a_path_run():
    offer = {"disk": "pc", "volume": "2", "kind": "pcap"}
    assert not srv._run_covers(offer, _known(CAPTURE))
    srv._note_offer_files("pc", "2", "pcap", [CAPTURE])
    assert srv._run_covers(offer, _known(CAPTURE))
    assert not srv._run_covers({**offer, "options": {"x": 1}}, _known(CAPTURE))
    assert not srv._run_covers({**offer, "volume": "3"}, _known(CAPTURE))
    srv._note_offer_files("pc", "2", "pcap", ["/second.pcap"])
    assert not srv._run_covers(offer, _known(CAPTURE))  # the second file is not named
    srv._note_offer_files("pc", "2", "evtx", ["/a.evtx"])
    assert ("pc", "2", "evtx") not in srv._offer_files


async def test_file_types_remembers_the_capture_and_offered_not_run_drops_it_once_run(call, monkeypatch):
    srv._note_offer_files("pc", "2", "pcap", *srv._per_file_paths([{"path": CAPTURE, "file_type": "pcap capture"}],
                                                                  "pcap"))
    _generation(monkeypatch)
    srv._offers[("1", srv._offer_key({"disk": "pc", "volume": "2", "kind": "pcap"}))] = {
        "kind": "pcap", "disk": "pc", "volume": "2", "why": "w"}
    srv._remember_run("1-5", "pc", "2", "pcap", {"path": CAPTURE})
    _jobs_listed(monkeypatch, [_analysis(5, "pcap")])
    assert await srv._offered_not_run() == []
    srv._offer_files.clear()
    assert [o["kind"] for o in await srv._offered_not_run()] == ["pcap"]


async def test_next_calls_remember_the_capture_and_a_path_run_then_covers_it(monkeypatch):
    volume = Volume()

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [], {}
        return volume.answer(segments, params)

    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    _features(monkeypatch, ["pcap", srv.PCAP_AGENTS_FEATURE])
    row = {"path": CAPTURE, "file_type": "pcap capture"}
    assert [c["arguments"]["kind"] for c in (await srv._next_calls([row], "pc", "2"))["next_calls"]] == ["pcap"]
    assert srv._offer_files[("pc", "2", "pcap")] == {CAPTURE.casefold(): True}
    srv._remember_run("1-5", "pc", "2", "pcap", {"path": CAPTURE})
    _jobs_listed(monkeypatch, [_analysis(5, "pcap")])
    assert "next_calls" not in await srv._next_calls([row], "pc", "2")


async def test_file_types_remembers_the_capture_it_offers_pcap_for(call, monkeypatch):
    async def post(*segments, body=None):
        return {"ticket": "t", "expires_in": 60}

    async def chunks(segments, ticket, params=None, headers=None):
        yield PCAP + bytes(24)

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    _features(monkeypatch, ["pcap", srv.PCAP_AGENTS_FEATURE])
    out = await call("cdexp_file_types", disk="ntfs", volume="0", items=[{"path": "/x/interception"}])
    assert [c["arguments"]["kind"] for c in out["next_calls"]] == ["pcap"]
    assert srv._offer_files[("ntfs", "0", "pcap")] == {"/x/interception": True}


def test_sticky_notes_files_are_remembered_where_sticky_notes_reads_them():
    path = "/Users/a/AppData/Roaming/Microsoft/Sticky Notes/StickyNotes.snt"
    assert srv._per_file_paths([{"path": path}, {"path": "/Users/a/x.snt"}], "sticky-notes") == ([path.casefold()], [])


# -- 7: a mail job's long summary notes once per job --------------------------------------------------------------------

# Each note its own text (round r1215, item 2 folds a mail job's notes that say the same of several stores).
LONG = [f"/Users/a/AppData/Local/Microsoft/Outlook/store{i}.pst: an empty store {i}, " + "x" * 160 for i in range(3)]


async def test_long_summary_notes_are_given_once_per_job(call, monkeypatch):
    _job(monkeypatch, [{"subject": "s", "folder": "Inbox"}], "mail", ["mail"],
         summary={"notes": [*LONG, "short note"]})
    _generation(monkeypatch)
    first = await call("cdexp_job_results", job_id="1-1")
    assert first["summary"]["notes"] == [*LONG, "short note"] and "notes_given_before" not in first
    again = await call("cdexp_job_results", job_id="1-1", where={"subject": "s"})
    assert again["summary"]["notes"] == ["short note"] and again["notes_given_before"] == 3
    assert again["notes_given_note"] == srv.NOTES_GIVEN_NOTE
    srv._notes_given.clear()  # a job not seen yet gets its notes whole
    assert "notes_given_before" not in await call("cdexp_job_results", job_id="1-1")


async def test_other_kinds_give_their_long_notes_once_too(call, monkeypatch):
    # Round r1110, item 7: every kind's long summary notes are given once per job, not mail's only.
    _job(monkeypatch, [{"n": 1}], "evtx", ["evtx"], summary={"notes": LONG})
    _generation(monkeypatch)
    assert (await call("cdexp_job_results", job_id="1-1"))["summary"]["notes"] == LONG
    again = await call("cdexp_job_results", job_id="1-1")
    assert again["notes_given_before"] == len([n for n in LONG if len(n) >= srv.NOTES_ONCE_MIN])


# -- 8: prefetch's null files ----------------------------------------------------------------------------------------------

PF = [{"executable": "A.EXE", "files": None, "files_total": 4}, {"executable": "B.EXE", "files": None,
                                                                    "files_total": 9}]


@pytest.mark.parametrize("rows, options, features, columns, noted", [
    (PF, {}, ["prefetch", "prefetch-files"], None, True),
    (PF, {}, ["prefetch", "prefetch-files"], ["executable", "files"], True),
    (PF, {}, ["prefetch", "prefetch-files"], ["executable"], False),
    (PF, {"files": True}, ["prefetch", "prefetch-files"], None, False),
    (PF, {}, ["prefetch"], None, False),
    ([{**PF[0], "files": ["\\X.DLL"]}, PF[1]], {}, ["prefetch", "prefetch-files"], None, False)])
async def test_prefetch_says_why_files_is_null(call, monkeypatch, rows, options, features, columns, noted):
    _job(monkeypatch, rows, "prefetch", features)
    srv._remember_options("1-1", options)
    out = await call("cdexp_job_results", job_id="1-1", **({"columns": columns} if columns else {}))
    assert (out.get("files_note") == srv.PREFETCH_FILES_NOTE) is noted


# -- 9: pcap form posts, read with http ------------------------------------------------------------------------------------

POST = {"kind": "http exchange", "first": "t", "source": "a", "destination": "b", "name": "h", "status": "200",
        "request": "POST /compose", "http": json.dumps({"request": {"type": "application/x-www-form-urlencoded",
                                                                    "size": 40, "preview": EVIDENCE}})}
FLOW = {"kind": "flow", "first": "t", "source": "a", "destination": "b", "name": None, "status": None, "request": None,
        "http": None}


@pytest.mark.parametrize("rows, columns, offset, pointed", [([FLOW, POST], ["kind", "request"], 0, True),
                                                            ([FLOW, POST], ["kind", "http"], 0, False),
                                                            ([FLOW, POST], None, 0, False),
                                                            ([FLOW, POST], ["kind"], 1, False),
                                                            ([FLOW, FLOW], ["kind"], 0, False)])
async def test_a_pcap_page_hiding_http_points_at_the_form_posts(call, monkeypatch, rows, columns, offset, pointed):
    _job(monkeypatch, rows, "pcap", ["pcap"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", offset=offset, **({"columns": columns} if columns else {}))
    assert ("read_with" in out) is pointed
    if pointed:
        assert out["read_with"]["arguments"] == {"job_id": "1-1", "where": srv.FORM_POSTS_WHERE,
                                                 "columns": srv.FORM_POSTS_COLUMNS}
        assert out["form_posts"] == 1 and EVIDENCE not in json.dumps({k: v for k, v in out.items() if k != "rows"})
        assert out["substance_left_out"]["http"] == 1  # beside it: the column named, and now the rows


# -- A: a cancelled analysis's kept rows ---------------------------------------------------------------------------------

CANCELLED = {"cancelled": True, "notes": ["cancelled: these 2 row(s) are what was found before the cancel, not the "
                                          "whole result; it had read 64 of 2048 MiB of free space"]}


@pytest.mark.parametrize("features, partial", [(["free-search", "analysis-partial"], True), (["free-search"], False)])
async def test_a_cancelled_jobs_rows_come_with_the_partial_count_first(call, monkeypatch, features, partial):
    _job(monkeypatch, [{"offset": 1}, {"offset": 2}], "free-search", features, summary=CANCELLED)
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1")
    assert (list(out)[1:3] == ["partial_rows", "partial_note"]) is partial
    if partial:
        assert out["partial_rows"] == 2 and out["partial_note"] == srv.PARTIAL_NOTE
    counted = await call("cdexp_job_results", job_id="1-1", count_only=True)
    assert ("partial_rows" in counted) is partial
    plain = await call("cdexp_job_results", job_id="1-1", where={"offset": 1}, offset=1)
    assert (list(plain)[1:3] == ["partial_rows", "partial_note"]) is partial


async def test_a_done_jobs_rows_are_never_called_partial(call, monkeypatch):
    _job(monkeypatch, [{"offset": 1}], "free-search", ["free-search", "analysis-partial"],
         summary={"cancelled": False, "notes": ["n"]})
    _generation(monkeypatch)
    assert "partial_rows" not in await call("cdexp_job_results", job_id="1-1")


def _cancelled_job(monkeypatch, features=("free-search", "analysis-partial")):
    _job(monkeypatch, [{"offset": 1, "context": EVIDENCE}, {"offset": 2}], "free-search", list(features),
         summary=CANCELLED)
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "free-search", {})
    _jobs_listed(monkeypatch, [{**_analysis(1, "free-search", "cancelled"), "partial_rows": 2,
                                "result": {"rows": 2, "formats": ["csv", "json"]}}])


async def test_a_cancelled_jobs_status_and_flagged_say_partial(call, monkeypatch):
    _cancelled_job(monkeypatch)
    flagged = await call("cdexp_flagged")
    assert flagged["unread"] == [{"job_id": "1-1", "kind": "free-search", "disk": "pc", "volume": "2", "rows": 2,
                                  "partial": True}]
    assert [f["flag"] for f in flagged["flagged"]] == ["partial_result"] and flagged["flagged"][0]["count"] == 2
    assert flagged["notes"]["partial_result"] == srv.FLAG_NOTES["partial_result"]
    status = await call("cdexp_job_status", job_id="1-1")
    assert list(status)[1:3] == ["partial_rows", "partial_note"] and status["columns"]
    assert EVIDENCE not in json.dumps(flagged)


async def test_the_partial_count_comes_before_the_other_unread_jobs(call, monkeypatch):
    _cancelled_job(monkeypatch)
    srv._remember_run("1-2", "pc", "2", "free-search", {})
    _jobs_listed(monkeypatch, [{**_analysis(1, "free-search", "cancelled"), "partial_rows": 2,
                                "result": {"rows": 2}}, {**_analysis(2, "free-search"), "result": {"rows": 4}}])
    status = await call("cdexp_job_status", job_id="1-1")
    assert list(status)[1:4] == ["partial_rows", "partial_note", "unread_jobs"]


async def test_a_partial_jobs_flags_are_marked_partial(call, monkeypatch):
    _job(monkeypatch, _clock("a.exe", "b.exe"), "clock-changes", ["clock-changes", "analysis-partial"],
         summary=CANCELLED)
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "clock-changes", {})
    _jobs_listed(monkeypatch, [{**_analysis(1, "clock-changes", "cancelled"), "partial_rows": 3,
                                "result": {"rows": 3}}])
    flagged = await call("cdexp_flagged")
    assert [(f["flag"], f.get("partial")) for f in flagged["flagged"]] == [("partial_result", None),
                                                                           ("clock_large_jumps", True)]


async def test_without_the_feature_a_cancelled_job_is_not_read_as_partial(call, monkeypatch):
    _cancelled_job(monkeypatch, features=("free-search",))
    status = await call("cdexp_job_status", job_id="1-1")
    assert "partial_note" not in status and "columns" not in status


async def test_a_cancelled_job_with_no_rows_kept_says_so(call, monkeypatch):
    _cancelled_job(monkeypatch)

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [{**_analysis(1, "free-search", "cancelled"), "message": "Cancelled."}], {}
        if segments == ("info",):
            return {"features": ["analysis-partial"]}, {}
        raise srv.CdexpApiError(409, "not_ready", "the analysis has no results")

    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["analysis-partial"])
    with pytest.raises(ToolFailed, match="cancelled before it kept any row"):
        await call("cdexp_job_results", job_id="1-1")


async def test_a_cancelled_jobs_text_says_partial_first(call, monkeypatch):
    data = b"offset,context\n1,x\n"

    async def job_in(job_id):
        return "1"

    async def job(job_id):
        return {"id": job_id, "analysis": "free-search", "status": "cancelled", "kind": "analysis",
                "partial_rows": 1}

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def download(segments, ticket, offset, max_bytes):
        return data[offset:offset + max_bytes], False

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "download", download)
    _generation(monkeypatch)
    _features(monkeypatch, ["analysis-partial"])
    out = await call("cdexp_job_result_text", job_id="1-1", format="csv")
    assert list(out)[1:3] == ["partial_rows", "partial_note"] and out["partial_rows"] == 1
    _features(monkeypatch, [])
    assert "partial_rows" not in await call("cdexp_job_result_text", job_id="1-1", format="csv")


def test_free_searchs_help_names_its_progress_and_the_kept_hits():
    assert "about T left" in srv.ANALYSIS_HELP["free-search"] and "partial_rows" in srv.ANALYSIS_HELP["free-search"]


# -- B: recycle-bin's removed, and the bin emptied at once -------------------------------------------------------------

def _bin_rows():
    rows = [{"original_path": f"C:\\Users\\a\\{EVIDENCE}{i}.doc", "removed": f"2015-03-25T15:14:19.{i:02d}00000Z",
             "removed_how": f"purged: the change journal's FILE_DELETE of $R{i} (USN 1): the bin emptied"}
            for i in range(16)]
    rows += [{"original_path": "C:\\x", "removed": "2015-03-26T10:00:00.0000000Z", "removed_how": "purged: alone"},
             {"original_path": "C:\\y", "removed": "2015-03-26T11:00:00.0000000Z",
              "removed_how": "renamed out of the bin to /Users/a/y (the change journal's RENAME records): restored"},
             {"original_path": "C:\\z", "removed": "2015-03-26T11:00:00.5000000Z", "removed_how": "renamed out"},
             {"original_path": "C:\\w", "removed": None, "removed_how": None}]
    return rows


def test_bin_groups_count_purges_within_two_seconds_of_their_first():
    assert srv._bin_groups([0.0, 0.12, 2.0, 2.01, 10.0, 11.0, 30.0]) == [3, 2]
    assert srv._bin_groups([5.0]) == [] and srv._bin_groups([]) == []
    assert srv._removed_seconds("2015-03-25T15:14:19.1200000Z") == pytest.approx(1427296459.12)
    assert srv._removed_seconds("-") is None and srv._removed_seconds(None) is None


@pytest.mark.parametrize("features, emptied", [(["recycle-bin", "recycle-bin-removed"], [16]),
                                               (["recycle-bin"], None)])
async def test_a_bin_emptied_at_once_is_counted_and_flagged(call, monkeypatch, features, emptied):
    _job(monkeypatch, _bin_rows(), "recycle-bin", features)
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "recycle-bin", {})
    _jobs_listed(monkeypatch, [{**_analysis(1, "recycle-bin"), "result": {"rows": 20}}])
    status = await call("cdexp_job_status", job_id="1-1")
    assert status.get("bin_emptied") == emptied
    flagged = await call("cdexp_flagged")
    flags = [f for f in flagged["flagged"] if f["flag"] == "bin_emptied"]
    assert flags == ([{"job_id": "1-1", "kind": "recycle-bin", "disk": "pc", "volume": "2", "flag": "bin_emptied",
                       "count": 16, "groups": [16]}] if emptied else [])
    if emptied:
        assert list(status).index("bin_emptied") < list(status).index("id")
        assert EVIDENCE not in json.dumps({k: v for k, v in status.items() if k != "rows_here"})
        assert "an inference" in srv.BIN_EMPTIED_NOTE and "at once" in srv.BIN_EMPTIED_NOTE


def test_max_cell_chars_never_cuts_removed_but_cuts_removed_how():
    row = _bin_rows()[0]
    rows, cut = srv._cut_cells([row], 16)[:2]
    assert rows[0]["removed"] == row["removed"] and rows[0]["removed_how"] != row["removed_how"]


def test_recycle_bins_help_names_removed_and_removed_how():
    help_ = srv.ANALYSIS_HELP["recycle-bin"]
    assert "removed_how" in help_ and "recycle-bin-removed" in help_ and "bin_emptied" in help_


# -- C: diff by folder ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("depth", [0, 65, True, "3", 2.5])
def test_folder_depth_is_checked_as_cdexp_checks_it(depth):
    with pytest.raises(srv.ToolError, match="folder_depth"):
        srv._check_options("diff", {"other_disk": "b", "other_volume": "2", "folder_depth": depth}, {"a", "b"})


@pytest.mark.parametrize("features, refused", [(["diff-by-folder"], False), ([], True)])
async def test_folder_depth_needs_the_feature(call, monkeypatch, features, refused):
    _features(monkeypatch, features)
    posted = []

    async def post(*segments, body=None):
        posted.append(body)
        return {"job": {"id": 7, "status": "running", "kind": "analysis"}}

    async def generation():
        return 1

    async def saved():
        return {"a", "b"}

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "generation", generation)
    monkeypatch.setattr(srv, "_saved_names", saved)
    args = {"disk": "a", "volume": "2", "kind": "diff",
            "options": {"other_disk": "b", "other_volume": "2", "folder_depth": 2}}
    if refused:
        with pytest.raises(ToolFailed, match="diff-by-folder"):
            await call("cdexp_run_analysis", **args)
        assert posted == []
    else:
        try:
            await call("cdexp_run_analysis", **args)
        except ToolFailed:
            pass  # what follows the post is not this test's
        assert posted and posted[0]["folder_depth"] == 2


def _folders(n):
    return [{"folder": f"/Users/a/{EVIDENCE}{i}" + ("/x" * 400 if i == 0 else ""), "total": n - i, "added": n - i,
             "removed": 0, "modified": 0, "moved": 0, "deleted": 0, "noise": 0} for i in range(n)]


@pytest.mark.parametrize("n", [3, 100])
async def test_by_folder_is_cut_to_twenty_on_the_first_page_only(call, monkeypatch, n):
    rows = [{"change": "added", "path": f"/r{i}"} for i in range(5)]
    _job(monkeypatch, rows, "diff", ["diff"], summary={"notes": ["n"], "by_folder": _folders(n)})
    _generation(monkeypatch)
    first = await call("cdexp_job_results", job_id="1-1", limit=2)
    shown = first["summary"]["by_folder"]
    assert len(shown) == min(n, srv.BY_FOLDER_SHOWN) and first["by_folder_count"] == n
    assert len(shown[0]["folder"]) <= srv.UNREAD_KEY_CHARS and first["by_folder_cut"] is True
    assert first["by_folder_note"] == srv.BY_FOLDER_NOTE and first["_untrusted"]
    later = await call("cdexp_job_results", job_id="1-1", offset=2)
    assert "by_folder" not in later["summary"] and later["by_folder_count"] == n


async def test_by_folder_leaves_room_on_the_page(call, monkeypatch):
    rows = [{"change": "added", "path": "/r" + "y" * 900 + str(i)} for i in range(60)]
    big = [{**f, "folder": f["folder"][:500]} for f in _folders(30)]
    _job(monkeypatch, rows, "diff", ["diff"], summary={"by_folder": big})
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", limit=60)
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET + 2000 and out["stopped"] == "page_budget"


def test_diffs_help_names_folder_depth():
    assert "folder_depth" in srv.ANALYSIS_HELP["diff"] and "diff-by-folder" in srv.ANALYSIS_HELP["diff"]


def test_on_a_case_sensitive_file_system_a_run_covers_only_the_file_it_names():
    # Review of 9ea2e5c (D3): on ext a run on cap.pcap does not cover Cap.pcap; elsewhere names are folded as before.
    offer = {"disk": "pc", "volume": "2", "kind": "pcap"}
    srv._note_offer_files("pc", "2", "pcap", ["/Cap.pcap"], exact=True)
    assert not srv._run_covers(offer, _known("/cap.pcap"))
    assert srv._run_covers(offer, _known("/Cap.pcap"))
    srv._note_offer_files("pc", "3", "pcap", ["/Cap.pcap"])
    assert srv._run_covers({**offer, "volume": "3"}, _known("/cap.pcap", volume="3"))
    srv._note_offer_files("pc", "3", "pcap", ["/Other.pcap"], exact=True)  # names kept folded stay folded
    assert srv._run_covers({**offer, "volume": "3"}, _known(["/cap.pcap", "/other.pcap"], volume="3"))


async def test_the_file_system_decides_whether_names_are_compared_exactly(monkeypatch):
    async def fs(disk, volume):
        return {"e": "ext4", "n": "ntfs"}.get(volume)
    monkeypatch.setattr(srv, "_fs_type", fs)
    assert await srv._case_sensitive("pc", "e") and not await srv._case_sensitive("pc", "n")
    assert not await srv._case_sensitive("pc", "unknown")


def test_a_forgotten_place_forgets_its_exactness(monkeypatch):
    monkeypatch.setattr(srv, "OFFER_FILES_MAX", 2)
    srv._note_offer_files("pc", "1", "pcap", ["/A.pcap"], exact=True)
    srv._note_offer_files("pc", "2", "pcap", ["/B.pcap"])
    srv._note_offer_files("pc", "3", "pcap", ["/C.pcap"])
    assert ("pc", "1", "pcap") not in srv._offer_exact


async def test_next_calls_keep_the_names_exact_on_a_case_sensitive_file_system(monkeypatch):
    volume = Volume()

    async def get(*segments, params=None):
        if segments == ("jobs",):
            return [], {}
        return volume.answer(segments, params)

    async def exact(disk, volume):
        return (disk, volume) == ("pc", "2")

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_case_sensitive", exact)
    _generation(monkeypatch)
    _features(monkeypatch, ["pcap", srv.PCAP_AGENTS_FEATURE])
    await srv._next_calls([{"path": CAPTURE, "file_type": "pcap capture"}], "pc", "2")
    assert srv._offer_files[("pc", "2", "pcap")] == {CAPTURE: True} and ("pc", "2", "pcap") in srv._offer_exact
    srv._remember_run("1-5", "pc", "2", "pcap", {"path": CAPTURE})  # the run naming it exactly covers it
    _jobs_listed(monkeypatch, [_analysis(5, "pcap")])
    assert "next_calls" not in await srv._next_calls([{"path": CAPTURE, "file_type": "pcap capture"}], "pc", "2")


async def test_file_types_keeps_the_name_exact_on_a_case_sensitive_file_system(call, monkeypatch):
    async def post(*segments, body=None):
        return {"ticket": "t", "expires_in": 60}

    async def chunks(segments, ticket, params=None, headers=None):
        yield PCAP + bytes(24)

    async def exact(disk, volume):
        return True

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "_case_sensitive", exact)
    _features(monkeypatch, ["pcap", srv.PCAP_AGENTS_FEATURE])
    await call("cdexp_file_types", disk="ntfs", volume="0", items=[{"path": "/x/Interception"}])
    assert srv._offer_files[("ntfs", "0", "pcap")] == {"/x/Interception": True}


async def test_a_later_page_says_where_the_long_notes_were_given(call, monkeypatch):
    # Review of 9ea2e5c (P6): past offset 0, the pointer to offset 0 said the notes were there, though a page at offset 0
    # after the first leaves out the long ones already given.
    _job(monkeypatch, [{"n": i} for i in range(3)], "evtx", ["evtx"], summary={"notes": [*LONG, "short note"]})
    _generation(monkeypatch)
    before = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert before["notes_note"] == srv.SUMMARY_NOTES_NOTE  # no long note given yet
    await call("cdexp_job_results", job_id="1-1")
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert later["notes_note"] == srv.SUMMARY_NOTES_NOTE + srv.SUMMARY_NOTES_ONCE


async def test_by_folder_given_before_takes_no_room(call, monkeypatch):
    # Not done in r1110: a first page read again kept room for by_folder though _fields_once left it out (given
    # before), so rows were cut for nothing.
    rows = [{"change": "added", "path": "/r" + "y" * 900 + str(i)} for i in range(60)]
    big = [{**f, "folder": f["folder"][:500]} for f in _folders(30)]
    _job(monkeypatch, rows, "diff", ["diff"], summary={"by_folder": big})
    _generation(monkeypatch)
    first = await call("cdexp_job_results", job_id="1-1", limit=60)
    assert "by_folder" in first["summary"]
    again = await call("cdexp_job_results", job_id="1-1", limit=60)
    assert "by_folder" in again["summary_given_before"] and "by_folder" not in again["summary"]
    assert len(again["rows"]) > len(first["rows"])
    # filled: less room left than two more rows would take (with the room kept for nothing, about three were left)
    assert srv.PAGE_BUDGET - srv._sent_bytes(again) < 2 * srv._sent_bytes(again["rows"][0])
    assert srv._sent_bytes(again) <= srv.PAGE_BUDGET + 2000


def test_a_field_is_given_only_once_it_was_given_as_it_is():
    folders = [{"folder": "/x" * 1200, "total": 1}]
    assert not srv._field_given("1-7", "by_folder", folders)  # nothing given yet
    assert srv._fields_once("1-7", {"by_folder": folders}) == []
    assert srv._field_given("1-7", "by_folder", folders)
    assert not srv._field_given("1-7", "by_folder", folders + [{"folder": "/y", "total": 2}])  # changed: given again
    assert not srv._field_given("1-7", "by_folder", [{"folder": "/z"}])  # too short to be given once


async def test_by_folder_given_before_is_compared_as_scrubbed(call, monkeypatch):
    # The room's check reads the folders as the page gives them (scrubbed), as _fields_once remembered them.
    real = srv._scrub
    monkeypatch.setattr(srv, "_scrub", lambda text: real(text).replace("Users", "[hidden]"))
    rows = [{"change": "added", "path": "/r" + "y" * 900 + str(i)} for i in range(60)]
    big = [{**f, "folder": f["folder"][:500]} for f in _folders(30)]
    _job(monkeypatch, rows, "diff", ["diff"], summary={"by_folder": big})
    _generation(monkeypatch)
    await call("cdexp_job_results", job_id="1-1", limit=60)
    again = await call("cdexp_job_results", job_id="1-1", limit=60)
    assert "by_folder" in again["summary_given_before"]
    assert srv.PAGE_BUDGET - srv._sent_bytes(again) < 2 * srv._sent_bytes(again["rows"][0])
