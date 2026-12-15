"""Fixes from eval round 35: an offer that a wider run already covers points at that job's rows with a where instead of
being offered again; cdexp_flagged lists the findings this server flagged on its finished jobs; from the review of
8e7b84d, no free space reads as no free count, and columns_only says what it left aside."""
from __future__ import annotations

import json

import pytest
from test_round26 import BURN, EVIDENCE, STICKY, Volume, _done, _features, _job, _kinds
from test_round27 import FsVolume
from test_round28 import _analysis, _generation, _jobs_listed
from test_round34 import _ext

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_burn_seen", "_probed_pace", "_burn_files_cache", "_flag_checked"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: a wider run covers an offer: read its rows with a where ---------------------------------------------------------

CDROM_WHERE = {"provider": {"in": ["cdrom"]}}


def _burn_rows(monkeypatch, runs: list[tuple[str, dict, str]]):
    """lnk rows that call for evtx with providers cdrom, and evtx runs (job ID, options, status) this server started."""
    _job(monkeypatch, [{"path": BURN}], "lnk", ["evtx"], FsVolume("ntfs", entries=[srv.VISTA_LOGS]))
    _generation(monkeypatch)
    listed = [_analysis(1, "lnk")]
    for job_id, options, status in runs:
        srv._remember_run(job_id, "pc", "2", "evtx", options)
        listed.append(_analysis(int(job_id.partition("-")[2]), "evtx", status))
    _jobs_listed(monkeypatch, listed)


async def test_a_whole_evtx_run_turns_the_cdrom_offer_into_a_where_on_its_rows(monkeypatch):
    _burn_rows(monkeypatch, [("1-5", {}, "done")])
    out = await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")
    assert "next_calls" not in out
    assert out["read_instead"] == [{"tool": "cdexp_job_results", "arguments": {"job_id": "1-5", "where": CDROM_WHERE},
                                    "why": srv.READ_INSTEAD_WHY.format(kind="evtx", job_id="1-5",
                                                                       options="`providers`")}]
    assert out["read_instead_note"] == srv.READ_INSTEAD_NOTE
    assert EVIDENCE not in json.dumps(out)
    # The where reads the rows cdexp's providers filter keeps (lowercased and equal), and no others.
    tests = srv._where_tests(out["read_instead"][0]["arguments"]["where"])
    rows = [{"provider": "cdrom"}, {"provider": "CdRom"}, {"provider": "cdrom2"}, {"provider": "Eventlog"},
            {"provider": None}]
    assert [r for r in rows if all(srv._passes(srv._cell(r, k), t) for k, t in tests.items())] == rows[:2]


async def test_the_finished_lnk_job_carries_it_too(monkeypatch):
    _burn_rows(monkeypatch, [("1-5", {"sort": "time", "free": True}, "done")])
    out = await srv._finished(_done("lnk"))
    assert "evtx" not in _kinds(out) and out["read_instead"][0]["arguments"] == {"job_id": "1-5",
                                                                                 "where": CDROM_WHERE}


async def test_a_running_wider_run_says_to_wait_for_it(monkeypatch):
    _burn_rows(monkeypatch, [("1-5", {}, "running")])
    why = (await srv._next_calls([{"path": BURN}], "pc", "2", "lnk"))["read_instead"][0]["why"]
    assert why.endswith(srv.READ_INSTEAD_RUNNING)


async def test_a_done_run_is_pointed_at_before_a_running_one(monkeypatch):
    _burn_rows(monkeypatch, [("1-5", {}, "running"), ("1-6", {}, "done")])
    out = await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")
    assert [r["arguments"]["job_id"] for r in out["read_instead"]] == ["1-6"]


@pytest.mark.parametrize("options, wider", [
    ({}, True),
    ({"sort": "time", "free": True}, True),  # options that select nothing away
    ({"providers": [], "ids": None}, True),  # narrowing options left at nothing
    ({"ids": [6005]}, False),  # narrower: it can have left the cdrom records out
    ({"after": "2015-03-25T00:00:00Z"}, False),
    ({"path": "/x/System.evtx"}, False),  # one file, not the default logs
    ({"providers": ["eventlog"]}, False),  # another provider
])
async def test_only_a_run_wider_by_where_options_alone_covers_it(monkeypatch, options, wider):
    _burn_rows(monkeypatch, [("1-5", options, "done")])
    out = await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")
    assert ("read_instead" in out) is wider and _kinds(out) == ([] if wider else ["evtx"])


async def test_the_exact_run_still_hides_the_offer_with_no_pointer(monkeypatch):
    _burn_rows(monkeypatch, [("1-5", {"providers": ["cdrom"]}, "done")])
    assert await srv._next_calls([{"path": BURN}], "pc", "2", "lnk") == {}


async def test_a_run_started_elsewhere_or_on_another_volume_is_not_pointed_at(monkeypatch):
    _burn_rows(monkeypatch, [])
    srv._remember_run("1-6", "pc", "3", "evtx", {})
    _jobs_listed(monkeypatch, [_analysis(1, "lnk"), _analysis(5, "evtx"), _analysis(6, "evtx", volume="3")])
    out = await srv._next_calls([{"path": BURN}], "pc", "2", "lnk")  # job 5's options are not known
    assert _kinds(out) == ["evtx"] and "read_instead" not in out


def _known(kind: str, options: dict | None, status: str = "done") -> list:
    return [("1-5", "pc", "2", kind, options, status)]


def test_search_index_stores_and_evtx_ids_are_read_with_a_where():
    found = srv._wider_run({"disk": "pc", "volume": "2", "kind": "search-index", "options": {"stores": ["mapi15"]}},
                           _known("search-index", {"text": True}))
    assert found is not None and found[1] == {"store": {"in": ["mapi15"]}}
    assert srv._wider_run({"disk": "pc", "volume": "2", "kind": "search-index", "options": {"stores": ["mapi15"]}},
                          _known("search-index", {"grep": "x"})) is None  # grep narrows
    found = srv._wider_run({"disk": "pc", "volume": "2", "kind": "evtx",
                            "options": {"providers": ["cdrom"], "ids": [133]}}, _known("evtx", {"ids": [133]}))
    assert found is not None and found[1] == CDROM_WHERE  # ids equal: only providers is left to the where
    found = srv._wider_run({"disk": "pc", "volume": "2", "kind": "evtx",
                            "options": {"providers": ["cdrom"], "ids": [133]}}, _known("evtx", {}))
    assert found is not None and found[1] == {**CDROM_WHERE, "event_id": {"in": [133]}}


def test_a_journal_without_names_does_not_cover_the_names_offer():
    # cdexp matches journal names with fnmatch, which no where test does: the offer stays.
    offer = srv._next_call("pc", "2", "journal-burn")["arguments"]
    assert srv._wider_run(offer, _known("journal", {})) is None
    assert srv._wider_run({**offer, "options": {}}, _known("journal", {})) is None  # nothing left to filter


def test_merged_calls_keep_read_instead():
    read = {"tool": "cdexp_job_results", "arguments": {"job_id": "1-5", "where": CDROM_WHERE}, "why": "w"}
    out: dict = {"next_calls": [{"tool": "cdexp_run_analysis", "arguments": {"kind": "pcap"}, "why": "p"}]}
    srv._merge_calls(out, {"read_instead": [read]})
    srv._merge_calls(out, {"read_instead": [read]})
    assert out["read_instead"] == [read] and out["read_instead_note"] == srv.READ_INSTEAD_NOTE
    assert len(out["next_calls"]) == 1


# -- 2: cdexp_flagged ------------------------------------------------------------------------------------------------

def _flag_job(monkeypatch, rows, analysis, features=(), started=True, volume="2", summary=None, status="done"):
    _job(monkeypatch, rows, analysis, list(features), Volume(volumes=(volume,)), place=("pc", volume),
         summary=summary)
    _generation(monkeypatch)
    if started:
        srv._remember_run("1-1", "pc", volume, analysis, {})
    job = {**_analysis(1, analysis, status, volume=volume), "result": {"rows": len(rows)}}
    _jobs_listed(monkeypatch, [job])


STICKY_ROW = {"source": STICKY, "text": EVIDENCE + " tomorrow", "created": "2015-03-24T18:31:17Z"}


async def test_flagged_lists_a_sticky_note_finding_without_its_text(call, monkeypatch):
    _flag_job(monkeypatch, [STICKY_ROW, {**STICKY_ROW, "text": ""}], "sticky-notes")
    out = await call("cdexp_flagged")
    assert out["flagged"] == [{"job_id": "1-1", "kind": "sticky-notes", "disk": "pc", "volume": "2",
                               "flag": "sticky_notes_with_text", "count": 1}]
    assert out["notes"] == {"sticky_notes_with_text": srv.STICKY_FLAG_NOTE}  # round 38, item 2
    assert out["jobs_checked"] == 1 and out["flagged_note"] == srv.FLAGGED_NOTE and "not_checked" not in out
    assert EVIDENCE not in json.dumps(out)


async def test_flagged_needs_a_job_this_server_started_and_finished(call, monkeypatch):
    _flag_job(monkeypatch, [STICKY_ROW], "sticky-notes", started=False)
    assert (await call("cdexp_flagged"))["flagged"] == []
    _flag_job(monkeypatch, [STICKY_ROW], "sticky-notes", status="running")
    out = await call("cdexp_flagged")
    assert out["flagged"] == [] and out["jobs_checked"] == 0 and "not_checked" not in out  # not one to check yet


async def test_flagged_comes_from_the_status_read_and_is_not_read_again(call, monkeypatch):
    _flag_job(monkeypatch, [STICKY_ROW], "sticky-notes")
    await call("cdexp_job_status", job_id="1-1")
    assert srv._flag_checked["1-1"] == [{"flag": "sticky_notes_with_text", "count": 1}]

    again: list = []

    async def finished(job, shown=True):
        again.append(job)
        return job

    monkeypatch.setattr(srv, "_finished", finished)
    assert (await call("cdexp_flagged"))["flagged"][0]["count"] == 1
    assert again == []  # checked once, by the status read


@pytest.mark.parametrize("rows, analysis, volume, summary, flag", [
    ([{"name": "DAT00001.tmp", "path": "/Users/a/AppData/Local/Temp/DAT00001.tmp"}, {"name": EVIDENCE}], "journal",
     "2", None, {"flag": "burn_working_files", "count": 1}),
    ([{"source": "sync_log", "path": "/" + EVIDENCE}], "google-drive", "2@vss1", None, {"flag": "drive_only_shadow"}),
    ([{"store": "/" + EVIDENCE + ".pst", "subject": EVIDENCE}], "mail", "2", {"indexed_only": 3, "notes": []},
     {"flag": "mail_indexed_only", "count": 3}),
    ([{"provider": "cdrom", "event_id": 133, "data": EVIDENCE}], "evtx", "2", None, {"flag": "cdrom_records"}),
])
async def test_each_flag(call, monkeypatch, rows, analysis, volume, summary, flag):
    _flag_job(monkeypatch, rows, analysis, [analysis], volume=volume, summary=summary)
    out = await call("cdexp_flagged")
    assert [{k: v for k, v in i.items() if k not in ("job_id", "kind", "disk", "volume")} for i in out["flagged"]] \
        == [flag]
    assert out["notes"] == {flag["flag"]: srv.FLAG_NOTES[flag["flag"]]}
    assert EVIDENCE not in json.dumps(out)


async def test_a_mail_job_with_nothing_only_in_the_index_is_not_flagged(call, monkeypatch):
    _flag_job(monkeypatch, [{"store": "/a.pst"}], "mail", ["mail"], summary={"indexed_only": 0})
    assert (await call("cdexp_flagged"))["flagged"] == []


async def test_jobs_past_the_time_are_named_not_checked(call, monkeypatch):
    _flag_job(monkeypatch, [STICKY_ROW], "sticky-notes")
    monkeypatch.setattr(srv, "FLAGGED_SECONDS", 0)
    out = await call("cdexp_flagged")
    assert out["not_checked"] == ["1-1"] and out["not_checked_note"] == srv.FLAGGED_NOT_CHECKED_NOTE
    assert out["flagged"] == [] and out["jobs_checked"] == 0


def test_the_instructions_name_it_within_their_limit():
    assert "Before writing a report, call cdexp_flagged." in srv.INSTRUCTIONS
    assert len(srv.INSTRUCTIONS) < 3896


# -- 3: from the review of 8e7b84d -----------------------------------------------------------------------------------

async def test_no_free_space_reads_as_no_free_count(monkeypatch):
    _ext(monkeypatch, {"free_bytes": 0})
    why = await srv._free_search_why("lin", "1")
    assert "the volume's size (an upper bound: free space is less) is 28800000000 bytes" in why
    assert " 0 bytes" not in why


@pytest.mark.parametrize("given, ignored", [
    ({"offset": 3}, ["offset"]), ({"limit": 7}, None), ({"max_cell_chars": 100}, ["max_cell_chars"]),
    ({"offset": 1, "limit": 2, "max_cell_chars": 16}, ["offset", "max_cell_chars"]),  # round r1215, item 12: no limit
    ({"offset": 0, "limit": srv.RESULT_DEFAULT}, None)])
async def test_columns_only_says_what_it_left_aside(call, monkeypatch, given, ignored):
    _job(monkeypatch, [{"a": 1, "b": 2}] * 4, "lnk", [])
    out = await call("cdexp_job_results", job_id="1-1", columns_only=True, **given)
    assert out.get("ignored") == ignored and out["columns"] == ["a", "b"] and out["total"] == 4
    assert ("ignored_note" in out) is bool(ignored)
