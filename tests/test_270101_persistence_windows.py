"""cdexp's feature persistence-windows (4cd64861): what starts by itself on Windows, and what of it a job could not read (asked for here)."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv
from test_backlog_macos_offers import MAC, _cdexp, _offered

WHOLE = {"system": "windows", "not_whole": [], "more_hives": False}


@pytest.mark.parametrize("summary, gaps", [
    ({**WHOLE, "not_whole": ["/Users/ann/NTUSER.DAT", "/x"]}, {"not_read": 2}), ({**WHOLE, "more_hives": True}, {"more_hives": True}),
    ({**WHOLE, "systems_not_read": ["linux"]}, {"systems_not_read": 1}), ({**WHOLE, "not_whole": None}, {"not_read": None}),
    ({**WHOLE, "not_whole": "/x"}, {"not_read": None}), (WHOLE, None), ({"system": "linux"}, None), ({**WHOLE, "more_hives": "yes"}, {"more_hives": None}),
    ({**WHOLE, "more_hives": None}, {"more_hives": None}), ({"system": "windows", "not_whole": []}, None)])
async def test_what_was_not_read_leads_the_job_its_pages_and_the_flags(call, monkeypatch, summary, gaps):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    _job(monkeypatch, [], "persistence", [], summary=summary)
    _generation(monkeypatch)
    for answer in (await srv._finished(_done("persistence")), await call("cdexp_job_results", job_id="1-1")):
        assert answer.get("persistence_not_whole") == gaps
        assert answer.get("persistence_not_whole_note") == (srv.PERSISTENCE_NOT_WHOLE_NOTE if gaps else None)
    flags = srv._summary_flags("persistence", summary)
    assert flags == ([{"flag": "persistence_not_whole", **gaps}] if gaps else []) and "ann" not in str(flags)
    assert srv._persistence_not_whole("tasks", summary) == {} and srv._persistence_not_whole("persistence", None) == {}
    assert {"persistence_not_whole", "persistence_not_whole_note"} <= set(srv.ROW_COUNTS_TOP) and "persistence_not_whole" in srv.FLAG_NOTES


WINDOWS = {"product": "Windows 10 Pro", "programs": [], "system": "/Windows/System32/config/SYSTEM"}  # as cdexp gives it: the hive's path


@pytest.mark.parametrize("found, features, offered", [
    ([WINDOWS], ["persistence", "persistence-windows"], True), ([{**WINDOWS, "system": None}], ["persistence", "persistence-windows"], True),
    ([WINDOWS], ["persistence"], False),
    ([{**WINDOWS, "error": "damaged"}], ["persistence", "persistence-windows"], False)])
async def test_a_windows_finding_offers_it_where_cdexp_reads_windows(call, monkeypatch, found, features, offered):
    _cdexp(monkeypatch, found, features)
    out = await call("cdexp_system", disk="d", volume="1")
    assert ("persistence" in _offered(out)) is offered
    if offered:
        assert next(c for c in out["next_calls"] if c["arguments"].get("kind") == "persistence")["why"].startswith("this volume holds a Windows")


async def test_a_macos_finding_keeps_its_own_words(call, monkeypatch):
    _cdexp(monkeypatch, [MAC], ["persistence", "persistence-windows"])
    out = await call("cdexp_system", disk="d", volume="1")
    assert _offered(out) == ["persistence"] and "macOS" in out["next_calls"][0]["why"]


async def test_a_damaged_windows_beside_a_macos_is_not_offered_as_one(call, monkeypatch):
    _cdexp(monkeypatch, [{**WINDOWS, "error": "damaged"}, MAC], ["persistence", "persistence-windows"])
    calls = (await call("cdexp_system", disk="d", volume="1"))["next_calls"]
    assert [c["why"] for c in calls if c["arguments"].get("kind") == "persistence"] == [srv.NEXT_WHY["macos-persistence"]]


def test_the_help_and_triage_name_it_with_its_cdexp():
    assert "4cd64861 (feature persistence-windows)" in srv.ANALYSIS_HELP["persistence"] and "not_whole" in srv.ANALYSIS_HELP["persistence"]
    assert all(k in srv.ANALYSIS_HELP["persistence"] for k in ("COM class", "open command", "Group Policy script"))
    assert "WMI subscription" in srv.ANALYSIS_HELP["persistence"] and "no longer in use" in srv.ANALYSIS_HELP["persistence"]
    assert srv.PERSISTENCE_WINDOWS_FEATURE in dict(srv.TRIAGE_PARITY["windows"])


async def test_a_real_windows_volume_offers_it_and_its_job_reads_windows(call):
    """The offer once looked for the word windows, which no finding has: the made-up ones above had passed."""
    if srv.PERSISTENCE_WINDOWS_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp reads nothing of Windows here")
    if "winsys" not in {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}:
        pytest.skip("needs cdexp's hive writer")
    on = {"disk": "winsys", "volume": (await call("cdexp_disk_info", disk="winsys"))["volumes"][0]["label"]}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    offer = next(c for c in (await call("cdexp_system", **on))["next_calls"] if c["arguments"].get("kind") == "persistence")
    assert offer["arguments"] == {**on, "kind": "persistence"} and offer["why"] == srv.NEXT_WHY["windows-persistence"]
    job = (await call("cdexp_run_analysis", **offer["arguments"], wait_seconds=60))["job"]
    summary = (await call("cdexp_job_results", job_id=job["id"]))["summary"]
    assert job["status"] == "done" and summary["system"] == "windows"
    assert isinstance(summary["not_whole"], list) and isinstance(summary["more_hives"], bool)  # what persistence_not_whole reads
