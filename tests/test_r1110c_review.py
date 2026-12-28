"""Review of 30f9016 (the round r1110c change): a hashed diff's excludes sized as cdexp matches them (the pattern as
given, no folder's contents, roots), its gate while the source waits out an outage, disk_info reading no bytes then,
the prefetch pace from a job that waited, and the lnk all offer beside the default run that raised it."""
from __future__ import annotations

import pytest
from test_r1110b import GIB, _diff_place
from test_r1110c import LNK_ROWS, OPTIONS, VM, _disk, _found
from test_round26 import _job, _kinds
from test_round28 import _generation

import clouddiskexplorer_mcp.server as srv


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_cost_tokens", "_search_pace",
                 "_job_options", "_flag_checked", "_results_read", "_row_counts_cache", "_prefetch_pace"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)


# -- D1, D2: the excludes as cdexp's find_filter matches them ------------------------------------------------------------

@pytest.mark.parametrize("pattern", [
    "/VMs",          # a folder: cdexp's fullmatch leaves out the folder entry only, never what it holds
    "VM.vmdk",       # no leading /: cdexp's paths start with one, so this matches nothing there
    " /VM.vmdk",     # a space is part of cdexp's pattern
    "/VM.vmdk/",     # a trailing / matches no path
    "/V[M].vmdk",    # [ is literal in cdexp's pattern, not a class
])
async def test_an_exclude_cdexp_would_not_match_takes_nothing_off(monkeypatch, pattern):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    rows = [{"path": "/VMs/VM.vmdk", "kind": "file", "size": 8 * GIB}] if pattern == "/VMs" else [VM]
    _found(monkeypatch, rows)
    assert await srv._too_costly("a", "1", "diff", {**OPTIONS, "exclude": [pattern]})


@pytest.mark.parametrize("pattern", ["/VMs*", "/vm.VMDK", "/V?.vmdk", "*.vmdk", "/V[M].vmdk"])
async def test_an_exclude_cdexp_matches_takes_the_file_off(monkeypatch, pattern):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    path = "/VMs/VM.vmdk" if pattern == "/VMs*" else "/V[M].vmdk" if "[" in pattern else "/VM.vmdk"
    _found(monkeypatch, [{"path": path, "kind": "file", "size": 8 * GIB}])
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "exclude": [pattern]})
    assert f"come to {2 * GIB} and {2 * GIB} bytes" in refused  # of the volumes' sizes, which start nothing by themselves


def test_the_exclude_test_is_cdexps():
    assert srv._exclude_test("/A*")("/a/b/c") and not srv._exclude_test("/A")("/a/b")
    assert srv._exclude_test("/ß")("/ß") and not srv._exclude_test("/ß")("/ss")  # IGNORECASE, not casefold


# -- D3: a side compared from a root matches excludes on paths relative to it -------------------------------------------

async def test_a_side_with_a_root_takes_nothing_off(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    asked = _found(monkeypatch, [{"path": "/backup/VM.vmdk", "kind": "file", "size": 8 * GIB}])
    options = {**OPTIONS, "exclude": ["/backup/*"], "root_a": "/backup", "root_b": "/backup"}
    assert await srv._too_costly("a", "1", "diff", options)  # cdexp reads /VM.vmdk there: nothing is left out
    # Backlog item 36: each side is sized by its folder's own find, never by the exclude's absolute path.
    assert asked == [("a", "*", "/backup"), ("b", "*", "/backup")]
    one = {**OPTIONS, "exclude": ["/backup/*"], "root_b": "/"}  # "/" is no root
    _found(monkeypatch, [{"path": "/backup/VM.vmdk", "kind": "file", "size": 8 * GIB}])
    assert f"come to {2 * GIB} and {2 * GIB} bytes" in await srv._too_costly("a", "1", "diff", one)


# -- D4: a hashed diff while a side's source waits out an outage ---------------------------------------------------------

async def test_a_hashed_diff_is_refused_while_a_sides_source_waits(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB})  # b's size not known: its layout was skipped
    _disk(monkeypatch, {"name": "b", "layout_skipped": True, "source_waiting": "waiting"})
    refused = await srv._too_costly("a", "1", "diff", {**OPTIONS, "exclude": []})
    assert refused == srv.DIFF_HASH_READS + srv.DIFF_HASH_WAITING
    changed = {k: v for k, v in OPTIONS.items() if k != "hash"} | {"hash_changed": True, "exclude": []}
    assert await srv._too_costly("a", "1", "diff", changed) == srv.DIFF_CHANGED_READS + srv.DIFF_HASH_WAITING
    _disk(monkeypatch, {"name": "b", "volumes": []})  # not known, and no outage: refused too since 2026-12-26 (acf_920e6326)
    said = await srv._too_costly("a", "1", "diff", {**OPTIONS, "exclude": []})
    assert said.startswith(srv.DIFF_HASH_READS + srv.DIFF_UNSIZED) and srv.DIFF_HASH_SUGGEST in said
    # Round r1232: hash_changed's opened as hash's does, and spoke of "the figures here", of which there are none
    said = await srv._too_costly("a", "1", "diff", changed)
    assert said.startswith(srv.DIFF_CHANGED_READS + srv.DIFF_UNSIZED) and said.count(srv.DIFF_HASH_SUGGEST) == 1
    assert "every file" not in said and "figures" not in said and "in place of hash" not in said


# -- D6: disk_info while the source waits reads no bytes -----------------------------------------------------------------

async def test_disk_info_reads_no_bytes_while_the_source_waits(call, monkeypatch):
    read = []

    async def get(*segments, params=None):
        if "bytes" in segments:
            read.append(segments)
            return {"base64": "", "size": 0}, {}
        if segments == ("info",):
            return {"features": ["raw-read"]}, {}
        return {"name": "pc", "description": "x", "source_waiting": "waiting",
                "volumes": [{"label": "1", "offset": 0, "description": "whole disk", "size": 4096}]}, {}

    async def features():
        return ["raw-read"]

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", features)
    out = await call("cdexp_disk_info", disk="pc")
    assert out["source_waiting_note"] == srv.DISK_WAITING_NOTE and read == []


# -- D5: no prefetch pace from a job that waited out an outage -----------------------------------------------------------

@pytest.mark.parametrize("extra, kept", [({}, True), ({"reads_recovered": 2}, False), ({"read_failures": 1}, False)])
def test_no_prefetch_pace_from_a_job_that_waited(extra, kept):
    srv._job_options["1-5"] = {}
    job = {"id": "1-5", "disk": "pc", "started": 100.0, "finished": 400.0, **extra}
    srv._keep_prefetch_pace(job, 100, {"files": 100})
    assert ("pc" in srv._prefetch_pace) is kept


# -- lnk all beside the default run that raised it -----------------------------------------------------------------------

async def test_lnk_all_is_offered_beside_the_default_run_this_server_started(call, monkeypatch):
    _job(monkeypatch, LNK_ROWS, "lnk", ["lnk", "lnk-coverage"], summary={"elsewhere": 9})
    _generation(monkeypatch)
    srv._remember_run("1-1", "pc", "2", "lnk", {})

    async def runs_known():
        return [("1-1", "pc", "2", "lnk", {}, "done")]

    monkeypatch.setattr(srv, "_runs_known", runs_known)
    out = await call("cdexp_job_results", job_id="1-1")
    assert "lnk" in _kinds(out)


# -- mutation check: rules the first tests left open ---------------------------------------------------------------------

async def test_unlock_while_the_source_waits_is_refused_as_waiting_before_any_dialog(call, monkeypatch):
    from conftest import ToolFailed

    from clouddiskexplorer_mcp import vault

    monkeypatch.setenv(vault.PREFIX_ENV, "op://Vault/cdexp-")

    async def present(_feature, _since=""):
        return None

    def approve(*_):
        raise AssertionError("no dialog may be shown")

    monkeypatch.setattr(srv, "_require", present)
    monkeypatch.setattr(vault, "approve", approve)
    _disk(monkeypatch, {"name": "pc", "layout_skipped": True, "source_waiting": "waiting"})
    with pytest.raises(ToolFailed, match="waiting out an outage"):
        await call("cdexp_unlock", disk="pc", volume="1", method="passphrase",
                   secret_ref="op://Vault/cdexp-disk3/password", purpose="checking an outage refusal")


async def test_waiting_texts_are_scrubbed(call, monkeypatch):
    monkeypatch.setattr(srv, "_scrub", lambda text: "SCRUBBED")
    job = srv._job_out({"id": 3, "kind": "analysis", "status": "running", "source_waiting": "from https://h/x.E01"}, 1)
    assert job["source_waiting"] == "SCRUBBED"
    _disk(monkeypatch, {"name": "pc", "layout_skipped": True, "source_waiting": "from https://h/x.E01"})
    assert (await call("cdexp_disk_info", disk="pc"))["source_waiting"] == "SCRUBBED"


@pytest.mark.parametrize("row, counted", [
    ({"time_from": "previous line", "kind": "line"}, 1), ({"time_from": "line", "kind": "continuation"}, 1),
    ({"time_from": "line", "kind": "line"}, None)])
async def test_either_mark_makes_a_continuation_in_a_where(call, monkeypatch, row, counted):
    rows = [{"time": "2015-01-01T09:41:58Z", "line": "x", **row}]
    _job(monkeypatch, rows, "text-logs", ["text-logs"])
    _generation(monkeypatch)
    out = await call("cdexp_job_results", job_id="1-1", where={"time": {"prefix": "2015"}})
    assert out.get("continued_in_where") == counted


async def test_only_text_logs_counts_continuations_in_a_where(call, monkeypatch):
    rows = [{"time": "2015-01-01T09:41:58Z", "time_from": "previous line", "kind": "continuation", "line": "x"}]
    _job(monkeypatch, rows, "journal", ["journal"])
    _generation(monkeypatch)
    assert "continued_in_where" not in await call("cdexp_job_results", job_id="1-1", where={"time": {"prefix": "2015"}})


async def test_the_excludes_sized_are_capped_and_live_files_only(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): 10 * GIB, ("b", "1"): 10 * GIB})
    asked = []

    async def select(disk, volume, pattern, deleted, under, kind, exclude, *rest, **kw):
        asked.append((disk, deleted, kind))
        return [], False, True

    monkeypatch.setattr(srv, "_select", select)
    await srv._too_costly("a", "1", "diff", {**OPTIONS, "exclude": [f"/f{i}" for i in range(40)]})
    assert len(asked) == 2 * srv.DIFF_EXCLUDES_SIZED
    assert {(d, tuple(k)) for _, d, k in asked} == {("exclude", ("file",))}


async def test_a_where_page_counts_from_row_0_not_from_its_matches(call, monkeypatch):
    from test_r1109 import JUMPS

    _job(monkeypatch, JUMPS, "clock-changes", ["clock-changes"])
    _generation(monkeypatch)
    where = await call("cdexp_job_results", job_id="1-1", where={"large": False})  # matches the last row only
    srv._row_counts_cache.clear()
    plain = await call("cdexp_job_results", job_id="1-1")
    assert where["large_jumps"] == plain["large_jumps"] and where["clock_jumps"] == plain["clock_jumps"]


async def test_a_size_that_is_a_boolean_takes_nothing_off(monkeypatch):
    _diff_place(monkeypatch, {("a", "1"): srv.COST_LARGE + 1, ("b", "1"): srv.COST_LARGE + 1})
    _found(monkeypatch, [{**VM, "size": True}])
    assert await srv._too_costly("a", "1", "diff", OPTIONS)


@pytest.mark.parametrize("elsewhere", [0, -3, 2.5, "7"])
def test_only_a_positive_count_of_other_shortcuts_counts(elsewhere):
    assert srv._lnk_elsewhere({"elsewhere": elsewhere}) == 0
    assert srv._lnk_elsewhere({"elsewhere": 7}) == 7
