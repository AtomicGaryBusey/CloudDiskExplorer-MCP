"""Programs installed for one account alone: a cdexp that reads the SOFTWARE hive's Uninstall keys only leaves them out, and this server says so."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv


def _found(monkeypatch, finding):
    async def nothing(*_a, **_k):
        return {}

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": ["system"]}, {}
        if len(segments) == 2:
            return {"volumes": [{"label": "0", "fs_type": "ntfs"}]}, {}
        return ({"path": "/"} if segments[-1] == "entry" else {"found": [dict(finding)]}), {}
    monkeypatch.setattr(srv, "_sticky_present", nothing)
    monkeypatch.setattr(srv, "_system_installs", nothing)
    monkeypatch.setattr(srv, "_offer_on", nothing)
    monkeypatch.setattr(srv.client, "get", get)


PROGRAM = {"name": "Seven", "key": r"Microsoft\Windows\CurrentVersion\Uninstall\Seven", "uninstall_command": "u.exe", "display_icon": "i.ico"}


@pytest.mark.parametrize("section", [None, "programs"])
@pytest.mark.parametrize("finding, said", [
    ({"programs": [PROGRAM]}, True), ({"programs": []}, True),  # an empty list says it the most
    ({"programs": [PROGRAM], "programs_not_read": []}, False), ({"programs": [PROGRAM], "programs_not_read": ["eve"]}, False),
    ({"system": "linux", "kernels": []}, False), ({"error": "no hive"}, False)])
async def test_an_answer_without_one_accounts_programs_says_so(call, monkeypatch, section, finding, said):
    _found(monkeypatch, {"product_name": "Windows 7", **finding} if "system" not in finding and "error" not in finding else finding)
    out = await call("cdexp_system", disk="pc", volume="0", **({"section": section} if section else {}))
    assert (out.get("programs_all_accounts_note") == srv.PROGRAMS_ALL_ACCOUNTS_NOTE) is said and ("programs_all_accounts_note" in out) is said


@pytest.mark.parametrize("summary, said", [
    ({"ran_not_installed": ["a.exe"]}, True), ({"ran_not_installed": []}, False), ({}, False), (None, False),
    ({"ran_not_installed": ["a.exe"], "programs_not_read": []}, False), ({"ran_not_installed": "a.exe"}, False)])
async def test_launched_says_it_beside_what_ran_with_no_entry(call, monkeypatch, summary, said):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    note = {"ran_not_installed_note": srv.RAN_NOT_INSTALLED_NOTE} if said else {}
    assert srv._ran_not_installed("launched", summary) == note and srv._ran_not_installed("execution", summary) == {}
    _job(monkeypatch, [], "launched", [], summary=summary or {})
    _generation(monkeypatch)
    out = await srv._finished(_done("launched"))
    assert out.get("ran_not_installed_note") == note.get("ran_not_installed_note")
    page = await call("cdexp_job_results", job_id="1-1")
    assert page.get("ran_not_installed_note") == note.get("ran_not_installed_note") and "ran_not_installed_note" in srv.ROW_COUNTS_TOP


def test_the_notes_say_where_such_a_program_is_and_what_a_gap_does_not_show():
    for note in (srv.PROGRAMS_ALL_ACCOUNTS_NOTE, srv.RAN_NOT_INSTALLED_NOTE):
        assert "NTUSER.DAT" in note and "installed for one account alone" in note
    assert "hive" in srv.PROGRAM_COMMANDS_NOTE and "SOFTWARE" in srv.PROGRAM_COMMANDS_NOTE
