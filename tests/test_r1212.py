"""Round r1212's server-side fixes (the owner's picks): item 2, the evtx job's address rows; item 4, read_bodies where
the mail rows shown have no identifier (in test_mail_message.py)."""
from __future__ import annotations

import json

import pytest

from conftest import ToolFailed
from test_round26 import _job
from test_round28 import _generation
from test_r1113 import _done

import clouddiskexplorer_mcp.server as srv

@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(srv, "_runs", {})
    monkeypatch.setattr(srv, "_job_options", {})


EVTX_ROWS = [
    {"provider": "Dhcp", "event_id": 1007, "decoded": "a card configured its address itself: 169.254.1.2"},
    {"provider": "W32Time", "event_id": 35, "decoded": "this machine 192.168.1.5:123, the server 10.0.0.1:123"},
    {"provider": "W32Time", "event_id": 35, "decoded": None},  # no decoded text: not counted
    {"provider": "Dhcp", "event_id": 1003, "decoded": "x"},  # another event of the provider
    {"provider": "Service Control Manager", "event_id": 7036, "decoded": "y"},
]


async def test_a_finished_evtx_job_counts_the_rows_that_name_an_address(monkeypatch):
    _job(monkeypatch, EVTX_ROWS, "evtx", ["evtx"])
    _generation(monkeypatch)
    out = await srv._finished(_done("evtx"))
    assert out["address_rows"] == 2 and out["address_rows_note"] == srv.ADDRESS_ROWS_NOTE
    assert json.dumps(srv.ADDRESS_WHERE) in srv.ADDRESS_ROWS_NOTE
    assert "address_rows" in srv.ROW_COUNTS_TOP


async def test_the_first_results_page_leads_with_it(call, monkeypatch):
    _job(monkeypatch, EVTX_ROWS, "evtx", ["evtx"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["address_rows"] == 2 and list(out).index("address_rows") < list(out).index("rows")


async def test_no_count_without_such_rows(monkeypatch):
    _job(monkeypatch, EVTX_ROWS[2:], "evtx", ["evtx"])
    _generation(monkeypatch)
    assert "address_rows" not in await srv._finished(_done("evtx"))


def test_the_where_reads_exactly_the_counted_rows():
    tests = srv._where_tests(srv.ADDRESS_WHERE)
    picked = [r for r in EVTX_ROWS if all(srv._passes(r.get(k), t) for k, t in tests.items())]
    assert picked == [r for r in EVTX_ROWS if srv._address_row(r)]


# -- item 3: ls of deleted ext names whose inode is another file's points at the ext-deleted job ----------------------

SHARED = {"path": "/tmp/ccK6FJ39.s", "deleted": True, "ref": 1177373,
          "ext_recovery": {"inode": 1177373, "inode_names": 2, "inode_fields": {"size": 0}}}
REUSED = {"path": "/tmp/resolvconf.config.x", "deleted": True, "ref": None,  # cdexp 11e52336: a directory holds it now
          "ext_recovery": {"inode": 1177366, "inode_names": 1, "inode_fields": {"kind": "directory"}}}
OWN = {"path": "/tmp/a", "deleted": True, "ref": 9, "ext_recovery": {"inode": 9, "inode_names": 1, "inode_fields": None}}


def _ext_runs(monkeypatch, runs):
    for job_id, disk, volume, kind, options, _ in runs:
        srv._remember_run(job_id, disk, volume, kind, options)

    async def known():
        return runs
    monkeypatch.setattr(srv, "_runs_known", known)


@pytest.mark.parametrize("row", [SHARED, REUSED])
async def test_rows_with_another_files_inode_point_at_the_done_ext_deleted_job(monkeypatch, row):
    _ext_runs(monkeypatch, [("1-3", "web", "root", "ext-deleted", {}, "done"),
                            ("1-4", "web", "other", "ext-deleted", {}, "done")])
    out = await srv._ext_slack_pointer("web", "root", "tmp/", [OWN, row])
    assert out["read_instead"] == {"tool": "cdexp_job_results", "arguments": {
        "job_id": "1-3", "where": {"parent_dir": {"eq": "/tmp"}}, "columns": srv.EXT_SLACK_COLUMNS},
        "why": srv.EXT_SLACK_WHY.format(job_id="1-3")}


@pytest.mark.parametrize("rows, runs", [
    ([OWN], [("1-3", "web", "root", "ext-deleted", {}, "done")]),  # the name's own inode: nothing to weigh
    ([SHARED], [("1-3", "web", "root", "ext-deleted", {}, "error")]),  # failed: nothing to read, nothing to offer
])
async def test_no_pointer_otherwise(monkeypatch, rows, runs):
    _ext_runs(monkeypatch, runs)
    assert await srv._ext_slack_pointer("web", "root", "/tmp", rows) == {}


async def test_a_running_ext_deleted_is_pointed_at_and_none_is_offered(monkeypatch):
    # Round r1214, item 11: while ext-deleted runs, its rows are pointed at (they come once it is done); where none ran
    # here, the run itself.
    _ext_runs(monkeypatch, [("1-3", "web", "root", "ext-deleted", {}, "running")])
    out = await srv._ext_slack_pointer("web", "root", "/tmp", [SHARED])
    assert out["read_instead"]["arguments"]["job_id"] == "1-3"
    assert out["read_instead"]["why"] == srv.EXT_SLACK_WHY.format(job_id="1-3") + srv.READ_INSTEAD_RUNNING
    _ext_runs(monkeypatch, [("1-3", "web", "root", "ext-deleted", {}, "done"),
                            ("1-5", "web", "root", "ext-deleted", {}, "running")])
    out = await srv._ext_slack_pointer("web", "root", "/tmp", [SHARED])
    assert out["read_instead"]["arguments"]["job_id"] == "1-3"  # a done job's rows over a running one's
    assert out["read_instead"]["why"] == srv.EXT_SLACK_WHY.format(job_id="1-3")
    monkeypatch.setattr(srv, "_runs", {})  # none remembered here
    _ext_runs(monkeypatch, [])
    out = await srv._ext_slack_pointer("web", "root", "/tmp", [SHARED])
    assert out == {"ext_deleted_call": {"tool": "cdexp_run_analysis", "arguments": {
        "disk": "web", "volume": "root", "kind": "ext-deleted", "options": {}}, "why": srv.EXT_SLACK_RUN_WHY}}


async def test_ls_carries_the_pointer(call, monkeypatch):
    _ext_runs(monkeypatch, [("1-3", "web", "root", "ext-deleted", {}, "done")])

    async def get(*segments, params=None):
        if segments[-1] == "ls":
            return [SHARED], {"X-Cdexp-Truncated": "0"}
        return {"volumes": [{"label": "root", "fs_type": "ext4"}]}, {}

    async def nothing(*args, **kwargs):
        return {}
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_next_calls", nothing)
    out = await call("cdexp_ls", disk="web", volume="root", path="/tmp")
    assert out["read_instead"]["arguments"]["job_id"] == "1-3"


# -- item 1c: forte-agent's default columns leave the articles' bodies out ---------------------------------------------

async def test_forte_agent_pages_leave_bodies_out_by_default_and_say_so(call, monkeypatch):
    row = {"folder": "Data", "kind": "article", "group": "alt.x", "subject": "s", "body": "a long article ...", "note": ""}
    _job(monkeypatch, [row, {**row, "kind": "group", "body": None}], "forte-agent", ["forte-agent"])
    out = await call("cdexp_job_results", job_id="1-1")
    assert "body" not in srv.COLUMNS_DEFAULT["forte-agent"] and "body" not in out["rows"][0]
    assert out["substance_left_out"] == {"body": 1}


# -- item 1b: a job's long notes are given whole once, then named ------------------------------------------------------

def test_a_long_note_is_given_whole_once_a_job_and_always_at_offset_0(monkeypatch):
    monkeypatch.setattr(srv, "_job_notes_given", {})
    note = "n" * srv.ONCE_MIN
    page = {"narrow_note": note, "short_note": "s", "rows": [1]}
    assert srv._job_notes_once("1-1", 0, page)["narrow_note"] == note
    later = srv._job_notes_once("1-1", 50, page)
    assert "narrow_note" in later["notes_given_on_job"] and later["short_note"] == "s" and later["rows"] == [1]
    assert srv._job_notes_once("1-1", 0, page)["narrow_note"] == note  # offset 0 gives it again
    assert srv._job_notes_once("1-2", 50, page)["narrow_note"] == note  # another job's first sight of it
    changed = srv._job_notes_once("1-1", 100, {"narrow_note": note + "x"})
    assert changed["narrow_note"] == note + "x"  # a different note is new


async def test_a_job_results_call_names_a_note_given_on_an_earlier_page(call, monkeypatch):
    monkeypatch.setattr(srv, "_job_notes_given", {})
    rows = [{"kind": "article", "body": "b" * 50, "note": ""} for _ in range(3)]
    _job(monkeypatch, rows, "forte-agent", ["forte-agent"])
    first = await call("cdexp_job_results", job_id="1-1", limit=1)
    second = await call("cdexp_job_results", job_id="1-1", limit=1, offset=1)
    long_notes = [k for k, v in first.items() if k.endswith("_note") and isinstance(v, str) and len(v) >= srv.ONCE_MIN]
    assert long_notes and all((k in second.get("notes_given_on_job", []) or k not in second) for k in long_notes)
    # Round r1214, item 1: a where at offset 0 names them too; a plain offset-0 page gives them whole.
    where = await call("cdexp_job_results", job_id="1-1", limit=1, where={"kind": {"eq": "article"}})
    named = [k for k in long_notes if k in where.get("notes_given_on_job", [])]
    assert named and all((k in where.get("notes_given_on_job", []) or k not in where) for k in long_notes)
    plain = await call("cdexp_job_results", job_id="1-1", limit=1)
    assert all(plain[k] == first[k] for k in long_notes)


# -- item 10: cdexp's "`carve`" gets this server's words ------------------------------------------------------------------

def test_carve_in_cdexps_notes_points_at_the_search_and_range_tools():
    note = ("Files may still be in the free space with no name or folder: `carve` finds them by their contents "
            "(`free-search` for a known string)")
    words = srv._cli_words({"notes": [note]})
    assert any("cdexp_search_bytes" in w and "cdexp_export_range" in w and "not an analysis" in w for w in words)
    assert not any("cdexp_search_bytes (hex" in w for w in srv._cli_words({"notes": ["17 files carved from free space"]}))


# -- item 13: evtx's event_id is read as ids ----------------------------------------------------------------------------

async def test_evtx_event_id_is_read_as_ids(call, monkeypatch):
    from test_round22 import _runs as _started
    _started(monkeypatch, 1 << 30, ["evtx"])
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="evtx", options={"event_id": [4624]})
    assert any("event_id was read as ids" in n for n in out["options_read_as"])


def test_an_unknown_evtx_option_names_evtxs_options():
    import pytest as _pytest
    with _pytest.raises(srv.ToolError, match=r"allowed: after, before, .*ids, path, providers"):
        srv._check_options("evtx", {"eventid": [1]}, set())


# -- item 12: ps-history with no path on a Linux volume is refused, naming where Linux PowerShell keeps it ----------------

import pytest as _pytest  # noqa: E402


@_pytest.mark.parametrize("fs, options, refused", [("ext4", {}, True), ("xfs", {"path": ""}, True),
                                                    ("ext4", {"path": "/root/.local/share/powershell"}, False),
                                                    ("ntfs", {}, False), (None, {}, False)])
async def test_ps_history_on_linux(call, monkeypatch, fs, options, refused):
    from test_round22 import _runs as _started
    _started(monkeypatch, 1 << 30, ["ps-history"])

    async def fs_type(*_a, **_k):
        return fs
    monkeypatch.setattr(srv, "_fs_type", fs_type)
    if refused:
        with _pytest.raises(Exception, match="ConsoleHost_history"):
            await call("cdexp_run_analysis", disk="meta", volume="0", kind="ps-history", options=options)
    else:
        out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="ps-history", options=options)
        assert "job" in out


# -- item 9: Forte Agent's files leave clients_not_read once a forte-agent job read them ---------------------------------

def test_forte_agents_name_is_cdexps_own():
    from conftest import CDEXP_SRC
    source = __import__("conftest").cdexp_ops_text()
    if "Agent (news and mail" not in source:
        _pytest.skip("this cdexp has no Forte Agent client name")
    assert f'what = "{srv.FORTE_CLIENT}"' in source


SUMMARY = {"clients_not_read": {srv.FORTE_CLIENT: 15, srv.MAIL_CLIENTS[0]: 2}}


def test_forte_agent_is_named_and_counted():
    total, by = srv._clients_unread(SUMMARY)
    assert total == 17 and by == {srv.FORTE_CLIENT: 15, srv.MAIL_CLIENTS[0]: 2}
    total, by = srv._clients_unread(SUMMARY, forte_read=True)
    assert total == 2 and by == {srv.MAIL_CLIENTS[0]: 2}
    assert srv._clients_unread({"clients_not_read": {srv.FORTE_CLIENT: 15}}, forte_read=True) == (None, {})


@_pytest.mark.parametrize("runs, read", [
    ([("1-3", "laptop", "1", "forte-agent", {}, "done")], True),
    ([("1-3", "laptop", "1", "forte-agent", {}, "running")], False),
    ([("1-3", "laptop", "2", "forte-agent", {}, "done")], False),  # another volume's
    ([("1-3", "laptop", "1", "forte-agent", {}, "running"), ("1-4", "laptop", "2", "forte-agent", {}, "done")], False),
    ([], False),
])
async def test_forte_read_needs_a_done_job_on_the_same_place(monkeypatch, runs, read):
    _ext_runs(monkeypatch, runs)
    assert await srv._forte_read("laptop", "1") is read


async def test_the_finished_mail_job_and_its_first_page_leave_forte_out_after_its_job(call, monkeypatch):
    _job(monkeypatch, [{"subject": "a"}], "mail", ["mail"], summary=SUMMARY)
    _generation(monkeypatch)
    _ext_runs(monkeypatch, [("1-1", "pc", "2", "mail", {}, "done"), ("1-3", "pc", "2", "forte-agent", {}, "done")])
    assert (await srv._finished(_done("mail")))["clients_not_read"] == 2
    assert (await call("cdexp_job_results", job_id="1-1"))["clients_not_read"] == 2


# -- cdexp 715dbc2a (feature ext-deleted-exclude): ext-deleted's exclude and earlier_files ------------------------------

@_pytest.mark.parametrize("options", [{"exclude": "/var/lib/postgresql/*"}, {"earlier_files": False},
                                      {"exclude": ["/a/*", "/b/*"], "earlier_files": False}])
async def test_ext_deleted_exclude_and_earlier_files_need_the_feature(call, monkeypatch, options):
    from test_round22 import _runs as _started
    _started(monkeypatch, 1 << 30, ["ext-deleted"])
    with _pytest.raises(Exception, match="ext-deleted-exclude"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="ext-deleted", options=options)
    _started(monkeypatch, 1 << 30, ["ext-deleted", "ext-deleted-exclude"])
    out = await call("cdexp_run_analysis", disk="meta", volume="0", kind="ext-deleted", options=options)
    assert "job" in out


async def test_earlier_files_true_needs_no_feature(call, monkeypatch):
    from test_round22 import _runs as _started
    _started(monkeypatch, 1 << 30, ["ext-deleted"])
    assert "job" in await call("cdexp_run_analysis", disk="meta", volume="0", kind="ext-deleted",
                               options={"earlier_files": True})


@_pytest.mark.parametrize("options", [{"exclude": 3}, {"exclude": [""]}, {"earlier_files": "no"}])
def test_ext_deleted_options_are_checked(options):
    with _pytest.raises(srv.ToolError):
        srv._check_r1203_options("ext-deleted", dict(options))


# -- item 11: a text-logs page of one repeated message offers the same run with collapse ---------------------------------

def _log_rows(n, message="Disconnecting: Too many authentication failures"):
    return [{"file": "/var/log/auth.log", "host": "web", "program": "sshd", "message": message, "line": i}
            for i in range(n)]


async def test_a_page_of_repeats_offers_collapse(call, monkeypatch):
    _job(monkeypatch, _log_rows(15) + [{"file": "/var/log/auth.log", "host": "web", "program": "su", "message": "x"}],
         "text-logs", ["text-logs", "text-logs-collapse"])
    srv._remember_run("1-1", "pc", "2", "text-logs", {"path": "/var/log"})
    out = await call("cdexp_job_results", job_id="1-1", columns=["line", "message"])
    assert out["collapse_call"] == {"tool": "cdexp_run_analysis", "arguments": {
        "disk": "pc", "volume": "2", "kind": "text-logs", "options": {"path": "/var/log", "collapse": True}}}
    assert out["collapse_note"] == srv.COLLAPSE_NOTE.format(n=14)


@_pytest.mark.parametrize("rows, features, options", [
    (_log_rows(10), ["text-logs", "text-logs-collapse"], {}),  # 9 repeats: under the minimum
    (_log_rows(15), ["text-logs"], {}),  # not declared
    (_log_rows(15), ["text-logs", "text-logs-collapse"], {"collapse": True}),  # already collapsed
    ([{**r, "message": f"m{i}"} for i, r in enumerate(_log_rows(15))], ["text-logs", "text-logs-collapse"], {}),
    (_log_rows(15, message=None), ["text-logs", "text-logs-collapse"], {}),  # no message: nothing to fold
])
async def test_no_collapse_call_otherwise(call, monkeypatch, rows, features, options):
    _job(monkeypatch, rows, "text-logs", features)
    srv._remember_run("1-1", "pc", "2", "text-logs", options)
    assert "collapse_call" not in await call("cdexp_job_results", job_id="1-1")


def test_clock_changes_help_names_cdexps_windows_and_pairs():
    help_ = srv.ANALYSIS_HELP["clock-changes"]
    for word in ("also_in", "changes_distinct", "affected_windows", "clock_moved_seconds"):
        assert word in help_, word


# -- item 16: unknown columns to show lead the page -----------------------------------------------------------------------

@_pytest.mark.parametrize("where", [None, {"target_path": {"contains": "x"}}])
async def test_unknown_columns_lead_the_page(call, monkeypatch, where):
    _job(monkeypatch, [{"lnk": "/a.lnk", "target_path": "C:\\x", "user": "u"}], "lnk", ["lnk"])
    # Names no alias reads (round r1214 made target an alias of target_path; lnk_path is not read as lnk while lnk
    # itself is asked for).
    out = await call("cdexp_job_results", job_id="1-1", columns=["lnk", "lnk_path", "local_path"],
                     **({"where": where} if where else {}))
    keys = list(out)
    assert out["columns_unknown"] == ["lnk_path", "local_path"]
    assert keys.index("columns_unknown") < keys.index("total") and keys.index("columns_unknown") < keys.index("rows")


def test_packages_help_names_the_rows_of_packages_no_longer_installed():
    help_ = srv.ANALYSIS_HELP["packages"]
    assert "not_installed_now" in help_ and "dpkg's status and the logs" in help_


# -- item 15: the exFAT macOS note says the times shown are already UTC ---------------------------------------------------

def test_the_mac_offset_note_says_the_times_shown_are_utc():
    assert "already UTC" in srv.MAC_OFFSET_NOTE and "times.KEY.utc" in srv.MAC_OFFSET_NOTE


def test_persistence_help_names_enabled_package_units_and_the_checked_note():
    help_ = srv.ANALYSIS_HELP["persistence"]
    assert "the unit file is X, read" in help_ and '"checked:"' in help_ and "when the unit was enabled" in help_


# -- item 7: a journal run with lifecycles and under says what under leaves out -----------------------------------------

@_pytest.mark.parametrize("options, said", [
    ({"lifecycles": True, "under": "/Users/john/Desktop"}, True),
    ({"lifecycles": True}, False), ({"under": "/Users/john"}, False), ({"lifecycles": True, "under": "/"}, False)])
async def test_a_journal_with_lifecycles_and_under_says_what_it_leaves_out(call, monkeypatch, options, said):
    _job(monkeypatch, [{"file": "1-1", "names": "[]"}], "journal", ["journal"])
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "journal", options)
    srv._remember_options("1-1", options)  # as cdexp_run_analysis remembers both
    assert ("under_note" in await srv._finished(_done("journal"))) is said
    page = await call("cdexp_job_results", job_id="1-1")
    assert (page.get("under_note") == srv.JOURNAL_UNDER_NOTE) is said


def test_only_a_journal_gets_the_under_note(monkeypatch):
    monkeypatch.setattr(srv, "_job_options", {"1-1": {"lifecycles": True, "under": "/Users"}})
    monkeypatch.setattr(srv, "_runs", {})  # no run known: the note alone (round r1216's call needs one)
    assert srv._journal_under("journal", "1-1") == {"under_note": srv.JOURNAL_UNDER_NOTE}
    assert srv._journal_under("text-logs", "1-1") == {}


# -- cdexp 24864031 (linux-system, item 4c): cdexp_system's Linux finding is trimmed to a page -----------------------------

async def test_a_linux_system_finding_fits_a_page_and_needs_no_linux_note(call, monkeypatch):
    boots = [{"logged": f"Oct  5 0{i % 10}:00:00", "host": "web", "kernel": "4.4.0-" + "x" * 80, "log": "/var/log/kern.log"}
             for i in range(3000)]
    finding = {"system": "linux", "name": "Ubuntu", "version": "16.04", "hostname": "web",
               "kernels": [{"kernel": "4.4.0", "found": ["/boot/vmlinuz-4.4.0"]}], "boots": boots, "boots_count": 3000,
               "install_clues": [{"path": "/lost+found", "what": "x", "created": 1, "modified": 1}]}

    async def get(*segments, params=None):
        return {"found": [finding]}, {}
    monkeypatch.setattr(srv.client, "get", get)

    async def features():
        return ["system", "linux-system"]
    monkeypatch.setattr(srv, "_features", features)

    async def nothing(*a, **k):
        return {}
    for name in ("_system_shadows", "_sticky_present"):
        monkeypatch.setattr(srv, name, nothing)
    out = await call("cdexp_system", disk="web", volume="0")
    found = out["found"][0]
    assert found["system"] == "linux" and 0 < len(found["boots"]) < 3000 and found["boots_count"] == 3000
    assert "linux_note" not in out
    assert len(srv.pydantic_core.to_json(out, indent=2)) <= srv.PAGE_BUDGET


# -- item 8: distinct gives each value's first and last time where the rows have a time --------------------------------

async def test_distinct_gives_each_values_first_and_last_time(call, monkeypatch):
    rows = [{"search_terms": "ftp server", "time": "2021-04-29T16:01:53Z"},
            {"search_terms": "ftp server", "time": "2021-04-30T01:00:00Z"},
            {"search_terms": "ftp server", "time": "2021-04-29T15:59:00.5Z"},  # the latest is not the last row
            {"search_terms": "ftp server", "time": None},  # a row with no time changes neither
            {"search_terms": "kali", "time": None},
            {"search_terms": "kali", "time": "not a time"}]
    _job(monkeypatch, rows, "browser-history", ["browser-history"])
    out = await call("cdexp_job_results", job_id="1-1", distinct="search_terms")
    by = {v["value"]: v for v in out["distinct"]["values"]}
    assert by["ftp server"]["first_time"] == "2021-04-29T15:59:00.5Z"
    assert by["ftp server"]["last_time"] == "2021-04-30T01:00:00Z"
    assert "first_time" not in by["kali"]  # no time in cdexp's form: nothing said


def test_webapps_help_names_packaged_and_removed_applications():
    help_ = srv.ANALYSIS_HELP["webapps"]
    assert "webapps-packaged" in help_ and "removed_packages" in help_ and "server_packages" in help_


# -- item 5: a finished udf-history job counts its folders with earlier names ----------------------------------------------

UDF_ROWS = [{"path": "/design", "kind": "dir", "earlier_names": "de"},
            {"path": "/design/a.docx", "kind": "file", "earlier_names": "x.docx"},  # a file: not counted
            {"path": "/other", "kind": "dir", "earlier_names": None}]


async def test_a_udf_history_job_counts_its_renamed_folders(monkeypatch):
    _job(monkeypatch, UDF_ROWS, "udf-history", ["udf-history"])
    _generation(monkeypatch)
    out = await srv._finished(_done("udf-history"))
    assert out["renamed_folders"] == 1 and out["renamed_folders_note"] == srv.RENAMED_FOLDERS_NOTE
    tests = srv._where_tests(srv.RENAMED_FOLDERS_WHERE)
    assert [r for r in UDF_ROWS if all(srv._passes(r.get(k), t) for k, t in tests.items())] == UDF_ROWS[:1]


async def test_no_count_without_renamed_folders(monkeypatch):
    _job(monkeypatch, UDF_ROWS[1:], "udf-history", ["udf-history"])
    _generation(monkeypatch)
    assert "renamed_folders" not in await srv._finished(_done("udf-history"))


def test_mail_help_names_outlook_express_owner_accounts():
    help_ = srv.ANALYSIS_HELP["mail"]
    assert "mail-owner-oe-accounts" in help_ and "Internet Account Manager" in help_


# -- item 19: a raw search refused for its cost, off ext, points at grep for the files' contents ------------------------

@_pytest.mark.parametrize("fs_type, features, hex_, pointed", [
    ("ntfs", ["grep"], False, True), ("ntfs", [], False, False), ("ntfs", ["grep"], True, False),
    ("ntfs", ["grep"], "case", True),  # case_sensitive carried over
    ("ext4", ["grep", "free-search"], False, True),  # both: free space there, the files' contents here
    ("ntfs", ["grep", "free-search", "free-search-ntfs-fat-exfat"], False, True)])
async def test_a_costly_raw_search_points_at_grep_for_files_only(monkeypatch, fs_type, features, hex_, pointed):
    from test_round20 import _search
    from test_round25 import _features

    async def range_size(_disk, _volume, _offset, _deadline=None):
        return 5 << 30

    async def fs(_disk, _volume):
        return fs_type

    async def get(*segments, params=None):
        raise srv.CdexpApiError(404, "not_found", "no")

    monkeypatch.setattr(srv, "_range_size", range_size)
    monkeypatch.setattr(srv, "_fs_type", fs)
    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, features)
    with _pytest.raises(srv.ToolError) as refused:
        await _search(disk="d", volume="1", pattern="4142" if hex_ is True else ["secret", "other"],
                      hex=hex_ is True, case_sensitive=hex_ == "case", length=5 << 30, encodings=None)
    text = str(refused.value)
    assert "too costly" in text or "GiB" in text, text[:200]  # the cost refusal itself, not an earlier one
    assert (srv.GREP_FILES_ONLY in text) is pointed
    assert (srv.FREE_SEARCH_POINTER in text) is (len(features) > 1)
    if pointed:
        made = json.loads(text.split(srv.GREP_POINTER.strip(), 1)[1])
        assert made["arguments"]["kind"] == "grep" and made["arguments"]["options"]["text"] == ["secret", "other"]
        assert made["arguments"]["options"]["ignore_case"] is (hex_ != "case")


# -- cdexp 126445a5 (text-logs-chat-identities): triage and help name the chat identities, generically ------------------

def test_text_logs_help_names_chat_identities():
    assert "chat_identities" in srv.ANALYSIS_HELP["text-logs"]


async def test_windows_triage_names_text_logs_where_chat_identities_are_declared(monkeypatch):
    for features, named in ((["text-logs-chat-identities"], True), ([], False)):
        async def feats(features=features):
            return features
        monkeypatch.setattr(srv, "_features", feats)
        lines = await srv._triage_newer()
        assert any("chat_identities" in line for line in lines) is named


# -- item 14: a zero-row doc-meta over a folder where cdexp_file_types found Office content offers by_content ----------

@_pytest.mark.parametrize("entries, folder, offered", [
    ([{"path": "/Users/u/Desktop/a.txt", "file_type": "Word document"}], "/Users/u/Desktop", 1),
    ([{"path": "/Users/u/Desktop/a.txt", "signature": {"type": "xlsx"}}], "/users/U/desktop/", 1),  # folded, slashes
    ([{"path": "/Users/u/Desktop/a.txt", "type": "ppt"}], ["/Other", "/Users"], 1),  # raw shape; a list of folders
    ([{"path": "/Users/u/Desktop/a.pdf", "file_type": "PDF document"}], "/Users/u/Desktop", 0),  # not by_content's
    ([{"path": "/Users/u/Desktop/a.txt", "signature": {"type": "zip"}}], "/Users/u/Desktop", 0),  # a plain zip
    ([{"path": "/Users/u/Desktopx/a.txt", "file_type": "Word document"}], "/Users/u/Desktop", 0),  # a sibling folder
    ([{"path": "/Users/u/Desktop", "file_type": "Word document"}], "/Users/u/Desktop", 0),  # the folder itself
    ([], "/Users/u/Desktop", 0)])
async def test_an_empty_doc_meta_offers_by_content_where_file_types_found_documents(monkeypatch, entries, folder,
                                                                                    offered):
    from test_round20 import _job
    _job(monkeypatch, [], "doc-meta")

    async def features():
        return [srv.DOC_META_BY_CONTENT_FEATURE]

    monkeypatch.setattr(srv, "_features", features)
    srv._note_typed_documents("d", "1", entries)
    srv._note_typed_documents("d", "2", [{"path": "/Users/u/Desktop/b.txt", "file_type": "Word document"}])  # elsewhere
    srv._remember_options("1-81", {"path": folder})
    job = {"id": "1-81", "kind": "analysis", "status": "done", "analysis": "doc-meta", "result": {"rows": 0},
           "disk": "d", "volume": "1"}
    out = await srv._finished(job)
    if offered:
        call = out["by_content_call"]
        assert call["arguments"] == {"disk": "d", "volume": "1", "kind": "doc-meta",
                                     "options": {"path": folder, "by_content": True}}
        assert call["why"] == srv.BY_CONTENT_CALL_WHY.format(n=offered)
    else:
        assert "by_content_call" not in out
    srv._remember_options("1-82", {"path": folder, "by_content": True})  # already by content: nothing more
    assert "by_content_call" not in await srv._finished({**job, "id": "1-82"})


def test_typed_documents_keep_the_newest(monkeypatch):
    monkeypatch.setattr(srv, "TYPED_DOCUMENTS_KEPT", 2)
    srv._note_typed_documents("d", "1", [{"path": f"/f/{i}", "type": "doc"} for i in range(3)])
    assert srv._typed_under("d", "1", "/f") == 2
    for path in ("/a/1", "/b/0", "/a/1", "/c/2"):  # /a/1, seen again, becomes the newest: /b/0 goes, not it
        srv._note_typed_documents("d", "1", [{"path": path, "type": "doc"}])
    assert srv._typed_under("d", "1", "/a") == 1 and srv._typed_under("d", "1", "/b") == 0


async def test_a_doc_meta_with_rows_offers_no_by_content(monkeypatch):
    from test_round20 import _job
    _job(monkeypatch, [{"path": "/Users/u/Desktop/a.doc"}], "doc-meta")

    async def features():
        return [srv.DOC_META_BY_CONTENT_FEATURE]

    monkeypatch.setattr(srv, "_features", features)
    srv._note_typed_documents("d", "1", [{"path": "/Users/u/Desktop/a.txt", "file_type": "Word document"}])
    srv._remember_options("1-83", {"path": "/Users/u/Desktop"})
    out = await srv._finished({"id": "1-83", "kind": "analysis", "status": "done", "analysis": "doc-meta",
                               "result": {"rows": 1}, "disk": "d", "volume": "1"})
    assert "by_content_call" not in out and out["by_content_note"] == srv.DOC_META_BY_CONTENT_NOTE


# -- item 20: the start of a Prefetch file read as bytes points at the prefetch analysis --------------------------------

@_pytest.mark.parametrize("data, start, noted", [
    (b"MAM\x04" + bytes(60), True, True),  # Windows 10 and later: compressed
    (b"\x1e\x00\x00\x00SCCA" + bytes(56), True, True),  # uncompressed (XP to 8.1)
    (b"MAM\x04" + bytes(60), False, False),  # not the file's start
    (b"MAM\x05" + bytes(60), True, False), (b"\x1e\x00\x00\x00SCCB" + bytes(56), True, False),
    (b"SCCA" + bytes(60), True, False)])  # SCCA only at byte 4
def test_a_prefetch_files_start_points_at_the_prefetch_analysis(data, start, noted):
    for encoding in ("auto", "hex"):
        out = srv._fit_bytes({}, data, encoding, 0, 4, start=start)
        assert (out.get("prefetch_note") == srv.PREFETCH_BYTES_NOTE) is noted


# -- item 20: cdexp_ls of an archive file points at check-archive with the agent's own path -----------------------------

@_pytest.mark.parametrize("path, entry, declared, pointed", [
    ("/Users/u/Downloads/stuff.ZIP", {"kind": "file"}, True, True),  # any case
    ("/Users/u/Downloads/a.tar.gz", {"kind": "file"}, True, True),
    ("/Users/u/Downloads/a.zip", {"kind": "file"}, False, False),  # no check-archive-path
    ("/Users/u/Downloads/a.zip", {"kind": "dir"}, True, False),  # a folder named .zip lists its own entries
    ("/Users/u/Downloads/a.zip", {"kind": "file", "deleted": True}, True, False),
    ("/Users/u/Downloads/a.zipx", {"kind": "file"}, True, False),
    ("/Users/u/Downloads/a.txt", {"kind": "file"}, True, False)])
async def test_ls_of_an_archive_file_points_at_check_archive(call, monkeypatch, path, entry, declared, pointed):
    row = {"path": path, "name": path.rsplit("/", 1)[1], "ref": 7, "deleted": False, **entry}

    async def get(*segments, params=None):
        if segments[-1] == "ls":
            return [row], {"X-Cdexp-Truncated": "0"}
        raise AssertionError(segments)

    async def declared_(feature):
        return declared and feature == srv.CHECK_ARCHIVE_PATH_FEATURE

    async def nothing(*args, **kwargs):
        return {}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_declared", declared_)
    monkeypatch.setattr(srv, "_next_calls", nothing)
    out = await call("cdexp_ls", disk="d", volume="1", path=path)
    if pointed:
        assert out["archive_note"] == srv.ARCHIVE_LS_NOTE
        assert out["check_archive_call"]["arguments"] == {"disk": "d", "volume": "1", "kind": "check-archive",
                                                          "options": {"path": path}}
    else:
        assert "check_archive_call" not in out and "archive_note" not in out


def test_two_entries_are_no_archive_file():
    import asyncio
    rows = [{"kind": "file", "path": "/a.zip"}] * 2
    assert asyncio.run(srv._archive_pointer("d", "1", "/a.zip", rows)) == {}


# -- item 20: check-image's verdict first, since its rows are findings only ------------------------------------------

def _check_image_job(monkeypatch, summary):
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": []}, {}
        if segments == ("jobs",):
            return [{"id": 1, "kind": "analysis", "status": "done", "analysis": "check-image", "message": "done",
                     "result": {"rows": 0}}], {}
        return {"analysis": "check-image", "total": 0, "offset": int(params["offset"]), "columns": [], "rows": [],
                "summary": summary}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


@_pytest.mark.parametrize("verified", [True, False, None, "true", 1])
async def test_check_image_gives_its_verdict_first(call, monkeypatch, verified):
    summary = {"chunks checked": 10, "damaged chunks": 0, **({"verified": verified} if verified is not None else {})}
    _check_image_job(monkeypatch, summary)
    job = {"id": "1-91", "kind": "analysis", "status": "done", "analysis": "check-image", "result": {"rows": 0}}
    out = await srv._finished(job)
    page = await call("cdexp_job_results", job_id="1-91")
    if isinstance(verified, bool):  # cdexp's boolean only
        for got in (out, page):
            assert got["image_verified"] is verified
            assert got["image_verified_note"] == srv.IMAGE_VERIFIED_NOTE[verified]
        assert [k for k in page if k != "_untrusted"][0] == "image_verified"  # first on the page
        async def unread(but=None):  # the other unread jobs come right after what is hoisted
            return {"unread_jobs": 1}

        monkeypatch.setattr(srv, "_unread_jobs", unread)
        status = await call("cdexp_job_status", job_id="1-1")
        assert [k for k in status if k != "_untrusted"][:2] == list(srv.IMAGE_VERIFIED_TOP)  # first on the status
    else:
        assert "image_verified" not in out and "image_verified" not in page


def test_only_check_image_gives_a_verdict():
    assert srv._image_verified("check-disk", {"verified": True}) == {}


def test_prefetch_help_says_when_a_whole_run_is_refused():
    # Round r1212, item 20: the gate, from its own constants.
    help_ = srv.ANALYSIS_HELP["prefetch"]
    assert f"over {srv.COST_LARGE >> 30} GiB" in help_ and f"over {srv.PREFETCH_MANY} .pf files" in help_
    assert "confirm_cost" in help_


# -- item 20: a where that matched nothing says how many rows read had a value in each column tested -------------------

async def test_a_where_matching_nothing_counts_each_columns_values(call, monkeypatch):
    from test_round20 import _job
    rows = [{"path": f"/etc/x{i}", "modified": "2020-01-0%dT00:00:00Z" % (i % 9 + 1) if i % 2 else None,
             "note": None} for i in range(10)]
    _job(monkeypatch, rows, "persistence")
    out = await call("cdexp_job_results", job_id="1-1",
                     where={"modified": {"gte": "2030-01-01"}, "note": {"exists": True}}, count_only=True)
    assert out["matched"] == 0 and out["where_columns_filled"] == {"modified": 5, "note": 0}
    assert out["where_columns_filled_note"] == srv.WHERE_FILLED_NOTE
    some = await call("cdexp_job_results", job_id="1-1", where={"modified": {"gte": "2020-01-02"}}, count_only=True)
    assert some["matched"] > 0 and "where_columns_filled" not in some  # only when nothing matched


async def test_a_where_on_a_job_with_no_rows_counts_nothing(call, monkeypatch):
    from test_round20 import _job
    _job(monkeypatch, [], "persistence")
    out = await call("cdexp_job_results", job_id="1-1", where={"modified": {"gte": "2030-01-01"}}, count_only=True)
    assert out["matched"] == 0 and "where_columns_filled" not in out  # no row read: nothing to say of any column


# -- item 17: a hashed into_images diff counts the images' contents (cdexp f8def56e, diff-root-images) -----------------

def _into_gate(monkeypatch, images: dict, outer: int = 1 << 30, place: str = "remote", features=None):
    """Two small sides (1 GiB each by default), compared from "/", read over a network; diff-root's images answer per
    disk (a value, or an exception to raise)."""
    features = {srv.DIFF_ROOT_BYTES, srv.DIFF_ROOT_IMAGES} if features is None else features
    asked: list = []

    async def size(_d, _v):
        return outer

    async def root(_d, _v, _g=None):
        return "/"

    async def declared(feature):
        return feature in features or feature == "diff-held-sizes"

    async def answer(_d, _v, _g, _r):
        return {"root": "/", "bytes": outer, "files": 1}

    async def fs(_d, _v):
        return "ntfs"

    async def no(*_a, **_k):
        return False

    async def where(_d):
        return place

    async def get(*segments, params=None):
        asked.append((segments, params))
        got = images[segments[1]]
        if isinstance(got, Exception):
            raise got
        return {"root": "/", "images": got}, {}

    for name, fn in [("_volume_size", size), ("_tm_root", root), ("_declared", declared), ("_root_answer", answer),
                     ("_root_short", no), ("_disk_place", where), ("_fs_type", fs)]:
        monkeypatch.setattr(srv, name, fn)
    monkeypatch.setattr(srv, "_pace", lambda *_a: None)
    monkeypatch.setattr(srv.client, "get", get)
    return asked


OPTS_INTO = {"hash": True, "into_images": True, "other_disk": "b", "other_volume": "1"}
SIZED = {"count": 1, "listed": [], "logical_bytes": 40 << 30, "unsized": 0}
NONE = {"count": 0, "listed": [], "logical_bytes": 0, "unsized": 0}


async def test_a_small_side_holding_a_large_image_is_refused(monkeypatch):
    asked = _into_gate(monkeypatch, {"a": SIZED, "b": NONE})
    text = await srv._diff_hash_refusal("a", "1", OPTS_INTO)
    assert text and srv.DIFF_IMAGES_WORDS.format(side="A", count=1, logical=40 << 30) in text
    assert "more with into_images" not in text  # counted, not hinted at
    assert all(p == {"images": "1", "root": "/"} for _s, p in asked) and len(asked) == 2


async def test_small_images_refuse_too_and_none_are_asked_without_into_images(monkeypatch):
    """An image's size bounds nothing: a sparse file inside is hashed at its own size (acf_920e6326, 2026-12-26)."""
    for sides in ({"a": {**SIZED, "logical_bytes": 1 << 20}, "b": NONE}, {"a": NONE, "b": {**SIZED, "logical_bytes": 0}}):
        _into_gate(monkeypatch, sides)
        text = await srv._diff_hash_refusal("a", "1", OPTS_INTO)
        assert "That is no limit: sparse" in text and "together), about " in text and "at most about" not in text
    _into_gate(monkeypatch, {"a": NONE, "b": NONE})
    said = await srv._diff_hash_refusal("a", "1", OPTS_INTO)
    assert srv.DIFF_FETCH_MORE in said and "image file" not in said  # no image: only the pages are not known
    asked = _into_gate(monkeypatch, {"a": SIZED, "b": NONE})
    assert "image file" not in await srv._diff_hash_refusal("a", "1", {**OPTS_INTO, "into_images": False}) and asked == []


@_pytest.mark.parametrize("b_answer, words", [
    ({**NONE, "unsized": 2}, srv.DIFF_IMAGES_UNSIZED.format(side="B", unsized=2)),
    (RuntimeError("no answer"), srv.DIFF_IMAGES_UNKNOWN.format(side="B")),
    ({"count": 1, "logical_bytes": True, "unsized": 0}, srv.DIFF_IMAGES_UNKNOWN.format(side="B")),  # read strictly
    ("no", srv.DIFF_IMAGES_UNKNOWN.format(side="B"))])
async def test_images_not_sized_refuse_even_small_sides(monkeypatch, b_answer, words):
    _into_gate(monkeypatch, {"a": NONE, "b": b_answer})
    text = await srv._diff_hash_refusal("a", "1", OPTS_INTO)
    assert text and words in text


async def test_local_sides_and_an_older_cdexp_keep_the_old_rule(monkeypatch):
    _into_gate(monkeypatch, {"a": SIZED, "b": {**NONE, "unsized": 1}}, place="local")
    assert await srv._diff_hash_refusal("a", "1", OPTS_INTO) is None  # both local: the gate's own exemption
    asked = _into_gate(monkeypatch, {"a": SIZED, "b": NONE}, features={srv.DIFF_ROOT_BYTES})
    assert (await srv._diff_hash_refusal("a", "1", OPTS_INTO)).count(srv.DIFF_IMAGES_UNBOUND) == 1 and asked == []
    assert srv.DIFF_IMAGES_UNBOUND not in await srv._diff_hash_refusal("a", "1", {**OPTS_INTO, "into_images": False})


# -- cdexp 04bf731d: a mail job's "PATH: None" notes stand for messages not listed, said first ----------------------

def _mail_job(monkeypatch, notes):
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": []}, {}
        if segments == ("jobs",):
            return [{"id": 1, "kind": "analysis", "status": "done", "analysis": "mail", "message": "done",
                     "result": {"rows": 1}}], {}
        return {"analysis": "mail", "total": 1, "offset": int(params["offset"]),
                "columns": [{"key": "subject", "label": "subject"}],
                "rows": [{"subject": "s", "folder": "(unused space)"}], "summary": {"notes": notes}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


@_pytest.mark.parametrize("notes, lost", [
    (["/Users/u/AppData/Local/Microsoft/Outlook/a.ost: None"] * 14, 14),
    (["/u/a.ost: None", "/u/b.pst: more than 1000 messages", "/u/a.ost: message 3 not read (x)"], 1),
    (["/u/a.ost: Nonesuch", "None", "/u/a.ost: None of the folders"], 0),  # only the exact form
    ([], 0)])
async def test_mail_notes_of_none_say_rows_were_lost(call, monkeypatch, notes, lost):
    _mail_job(monkeypatch, notes)
    out = await srv._finished({"id": "1-1", "kind": "analysis", "status": "done", "analysis": "mail",
                               "result": {"rows": 1}})
    page = await call("cdexp_job_results", job_id="1-1")
    for got in (out, page):
        assert got.get("mail_rows_lost_notes") == (lost or None)
        assert (got.get("mail_rows_lost_note") == srv.MAIL_ROWS_LOST_NOTE) is bool(lost)
    if lost:
        assert [k for k in page if k != "_untrusted"][0] == "mail_rows_lost_notes"  # first on the page

        async def unread(but=None):
            return {"unread_jobs": 1}

        monkeypatch.setattr(srv, "_unread_jobs", unread)
        status = await call("cdexp_job_status", job_id="1-1")
        assert [k for k in status if k != "_untrusted"][:2] == list(srv.MAIL_ROWS_LOST_TOP)


def test_only_mail_counts_none_notes():
    assert srv._mail_rows_lost("text-logs", {"notes": ["/x: None"]}) == {}


# -- round r1214, item 2: the packages offer says it covers the whole history ------------------------------------------

def test_the_packages_offer_says_it_covers_the_whole_history():
    why = srv.NEXT_WHY["packages"]
    assert "installs_by_hand" in why and "whole history" in why and "older than the events" in why
    assert "by hand" in srv.TRIAGE_PACKAGES


# -- round r1214, item 4: more names agents asked for, read as the kind's own -----------------------------------------

NEW_ALIASES = [("text-logs", "path", "file"), ("evtx", "message", "decoded"), ("lnk", "lnk_path", "lnk"),
               ("lnk", "target", "target_path"), ("jumplists", "target", "target_path"), ("prefetch", "pf", "file")]


@_pytest.mark.parametrize("analysis, asked, read", NEW_ALIASES)
async def test_r1214_names_are_read_as_the_kinds_own(call, monkeypatch, analysis, asked, read):
    from test_r1110 import _job
    _job(monkeypatch, [{read: "x", "other": 1}], analysis, [analysis])
    out = await call("cdexp_job_results", job_id="1-1", columns=[asked])
    assert out["columns_read_as"] == {asked: read} and out["rows"] == [{read: "x"}]


def test_r1214_aliases_name_cdexps_own_columns():
    import re
    from conftest import CDEXP_SRC
    source = __import__("conftest").cdexp_ops_text()
    lists = {"text-logs": "TEXT_LOG_COLUMNS", "evtx": "EVTX_COLUMNS", "lnk": "LINK_COLUMNS|LNK_COLUMNS",
             "jumplists": "LINK_COLUMNS", "prefetch": "PREFETCH_COLUMNS"}
    for analysis, asked, read in NEW_ALIASES:
        found = any(f'"{read}"' in m.group(1) for name in lists[analysis].split("|")
                    for m in re.finditer(rf"^{name} = (\[[^\]]*\])", source, re.M))
        assert found, (analysis, read)
        assert srv.COLUMN_ALIASES[analysis][asked] == read


# -- round r1214, item 1: a new where at offset 0 does not give the job's long notes whole again ------------------------

@_pytest.mark.parametrize("asked", [{"where": {"a": 1}}, {"distinct": "a"}, {"count_only": True},
                                    {"columns_only": True}])
def test_a_new_where_at_offset_0_names_notes_already_given(asked):
    note = "n" * srv.ONCE_MIN
    page = {"narrow_note": note}
    assert srv._job_notes_once("1-5", 0, page, asked)["narrow_note"] == note  # first sight: whole
    assert "narrow_note" in srv._job_notes_once("1-5", 0, page, asked)["notes_given_on_job"]  # again: named
    assert srv._job_notes_once("1-5", 0, page, {**asked, **{k: None for k in asked}})["narrow_note"] == note  # plain
    assert srv._job_notes_once("1-5", 0, page, {"where": None, "limit": 5})["narrow_note"] == note  # still plain


@_pytest.mark.parametrize("key", ["where_note", "offset_where_note", "past_end_note", "skipped_note",
                                  "rows_not_read_note", "burn_files_dropped_note", "read_bodies_stores_note"])
def test_notes_about_the_call_are_never_named(key):
    note = "n" * srv.ONCE_MIN
    for offset in (0, 0, 50):  # given before, a where's page and a later page alike
        assert srv._job_notes_once("1-7", offset, {key: note}, {"where": {"a": 1}})[key] == note
    assert srv._job_notes_once("1-7", 50, {"columns_note": note})["columns_note"] == note  # a job note: first sight
    assert "columns_note" in srv._job_notes_once("1-7", 50, {"columns_note": note})["notes_given_on_job"]


# -- round r1214, item 13: a clock-changes job leads with its affected windows ------------------------------------------

W1 = {"from": "2021-04-29T10:00:00.0000000Z", "until": "2021-04-29T12:00:00.0000000Z", "clock_moved_seconds": -10798,
      "change_logged": "x", "change": "System log, Kernel-General 1 (record 5)"}
W2 = {**W1, "from": "2021-04-30T01:00:00.123456789Z", "until": None, "clock_moved_seconds": 3600}


def _clock_job(monkeypatch, summary):
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": []}, {}
        if segments == ("jobs",):
            return [{"id": 1, "kind": "analysis", "status": "done", "analysis": "clock-changes", "message": "done",
                     "result": {"rows": 0}}], {}
        return {"analysis": "clock-changes", "total": 0, "offset": int(params["offset"]), "columns": [], "rows": [],
                "summary": summary}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


@_pytest.mark.parametrize("summary, windows, unlogged", [
    ({"affected_windows": [W1, W2]}, [W1, W2], None),
    ({"affected_windows": [W1, {**W2, "from": "yesterday"}, {**W2, "clock_moved_seconds": True}, "x"]}, [W1], None),
    ({"affected_windows": [], "inferred_windows": [{"explained_by": None}, {"explained_by": "S (record 2)"}]}, None, 1),
    ({"affected_windows": []}, None, None)])
async def test_clock_changes_leads_with_its_windows(call, monkeypatch, summary, windows, unlogged):
    _clock_job(monkeypatch, summary)
    out = await srv._finished({"id": "1-1", "kind": "analysis", "status": "done", "analysis": "clock-changes",
                               "result": {"rows": 0}})
    page = await call("cdexp_job_results", job_id="1-1")
    shown = [{k: w[k] for k in ("from", "until", "clock_moved_seconds")} for w in windows] if windows else None
    for got in (out, page):
        assert got.get("affected_windows") == shown and got.get("unlogged_clock_steps") == unlogged
        assert (got.get("affected_windows_note") == srv.CLOCK_WINDOWS_NOTE) is bool(windows or unlogged)
        assert "change" not in str(got.get("affected_windows"))  # cdexp's source text is not echoed
    if windows:

        async def unread(but=None):
            return {"unread_jobs": 1}

        monkeypatch.setattr(srv, "_unread_jobs", unread)
        status = await call("cdexp_job_status", job_id="1-1")
        assert [k for k in status if k != "_untrusted"][0] == "affected_windows"


def test_clock_windows_are_capped(monkeypatch):
    monkeypatch.setattr(srv, "CLOCK_WINDOWS_SHOWN", 1)
    out = srv._clock_windows("clock-changes", {"affected_windows": [W1, W2]})
    assert out["affected_windows"] == [{k: W1[k] for k in ("from", "until", "clock_moved_seconds")}]
    assert out["affected_windows_left_out"] == 1
    assert srv._clock_windows("evtx", {"affected_windows": [W1]}) == {}


# -- round r1214, items 9 and 10: a diff whose sides are reversed, or not swapped on likely_older, says so first --------

def _diff_job(monkeypatch, order, features=()):
    async def job_in(job_id):
        return "1"

    async def get(*segments, params=None):
        if segments == ("info",):
            return {"features": list(features)}, {}
        return {"analysis": "diff", "total": 0, "offset": int(params["offset"]), "columns": [], "rows": [],
                "summary": {"sides_order": order}}, {}

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv.client, "get", get)


OPTS_DIFF = {"other_disk": "b", "other_volume": "1"}


@_pytest.mark.parametrize("options, order, features, note, value", [
    (OPTS_DIFF, {"older": "B", "swapped": False}, (), "SIDES_REVERSED_NOTE", True),
    ({**OPTS_DIFF, "older_first": True}, {"older": None, "likely_older": "B", "swapped": False},
     ("diff-older-first-likely",), "SIDES_NOT_SWAPPED_NOTE", "likely"),
    ({**OPTS_DIFF, "older_first": True}, {"older": None, "likely_older": "B", "swapped": False}, (), None, None),
    (OPTS_DIFF, {"older": "A", "swapped": False}, (), None, None),  # already in order
    ({**OPTS_DIFF, "older_first": True}, {"older": "A", "swapped": True}, (), None, None),  # swapped as asked
    (OPTS_DIFF, {"older": None, "likely_older": "B", "swapped": False}, ("diff-older-first-likely",), None, None),
    ({**OPTS_DIFF, "older_first": "likely"}, {"older": "B", "swapped": False}, (), None, None),  # asked already
])
async def test_a_diff_in_the_wrong_order_says_so_first(call, monkeypatch, options, order, features, note, value):
    _diff_job(monkeypatch, order, features)
    srv._remember_run("1-1", "a", "1", "diff", options)
    page = await call("cdexp_job_results", job_id="1-1")
    out = await srv._finished({"id": "1-1", "kind": "analysis", "status": "done", "analysis": "diff",
                               "result": {"rows": 0}})
    for got in (page, out):
        if note is None:
            assert "older_first_call" not in got and "sides_reversed_note" not in got
            continue
        assert got["sides_reversed_note"] == getattr(srv, note)
        assert got["older_first_call"]["arguments"] == {"disk": "a", "volume": "1", "kind": "diff",
                                                        "options": {**options, "older_first": value}}
    if note:
        assert [k for k in page if k != "_untrusted"][0] == "sides_reversed_note"


async def test_a_diff_started_elsewhere_gets_no_rerun(call, monkeypatch):
    _diff_job(monkeypatch, {"older": "B", "swapped": False})
    assert "older_first_call" not in await call("cdexp_job_results", job_id="1-1")  # its options are not known


def test_a_mail_diff_gets_no_diff_rerun():
    import asyncio
    srv._remember_run("1-3", "a", "1", "mail-diff", OPTS_DIFF)
    assert asyncio.run(srv._diff_rerun("1-3", "mail-diff", {"sides_order": {"older": "B", "swapped": False}})) == {}


# -- round r1214, item 12: a refused wide exif or doc-meta names its wide paths and starts the rest ---------------------

@_pytest.mark.parametrize("kind, options, wide, rest", [
    ("doc-meta", {"by_content": True, "path": ["/Users", "/Users/u/Desktop", "/tmp"]}, ["/Users"],
     ["/Users/u/Desktop", "/tmp"]),
    ("doc-meta", {"by_content": True, "path": "/Users/u"}, ["/Users/u"], None),  # a user's folder alone: nothing else
    ("exif", {"path": ["/", "/DCIM"]}, ["/"], ["/DCIM"]),
])
async def test_a_wide_refusal_names_its_wide_paths(monkeypatch, kind, options, wide, rest):
    async def size(_d, _v):
        return 10 << 30

    async def waits(_d):
        return False

    monkeypatch.setattr(srv, "_volume_size", size)
    monkeypatch.setattr(srv, "_source_waits", waits)
    text = await srv._too_costly("pc", "2", kind, options)
    assert srv.WIDE_PATHS_WORDS.format(wide=json.dumps(wide)) in text
    assert text.endswith(" To run it anyway") and text.index(json.dumps(wide)) < text.rindex(" To run it anyway")
    if rest is None:
        assert "next_call" not in text
    else:
        call = json.loads(text.split("next_call: ", 1)[1].rsplit(". To run it anyway", 1)[0])
        assert call["arguments"] == {"disk": "pc", "volume": "2", "kind": kind, "options": {**options, "path": rest}}


# -- round r1214, item 7, and r1217, item 13: an offset reused under other filters is refused, naming the call from 0 --

async def test_an_offset_from_another_filters_page_is_refused(call, monkeypatch):
    from test_r1113 import _ls
    _ls(monkeypatch, [{"path": f"/d/f{i}", "kind": "file", "name": f"f{i}"} for i in range(30)])
    first = await call("cdexp_ls", disk="web", volume="2", path="/d", limit=10)
    assert first["next_offset"] == 10
    with _pytest.raises(ToolFailed) as refused:
        await call("cdexp_ls", disk="web", volume="2", path="/d", limit=10, offset=10, deleted="exclude")
    text = str(refused.value)
    assert srv.SKIPPED_ENTRIES_REFUSED.format(offset=10) in text
    assert json.loads(text.split(srv.SKIPPED_ENTRIES_REFUSED.format(offset=10), 1)[1]) == {"tool": "cdexp_ls",
        "arguments": {"disk": "web", "volume": "2", "path": "/d", "limit": 10, "offset": 0, "deleted": "exclude"}}
    await call("cdexp_ls", disk="web", volume="2", path="/d", limit=10, offset=10)  # its own filter's offset
    await call("cdexp_ls", disk="web", volume="2", path="/d", limit=5, offset=10, rows_as="table")  # shape only
    await call("cdexp_ls", disk="web", volume="2", path="/d", limit=10, offset=10, deleted="include")  # the default
    await call("cdexp_ls", disk="web", volume="2", path="/d", offset=7, deleted="exclude")  # no page gave 7
    with _pytest.raises(ToolFailed):
        await call("cdexp_ls", disk="web", volume="2", path="/e", offset=10)  # another path is another filter
    await call("cdexp_ls", disk="web", volume="3", path="/d", offset=10, deleted="exclude")  # another volume's pages
    own = await call("cdexp_ls", disk="web", volume="2", path="/d", limit=10, deleted="exclude")
    assert own["next_offset"] == 10  # this filter's own page gives 10 too
    await call("cdexp_ls", disk="web", volume="2", path="/d", limit=10, offset=10, deleted="exclude")  # now its own
