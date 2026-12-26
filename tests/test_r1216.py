"""Round r1216's server items (section 4a of scores/r1216): column names, ready follow-up calls, the small fixes and the
larger items."""

from __future__ import annotations

import pytest
from conftest import ToolFailed
from test_r1110 import _job
from test_r1203 import LNK_ALL, START
from test_round22 import NEW, _runs

import clouddiskexplorer_mcp.server as srv


# -- item 1: column names ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("analysis, asked, read", [
    ("launched", "user", "users"), ("clock-changes", "time", "logged"), ("clock-changes", "account", "user")])
async def test_names_asked_of_launched_and_clock_changes_are_read_as_theirs(call, monkeypatch, analysis, asked, read):
    _job(monkeypatch, [{read: "x", "other": 1}], analysis, [analysis])
    out = await call("cdexp_job_results", job_id="1-1", columns=[asked])
    assert out["columns_read_as"] == {asked: read} and out["rows"] == [{read: "x"}]


async def test_launched_run_count_names_each_sources_count(call, monkeypatch):
    _job(monkeypatch, [{"program": "a.exe", "prefetch_runs": 3, "userassist_runs": 1}], "launched", ["launched"])
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_job_results", job_id="1-1", where={"run_count": {"gte": 1}})
    assert "prefetch_runs (Prefetch's run count) or userassist_runs" in str(refused.value)
    out = await call("cdexp_job_results", job_id="1-1", columns=["program", "run_count"])
    assert out["columns_unknown"] == ["run_count"] and "userassist_runs (UserAssist's)" in out["columns_unknown_note"]


async def test_a_launched_page_leaving_sources_out_names_it(call, monkeypatch):
    _job(monkeypatch, [{"program": "a.exe", "sources": ["prefetch", "bam"]}], "launched", ["launched"])
    out = await call("cdexp_job_results", job_id="1-1", columns=["program"])
    assert "sources" in str(out.get("substance_left_out"))
    out = await call("cdexp_job_results", job_id="1-1", columns=["program", "sources"])
    assert "substance_left_out" not in out


# -- item 7: orphaned shortcuts keep the lnk all offer ----------------------------------------------------------------

async def test_orphaned_shortcuts_are_their_own_kind_and_keep_the_offer(monkeypatch):
    async def listing(_d, _v):
        return [START, "/$OrphanFiles/z.lnk"]

    monkeypatch.setattr(srv, "_lnk_listing", listing)
    monkeypatch.setattr(srv, "_lnk_wide_default", [])
    assert srv._lnk_kinds(["/$OrphanFiles/z.lnk"]) == {"orphaned shortcuts": 1}
    assert "orphaned shortcuts" not in srv.LNK_ROUTINE_KINDS
    assert await srv._not_worth_offering(LNK_ALL) is False


# -- item 9: the prefetch refusal names launched ----------------------------------------------------------------------

@pytest.mark.parametrize("declared", [True, False])
async def test_the_prefetch_refusal_names_launched_where_declared(call, monkeypatch, declared):
    started = _runs(monkeypatch, 64 << 30, [*NEW, *(["launched"] if declared else [])], 300)
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="prefetch")
    text = str(refused.value)
    assert not started and (srv.PREFETCH_LAUNCHED in text) is declared
    if declared:  # first: before the estimate and its list pointer
        assert text.index(srv.PREFETCH_LAUNCHED) < text.index("The Prefetch folder holds")


# -- item 10: "cdexp carve" gets notes_here --------------------------------------------------------------------------

def test_cdexp_carve_in_a_note_gets_the_search_and_range_tools():
    words = srv._cli_words({"notes": ["the rest can be found with `cdexp carve` (PhotoRec) by contents"]})
    assert any(w.startswith('"cdexp carve"') and "cdexp_search_bytes" in w for w in words)
    assert not any(w.startswith('"cdexp carve"') for w in srv._cli_words({"notes": ["17 files carved"]}))


# -- item 3: the journal run again without under, as one ready call ----------------------------------------------------

async def test_a_journal_under_a_folder_gives_the_call_without_under(call, monkeypatch):
    from test_r1113 import _done
    from test_round28 import _generation
    options = {"lifecycles": True, "under": "/Users/john/Desktop", "keep_unresolved": True, "name": "*.docx"}
    _job(monkeypatch, [{"file": "1-1", "names": "[]"}], "journal", ["journal"])
    _generation(monkeypatch)
    monkeypatch.setattr(srv, "_runs", {})  # this test's run only, never left for later tests
    monkeypatch.setattr(srv, "_job_options", {})
    srv._remember_run("1-1", "pc", "2", "journal", options)
    srv._remember_options("1-1", options)
    want = {"tool": "cdexp_run_analysis", "arguments": {
        "disk": "pc", "volume": "2", "kind": "journal", "options": {"lifecycles": True, "name": "*.docx"}}}
    assert (await srv._finished(_done("journal")))["without_under_call"] == want
    assert (await call("cdexp_job_results", job_id="1-1"))["without_under_call"] == want


def test_no_call_where_this_server_does_not_know_the_run(monkeypatch):
    monkeypatch.setattr(srv, "_job_options", {"1-1": {"lifecycles": True, "under": "/Users"}})
    monkeypatch.setattr(srv, "_runs", {})
    assert srv._journal_under("journal", "1-1") == {"under_note": srv.JOURNAL_UNDER_NOTE}


# -- item 4: a few inodes' earlier files filling ext-deleted's first page ---------------------------------------------

def _earlier(inode, n):
    return [{"inode": inode, "earlier_file": "an earlier file of inode", "likely_name": None} for _ in range(n)]


@pytest.mark.parametrize("rows, options, features, offered", [
    (_earlier(7, 6) + _earlier(8, 3) + [{"inode": 9, "likely_name": "/a"}], {}, True, True),
    (_earlier(7, 6) + _earlier(8, 3) + [{"inode": 9, "likely_name": "/a"}], {"hash": True}, True, True),
    (_earlier(7, 6) + _earlier(8, 3) + [{"inode": 9}], {"earlier_files": False}, True, False),  # already left out
    (_earlier(7, 6) + _earlier(8, 3) + [{"inode": 9}], {}, False, False),  # not declared
    (_earlier(7, 3) + [{"inode": i} for i in range(3)], {}, True, False),  # half, not most
    ([r for i in range(6) for r in _earlier(i, 2)] + [{"inode": 99}], {}, True, False),  # six inodes: not a few
])
async def test_a_page_mostly_of_a_few_inodes_earlier_files_offers_earlier_files_false(
        call, monkeypatch, rows, options, features, offered):
    _job(monkeypatch, rows, "ext-deleted", ["ext-deleted", *(["ext-deleted-exclude"] if features else [])])
    monkeypatch.setattr(srv, "_runs", {})  # this test's run only
    srv._remember_run("1-1", "srv", "1", "ext-deleted", options)
    out = await call("cdexp_job_results", job_id="1-1")
    assert ("earlier_files_call" in out) is offered
    if offered:
        assert out["earlier_files_call"]["arguments"] == {"disk": "srv", "volume": "1", "kind": "ext-deleted",
                                                          "options": {**options, "earlier_files": False}}
        assert out["earlier_files_note"].startswith("9 of the 10 row(s) shown are inodes' earlier files, of 2 inode")
        assert "earlier_files_call" not in await call("cdexp_job_results", job_id="1-1", offset=1)
        assert "earlier_files_call" not in await call("cdexp_job_results", job_id="1-1",
                                                      where={"inode": {"eq": 7}})


async def test_no_earlier_files_call_for_a_job_started_elsewhere(call, monkeypatch):
    _job(monkeypatch, _earlier(7, 9), "ext-deleted", ["ext-deleted", "ext-deleted-exclude"])
    monkeypatch.setattr(srv, "_runs", {})
    assert "earlier_files_call" not in await call("cdexp_job_results", job_id="1-1")


# -- item 12: a cut subkey's values get a ready call by its place ----------------------------------------------------

def _hive(monkeypatch, subkeys, big):
    import json
    from test_adopt1109 import _features

    async def get(*segments, params=None):
        key = "\\".join(json.loads(params["segments"])) if "segments" in params else params.get("key", "")
        if key == "Uninstall":
            return {"path": key, "written": None, "values": [],
                    "subkeys": [{"name": n, "written": None} for n in subkeys]}, {}
        many = 4000 if key.endswith(big) else 2
        return {"path": key, "written": None, "subkeys": [],
                "values": [{"name": f"v{i}", "type": "REG_SZ", "data": "x" * 40} for i in range(many)]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    _features(monkeypatch, ["registry", "registry-segments"])


async def test_a_cut_subkey_gets_a_read_call_by_its_place(call, monkeypatch):
    _hive(monkeypatch, ["A", "Big", "C"], "Big")
    out = await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="Uninstall", subkey_values=True,
                     value_names=None)
    a, big, c = out["subkeys"]
    assert "read_call" not in a and "read_call" not in c
    assert big["values_note"] == srv.REG_SUBKEY_NOTES["cut"]
    assert big["read_call"] == {"tool": "cdexp_registry", "arguments": {
        "disk": "pc", "volume": "1", "hive": "/h", "key": "Uninstall", "subkey_values": True, "subkey_offset": 1,
        "limit": 1}}
    assert "Big" not in str(big["read_call"])  # the place, never the evidence's name
    alone = await call("cdexp_registry", **big["read_call"]["arguments"])
    only, = alone["subkeys"]
    assert len(only["values"]) > 3 * len(big["values"])  # alone it has the subkeys' whole room
    assert "read_call" not in only and srv._size(alone) <= srv.PAGE_BUDGET


# -- cdexp 213ae35e: a continuation's time is null, time_from "none of its own" ----------------------------------------

async def test_cdexps_new_continuation_form_is_counted(call, monkeypatch):
    from test_round28 import _generation
    rows = [{"time": None, "time_after": "2015-01-01T09:41:58Z", "time_from": "none of its own", "kind": "line",
             "line": "x"}]
    _job(monkeypatch, rows, "text-logs", ["text-logs"])
    _generation(monkeypatch)
    assert (await call("cdexp_job_results", job_id="1-1", columns=["line"]))["continued_left_out"] == 1
    page = await call("cdexp_job_results", job_id="1-1", columns=["time"])
    assert page["columns_added"] == ["time_from", "time_after"]  # a job without time_before: the two it has


async def test_a_continuations_time_brings_time_before_too(call, monkeypatch):
    # cdexp fd2d0e39 (r1221 Linux r2 item 3): the interval's end, the line after's time
    from test_round28 import _generation
    rows = [{"time": None, "time_after": "2015-01-01T09:41:58Z", "time_before": "2015-01-01T11:17:48Z",
             "time_from": "none of its own", "kind": "line", "line": "x"}]
    _job(monkeypatch, rows, "text-logs", ["text-logs"])
    _generation(monkeypatch)
    page = await call("cdexp_job_results", job_id="1-1", columns=["time"])
    assert page["columns_added"] == ["time_from", "time_after", "time_before"]
    assert page["rows"][0]["time_before"] == "2015-01-01T11:17:48Z"


# -- item 2: max_cell_chars per column ------------------------------------------------------------------------------

async def test_max_cell_chars_takes_a_columns_own(call, monkeypatch):
    rows = [{"url": "https://example.org/" + "a" * 300, "search_terms": "w " * 150, "title": "t" * 300}]
    _job(monkeypatch, rows, "browser-history", ["browser-history"])
    out = await call("cdexp_job_results", job_id="1-1", max_cell_chars={"url": 40})
    row, = out["rows"]
    assert row["url"].endswith(srv.CELL_CUT_MARK) and len(row["url"]) == 40 + len(srv.CELL_CUT_MARK)
    assert row["search_terms"] == rows[0]["search_terms"] and row["title"] == rows[0]["title"]  # not named: whole
    assert out["cells_cut"] == 1 and out["max_cell_chars"] == {"url": 40}
    row, = (await call("cdexp_job_results", job_id="1-1", max_cell_chars={"url": 40, "*": 100}))["rows"]
    assert len(row["title"]) == 100 + len(srv.CELL_CUT_MARK) and len(row["url"]) == 40 + len(srv.CELL_CUT_MARK)
    row, = (await call("cdexp_job_results", job_id="1-1", max_cell_chars=50))["rows"]  # a number, as before
    assert all(len(row[k]) == 50 + len(srv.CELL_CUT_MARK) for k in ("url", "title", "search_terms"))


@pytest.mark.parametrize("given", [{}, {f"c{i}": 20 for i in range(65)}, {"url": 3}])
async def test_a_columns_object_is_checked(call, monkeypatch, given):
    _job(monkeypatch, [{"url": "x"}], "browser-history", ["browser-history"])
    with pytest.raises(ToolFailed):
        await call("cdexp_job_results", job_id="1-1", max_cell_chars=given)


def test_name_times_is_cut_as_names_is():
    import json
    names = json.dumps([f"/n{i}" * 40 for i in range(400)])
    times = json.dumps([f"2020-01-01T00:00:{i % 60:02d}Z" for i in range(400)])
    row, = srv._cut_cells([{"names": names, "name_times": times}], {"names": 100})[0]
    assert len(json.loads(row["names"])) == len(json.loads(row["name_times"]))
    row, = srv._cut_cells([{"names": names, "name_times": times}], {"name_times": 100})[0]
    assert row == {"names": names, "name_times": times}  # names not named: neither is cut


# -- item 5: no adapter address on XP: ready searches of settings files ----------------------------------------------

async def test_network_without_an_address_gives_ready_settings_searches(call, monkeypatch):
    import re
    from test_round21 import CASES
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "network":
            return await real(*segments, params=params)
        return {"volume": "0", "found": [{"location": "system", "adapters": [{"name": "a", "addresses": []}]}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_network", disk="ntfs", volume="0")
    calls = out["search_calls"]
    assert [c["arguments"]["name"] for c in calls] == ["*.ini", "*.cfg"]
    for c in calls:
        args = c["arguments"]
        assert c["tool"] == "cdexp_search_files" and args["regex"] is True and args["under"] == "/Program Files"
        assert args["disk"] == "ntfs" and args["volume"] == "0"
        assert not CASES.search(str(c)) and not CASES.search(out["search_calls_note"])
    found = re.compile(srv.IPV4_PATTERN.encode())
    assert found.search(b"Server=192.168.1.111\r\n") and not found.search(b"version 1.2.3 build")
    assert not srv._regex_risky(srv.IPV4_PATTERN)


async def test_no_settings_searches_where_an_adapter_has_an_address(call, monkeypatch):
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "network":
            return await real(*segments, params=params)
        return {"volume": "0", "found": [{"location": "system", "adapters": [{"name": "a",
                                                                             "addresses": ["10.0.0.5"]}]}]}, {}

    monkeypatch.setattr(srv.client, "get", get)
    assert "search_calls" not in await call("cdexp_network", disk="ntfs", volume="0")


# -- item 6: a mail job's long message is cut on its status ------------------------------------------------------------

async def test_a_long_mail_message_is_cut_at_a_notes_end(monkeypatch):
    from test_round25 import _done
    # Each note differs (round r1221 folds notes said of several stores before cutting), and none is a single store's
    # (round r1223 leaves those off the status before cutting).
    stores = "; ".join(f"folder {i} of the stores: {i} message(s) deleted or moved from it" for i in range(200))
    message = "2035 row(s). not read here: none; 27 mail store(s), 2035 message(s); " + stores
    _job(monkeypatch, [{"subject": "s"}], "mail", ["mail"])
    out = await srv._finished({**_done("mail"), "message": message})
    assert out["message"].endswith(srv.CELL_CUT_MARK) and out["message_cut"] == len(message)
    kept = out["message"][:-len(srv.CELL_CUT_MARK)]
    assert len(kept) <= srv.MAIL_MESSAGE_KEEP and message.startswith(kept) and message[len(kept):].startswith("; ")
    assert "cdexp_job_results at offset 0" in out["message_cut_note"]
    short = await srv._finished({**_done("mail"), "message": "3 row(s). 1 mail store(s)"})
    assert short["message"] == "3 row(s). 1 mail store(s)" and "message_cut" not in short


async def test_another_kinds_long_message_is_kept(monkeypatch):
    from test_round25 import _done
    _job(monkeypatch, [{"x": 1}], "evtx", ["evtx"])
    out = await srv._finished({**_done("evtx"), "message": "a; " * 2000})
    assert out["message"] == "a; " * 2000 and "message_cut" not in out


# -- item 11: an unpaired USB volume points at the shortcut rows cdexp paired with a USB volume -------------------------

def _usb(monkeypatch, volumes, runs):
    real = srv.client.get

    async def get(*segments, params=None):
        if segments[-1] != "usb":
            return await real(*segments, params=params)
        return {"volume": "1", "found": [{"location": "system", "devices": [], "volume_names": volumes}]}, {}

    async def known():
        return runs

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_runs_known", known)


async def test_an_unpaired_volume_points_at_done_shortcut_jobs(call, monkeypatch):
    _usb(monkeypatch, [{"label": "STICK", "volume_serial": "1A2B3C4D", "unpaired": "no device with that label"},
                       {"label": "OTHER", "volume_serial": "99", "device_serial": "X"}],
         [("1-1", "ntfs", "0", "lnk", {}, "done"), ("1-2", "ntfs", "0", "jumplists", None, "done"),
          ("1-3", "ntfs", "0", "lnk", {}, "running"), ("1-4", "ntfs", "1", "lnk", {}, "done"),
          ("1-5", "ntfs", "0", "evtx", {}, "done")])
    out = await call("cdexp_usb", disk="ntfs", volume="0")
    assert out["unpaired_volumes"] == 1 and out["unpaired_note"].endswith(srv.UNPAIRED_READ)
    assert [(r["arguments"]["job_id"], r["arguments"]["columns"][0]) for r in out["read_with"]] == [
        ("1-1", "lnk"), ("1-2", "jumplist")]
    for r in out["read_with"]:
        assert r["arguments"]["where"] == {"usb_volume": {"exists": True}}
        assert "1A2B3C4D" not in str(r) and "STICK" not in str(r)  # no evidence in a call


async def test_with_no_shortcut_job_the_note_says_to_run_one(call, monkeypatch):
    _usb(monkeypatch, [{"label": "STICK", "volume_serial": "1", "unpaired": "x"}], [])
    out = await call("cdexp_usb", disk="ntfs", volume="0")
    assert out["unpaired_note"].endswith(srv.UNPAIRED_RUN) and "read_with" not in out


async def test_every_volume_paired_gives_nothing(call, monkeypatch):
    _usb(monkeypatch, [{"label": "S", "volume_serial": "1", "device_serial": "X"}], [("1-1", "ntfs", "0", "lnk", {}, "done")])
    out = await call("cdexp_usb", disk="ntfs", volume="0")
    assert "unpaired_volumes" not in out and "read_with" not in out


async def test_a_cut_subkeys_call_counts_from_the_pages_own_offset(call, monkeypatch):
    _hive(monkeypatch, ["A", "B", "Big", "C"], "Big")
    out = await call("cdexp_registry", disk="pc", volume="1", hive="/h", key="Uninstall", subkey_values=True,
                     subkey_offset=1)
    b, big, c = out["subkeys"]
    assert big["read_call"]["arguments"]["subkey_offset"] == 2  # its place in the key, not on the page


# -- item 14 (part): a Linux finding offers persistence and packages ---------------------------------------------------

async def test_a_linux_finding_offers_persistence_and_packages(call, monkeypatch):
    from test_backlog_macos_offers import _cdexp, _offered

    async def check(_d, _v, need):
        return True if need == "linux-packages" else None

    linux = {"system": "linux", "release": "Ubuntu 14.04", "hostname": "h"}
    _cdexp(monkeypatch, [linux], ["persistence", "packages"])
    monkeypatch.setattr(srv, "_volume_check", check)
    out = await call("cdexp_system", disk="d", volume="1")
    assert _offered(out) == ["persistence", "packages"]
    why = next(c["why"] for c in out["next_calls"] if c["arguments"]["kind"] == "persistence")
    assert "Linux installation" in why and "setuid" in why
    for why in srv.LINUX_SYSTEM_WHYS:
        assert why in srv.NEXT_WHY and why in srv.WHY_ORDER


@pytest.mark.parametrize("found", [[{"product": "Windows 10 Pro", "programs": []}],
                                   [{"system": "linux", "error": "no /etc"}],
                                   [{"product": "Windows 10 Pro", "programs": []},
                                    {"system": "linux", "error": "no /etc"}]])
async def test_no_linux_offer_without_a_readable_linux_finding(call, monkeypatch, found):
    from test_backlog_macos_offers import _cdexp, _offered
    _cdexp(monkeypatch, found, ["persistence", "packages"])
    assert not {"persistence", "packages"} & set(_offered(await call("cdexp_system", disk="d", volume="1")))


# -- recycle-bin items on the volume, not hashed, offer contents_info (cdexp b0d80289's note; owner's pick) -----------

@pytest.mark.parametrize("rows, features, why", [
    ([{"contents_kind": "file"}, {"contents_kind": "file"}], ["recycle-bin", "recycle-bin-contents-info"],
     "recycle-bin-hashes"),
    ([{"contents_kind": "file"}], ["recycle-bin"], None),  # an older cdexp: no contents_info
    ([{"contents_kind": "file", "contents_sha256": "a" * 64, "contents_type": "PDF"}],
     ["recycle-bin", "recycle-bin-contents-info"], None),  # hashed
    ([{"contents_kind": "folder"}, {"contents_kind": "not on the volume"}],
     ["recycle-bin", "recycle-bin-contents-info"], None),  # nothing on the volume to hash
])
async def test_items_on_the_volume_not_hashed_offer_contents_info(monkeypatch, rows, features, why):
    from test_round25 import _done
    from test_round26 import _job as _job26
    _job26(monkeypatch, rows, "recycle-bin", features)
    from test_round28 import _generation
    _generation(monkeypatch)
    monkeypatch.setattr(srv, "_offers", {})
    out = await srv._finished(_done("recycle-bin"))
    # Round r1217, item 13: kept for cdexp_flagged's offered_not_run only, never on the page.
    assert not [c for c in out.get("next_calls", []) if c["arguments"].get("kind") == "recycle-bin"]
    kept = [o for o in srv._offers.values() if o.get("kind") == "recycle-bin"]
    assert bool(kept) is (why is not None)
    if why:
        assert kept[0]["options"] == {"contents_info": True}
        assert kept[0]["why"].startswith(f"{len(rows)} of this job's items have their contents on the volume")
        assert "does not mean the contents could not be read" in kept[0]["why"]


def test_only_cdexps_exact_word_counts_as_on_the_volume():
    shadow = {"contents_kind": "not on the volume; in shadow copy 1@vss1:/$Recycle.Bin/S-1/$R1.doc (a file)"}
    assert srv._unhashed_items([shadow, {"contents_kind": "File"}, {"contents_kind": "file"}]) == 1


# -- item 14 (part): an empty deleted "only" find on ext offers the ext-deleted run ----------------------------------

async def test_an_empty_deleted_find_on_ext_offers_ext_deleted(call, indexed_ntfs, monkeypatch):
    async def fs(_d, _v):
        return "ext"

    monkeypatch.setattr(srv, "_fs_type", fs)
    monkeypatch.setattr(srv, "_runs", {})
    none = await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such-name*", deleted="only")
    assert none["ext_deleted_call"] == {"tool": "cdexp_run_analysis", "why": srv.EXT_FIND_RUN_WHY, "arguments": {
        "disk": indexed_ntfs, "volume": "0", "kind": "ext-deleted", "options": {}}}
    srv._remember_run("9-9", indexed_ntfs, "0", "ext-deleted", {})  # one ran here: its rows are the place to look
    assert "ext_deleted_call" not in await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such-name*",
                                                deleted="only")


async def test_no_ext_deleted_call_on_another_file_system(call, indexed_ntfs, monkeypatch):
    async def fs(_d, _v):
        return "xfs"

    monkeypatch.setattr(srv, "_fs_type", fs)
    monkeypatch.setattr(srv, "_runs", {})
    assert "ext_deleted_call" not in await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such*",
                                                deleted="only")


async def test_no_ext_deleted_call_where_cdexp_lacks_the_kind(call, indexed_ntfs, monkeypatch):
    async def fs(_d, _v):
        return "ext"

    real = srv._features

    async def features():
        return [f for f in await real() or [] if f != "ext-deleted"]

    monkeypatch.setattr(srv, "_fs_type", fs)
    monkeypatch.setattr(srv, "_features", features)
    monkeypatch.setattr(srv, "_runs", {})
    assert "ext_deleted_call" not in await call("cdexp_find", disk=indexed_ntfs, volume="0", pattern="no-such*",
                                                deleted="only")


# -- cdexp f144a2aa: browser-history visits_once; a page leaving same_as out says so ---------------------------------

async def test_visits_once_is_sent_where_declared_and_refused_without(call, monkeypatch):
    started = _runs(monkeypatch, 1 << 30, [*NEW, "browser-history", "browser-visits-once"])
    await call("cdexp_run_analysis", disk="meta", volume="0", kind="browser-history", options={"visits_once": True})
    assert started == [{"visits_once": True}]
    _runs(monkeypatch, 1 << 30, [*NEW, "browser-history"])
    with pytest.raises(ToolFailed, match="browser-visits-once"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="browser-history", options={"visits_once": True})
    with pytest.raises(ToolFailed, match="visits_once: true or false"):
        await call("cdexp_run_analysis", disk="meta", volume="0", kind="browser-history", options={"visits_once": "yes"})
    assert "visits_once" in srv.NOT_NARROWING and "visits_once" in srv.COVERING_EXTRAS


async def test_a_page_leaving_same_as_out_names_it(call, monkeypatch):
    rows = [{"url": "http://a", "time": "t", "same_as": "/W/index.dat (History)"}, {"url": "http://a", "time": "t"}]
    _job(monkeypatch, rows, "browser-history", ["browser-history"])
    out = await call("cdexp_job_results", job_id="1-1", columns=["url", "time"])
    assert "same_as" in str(out.get("substance_left_out"))
    assert "substance_left_out" not in await call("cdexp_job_results", job_id="1-1", columns=["url", "same_as"])


# -- r1216 (W10 r1): fields without deleted still mark a deleted entry -------------------------------------------------

def test_a_deleted_entry_says_so_whatever_fields_are_asked():
    live = {"path": "/a/Q.ini", "deleted": False, "size": 9, "mtime": "2021-04-30T00:28:41Z"}
    gone = {"path": "/a/Q.ini", "deleted": True, "size": 9, "mtime": "2021-04-30T00:25:55Z"}
    assert srv._shape(gone, False, ["size", "mtime"]) == {"path": "/a/Q.ini", "deleted": True, "size": 9,
                                                          "mtime": "2021-04-30T00:25:55Z"}
    assert "deleted" not in srv._shape(live, False, ["size", "mtime"])
    assert srv._shape(live, False, ["deleted"])["deleted"] is False  # asked for: as before


# -- item 14 (part): an inner image's volumes with a file system get their index build as ready calls ----------------

async def test_open_inner_gives_each_volume_with_a_file_system_its_index_call(call, monkeypatch):
    from test_round26 import _features

    async def post(*segments, body=None):
        return {"name": "inner-1", "volumes": [{"label": "0", "fs_type": "ntfs"}, {"label": "1", "fs_type": None},
                                               {"label": "2", "fs_type": "fat"}]}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["open-inner"])
    out = await call("cdexp_open_inner", disk="case", volume="0", path="/evidence/stick.zip")
    assert out["index_calls"] == [{"tool": "cdexp_index_volume", "arguments": {"disk": "inner-1", "volume": "0"}},
                                  {"tool": "cdexp_index_volume", "arguments": {"disk": "inner-1", "volume": "2"}}]
    assert out["index_calls_note"] == srv.INNER_INDEX_NOTE


async def test_no_index_calls_where_no_volume_has_a_file_system(call, monkeypatch):
    from test_round26 import _features

    async def post(*segments, body=None):
        return {"name": "inner-1", "volumes": [{"label": "0", "fs_type": None}]}

    monkeypatch.setattr(srv.client, "post", post)
    _features(monkeypatch, ["open-inner"])
    out = await call("cdexp_open_inner", disk="case", volume="0", path="/evidence/blob.bin")
    assert "index_calls" not in out and "warning" in out


# -- cdexp 626b3975: clock-changes' summary.verdicts come first ----------------------------------------------------

def test_clock_verdicts_lead_scrubbed_and_cut(monkeypatch):
    monkeypatch.setattr(srv, "_scrub_all", lambda v: v.replace("SECRET", "[hidden]"))
    verdicts = ["times between 2019-01-01T00:00:00Z and 2019-01-02T00:00:00Z were written on a clock 18002 s fast",
                "x SECRET " + "y" * 900, 7, "  "]
    out = srv._clock_windows("clock-changes", {"verdicts": verdicts})
    assert out["clock_verdicts"][0] == verdicts[0] and out["clock_verdicts"][1].startswith("x [hidden] ")
    assert len(out["clock_verdicts"]) == 2 and len(out["clock_verdicts"][1]) == srv.CLOCK_VERDICT_CHARS
    assert out["affected_windows_note"] == srv.CLOCK_WINDOWS_NOTE and "clock_verdicts" in srv.CLOCK_WINDOWS_NOTE
    assert list(out)[0] == "clock_verdicts" and srv.CLOCK_WINDOWS_TOP[:8] == (
        "checked_times", "checked_times_note", "guest_clock", "guest_clock_note", "clock_stretches",
        "clock_stretches_left_out", "clock_stretches_note", "clock_verdicts")  # the times asked about (check_times) first
    many = srv._clock_windows("clock-changes", {"verdicts": [f"v{i}" for i in range(25)]})
    assert len(many["clock_verdicts"]) == srv.CLOCK_VERDICTS_SHOWN and many["clock_verdicts_left_out"] == 5
    assert srv._clock_windows("clock-changes", {"verdicts": "not a list"}) == {}


# -- item 14 (part): a range test that matched nothing says the least and most its column holds ----------------------

async def test_a_missed_range_names_the_least_and_most_seen(call, monkeypatch):
    rows = [{"unit": "z", "modified": 3, "size": "big"},  # first cells that order against neither bound
            {"unit": "a", "modified": "2015-08-24T01:00:00Z", "size": 5},
            {"unit": "b", "modified": "2014-01-01T00:00:00Z", "size": 9},
            {"unit": "c", "modified": None, "size": True}, {"unit": "d", "modified": 7, "size": 2}]
    _job(monkeypatch, rows, "persistence", ["persistence"])
    out = await call("cdexp_job_results", job_id="1-1", where={"modified": {"gte": "2019-01-01"}, "size": {"lt": 1}})
    assert out["matched"] == 0
    seen = out["where_range_seen"]
    assert seen["modified"] == {"least": "2014-01-01T00:00:00Z", "most": "2015-08-24T01:00:00Z"}  # text with text
    assert seen["size"] == {"least": 2, "most": 9}  # numbers with a number; a boolean left out
    assert out["where_range_seen_note"] == srv.WHERE_RANGE_SEEN_NOTE and "_untrusted" in seen
    hit = await call("cdexp_job_results", job_id="1-1", where={"modified": {"gte": "2015"}})
    assert hit["matched"] == 1 and "where_range_seen" not in hit


async def test_no_range_seen_without_a_range_test(call, monkeypatch):
    _job(monkeypatch, [{"unit": "a"}], "persistence", ["persistence"])
    out = await call("cdexp_job_results", job_id="1-1", where={"unit": {"eq": "zzz"}})
    assert out["matched"] == 0 and "where_range_seen" not in out


# -- item 14 (part): fat-orphans beside udf-history gives the match_hashes call ----------------------------------------

@pytest.mark.parametrize("runs, offered", [
    ([("1-2", "pc", "3", "udf-history", {}, "done")], "1-2"),
    ([("1-2", "pc", "3", "udf-history", {}, "running")], None),  # not finished
    ([("1-2", "pc", "3", "udf-history", None, "done")], None),  # started elsewhere: not this server's
    ([("1-2", "pc", "3", "evtx", {}, "done")], None),
])
async def test_fat_orphans_beside_udf_history_offers_match_hashes(monkeypatch, runs, offered):
    from test_round25 import _done
    from test_round26 import _job as _job26

    async def known():
        return runs

    _job26(monkeypatch, [{"path": "/a.doc", "sha256": "a" * 64}], "fat-orphans", ["fat-orphans"])
    monkeypatch.setattr(srv, "_runs", {r[0]: (r[1], r[2], r[3], r[4] or {}) for r in runs})
    monkeypatch.setattr(srv, "_runs_known", known)
    out = await srv._finished(_done("fat-orphans"))
    if offered:
        assert out["match_hashes_call"] == {"tool": "cdexp_match_hashes", "arguments": {"job_ids": ["1-1", offered]}}
        assert out["match_hashes_note"] == srv.MATCH_TIME_NOTE
    else:
        assert "match_hashes_call" not in out


async def test_no_request_without_the_other_kind_in_memory(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job as _job26

    asked = []

    async def known():
        asked.append(1)
        return []

    _job26(monkeypatch, [{"path": "/a.doc"}], "udf-history", ["udf-history"])
    monkeypatch.setattr(srv, "_runs", {})
    monkeypatch.setattr(srv, "_runs_known", known)
    assert "match_hashes_call" not in await srv._finished(_done("udf-history"))
    assert not asked  # no job list read with no such run in memory


async def test_only_the_other_kind_is_paired(monkeypatch):
    from test_round25 import _done
    from test_round26 import _job as _job26

    async def known():
        return [("1-3", "pc", "3", "evtx", {}, "done")]

    _job26(monkeypatch, [{"path": "/a.doc"}], "fat-orphans", ["fat-orphans"])
    monkeypatch.setattr(srv, "_runs", {"1-2": ("pc", "3", "udf-history", {})})  # one in memory, gone from the list
    monkeypatch.setattr(srv, "_runs_known", known)
    assert "match_hashes_call" not in await srv._finished(_done("fat-orphans"))


# -- r1216 (HC r2, r3): a Windows zone's name reads as standard time whatever the season ------------------------------

@pytest.mark.parametrize("finding, noted", [
    ({"source": "Windows registry", "location": "system", "name": "Central Standard Time", "standard_offset": -360,
      "daylight_offset": -300, "active_offset": -300}, True),
    ({"source": "Windows registry", "location": "system", "name": "UTC", "standard_offset": 0,
      "daylight_offset": 0}, False),  # no daylight saving: one offset
    ({"source": "Linux", "location": "system", "name": "America/Chicago", "standard_offset": -360,
      "daylight_offset": -300}, False),  # a tz database name says nothing of the season
])
async def test_a_windows_zone_with_two_offsets_says_how_its_name_reads(call, monkeypatch, finding, noted):
    import json
    from test_round26 import Volume, _features
    _features(monkeypatch, ["timezone"])

    async def get(*segments, params=None):
        if segments[-1] == "timezone":
            return {"found": [json.loads(json.dumps(finding))]}, {}
        return Volume().answer(segments, params)

    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_timezone", disk="pc", volume="2")
    assert (out.get("zone_name_note") == srv.WINDOWS_ZONE_NAME_NOTE) is noted
    assert "Central" not in srv.WINDOWS_ZONE_NAME_NOTE  # fixed words, no zone named
