"""Backlog 2026-11-12: what this server does with GET /api/disks/{disk} while a read of the disk waits out an outage
of its source (cdexp 722dce2, a2e0d67: disk-source-waiting). The answer then reads nothing: its layout is cached, with
a volume's indexed left out where it cannot be told, or left out (layout_skipped, no volumes). Either absence is
unknown, never none: no offer, refusal, note or error may be decided on it, and a cost gate that cannot size the run
refuses with a waiting note and a token rather than start it blind."""
from __future__ import annotations

import base64

import pytest
from conftest import ToolFailed, cost_token
from test_round28 import _generation

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

GIB = 1 << 30
SKIPPED = {"name": "pc", "description": "x", "layout_skipped": True, "source_waiting": "waiting 30 s (1 of 4)"}
# A cached layout while the source waits: indexed left out where it cannot be told (here, on every volume).
CACHED = {"name": "pc", "description": "x", "size": 64 * GIB, "image": "EnCase image (E01)",
          "evidence": [{"key": "acquired", "value": "2015-03-01T10:00:00"}],
          "source_waiting": "waiting 30 s (1 of 4)",
          "volumes": [{"label": "1", "offset": 1048576, "size": 60 * GIB, "fs_type": "ntfs"},
                      {"label": "1@vss1", "offset": 1048576, "size": 60 * GIB, "fs_type": "ntfs"},
                      {"label": "2", "offset": 2000, "size": 1000, "fs_type": "ext"}]}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_cost_tokens", "_search_pace", "_sides_cache",
                 "_job_options", "_prefetch_pace", "_probed_pace"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_recovered_started", [])


def _cdexp(monkeypatch, info, features=(), routes=None):
    """A cdexp whose disk route answers `info`; `routes` answers other routes by their last segment (a callable, a
    value, or an exception to raise). Returns the routes asked, in order."""
    asked: list[tuple[str, ...]] = []
    routes = routes or {}

    async def get(*segments, params=None):
        asked.append(segments)
        if segments == ("info",):
            return {"features": list(features)}, {}
        if segments == ("disks",):
            return [{"name": "pc", "description": "https://example.invalid/x.E01"}], {}
        if segments == ("disks", "pc"):
            return info, {}
        answer = routes.get(segments[-1])
        if callable(answer):
            answer = answer(segments, params)
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            raise AssertionError(f"no route may be read here: {segments}")
        return answer, {}

    async def feats():
        return list(features)

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", feats)
    return asked


def _volume_routes(asked):
    return [s for s in asked if len(s) > 2 and s[2] == "volumes"]


# -- _layout_unknown ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("info, unknown", [(SKIPPED, True), (CACHED, False), ({"name": "pc", "volumes": []}, False)])
async def test_layout_unknown(monkeypatch, info, unknown):
    _cdexp(monkeypatch, info)
    assert await srv._layout_unknown("pc") is unknown


async def test_layout_unknown_is_false_where_cdexp_does_not_answer(monkeypatch):
    async def get(*segments, params=None):
        raise CdexpApiError(404, "no_disk", "unknown disk")

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._layout_unknown("pc") is False


# -- _raw_container: no bytes read during the outage ---------------------------------------------------------------------

async def test_no_container_check_reads_bytes_while_the_source_waits(monkeypatch):
    e01 = base64.b64encode(b"EVF\x09\x0d\x0a\xff\x00" + bytes(504)).decode()
    one = {"name": "pc", "volumes": [{"label": "1", "offset": 0, "description": "whole disk", "size": 4096}]}
    asked = _cdexp(monkeypatch, {**one, "source_waiting": "waiting"}, ["raw-read"],
                   {"bytes": {"base64": e01, "size": 4096}})
    assert await srv._raw_container_or_none("pc") is None
    assert not [s for s in asked if "bytes" in s]
    _cdexp(monkeypatch, one, ["raw-read"], {"bytes": {"base64": e01, "size": 4096}})
    assert await srv._raw_container_or_none("pc") == "e01"  # the same disk, answering: as before


# -- _volume_start, _volume_starts, _volume_extent and the recovered pointers --------------------------------------------

async def test_volume_start_and_extent_are_unknown_while_skipped(monkeypatch):
    _cdexp(monkeypatch, SKIPPED)
    assert await srv._volume_start("pc", "1") is None and await srv._volume_extent("pc", "1") is None
    assert await srv._volume_starts("pc") is None
    assert await srv._volume_start("pc", "at:4096") == 4096  # a label that says it needs no layout
    _cdexp(monkeypatch, CACHED)
    assert await srv._volume_start("pc", "1") == 1048576 and await srv._volume_starts("pc") == [1048576, 1048576, 2000]


def _recovered(monkeypatch, label="1"):
    async def job(job_id):
        return {"id": job_id, "analysis": "fat-orphans", "status": "done", "disk": "pc", "volume": label,
                "result": {"rows": 3}}

    async def job_in(job_id):
        return "1"

    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv, "_job_in", job_in)


async def test_a_disk_wide_recovered_search_while_skipped_says_waiting(monkeypatch):
    _recovered(monkeypatch)
    _cdexp(monkeypatch, SKIPPED)
    with pytest.raises(srv.ToolError, match="waiting out an outage") as caught:
        await srv._recovered_job("pc", "", "1-1")
    assert "is not known: search the volume" not in str(caught.value)
    _cdexp(monkeypatch, {"name": "pc", "volumes": [{"label": "2", "offset": 0}]})  # not listed, cdexp answering
    with pytest.raises(srv.ToolError, match="is not known: search the volume"):
        await srv._recovered_job("pc", "", "1-1")


async def test_no_recovered_job_is_named_where_its_volumes_end_is_not_known(monkeypatch):
    _recovered(monkeypatch, "at:1000")  # an at: volume of unknown size: it ends at the next volume listed
    srv._recovered_started.append("1-1")
    matches = [{"offset": 1500}]
    _cdexp(monkeypatch, {"name": "pc", "volumes": [{"label": "1", "offset": 0}, {"label": "3", "offset": 4000}]})
    assert (await srv._recovered_hint("pc", "", matches))["recovered_job"] == "1-1"
    _cdexp(monkeypatch, SKIPPED)  # no volume listed: its end is not known, so no match is its
    assert await srv._recovered_hint("pc", "", matches) == {}
    assert (await srv._recovered_hint("pc", "at:1000", matches))["recovered_job"] == "1-1"  # its own volume: as before


# -- _select's older-cdexp fallback ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("info, kept", [(SKIPPED, True), ({"name": "pc", "volumes": [{"label": "1", "fs_type": "ext"}]},
                                                          False),
                                        ({"name": "pc", "volumes": [{"label": "1", "fs_type": "ntfs"}]}, True)])
async def test_an_older_cdexps_under_is_folded_where_the_file_system_is_not_known(monkeypatch, info, kept):
    _cdexp(monkeypatch, info, routes={"find": [{"path": "/Windows/notepad.exe", "kind": "file"}]})

    async def client_side(disk, volume):
        return False

    monkeypatch.setattr(srv, "_find_filters_server_side", client_side)
    rows, _, _ = await srv._select("pc", "1", "*", "include", "/windows", None, "")
    assert bool(rows) is kept


# -- _fs_type, and what is decided on it ----------------------------------------------------------------------------------

async def test_fs_type_is_unknown_while_skipped_and_reads_no_volume_route(monkeypatch):
    asked = _cdexp(monkeypatch, SKIPPED, ["volume-metadata"], {"metadata": {"fs_type": "ntfs"}})
    assert await srv._fs_type("pc", "1") is None and _volume_routes(asked) == []
    asked = _cdexp(monkeypatch, CACHED, ["volume-metadata"], {"metadata": {"fs_type": "xfs"}})
    assert await srv._fs_type("pc", "2") == "ext" and _volume_routes(asked) == []
    assert await srv._fs_type("pc", "at:9") == "xfs"  # an at: volume, not in the layout: its metadata, as before


async def test_nothing_fs_shaped_is_decided_while_skipped(monkeypatch):
    asked = _cdexp(monkeypatch, SKIPPED, ["volume-metadata", "free-search", "xfs-deleted"],
                   {"metadata": {"fs_type": "ext"}})
    _generation(monkeypatch)
    assert await srv._etc_doubt("pc", "1") == {"etc_note": srv.ETC_WAITING_NOTE}  # backlog item 21: a doubt
    assert await srv._free_search_pointer("pc", "1", "secret", False, False) == ""
    assert await srv._cost_note("pc", "1", "doc-meta", {"recovered": True}) is None
    assert await srv._volume_check("pc", "1", "ntfs") is None  # unknown, not lacking
    assert _volume_routes(asked) == []


# -- triage ---------------------------------------------------------------------------------------------------------------

async def test_triage_while_skipped_says_waiting_and_reads_nothing(call, monkeypatch):
    asked = _cdexp(monkeypatch, SKIPPED, ["volume-metadata"])
    with pytest.raises(ToolFailed, match="waiting out an outage"):
        await call("cdexp_triage", disk="pc", volume="1")
    assert _volume_routes(asked) == []


# -- export records -------------------------------------------------------------------------------------------------------

async def test_an_export_header_while_skipped_is_refused(monkeypatch):
    _cdexp(monkeypatch, SKIPPED)
    with pytest.raises(srv.ToolError, match="waiting out an outage"):
        await srv._export_header("pc", "1")


async def test_an_export_header_from_a_cached_layout_keeps_no_outage_state(monkeypatch):
    _cdexp(monkeypatch, CACHED)
    header = await srv._export_header("pc", "1")
    assert header["volume"]["label"] == "1" and header["image"]["image"] == "EnCase image (E01)"
    assert not {"volumes", "source_waiting", "layout_skipped"} & set(header["image"])
    assert srv._image_header("pc", SKIPPED) == {"name": "pc", "description": srv._logged_source("pc", "x")}


# -- sides_order ---------------------------------------------------------------------------------------------------------

async def test_sides_order_is_not_decided_or_kept_while_a_side_is_skipped(monkeypatch):
    infos = {"pc": SKIPPED, "pc2": {"name": "pc2", "evidence": [{"key": "acquired", "value": "2015-06-01T10:00:00"}]}}

    async def get(*segments, params=None):
        return infos[segments[1]], {}

    monkeypatch.setattr(srv.client, "get", get)
    assert await srv._acquired("pc") is False
    assert await srv._sides_order("pc", "1", "pc2", "1") == {} and srv._sides_cache == {}
    infos["pc"] = CACHED  # the source answers again: decided now
    assert (await srv._sides_order("pc", "1", "pc2", "1"))["sides_order"] == {"later": "b", "basis": "acquired"}


# -- compare_with and index-shadow ----------------------------------------------------------------------------------------

def _entry(indexed):
    def answer(segments, params):
        return {"path": "/"} if segments[3] in indexed else CdexpApiError(409, "not_indexed", "not indexed")
    return answer


async def test_no_compare_with_or_shadow_offer_while_skipped(monkeypatch):
    asked = _cdexp(monkeypatch, SKIPPED)
    assert await srv._system_shadows("pc", "1") == {}
    assert await srv._shadow_calls("pc", "1") == []
    assert _volume_routes(asked) == []


async def test_a_cached_layout_without_indexed_is_told_by_the_index_itself(monkeypatch):
    _cdexp(monkeypatch, CACHED, routes={"entry": _entry({"1@vss1"})})
    shadows = await srv._system_shadows("pc", "1")
    assert shadows["compare_with"] == [{"tool": "cdexp_system", "arguments": {"disk": "pc", "volume": "1@vss1"}}]
    calls = await srv._shadow_calls("pc", "1")
    assert [c["tool"] for c in calls] == ["cdexp_run_analysis"]  # no index call: the copy is indexed
    _cdexp(monkeypatch, CACHED, routes={"entry": _entry(set())})
    assert [c["tool"] for c in (await srv._system_shadows("pc", "1"))["compare_with"]] == [
        "cdexp_index_volume", "cdexp_system"]  # not indexed by the index's own answer, never by indexed's absence


# -- cost gates -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind, options", [("journal", {}), ("exif", {}), ("exif", {"path": "/Users"})])
async def test_a_slow_form_is_refused_as_waiting_while_skipped(monkeypatch, kind, options):
    _cdexp(monkeypatch, SKIPPED)
    refused = await srv._too_costly("pc", "1", kind, options)
    assert refused == srv.COST_WAITING[kind] and "waiting out an outage" in refused and "4 GiB" not in refused
    _cdexp(monkeypatch, {"name": "pc", "volumes": []})  # not known and no outage: as before
    assert await srv._too_costly("pc", "1", kind, options) is None
    _cdexp(monkeypatch, {**CACHED, "volumes": [{"label": "1", "size": GIB}]})  # cached and small: starts
    assert await srv._too_costly("pc", "1", kind, options) is None


async def test_a_narrow_form_is_not_refused_while_skipped(monkeypatch):
    _cdexp(monkeypatch, SKIPPED)
    assert await srv._too_costly("pc", "1", "journal", {"under": "/Users"}) is None
    assert await srv._too_costly("pc", "1", "exif", {"path": "/Users/a/Pictures"}) is None
    assert await srv._too_costly("pc", "1", "prefetch", {"name": ["cmd.exe"]}) is None


@pytest.mark.parametrize("count, refused", [(None, False), (srv.PREFETCH_MANY, False), (srv.PREFETCH_MANY + 1, True)])
async def test_a_whole_prefetch_while_skipped_is_refused_only_where_its_files_are_many(monkeypatch, count, refused):
    _cdexp(monkeypatch, SKIPPED)

    async def files(disk, volume):
        return count

    monkeypatch.setattr(srv, "_prefetch_files", files)
    assert (await srv._too_costly("pc", "1", "prefetch", {}) == srv.COST_WAITING["prefetch"]) is refused
    if not refused:
        assert await srv._too_costly("pc", "1", "prefetch", {}) is None


async def test_evtx_free_while_skipped_says_why_its_size_is_not_known(monkeypatch):
    _cdexp(monkeypatch, SKIPPED)
    refused = await srv._too_costly("pc", "1", "evtx", {"free": True})
    assert srv.EVTX_FREE_WAITING in refused and "GiB" not in refused
    _cdexp(monkeypatch, {"name": "pc", "volumes": []})
    assert srv.EVTX_FREE_WAITING not in await srv._too_costly("pc", "1", "evtx", {"free": True})


async def test_the_waiting_refusal_carries_a_token_and_the_token_starts_it(call, monkeypatch):
    _cdexp(monkeypatch, SKIPPED, list(srv.NEWER_KINDS))
    started = []

    async def post(*segments, body=None):
        started.append(segments)
        return {"job": {"id": "4", "kind": "analysis", "status": "running", "analysis": segments[-1]}}

    monkeypatch.setattr(srv.client, "post", post)
    with pytest.raises(ToolFailed) as caught:
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="journal")
    assert "waiting out an outage" in str(caught.value) and not started
    token = cost_token(str(caught.value))
    await call("cdexp_run_analysis", disk="pc", volume="1", kind="journal", confirm_cost=token)
    assert started and started[0][-1] == "journal"


async def test_notes_sized_by_the_volume_are_left_out_while_skipped(monkeypatch):
    _cdexp(monkeypatch, SKIPPED, ["ext-deleted-times"])
    # Backlog item 21: exif's cost note is no longer left out: a run the waiting token confirmed is a wide one.
    assert await srv._cost_note("pc", "1", "exif", {}) == srv.COST_NOTES["exif"]
    srv._job_options["1-2"] = {}
    assert await srv._ext_deleted_note("1-2", "pc", "1", 10) == {}
    assert await srv._free_search_why("pc", "1") == ""
