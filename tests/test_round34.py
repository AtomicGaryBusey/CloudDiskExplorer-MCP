"""Fixes from eval round 34: cdexp_system says a Sticky Notes file is present and offers sticky-notes and clock-changes;
cdexp_job_results reads lnk's and jumplists' column names as each other's, and gives a job's columns alone; the XP
evtx whys cover the time service; the free-search estimate sizes a run by the ext volume's free space; help for cdexp's
owner, text-logs and journal answers."""
from __future__ import annotations

import json

import pytest
from conftest import ToolFailed
from test_round26 import STICKY, Volume, _features, _job
from test_round28 import _generation, _jobs_listed

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_burn_seen", "_probed_pace", "_burn_files_cache"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- 1: cdexp_system carries the Sticky Notes line and the calls --------------------------------------------------------

def _system(monkeypatch, files=(STICKY,), entries=(srv.VISTA_LOGS,), found=({"location": "system"},),
            features=("system", "sticky-notes", "clock-changes")):
    volume = Volume(entries=entries, files=files)

    async def findings(*_args, **_kwargs):
        return {"_untrusted": srv.UNTRUSTED, "volume": "2", "found": [dict(f) for f in found]}

    async def get(*segments, params=None):
        return volume.answer(segments, params)

    monkeypatch.setattr(srv, "_windows_findings", findings)
    monkeypatch.setattr(srv.client, "get", get)
    _generation(monkeypatch)
    _jobs_listed(monkeypatch, [])
    _features(monkeypatch, list(features))
    return volume


async def test_system_says_a_sticky_notes_file_is_present_and_offers_both_calls(call, monkeypatch):
    _system(monkeypatch)
    out = await call("cdexp_system", disk="pc", volume="2")
    assert list(out)[:2] == ["_untrusted", "sticky_notes"]  # near the top
    assert out["sticky_notes"] == srv.TRIAGE_STICKY_PRESENT
    assert out["next_calls"] == [
        {"tool": "cdexp_run_analysis", "arguments": {"disk": "pc", "volume": "2", "kind": "sticky-notes"},
         "why": srv.NEXT_WHY["sticky-notes-present"] + ". This volume holds 1 such file(s) where it reads them"},
        {"tool": "cdexp_run_analysis", "arguments": {"disk": "pc", "volume": "2", "kind": "clock-changes"},
         "why": srv.NEXT_WHY["clock-changes-system"]}]
    assert out["next_calls_note"] == srv.NEXT_CALLS_NOTE
    assert out["found"] == [{"location": "system"}]


@pytest.mark.parametrize("files, entries, features, sticky, kinds", [
    ([], [srv.VISTA_LOGS], ["sticky-notes", "clock-changes"], False, ["clock-changes"]),  # no notes file
    (["/Users/a/Desktop/StickyNotes.snt"], [], ["sticky-notes", "clock-changes"], False, []),  # not where it reads; XP
    ([STICKY], [], ["sticky-notes", "clock-changes"], True, ["sticky-notes"]),  # no Vista logs: no clock-changes
    ([STICKY], [srv.VISTA_LOGS], ["clock-changes"], False, ["clock-changes"]),  # an older cdexp: no sticky-notes
    ([STICKY], [srv.VISTA_LOGS], ["sticky-notes"], True, ["sticky-notes"]),  # no clock-changes feature
])
async def test_system_gives_each_only_where_it_fits(call, monkeypatch, files, entries, features, sticky, kinds):
    _system(monkeypatch, files=files, entries=entries, features=features)
    out = await call("cdexp_system", disk="pc", volume="2")
    assert ("sticky_notes" in out) is sticky
    assert [c["arguments"]["kind"] for c in out.get("next_calls", [])] == kinds


@pytest.mark.parametrize("found", [(), ({"location": "system", "error": "SOFTWARE not read"},)])
async def test_system_with_no_installation_read_adds_nothing(call, monkeypatch, found):
    volume = _system(monkeypatch, found=found)
    out = await call("cdexp_system", disk="pc", volume="2")
    assert "sticky_notes" not in out and "next_calls" not in out
    assert volume.asked == []  # no volume check made


async def test_system_offers_neither_once_run(call, monkeypatch):
    _system(monkeypatch)
    _jobs_listed(monkeypatch, [{"id": 4, "kind": "analysis", "analysis": "sticky-notes", "status": "done",
                                "disk": "pc", "volume": "2"},
                               {"id": 5, "kind": "analysis", "analysis": "clock-changes", "status": "done",
                                "disk": "pc", "volume": "2"}])
    srv._remember_run("1-4", "pc", "2", "sticky-notes", {})
    srv._remember_run("1-5", "pc", "2", "clock-changes", {})
    out = await call("cdexp_system", disk="pc", volume="2")
    assert "next_calls" not in out
    assert out["sticky_notes"] == srv.TRIAGE_STICKY_PRESENT  # a fact about the volume, kept


def test_the_new_whys_are_wired():
    for why, kind, need in (("sticky-notes-present", "sticky-notes", "sticky-file"),
                            ("clock-changes-system", "clock-changes", "vista")):
        assert srv.NEXT_KIND[why] == kind and srv.NEEDS[why] == (need,) and why in srv.WHY_ORDER
    assert srv.NEXT_WHY["clock-changes-system"].endswith(srv.CLOCK_CHANGES_COST)
    assert "Security 4616" in srv.NEXT_WHY["clock-changes-system"]
    assert srv.NEXT_WHY["sticky-notes-present"].endswith(srv.STICKY_COST)


# -- 2: lnk and jumplists column names ---------------------------------------------------------------------------------

JUMP_ROW = {"jumplist": "/Users/a/x.automaticDestinations-ms", "user": "a", "app_id": "1b4dd67f29cb1962",
            "application": "Windows Explorer", "kind": "automatic", "entry": 1, "mru_position": 0,
            "last_access": "2015-03-24T19:00:00Z", "target_path": "E:\\a.zip", "volume_label": "L", "note": None}
LNK_ROW = {"lnk": "/Users/a/AppData/Roaming/Microsoft/Windows/Recent/a.lnk", "user": "a", "deleted": False,
           "lnk_created": "2015-03-24T18:00:00Z", "lnk_modified": "2015-03-24T19:00:00Z",
           "lnk_accessed": "2015-03-24T19:00:00Z", "target_path": "E:\\a.zip", "note": None}


async def test_jumplists_read_lnk_names_as_their_own(call, monkeypatch):
    _job(monkeypatch, [JUMP_ROW, {**JUMP_ROW, "application": "Word"}], "jumplists", [])
    out = await call("cdexp_job_results", job_id="1-1", columns=["app", "lnk_modified", "target_path", "lnk"])
    assert out["columns_read_as"] == {"app": "application", "lnk_modified": "last_access", "lnk": "jumplist"}
    assert out["columns_read_as_note"] == srv.COLUMNS_READ_AS_NOTE
    assert [c["key"] for c in out["columns"]] == ["jumplist", "application", "last_access", "target_path"]
    assert list(out["rows"][0]) == ["application", "last_access", "target_path", "jumplist"]
    out = await call("cdexp_job_results", job_id="1-1", where={"app": "word"}, columns=["time"])
    assert out["matched"] == 1 and out["rows"] == [{"last_access": "2015-03-24T19:00:00Z"}]
    assert out["columns_read_as"] == {"app": "application", "time": "last_access"}
    out = await call("cdexp_job_results", job_id="1-1", distinct="app")
    assert {d["value"] for d in out["distinct"]["values"]} == {"Windows Explorer", "Word"}
    assert out["columns_read_as"] == {"app": "application"}


async def test_lnk_reads_jumplists_names_as_its_own(call, monkeypatch):
    _job(monkeypatch, [LNK_ROW], "lnk", [])
    out = await call("cdexp_job_results", job_id="1-1", columns=["jumplist", "last_access"])
    assert out["columns_read_as"] == {"jumplist": "lnk", "last_access": "lnk_modified"}
    assert out["rows"] == [{"lnk": LNK_ROW["lnk"], "lnk_modified": "2015-03-24T19:00:00Z"}]
    with pytest.raises(ToolFailed, match="no column 'app'"):  # jumplists' only: no alias
        await call("cdexp_job_results", job_id="1-1", columns=["app"])


async def test_a_columns_own_name_and_other_kinds_are_not_read_as(call, monkeypatch):
    _job(monkeypatch, [JUMP_ROW], "jumplists", [])
    out = await call("cdexp_job_results", job_id="1-1", columns=["application", "target_path"])
    assert "columns_read_as" not in out and "columns_read_as_note" not in out
    # its column asked for by name too: round 38, item 5, left out with a note (the other column is shown)
    out = await call("cdexp_job_results", job_id="1-1", columns=["last_access", "time"])
    assert out["columns_unknown"] == ["time"] and list(out["rows"][0]) == ["last_access"]
    with pytest.raises(ToolFailed, match="names one column twice"):
        await call("cdexp_job_results", job_id="1-1", where={"time": {"exists": True},
                                                            "lnk_modified": {"exists": True}})
    _job(monkeypatch, [{k: v for k, v in JUMP_ROW.items() if k != "application"}], "jumplists", [])
    with pytest.raises(ToolFailed, match="no column 'app'"):  # the job lacks the column it would be read as
        await call("cdexp_job_results", job_id="1-1", columns=["app"])
    _job(monkeypatch, [{**JUMP_ROW, "app": "a later cdexp's own column"}], "jumplists", [])
    out = await call("cdexp_job_results", job_id="1-1", columns=["app"])
    assert out["rows"] == [{"app": "a later cdexp's own column"}] and "columns_read_as" not in out
    _job(monkeypatch, [{"provider": "x", "time_created": "2015-03-24T19:00:00Z"}], "evtx", [])
    with pytest.raises(ToolFailed, match="no column 'app'"):
        await call("cdexp_job_results", job_id="1-1", columns=["app"])


def test_every_alias_names_cdexps_own_columns():
    # cdexp's ops.LNK_COLUMNS and ops.JUMPLIST_COLUMNS (with ops.LINK_COLUMNS), as of cdexp 35f1036
    link = ["target_path", "arguments", "working_dir", "target_created", "target_modified", "target_accessed",
            "target_size", "drive_type", "volume_serial", "volume_label", "network_share", "machine_id",
            "droid_mac", "description", "relative_path", "id_list_path"]
    lnk = ["lnk", "user", "deleted", "lnk_created", "lnk_modified", "lnk_accessed"] + link + ["note"]
    jump = ["jumplist", "user", "app_id", "application", "kind", "stream", "entry", "mru_position", "last_access",
            "pinned", "access_count", "netbios_name", "destlist_path"] + link + ["note"]
    for kind, own, other in (("jumplists", jump, lnk), ("lnk", lnk, jump)):
        for name, to in srv.COLUMN_ALIASES[kind].items():
            assert to in own and name not in own, (kind, name)
        assert {"lnk": "jumplist", "jumplist": "lnk"}.get(other[0]) == own[0]


# -- 3: columns_only ---------------------------------------------------------------------------------------------------

async def test_columns_only_gives_the_columns_and_the_count(call, monkeypatch):
    _job(monkeypatch, [JUMP_ROW] * 7, "jumplists", [])
    out = await call("cdexp_job_results", job_id="1-1", columns_only=True)
    # Round r1217, item 8: each column's form too.
    assert {k: v for k, v in out.items() if not k.startswith("column_forms")} == {
        "analysis": "jumplists", "total": 7, "columns": list(JUMP_ROW)}
    assert set(out["column_forms"]) == set(JUMP_ROW)


@pytest.mark.parametrize("given", [{"columns": ["user"]}, {"where": {"user": "a"}}, {"distinct": "user"},
                                   {"count_only": True}, {"rows_from": 3}])
async def test_columns_only_takes_nothing_that_shapes_rows(call, monkeypatch, given):
    # Round 38, item 5: left aside and named (ignored), no longer refused.
    _job(monkeypatch, [JUMP_ROW], "jumplists", [])
    out = await call("cdexp_job_results", job_id="1-1", columns_only=True, **given)
    assert out["ignored"] == [next(iter(given))] and out["columns"] == list(JUMP_ROW) and "rows" not in out


# -- 4: the XP evtx whys name the time service --------------------------------------------------------------------------

def test_the_xp_whys_name_the_time_service_and_read_its_rows():
    for why in ("evtx-dhcp", "evtx-evt"):
        text = srv.NEXT_WHY[why]
        assert srv.XP_W32TIME_WHY in text and text.index("W32Time") < text.index("cost:")
    assert "may name the time source it reached and the address it reached it from" in srv.XP_W32TIME_WHY
    assert '{"provider": {"in": ["Dhcp", "W32Time"]}}' in srv.NEXT_WHY["evtx-dhcp"]  # round r1215, item 12
    assert '{"provider": "dhcp"}' not in srv.NEXT_WHY["evtx-dhcp"]
    tests = srv._where_tests(json.loads(srv.XP_ADDRESS_WHERE))
    rows = [{"provider": "W32Time"}, {"provider": "Dhcp"}, {"provider": "Tcpip"}]
    assert [r for r in rows if all(srv._passes(srv._cell(r, k), t) for k, t in tests.items())] == rows[:2]


# -- 5: cdexp adoptions ------------------------------------------------------------------------------------------------

def _ext(monkeypatch, fields: dict | None, notes=(), size: int = 28_800_000_000, broken: bool = False):
    async def get(*segments, params=None):
        if segments == ("disks",):
            return [{"name": "lin", "description": "https://example.com/x.E01"}], {}
        if segments == ("disks", "lin"):
            return {"size": size, "volumes": [{"label": "1", "size": size, "fs_type": "ext"}]}, {}
        if segments[-1] == "metadata":
            if broken:
                raise srv.CdexpApiError(500, "internal", "no")
            return {"volume": "1", "fs_type": "ext", "fields": fields, "notes": list(notes)}, {}
        raise AssertionError(segments)

    async def fs_type(*_args):
        return "ext"

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_fs_type", fs_type)
    _features(monkeypatch, ["free-search"])


LAG = ("free_blocks and free_inodes are the superblock's, which Linux writes at unmount: this volume was not "
       "unmounted cleanly, so they can be behind its block groups' counts")


async def test_free_search_is_sized_by_the_free_space(monkeypatch):
    _ext(monkeypatch, {"block_size": 4096, "free_blocks": 732_422, "free_bytes": 3_000_000_512})
    why = await srv._free_search_why("lin", "1")
    assert ("the volume's free space, from its superblock's free block count, is 3000000512 bytes (2.8 GiB); at "
            "about 2.50 MB/s") in why
    assert "about 20 minutes" in why and "upper bound" not in why and "over twice" not in why
    assert "may lag" not in why


async def test_free_search_says_the_count_may_lag(monkeypatch):
    _ext(monkeypatch, {"free_bytes": 3_000_000_512}, notes=["other note", LAG])
    why = await srv._free_search_why("lin", "1")
    assert srv.FREE_LAG_WORDS in why and "may lag" in srv.FREE_LAG_WORDS
    assert why.index("3000000512 bytes") < why.index("may lag") < why.index("MB/s")


@pytest.mark.parametrize("fields, broken", [({"block_size": 4096}, False), ({"free_bytes": True}, False),
                                            ({"free_bytes": -1}, False), ({"free_bytes": "12"}, False),
                                            (None, False), ({"free_bytes": 5}, True)])
async def test_free_search_without_a_free_count_is_sized_by_the_volume(monkeypatch, fields, broken):
    _ext(monkeypatch, fields, broken=broken)
    why = await srv._free_search_why("lin", "1")
    assert "the volume's size (an upper bound: free space is less) is 28800000000 bytes" in why


def test_no_todo_is_left_for_the_free_count():
    import inspect
    assert "TODO" not in inspect.getsource(srv._free_search_why)


def test_help_names_cdexps_answers():
    owner, logs, journal = (srv.ANALYSIS_HELP[k] for k in ("owner", "text-logs", "journal"))
    assert 'A note beginning "in a range not read (read error)" (cdexp 4fb7e91+)' in owner
    assert "the image's bytes there are not the disk's" in owner
    assert 'time_from (cdexp 7c13ac8+: whose time the row has, "this line", or "previous line" for a continuation' \
        in logs
    assert "took_name_of stays null by design, and renamed_from gives the .crdownload name" in journal
    assert "cdexp c908395+" in journal
