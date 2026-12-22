"""Fixes from eval round 33: a journal holding burn working files says so first, and a where that drops them all says
so; contains on a text cell looks for the text inside it; triage says a Sticky Notes file is present; the CD Burning
setting and the cdrom records say a burn with working files was mastered; cdexp_network on XP offers evtx for DHCP; the
free-search pointer carries its own time estimate."""
from __future__ import annotations

import json
import re

import pytest
from conftest import ToolFailed
from test_round26 import EVIDENCE, STICKY, Volume, _done, _features, _job, _kinds
from test_round27 import FsVolume, _count_reads
from test_round28 import _generation, _jobs_listed
from test_round30 import SYSEVENT
from test_vault import features_on, prefix  # noqa: F401 - fixtures

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import vault
from clouddiskexplorer_mcp.client import CdexpApiError


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_burn_seen", "_probed_pace", "_burn_files_cache"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: burn working files in a journal job ---------------------------------------------------------------------------

TEMP = f"/Users/{EVIDENCE}/AppData/Local/Temp/"


def _row(name: str, n: int) -> dict:
    return {"n": n, "time": "2015-03-24T19:47:40Z", "reasons": ["FILE_CREATE", "CLOSE"], "name": name,
            "path": TEMP + name}


def _journal_rows(burn_at: list[int], total: int = 30) -> list[dict]:
    names = {0: "DAT00001.tmp", 1: "fil00002.TMP", 2: "POST00003.tmp"}
    rows = [_row(f"{EVIDENCE}{i}.docx", i) for i in range(total)]
    for k, i in enumerate(burn_at):
        rows[i] = _row(names[k % 3], i)
    return rows


@pytest.mark.parametrize("name, burn", [
    ("DAT00001.tmp", True), ("FIL12345.TMP", True), ("post00003.tmp", True), ("DAT0001.tmp", False),
    ("DAT000011.tmp", False), ("XDAT00001.tmp", False), ("DAT00001.tmp.lnk", False), ("TCD1234.tmp", False),
    # Review of d976d20 (re.ASCII): Unicode case folding took the long s, dotless i and dotted capital I as letters.
    ("po\u017ft00001.tmp", False), ("f\u0131l00001.tmp", False), ("F\u0130L00001.tmp", False),
    ("DAT\u0661\u0662\u0663\u0664\u0665.tmp", False),
])
def test_burn_working_file_names(name, burn):
    assert srv._is_burn_file({"name": name}) is burn
    assert srv._is_burn_file({"path": "C:\\Users\\a\\AppData\\Local\\Temp\\" + name}) is burn  # no name column


async def test_a_finished_journal_with_burn_files_says_so_first(call, monkeypatch):
    _job(monkeypatch, _journal_rows([3, 7, 25]), "journal", [])
    _generation(monkeypatch)
    out = await srv._finished(_done("journal"))
    assert list(out)[:2] == ["burn_files", "burn_files_note"] and out["burn_files"] == 3
    assert out["burn_files_note"] == srv.BURN_FILES_NOTE

    async def job(_job_id):
        return _done("journal")

    monkeypatch.setattr(srv, "_job", job)
    status = await call("cdexp_job_status", job_id="1-1")
    assert list(status)[1:3] == ["burn_files", "burn_files_note"]  # after _untrusted
    page = await call("cdexp_job_results", job_id="1-1", columns=["time", "path"])
    assert list(page)[1:3] == ["burn_files", "burn_files_note"] and page["burn_files"] == 3
    later = await call("cdexp_job_results", job_id="1-1", offset=10)
    assert "burn_files" not in later  # offset 0 only


async def test_burn_files_count_rows_past_the_first_page(call, monkeypatch):
    rows = _journal_rows([srv.FINISHED_ROWS + 5, srv.FINISHED_ROWS + 6], total=srv.FINISHED_ROWS + 50)
    _job(monkeypatch, rows, "journal", [])
    _generation(monkeypatch)
    out = await srv._finished(_done("journal"))
    assert out["burn_files"] == 2


async def test_burn_files_not_all_read_are_at_least(call, monkeypatch):
    rows = _journal_rows([1, srv.FINISHED_ROWS + 5], total=srv.FINISHED_ROWS + 50)
    _job(monkeypatch, rows, "journal", [])
    _generation(monkeypatch)
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", srv.FINISHED_ROWS)
    out = await srv._finished(_done("journal"))
    assert out["burn_files_at_least"] == 1 and "burn_files" not in out


@pytest.mark.parametrize("analysis, rows", [
    ("journal", _journal_rows([])), ("mft", _journal_rows([1, 2])),
])
async def test_no_burn_files_no_word(call, monkeypatch, analysis, rows):
    _job(monkeypatch, rows, analysis, [])
    _generation(monkeypatch)
    out = await srv._finished(_done(analysis))
    assert "burn_files" not in out and "burn_files_note" not in out


async def test_burn_files_note_names_no_case_and_gives_a_where_that_reads_them(call, monkeypatch):
    for note in (srv.BURN_FILES_NOTE, srv.BURN_FILES_DROPPED_NOTE):
        assert "AppData/Local/Temp" in note and "mastered" in note and EVIDENCE not in note
        assert not re.search(r"\b1[13]3\b|informant|Q3\d", note)
    _job(monkeypatch, _journal_rows([3, 7, 25]), "journal", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where=srv.BURN_FILES_WHERE)
    assert out["matched"] == 3 and "burn_files_dropped" not in out


@pytest.mark.parametrize("where, dropped", [
    ({"name": {"not": [".pf", "~$", ".tmp"]}}, 3),  # round 33's where
    ({"path": {"not": "/Temp/"}}, 3),
    ({"name": {"not": "DAT"}}, None),  # FIL and POST pass
    ({"name": "docx"}, 3),
    ({"n": {"gte": 0}}, None),
    # Review of d976d20: a where narrowed by time or by another column says nothing of these names.
    ({"time": {"gte": "2016-01-01T00:00:00Z"}}, None), ({"reasons": {"contains": "FILE_DELETE"}}, None),
])
async def test_a_where_that_drops_every_burn_file_says_so(call, monkeypatch, where, dropped):
    _job(monkeypatch, _journal_rows([3, 7, 25]), "journal", [])
    _generation(monkeypatch)
    for out in (await call("cdexp_job_results", job_id="1-1", where=where),
                await call("cdexp_job_results", job_id="1-1", where=where, count_only=True)):
        assert out.get("burn_files_dropped") == dropped
        assert out.get("burn_files_dropped_note") == (srv.BURN_FILES_DROPPED_NOTE if dropped else None)


async def test_a_where_on_another_kind_never_counts_burn_files(call, monkeypatch):
    _job(monkeypatch, _journal_rows([3]), "mft", [])
    out = await call("cdexp_job_results", job_id="1-1", where={"name": {"not": ".tmp"}})
    assert "burn_files_dropped" not in out


async def test_a_capped_where_scan_fills_the_count_of_the_rows_it_read(call, monkeypatch):
    # Review of d976d20: a capped scan read the rows again for burn_files.
    monkeypatch.setattr(srv, "JOB_ROWS_READ_MAX", 20)
    monkeypatch.setattr(srv, "RESULT_MAX", 10)
    _job(monkeypatch, _journal_rows([3, 7, 25]), "journal", [])
    _generation(monkeypatch)
    reads = _count_reads(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where={"n": {"gte": 0}})
    assert out["capped"] and srv._burn_files_cache == {(1, "1-1"): (2, False)}
    assert out["burn_files_at_least"] == 2 and reads == [(0, 10), (10, 10)]


async def test_burn_files_where_reads_only_the_working_files():
    rows = [_row("DAT00001.tmp", 0), _row("POST00009.tmp", 1),
            {"n": 2, "name": "x.json.tmp", "path": "/Users/a/AppData/Roaming/Mozilla/Firefox/Profiles/p/datareporting/"
                                                 "x.json.tmp"},
            {"n": 3, "name": "a.inf.tmp", "path": "/Windows/System32/DriverStore/FileRepository/a.inf.tmp"},
            {"n": 4, "name": "p.tmp", "path": "/Users/a/AppData/Local/Temp/Postman/p.tmp"},
            {"n": 5, "name": "d.tmp", "path": "/Users/a/AppData/Local/Temp/Data/d.tmp"}]
    where = srv._where_tests(srv.BURN_FILES_WHERE)
    assert [r["n"] for r in rows if all(srv._passes(srv._cell(r, k), t) for k, t in where.items())] == [0, 1]


async def test_a_where_read_of_the_whole_journal_fills_the_count(call, monkeypatch):
    _job(monkeypatch, _journal_rows([3, 7]), "journal", [])
    _generation(monkeypatch)
    reads = _count_reads(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where={"n": {"gte": 0}})
    assert srv._burn_files_cache == {(1, "1-1"): (2, True)} and out["burn_files"] == 2
    assert reads == [(0, srv.RESULT_MAX)]  # the scan's own read: burn_files does not read the rows again


async def test_a_started_journal_puts_burn_files_at_the_top(call, monkeypatch):
    _job(monkeypatch, _journal_rows([3, 7, 25]), "journal", ["journal", "journal-names"], FsVolume("ntfs"))
    _generation(monkeypatch)

    async def post(*segments, body=None):
        return {"job": _done("journal")}

    monkeypatch.setattr(srv.client, "post", post)
    out = await srv.cdexp_run_analysis(disk="pc", kind="journal", volume="2", options={"name": ["DAT*.tmp"]},
                                       wait_seconds=0, confirm_cost=False)
    assert list(out)[:3] == ["_untrusted", "burn_files", "burn_files_note"] and out["burn_files"] == 3


# -- 2: contains on text cells -----------------------------------------------------------------------------------------

ROWS = [{"n": 0, "path": "/Users/a/AppData/Local/Temp/DAT00001.tmp", "reasons": ["FILE_CREATE", "CLOSE"]},
        {"n": 1, "path": "/Users/a/Desktop/x.docx", "reasons": ["CLOSE"]},
        {"n": 2, "path": "/Users/a/AppData/Local/Temp/FIL00001.TMP", "reasons": "file_create"},
        {"n": 3, "path": None, "reasons": None}, {"n": 4, "path": 1102, "reasons": [1102]},
        {"n": 5, "path": "TRUE", "reasons": [True]}]


@pytest.mark.parametrize("where, matched", [
    ({"path": {"contains": ".tmp"}}, [0, 2]),  # round 33: whole-cell equality matched none
    ({"path": {"contains": [".TMP", "temp/fil"]}}, [2]),  # a list: each one
    ({"path": {"not_contains": ".tmp"}}, [1, 4, 5]),  # symmetric; a null cell passes no not-test
    ({"path": {"not_contains": [".docx", "dat0"]}}, [2, 4, 5]),
    ({"reasons": {"contains": "CLOS"}}, []),  # list cells: elements whole, as before
    ({"reasons": {"contains": "close"}}, [0, 1]),
    ({"reasons": {"contains": "create"}}, [2]),  # a text cell in a list column: inside it
    ({"path": {"contains": 110}}, []), ({"path": {"contains": 1102}}, [4]),  # a number is still equality
    ({"path": {"contains": True}}, []), ({"reasons": {"contains": True}}, [5]),  # true matches only true
])
async def test_contains_on_text_is_a_substring(call, monkeypatch, where, matched):
    _job(monkeypatch, ROWS, "journal", [])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where=where)
    assert [r["n"] for r in out["rows"]] == matched


async def test_contains_of_several_texts_matching_none_points_at_any(call, monkeypatch):
    _job(monkeypatch, ROWS, "journal", [])
    out = await call("cdexp_job_results", job_id="1-1", where={"path": {"contains": [".tmp", ".docx"]}})
    assert out["matched"] == 0 and out["where_contains_all_columns"] == ["path"]
    assert out["where_contains_all_note"] == srv.WHERE_CONTAINS_ALL_NOTE and '"any"' in srv.WHERE_CONTAINS_ALL_NOTE
    assert "on a text cell each text inside it" in srv.WHERE_CONTAINS_ALL_NOTE
    for gone in ("WHERE_CONTAINS_NOTE", "WHERE_NOT_CONTAINS_NOTE"):
        assert not hasattr(srv, gone)


@pytest.mark.parametrize("test", [{"contains": ""}, {"not_contains": ""}, {"contains": ["a", ""]},
                                  {"not_contains": [""]}, {"any": [""]}, {"any": ""}])
async def test_an_empty_text_is_refused_where_it_would_match_every_cell(call, monkeypatch, test):
    # Review of d976d20: contains "" now matched (and not_contains "" excluded) every text cell, silently.
    _job(monkeypatch, ROWS, "journal", [])
    with pytest.raises(ToolFailed) as exc:
        await call("cdexp_job_results", job_id="1-1", where={"path": test})
    key = next(iter(test))
    assert f"where path: `{key}`" in str(exc.value)


async def test_where_help_says_contains_looks_inside_text():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_job_results")
    text = tool.input_schema["properties"]["where"]["description"]
    assert "on a text column V inside the text, ignoring case" in text
    assert "on a list column (journal reasons) an element equal to V" in text


# -- 3: triage says a Sticky Notes file is present -------------------------------------------------------------------

async def test_triage_says_a_sticky_notes_file_is_present(call, monkeypatch, indexed_meta):
    real_get = srv.client.get
    found = {"StickyNotes.snt": [{"path": STICKY, "kind": "file"}], "sync_log.log": []}

    async def get(*segments, params=None):
        if segments[-1] == "find" and (params or {}).get("pattern") in found:
            return found[params["pattern"]], {}
        return await real_get(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "XP_WHYS", ())
    _features(monkeypatch, ["sticky-notes"])
    out = await call("cdexp_triage", disk=indexed_meta, volume="0")
    assert out["sticky_notes"] == srv.TRIAGE_STICKY_PRESENT
    assert list(out).index("sticky_notes") < list(out).index("deleted")  # near the top
    assert srv.TRIAGE_STICKY_PRESENT.startswith("a Sticky Notes file is present")
    assert "kind sticky-notes reads its notes and times (seconds)" in srv.TRIAGE_STICKY_PRESENT
    _features(monkeypatch, [])
    srv._has_cache.clear()
    assert "sticky_notes" not in await call("cdexp_triage", disk=indexed_meta, volume="0")
    _features(monkeypatch, ["sticky-notes"])
    found["StickyNotes.snt"] = [{"path": "/Users/a/Desktop/StickyNotes.snt", "kind": "file"}]  # not where it reads
    srv._has_cache.clear()
    assert "sticky_notes" not in await call("cdexp_triage", disk=indexed_meta, volume="0")


# -- 4: the burn type ------------------------------------------------------------------------------------------------

def test_the_setting_note_says_its_time_dates_only_the_choice_and_what_a_mastered_burn_makes():
    for note in (srv.BURN_SETTING_NOTE, srv.CDROM_TYPE_NOTE):
        assert "dates only the last change of that choice" in note
        assert "A mastered burn makes the working files" in note
        assert "whether a Live File System disc ever makes them is not established here" in note
        # Review of d976d20: the converse (files, so mastered) is not what the source supports.
        assert "was mastered" not in note and "whatever" not in note
        assert "AppData/Local/Temp" in note and "DAT#####.tmp" in note
        assert not re.search(r"\b1[13]3\b|\b20:|informant|IAMAN|Live File System mode", note)


async def test_a_cdrom_evtx_job_carries_the_type_note(call, monkeypatch):
    rows = [{"provider": "cdrom", "event_id": 7, "time_created": "2015-03-24T21:32:21Z"}]
    _job(monkeypatch, rows, "evtx", [], FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])
    out = await srv._finished(_done("evtx"))
    assert out["cdrom_type_note"] == srv.CDROM_TYPE_NOTE
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["cdrom_type_note"] == srv.CDROM_TYPE_NOTE
    _job(monkeypatch, [{**rows[0], "provider": "Microsoft-Windows-Kernel-General"}], "evtx", [],
         FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    assert "cdrom_type_note" not in await srv._finished(_done("evtx"))
    assert "cdrom_type_note" not in await call("cdexp_job_results", job_id="1-1")


# -- 5: cdexp_network on XP offers evtx for DHCP ------------------------------------------------------------------------

def _network(monkeypatch, addresses: list, files: list, entries: list = ()):
    volume = Volume(entries=entries, files=files)

    async def findings(*_args, **_kwargs):
        return {"found": [{"location": "system", "adapters": [{"name": "a", "addresses": addresses}]}]}

    async def get(*segments, params=None):
        return volume.answer(segments, params)

    monkeypatch.setattr(srv, "_windows_findings", findings)
    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])


@pytest.mark.parametrize("addresses, files, entries, features, offered", [
    ([], [SYSEVENT], [], ["evtx", "evtx-evt"], True),
    (["10.0.0.5"], [SYSEVENT], [], ["evtx", "evtx-evt"], False),  # an address: no where_else, no call
    ([], [SYSEVENT], [srv.VISTA_LOGS], ["evtx", "evtx-evt"], False),  # Vista or later
    ([], [], [], ["evtx", "evtx-evt"], False),  # no .evt logs
    ([], [SYSEVENT], [], ["evtx"], False),  # an older cdexp reads no .evt
])
async def test_network_on_xp_offers_evtx_for_dhcp(call, monkeypatch, addresses, files, entries, features, offered):
    _network(monkeypatch, addresses, files, entries)
    _features(monkeypatch, features)
    out = await call("cdexp_network", disk="pc", volume="2")
    calls = out.get("next_calls", [])
    assert bool(calls) is offered
    if offered:
        assert calls == [{"tool": "cdexp_run_analysis", "arguments": {"disk": "pc", "volume": "2", "kind": "evtx"},
                          "why": srv.NEXT_WHY["evtx-dhcp"]}]
        assert out["next_calls_note"] == srv.NEXT_CALLS_NOTE
        assert "where_else" in out


def test_the_dhcp_why_names_dhcp_entries_in_the_system_log():
    why = srv.NEXT_WHY["evtx-dhcp"]
    assert "the System log's DHCP entries may name addresses or lease problems" in why
    assert "can name the address" not in why  # review of d976d20: XP mostly logs failures and autoconfiguration
    assert why.index("DHCP entries") < why.index("cost:")
    assert srv.NEXT_KIND["evtx-dhcp"] == "evtx" and srv.WHY_OPTIONS["evtx-dhcp"] == {}
    assert srv.NEXT_FEATURE["evtx-dhcp"] == "evtx-evt"


async def test_an_evtx_already_run_is_not_offered_from_network(call, monkeypatch):
    _network(monkeypatch, [], [SYSEVENT])
    _features(monkeypatch, ["evtx", "evtx-evt"])
    _jobs_listed(monkeypatch, [{"id": 4, "kind": "analysis", "analysis": "evtx", "status": "done", "disk": "pc",
                                "volume": "2"}])
    srv._remember_run("1-4", "pc", "2", "evtx", {})
    out = await call("cdexp_network", disk="pc", volume="2")
    assert "next_calls" not in out
    # round r1205, item 8: the run's rows are pointed at instead; round r1214, item 8: with the address records' where
    assert out["read_instead"] == [{"tool": "cdexp_job_results", "arguments": {
        "job_id": "1-4", "where": srv.ADDRESS_WHERE}, "why": srv.XP_ADDRESS_READ_WHY.format(job_id="1-4")}]
    monkeypatch.setattr(srv.client.server, "generation", 7)  # the count is the generation's, never another's
    srv._row_counts_cache[(7, "1-4")] = ({"address_rows": 3}, True)
    srv._row_counts_cache[(6, "1-4")] = ({"address_rows": 9}, True)
    out = await call("cdexp_network", disk="pc", volume="2")
    assert out["read_instead"][0]["why"] == (srv.XP_ADDRESS_READ_WHY.format(job_id="1-4")
                                             + srv.XP_ADDRESS_COUNTED.format(n=3))


# -- 6: the free-search pointer's own estimate -------------------------------------------------------------------------

def _ext(monkeypatch, size: int, description: str = "https://example.com/x.E01"):
    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "lin", "description": description}], {}
        if segments == ("disks", "lin"):
            return {"size": size, "volumes": [{"label": "1", "size": size, "fs_type": "ext"}]}, {}
        if segments[-1] == "metadata":  # round 34: an older cdexp's ext metadata, with no free_bytes
            return {"volume": "1", "fs_type": "ext", "fields": {"block_size": 4096}, "notes": []}, {}
        raise AssertionError(segments)

    async def fs_type(*_args):
        return "ext"

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_fs_type", fs_type)
    _features(monkeypatch, ["free-search"])


def _pointed(text: str) -> dict:
    return json.loads(text[len(srv.FREE_SEARCH_POINTER):])


async def test_the_free_search_pointer_estimates_from_the_volume_size(monkeypatch):
    _ext(monkeypatch, 28_800_000_000)
    pointer = await srv._free_search_pointer("lin", "1", ["ns_sploit"], False, False)
    why = _pointed(pointer)["why"]
    assert "the volume's size (an upper bound: free space is less) is 28800000000 bytes" in why
    assert "2.50 MB/s" in why and "about 192 minutes" in why
    assert "over twice the 30 minutes a run should take" in why and "cdexp_cancel_job" in why
    assert _pointed(pointer)["arguments"]["options"] == {"text": ["ns_sploit"], "ignore_case": True}


async def test_the_free_search_pointer_uses_the_measured_pace(monkeypatch):
    _ext(monkeypatch, 1_024_000_000)
    srv._search_pace[("lin", "1")] = 4_000_000.0
    why = _pointed(await srv._free_search_pointer("lin", "1", "x", False, True))["why"]
    assert "1024000000 bytes" in why and "4.00 MB/s (the pace measured" in why
    assert "about 4 minutes" in why and "over twice" not in why


async def test_the_free_search_pointer_uses_a_probed_or_local_pace(monkeypatch):
    _ext(monkeypatch, 8_000_000_000, description="/images/lin.E01")
    why = _pointed(await srv._free_search_pointer("lin", "1", "x", False, True))["why"]
    assert "40.00 MB/s (a local source's typical pace" in why and "about 3 minutes" in why
    srv._probed_pace[("lin", "1")] = (1_000_000.0, 16 << 20)
    why = _pointed(await srv._free_search_pointer("lin", "1", "x", False, True))["why"]
    assert "1.00 MB/s (the pace a probe of this disk read at)" in why and "over twice" in why


async def test_the_free_search_pointer_without_a_size_has_no_why(monkeypatch):
    _ext(monkeypatch, 0)
    pointer = await srv._free_search_pointer("lin", "1", "x", False, True)
    assert pointer.startswith(srv.FREE_SEARCH_POINTER) and "why" not in _pointed(pointer)


# -- 8a: check-volume on exFAT (cdexp 2c31569, feature check-volume-exfat) ---------------------------------------------

def test_check_volume_help_lists_the_exfat_checks():
    text = srv.ANALYSIS_HELP["check-volume"]
    for words in ("check-volume-exfat", "cdexp 2c31569+", "SetChecksum", "NameHash", "PercentInUse", "up-case",
                  "TexFAT", "repairs nothing"):
        assert words in text, words
    assert srv.CHECK_VOLUME_FS["exfat"] == (srv.CHECK_VOLUME_EXFAT_FEATURE, "2c31569")
    assert srv.CHECK_VOLUME_EXFAT_FEATURE == "check-volume-exfat"


@pytest.mark.parametrize("declared", [True, False])
async def test_exfat_triage_suggests_check_volume_where_declared(call, monkeypatch, declared):
    async def get(*segments, params=None):
        if segments == ("disks", "usb"):
            return {"volumes": [{"label": "0", "size": 1 << 20, "fs_type": "exfat"}]}, {}
        if segments[-1] == "find":
            return [{"path": "/a.jpg", "kind": "file", "name": "a.jpg"}] * 300, {}
        return [], {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_server_filters", {})
    _features(monkeypatch, ["find-filters", *([srv.CHECK_VOLUME_EXFAT_FEATURE] if declared else [])])
    out = await call("cdexp_triage", disk="usb", volume="0")
    assert (srv.TRIAGE_EXFAT_CHECK in out["suggested_analyses"]) == declared


# The gate itself (the feature required on exFAT, no options) is tested with FAT's and UDF's in
# tests/test_round27.py's test_check_volume_on_fat_needs_its_feature_and_takes_no_options.


# -- 8b: Ex01 (cdexp e53c0fa) -----------------------------------------------------------------------------------------

EX01_IMAGE = (f"EnCase image (EWF2 Ex01, 2 segment files; fixed disk; case number '{EVIDENCE}-7'; evidence number "
              f"'{EVIDENCE}-E1'; examiner '{EVIDENCE} X'; acquired 2026-10-24 09:00:00)")
# cdexp ewf2.CASE_FIELDS' labels, and drive type.
EX01_EVIDENCE = [{"key": "description", "value": EVIDENCE + " desc"}, {"key": "case number", "value": EVIDENCE + "-7"},
                 {"key": "evidence number", "value": EVIDENCE + "-E1"}, {"key": "examiner", "value": EVIDENCE + " X"},
                 {"key": "notes", "value": EVIDENCE + " notes"}, {"key": "acquired with", "value": "libewf"},
                 {"key": "acquired on", "value": "Linux"}, {"key": "acquired", "value": "2026-10-24 09:00:00"},
                 {"key": "system time", "value": "2026-10-24 09:00:00"}, {"key": "drive type", "value": "fixed"}]


async def test_check_image_treats_an_ex01_as_an_e01(call, monkeypatch):
    from test_round30 import _image_disk
    assert srv._checked_image({"image": EX01_IMAGE})
    started = _image_disk(monkeypatch, 50 << 30, "https://example.org/x.Ex01", EX01_IMAGE, EX01_EVIDENCE)
    with pytest.raises(ToolFailed, match="not started: check-image"):
        await call("cdexp_run_analysis", disk="w10", kind="check-image")
    assert not started


def test_a_blind_ex01_hides_its_acquirer_labels(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    info = srv._blind_info({"image": EX01_IMAGE, "evidence": [dict(e) for e in EX01_EVIDENCE]})
    assert EVIDENCE not in json.dumps(info)
    assert info["image"].startswith("EnCase image (EWF2 Ex01, 2 segment files; fixed disk; case number (hidden")
    values = {e["key"]: e["value"] for e in info["evidence"]}
    for key in ("description", "case number", "evidence number", "examiner", "notes"):
        assert values[key] == srv.HIDDEN_LABEL, key
    assert values["acquired with"] == "libewf" and values["drive type"] == "fixed"


def test_the_help_names_ex01_and_aff4_logical_images():
    for kind in ("check-image", "pageranges"):  # one text, given under both
        assert "E01, or Ex01" in srv.ANALYSIS_HELP[kind], kind
    assert "an AFF4 logical image is files: check-archive" in srv.ANALYSIS_HELP["check-image"]


# -- 8c: AFF4 logical images (cdexp ec01170) and encrypted AFF4 (6a8a0bc) -------------------------------------------------

AFF4L_IMAGE = "AFF4 logical image (AFF4-L, version 1.1, by pyaff4; 18 file(s))"


def test_an_aff4_logical_image_is_not_one_check_image_checks(monkeypatch):
    assert not srv._checked_image({"image": AFF4L_IMAGE})
    assert srv._checked_image({"image": "AFF4 image (deflate, by Evimetry 3.0)"})
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    assert srv._blind_info({"image": AFF4L_IMAGE})["image"] == AFF4L_IMAGE  # no acquirer label in it: kept


AFF4_LOCKED = "vm is an encrypted AFF4 container: enter its password to open it"


def test_a_locked_aff4_points_at_cdexp_unlock():
    text = srv._describe(CdexpApiError(423, "image_locked", AFF4_LOCKED))
    assert text.endswith("; " + srv.IMAGE_LOCKED_NOTE)
    assert "an encrypted AFF4 container" in srv.IMAGE_LOCKED_NOTE
    assert 'cdexp_unlock, volume "image" and method image_password' in srv.IMAGE_LOCKED_NOTE
    assert srv.IMAGE_LOCKED_NOTE.endswith(srv.AFF4_CERTIFICATE_NOTE)
    assert "method image_keyfile" in srv.AFF4_CERTIFICATE_NOTE  # since the owner's backlog pick, 2026-12-11


async def test_unlocks_text_names_aff4_and_the_certificate_key():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_unlock")
    props = tool.input_schema["properties"]
    assert "an encrypted AFF4 container" in props["volume"]["description"]
    assert "image_keyfile (the certificate's private key" in props["method"]["description"]
    assert "a certificate's private key" in tool.description
    assert srv.UNLOCK_FIELDS["image_password"] == "password"
    assert srv.UNLOCK_FIELDS["image_keyfile"] == "keyfile_base64"


AFF4_PASSWORD = "aff4-Secret-Passw0rd"


async def test_an_encrypted_aff4_unlocks_through_unlock_image(call, outputs, prefix, features_on, monkeypatch):
    monkeypatch.setattr(vault, "approve", lambda *_: True)
    monkeypatch.setattr(vault, "read", lambda _ref: AFF4_PASSWORD.encode() + b"\n")
    posted = []

    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "vm"}], {}
        raise CdexpApiError(423, "image_locked", AFF4_LOCKED)

    async def post(*segments, body=None):
        posted.append((segments, body))
        return {"unlocked": True, "encryption": "image", "saved": False}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    start = len(outputs)
    out = await call("cdexp_unlock", disk="vm", volume="image", method="image_password",
                     secret_ref="op://Vault/cdexp-image/password", purpose="test")
    assert posted == [(("disks", "vm", "unlock-image"), {"password": AFF4_PASSWORD, "save": False})]
    assert out["unlocked"] and all(AFF4_PASSWORD not in text for text in outputs[start:])
    with pytest.raises(ToolFailed, match="AFF4 container"):
        await call("cdexp_unlock", disk="vm", volume="0", method="image_password",
                   secret_ref="op://Vault/cdexp-image/password", purpose="test")
