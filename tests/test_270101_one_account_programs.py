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


NEW = {"programs_not_read": [], "programs_hives_not_read": [], "programs_accounts_left_out": False}


@pytest.mark.parametrize("section", [None, "programs"])
@pytest.mark.parametrize("fields, said", [
    ({}, False), ({"programs_not_read": ["eve"]}, True), ({"programs_hives_not_read": ["/old/NTUSER.DAT"]}, True), ({"programs_hives_not_read": None}, True),
    ({"programs_accounts_left_out": True}, True), ({"programs_accounts_left_out": "yes"}, False), ({"programs_not_read": None}, True)])
async def test_a_list_that_is_not_whole_says_so(call, monkeypatch, section, fields, said):
    """cdexp's feature system-user-programs."""
    _found(monkeypatch, {"product_name": "Windows 7", "programs": [PROGRAM], **NEW, **fields})
    out = await call("cdexp_system", disk="pc", volume="0", **({"section": section} if section else {}))
    assert out.get("programs_not_whole_note") == (srv.PROGRAMS_NOT_WHOLE_NOTE if said else None)
    assert "programs_all_accounts_note" not in out


@pytest.mark.parametrize("fields, keys", [
    ({}, set()), ({"programs_not_read": ["eve"]}, {"ran_not_installed_note"}), ({"programs_accounts_left_out": True}, {"ran_not_installed_note"}),
    ({"ran_installed_by_account": ["b.exe"]}, {"ran_installed_by_account_note"}), ({"ran_installed_by_account": []}, set()),
    ({"ran_installed_by_account": "b.exe"}, set()),
    ({"ran_installed_by_account": ["b.exe"], "programs_not_read": ["eve"]}, {"ran_not_installed_note", "ran_installed_by_account_note"})])
def test_launched_tells_an_accounts_own_key_from_an_installation(fields, keys):
    out = srv._ran_not_installed("launched", {"ran_not_installed": ["a.exe"], "programs_not_read": [], "programs_accounts_left_out": False, **fields})
    assert set(out) == keys <= set(srv.ROW_COUNTS_TOP) and out.get("ran_not_installed_note") in (None, srv.RAN_NOT_INSTALLED_PART_NOTE)
    assert srv._ran_not_installed("launched", {**fields, "programs_not_read": ["eve"], "ran_not_installed": []}).get("ran_not_installed_note") is None


def test_an_accounts_own_key_is_never_called_an_installation():
    assert "no proof" in srv.RAN_BY_ACCOUNT_NOTE and "can write" in srv.RAN_BY_ACCOUNT_NOTE
    help_ = srv.ANALYSIS_HELP["launched"]
    assert "summary.ran_installed_by_account" in help_ and "system-user-programs" in help_


def test_the_notes_say_where_such_a_program_is_and_what_a_gap_does_not_show():
    for note in (srv.PROGRAMS_ALL_ACCOUNTS_NOTE, srv.RAN_NOT_INSTALLED_NOTE):
        assert "NTUSER.DAT" in note and "installed for one account alone" in note
    assert "hive" in srv.PROGRAM_COMMANDS_NOTE and "SOFTWARE" in srv.PROGRAM_COMMANDS_NOTE


async def test_a_long_list_of_accounts_is_cut_with_its_count(call, monkeypatch):
    names = [f"user{i}" for i in range(70)]
    _found(monkeypatch, {"product_name": "Windows 7", "programs": [PROGRAM], **NEW, "programs_not_read": names, "programs_hives_not_read": names[:50]})
    finding = (await call("cdexp_system", disk="pc", volume="0"))["found"][0]
    assert finding["programs_not_read"] == names[:50] and finding["programs_not_read_total"] == 70
    assert finding["programs_hives_not_read"] == names[:50] and "programs_hives_not_read_total" not in finding


async def test_what_was_not_compared_is_cut_too(call, monkeypatch):
    from test_1223_system import _compared
    _compared(monkeypatch, 1, programs=1)
    get = srv.client.get

    async def more(*segments, params=None):
        out, headers = await get(*segments, params=params)
        for finding in out.get("found", []) if (params or {}).get("against") else []:
            finding["programs_against"]["not_compared"] = [{"hive": f"/u{i}", "why": "not read"} for i in range(60)]
        return out, headers
    monkeypatch.setattr(srv.client, "get", more)
    out = await call("cdexp_system", disk="pc", volume="0")
    against = out["found"][0]["programs_against"]
    assert len(against["not_compared"]) == 50 and against["not_compared_total"] == 60 and "not_compared" in out["programs_against_note"]


@pytest.mark.parametrize("kind, summary, flags", [
    ("launched", {"ran_not_installed": ["a.exe", "b.exe"]}, {"not_installed_unsure": 2}),
    ("launched", {"ran_not_installed": ["a.exe"], "programs_not_read": ["eve"]}, {"not_installed_unsure": 1}),
    ("launched", {"ran_not_installed": ["a.exe"], "programs_not_read": []}, {}),  # all read: nothing is unsure
    ("launched", {"ran_not_installed": ["a.exe"], "programs_not_read": [], "ran_installed_by_account": ["b.exe", "c.exe", "d.exe"]},
     {"ran_installed_by_account": 3}),
    ("launched", {"ran_not_installed": ["a.exe"], "programs_not_read": ["eve"], "ran_installed_by_account": ["b.exe", "c.exe"]},
     {"not_installed_unsure": 1, "ran_installed_by_account": 2}),
    ("execution", {"ran_not_installed": ["a.exe"]}, {})])
def test_it_is_among_the_flags_read_before_a_report(kind, summary, flags):
    found = srv._summary_flags(kind, summary)
    assert found == [{"flag": flag, "count": count} for flag, count in flags.items()]  # no program's name
    assert all(srv.FLAG_NOTES[flag].startswith(f"{flag}: ") for flag in srv.RAN_FLAGS)


async def test_cdexp_flagged_gives_it(call, monkeypatch):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    _job(monkeypatch, [], "launched", [], summary={"ran_not_installed": ["a.exe"]})
    _generation(monkeypatch)
    await srv._finished(_done("launched"))
    assert {"flag": "not_installed_unsure", "count": 1} in next(iter(srv._flag_checked.values()))


@pytest.mark.parametrize("section", [None, "programs"])
@pytest.mark.parametrize("finding, said", [
    ({"programs": [PROGRAM], **NEW, "programs_for_all_not_whole": True}, True), ({"programs": [PROGRAM], **NEW, "programs_for_all_not_whole": False}, False),
    ({"programs": [PROGRAM], **NEW, "programs_for_all_not_whole": "yes"}, False), ({"error": "damaged", "programs_for_all_not_whole": True}, True)])
async def test_the_list_for_all_accounts_can_be_cut_too(call, monkeypatch, section, finding, said):
    _found(monkeypatch, finding)
    out = await call("cdexp_system", disk="pc", volume="0", **({"section": section} if section else {}))
    assert out.get("programs_for_all_note") == (srv.PROGRAMS_FOR_ALL_NOTE if said else None) and "programs_not_whole_note" not in out


@pytest.mark.parametrize("summary, notes, flags", [
    ({"ran_not_installed": ["a.exe"], "programs_for_all_not_whole": True}, {"programs_for_all_note"}, [{"flag": "not_installed_unsure", "count": 1}]),
    ({"programs_for_all_not_whole": True}, {"programs_for_all_note"}, []),  # no Uninstall key could be read: nothing was compared
    ({"ran_not_installed": [], "programs_for_all_not_whole": True}, {"programs_for_all_note"}, []),
    ({"ran_not_installed": ["a.exe"], "programs_for_all_not_whole": False}, set(), [])])
def test_launched_says_it_of_the_list_for_all_accounts(summary, notes, flags):
    summary = {"programs_not_read": [], "programs_accounts_left_out": False, **summary}
    assert set(srv._ran_not_installed("launched", summary)) == notes <= set(srv.ROW_COUNTS_TOP)
    assert srv._summary_flags("launched", summary) == flags


async def test_a_real_cdexp_answers_as_read_here(call):
    """cdexp's own answer on a volume with a SOFTWARE hive: the new fields with one that has the feature, the warning with one that has not."""
    if "winsys" not in {d["name"] for d in (await call("cdexp_list_disks"))["disks"]}:
        pytest.skip("needs cdexp's hive writer")
    volume = (await call("cdexp_disk_info", disk="winsys"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="winsys", volume=volume, wait_seconds=60)
    out = await call("cdexp_system", disk="winsys", volume=volume)
    finding = next(f for f in out["found"] if isinstance(f.get("programs"), list))
    has = await srv._declared("system-user-programs")
    assert ("programs_not_read" in finding) is has and ("programs_all_accounts_note" in out) is not has
    if has:
        assert finding["programs_for_all_not_whole"] is False and finding["programs_hives_not_read"] == []
        assert all({"user", "hive", "profile"} <= set(p) for p in finding["programs"])


@pytest.mark.parametrize("named", ["a.exe", 1, {"a": 1}, None, []])
def test_a_list_that_is_none_gives_no_count_and_no_fault(named):
    """The engineering review of 2027-01-01: a text gave its length as the count of programs, and a number a TypeError."""
    summary = {"ran_not_installed": named, "programs_for_all_not_whole": True}
    assert srv._summary_flags("launched", summary) == []


def test_programs_not_read_that_is_null_is_not_known_and_not_none():
    """The same review: null silenced the older cdexp's note and the one for a list that is not whole."""
    out = srv._ran_not_installed("launched", {"ran_not_installed": ["a.exe"], "programs_not_read": None})
    assert out == {"ran_not_installed_note": srv.RAN_NOT_INSTALLED_PART_NOTE}
