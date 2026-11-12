"""Backlog item 12 (2026-11-12): cdexp's nonzero-map (fd6040e, feature nonzero-map), a map of a volume's non-zero ranges.
Its options checked as cdexp checks them, no index asked for, a cost gate for a whole volume read over a network, the
raw tools for its rows on the finished job and its first page, scan_on for a map cut at max_runs, help, triage and the
README."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from conftest import ToolFailed, cost_token
from test_parity import _cdexp_kinds
from test_round26 import _done, _job
from test_round28 import _real_features

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

GIB = 1 << 30
REMOTE, LOCAL = "https://example.invalid/disk.E01", "/images/disk.dd"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_options", "_job_wanted", "_offers", "_job_offers",
                 "_burn_noted", "_row_counts_cache", "_flag_checked", "_results_read", "_cost_tokens",
                 "_search_pace", "_probed_pace", "_where_matched", "_plain_pages", "_read_as_next", "_tool_flags"):
        monkeypatch.setattr(srv, name, {})


def _cdexp(monkeypatch, description=REMOTE, size=8 * GIB, volumes=None, info_extra=None, bytes_size=None,
           features=("nonzero-map",)):
    """A cdexp whose disk pc lists volume 1 of `size` bytes (or `volumes`), its source `description`; the bytes route
    gives `bytes_size` (an exception to raise, or None: no answer expected). Returns the routes asked, and the posts."""
    asked: list[tuple] = []
    posts: list[tuple] = []
    info = {"name": "pc", "size": 64 * GIB, **(info_extra or {}),
            "volumes": volumes if volumes is not None else [{"label": "1", "offset": 1 << 20, "size": size}]}
    if info.get("layout_skipped"):
        info.pop("volumes")

    async def get(*segments, params=None):
        asked.append(segments)
        if segments == ("info",):
            return {"features": list(features)}, {}
        if segments == ("disks",):
            return [{"name": "pc", "description": description}], {}
        if segments == ("disks", "pc"):
            return info, {}
        if segments == ("disks", "pc", "bytes"):
            if isinstance(bytes_size, Exception):
                raise bytes_size
            assert bytes_size is not None, segments
            return {"size": bytes_size, "offset": params["offset"]}, {}
        if segments[-1] == "find":
            return [], {}
        raise AssertionError(f"no route may be read here: {segments}")

    async def post(*segments, body=None):
        posts.append((segments, body))
        return {"job": {"id": 7, "kind": "analysis", "status": "running", "analysis": "nonzero-map"}}

    async def feats():
        return list(features)

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_features", feats)
    return asked, posts


# -- the kind ---------------------------------------------------------------------------------------------------------

def test_the_kind_is_listed_everywhere_with_cdexps_options():
    assert srv.ANALYSIS_OPTIONS["nonzero-map"] == _cdexp_kinds()["nonzero-map"] - {"format", "output"}
    assert srv.NEWER_KINDS["nonzero-map"] == "fd6040e" and "nonzero-map" in _real_features()
    assert "nonzero-map" in srv.AnalysisKind.__args__ and "nonzero-map" not in srv.BASE_KINDS
    assert srv.RESULT_FORMATS["nonzero-map"] == ["csv", "json"]
    help_ = srv.ANALYSIS_HELP["nonzero-map"]
    for words in ("feature nonzero-map", "fd6040e", "needs no index", "at:OFFSET", "start", "min_run", "granularity",
                  "max_runs", "0x", "disk_offset", "next_offset", "truncated", "scan_on", "confirm_cost",
                  "cdexp_read_bytes", "cdexp_search_bytes", "can hold zeros"):
        assert words in help_, words
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    assert "`nonzero-map`" in readme and "fd6040e" in readme


async def test_it_is_refused_where_cdexp_does_not_declare_it(call, monkeypatch):
    _, posts = _cdexp(monkeypatch, LOCAL, features=())
    with pytest.raises(ToolFailed, match="no nonzero-map support.*fd6040e"):
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="nonzero-map")
    assert not posts


@pytest.mark.parametrize("options", [
    {}, {"start": "0x100000", "min_run": 2 << 20, "granularity": 4096, "max_runs": 5},
    {"start": 8192, "granularity": "512", "min_run": " 0x1000 "}, {"max_runs": 0}, {"max_runs": 200_000},
    {"granularity": 1 << 20}, {"start": None, "min_run": ""}, {"max_runs": "1" * 40}, {"start": "1_048_576"}])
async def test_its_options_are_sent_as_given_and_no_index_is_asked_for(call, monkeypatch, options):
    asked, posts = _cdexp(monkeypatch, LOCAL)
    out = await call("cdexp_run_analysis", disk="pc", volume="1", kind="nonzero-map", options=options)
    assert posts == [(("disks", "pc", "volumes", "1", "analysis", "nonzero-map"), options)]
    assert out["job"]["status"] == "running"
    # nothing of the volume's index (ls, find, entry, metadata) is read for it
    assert not [s for s in asked if len(s) > 2 and s[2] == "volumes"]


@pytest.mark.parametrize("options, words", [
    ({"start": True}, "nonzero-map start: a number of bytes.*given a boolean"),
    ({"min_run": 1.5}, "nonzero-map min_run: a number of bytes.*given a number"),
    ({"granularity": "4 KiB"}, "nonzero-map granularity: a number of bytes.*given a string"),
    ({"start": -4096}, "nonzero-map start: a number of bytes, not negative.*given an integer"),
    ({"start": "-4096"}, "nonzero-map start: a number of bytes"),
    ({"max_runs": [5]}, "nonzero-map max_runs.*given a list"),
    ({"max_runs": "1" * 41}, "nonzero-map max_runs"),
    ({"max_runs": "  "}, "nonzero-map max_runs"),
    ({"start": "0x"}, "nonzero-map start"),
    ({"granularity": 256}, "granularity: a power of two from 512 to 1048576"),
    ({"granularity": 2 << 20, "min_run": 4 << 20}, "granularity: a power of two"),
    ({"granularity": 3072}, "granularity: a power of two"),
    ({"granularity": 0}, "granularity: a power of two"),
    ({"min_run": 2048}, "min_run: at least the granularity"),
    ({"min_run": 2047, "granularity": 2048}, "min_run: at least the granularity"),
    ({"start": 4097}, "start: a multiple of the granularity"),
    ({"start": "0x800"}, "start: a multiple of the granularity"),
    ({"offset": 0}, "does not take offset"),
])
async def test_its_options_are_refused_as_cdexp_refuses_them(call, monkeypatch, options, words):
    _, posts = _cdexp(monkeypatch, LOCAL)
    with pytest.raises(ToolFailed, match=words):
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="nonzero-map", options=options)
    assert not posts


def test_check_nonzero_gives_each_options_number():
    assert srv._check_nonzero({}) == srv.NONZERO_DEFAULTS == {"start": 0, "min_run": 1 << 20, "granularity": 4096,
                                                              "max_runs": 1000}
    assert srv._check_nonzero({"start": "0X2000", "min_run": "8192", "granularity": 2048, "max_runs": " 7 "}) == {
        "start": 8192, "min_run": 8192, "granularity": 2048, "max_runs": 7}
    assert srv._check_nonzero({"min_run": 4096}) == {**srv.NONZERO_DEFAULTS, "min_run": 4096}  # equal: allowed
    assert srv._check_nonzero({"granularity": 512, "min_run": 512})["granularity"] == 512
    assert [srv._nonzero_number(v) for v in (0, "0", "0x0", "0x1F", 10, "1" * 40, False, None, 1.0, "1e3")] == [
        0, 0, 0, 31, 10, int("1" * 40), None, None, None, None]


# -- the cost gate -----------------------------------------------------------------------------------------------------

async def test_a_whole_volume_over_4_gib_read_over_a_network_is_refused_with_an_estimate(monkeypatch):
    _cdexp(monkeypatch, REMOTE, 8 * GIB)
    out = await srv._too_costly("pc", "1", "nonzero-map", {})
    assert out == srv.NONZERO_REFUSED.format(left=8 * GIB, gib=8.0, when="57 minutes",
                                             pace="at 2.50 MB/s, a typical pace over a network")
    assert f"{8 * GIB} bytes (8.0 GiB)" in out and out.endswith("To map it anyway")


@pytest.mark.parametrize("description, size, options, refused", [
    (REMOTE, srv.COST_LARGE, {}, False),
    (REMOTE, srv.COST_LARGE + 1, {}, True),
    (REMOTE, srv.COST_LARGE + 4096, {"start": 4096}, False),  # from start to the end: 4 GiB, not over it
    (REMOTE, srv.COST_LARGE + 8192, {"start": "0x1000"}, True),
    (REMOTE, 64 * GIB, {"start": 63 * GIB}, False),
    (None, 8 * GIB, {}, True),  # not known to be local
    (LOCAL, 64 * GIB, {}, False),
])
async def test_the_gate_counts_from_start_and_spares_a_local_source(monkeypatch, description, size, options, refused):
    _cdexp(monkeypatch, description, size)
    assert (await srv._too_costly("pc", "1", "nonzero-map", options) is not None) is refused


async def test_a_local_source_reads_nothing_more(monkeypatch):
    asked, _ = _cdexp(monkeypatch, LOCAL, 64 * GIB)
    assert await srv._too_costly("pc", "1", "nonzero-map", {}) is None
    assert asked == [("disks",)]


async def test_the_estimate_uses_this_volumes_measured_pace(monkeypatch):
    _cdexp(monkeypatch, REMOTE, 6 * GIB)
    srv._search_pace[("pc", "2")] = 100e6  # another volume's is not this one's
    assert "2.50 MB/s, a typical pace" in await srv._too_costly("pc", "1", "nonzero-map", {})
    srv._search_pace[("pc", "1")] = 20e6
    out = await srv._too_costly("pc", "1", "nonzero-map", {})
    assert "about 5 minutes at 20.00 MB/s, the pace measured on this volume by an earlier raw search here" in out


@pytest.mark.parametrize("volume, bytes_size, refused", [
    (f"at:4096:{5 * GIB}", None, True),  # the label gives the size: no read
    (f"at:4096:{4 * GIB}", None, False),
    ("at:4096", 5 * GIB, True),  # the size from a 1-byte read
    ("at:4096", 3 * GIB, False),
    ("at:4096", CdexpApiError(404, "no_volume", "no file system there"), False),
])
async def test_an_at_volume_is_sized_by_its_label_or_a_one_byte_read(monkeypatch, volume, bytes_size, refused):
    asked, _ = _cdexp(monkeypatch, REMOTE, volumes=[], bytes_size=bytes_size)
    assert (await srv._too_costly("pc", volume, "nonzero-map", {}) is not None) is refused
    assert (("disks", "pc", "bytes") in asked) is (bytes_size is not None)


async def test_the_one_byte_read_is_bounded_in_time(monkeypatch):
    _cdexp(monkeypatch, REMOTE, volumes=[])
    inner = srv.client.get

    async def get(*segments, params=None):
        if segments == ("disks", "pc", "bytes"):
            await asyncio.sleep(30)  # a read that queues behind another
        return await inner(*segments, params=params)

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "RANGE_SIZE_ESTIMATE_SECONDS", 0.1)  # given PRE_STREAM_MIN_SECONDS (1 s) at least
    async with asyncio.timeout(5):
        # review of the 2026-11-12 backlog work: a size read too slow is refused, not started as "not known"
        assert await srv._too_costly("pc", "at:4096", "nonzero-map", {}) == srv.NONZERO_SIZE_SLOW.format(
            seconds=0.1)


async def test_while_the_source_waits_it_is_refused_with_the_waiting_words(monkeypatch):
    asked, _ = _cdexp(monkeypatch, REMOTE, info_extra={"layout_skipped": True, "source_waiting": "waiting 30 s"})
    out = await srv._too_costly("pc", "1", "nonzero-map", {})
    assert out == srv.COST_WAITING["nonzero-map"] and "waiting out an outage" in out and "GiB" not in out
    assert ("disks", "pc", "bytes") not in asked  # never a read that would queue behind the wait


async def test_it_is_refused_with_a_token_and_starts_with_it(call, monkeypatch):
    _, posts = _cdexp(monkeypatch, REMOTE, 8 * GIB)
    options = {"start": 0, "max_runs": 50}
    with pytest.raises(ToolFailed) as refused:
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="nonzero-map", options=options)
    assert "nonzero-map reads every byte" in str(refused.value) and "read over a network" in str(refused.value)
    assert not posts
    token = cost_token(str(refused.value))
    with pytest.raises(ToolFailed):  # bound to the options
        await call("cdexp_run_analysis", disk="pc", volume="1", kind="nonzero-map", options={"max_runs": 51},
                   confirm_cost=token)
    assert not posts
    await call("cdexp_run_analysis", disk="pc", volume="1", kind="nonzero-map", options=options, confirm_cost=token)
    assert posts == [(("disks", "pc", "volumes", "1", "analysis", "nonzero-map"), options)]


# -- the finished job and its first page --------------------------------------------------------------------------------

ROWS = [{"offset": 1 << 20, "length": 3 << 20, "end": 4 << 20, "disk_offset": 2 << 20},
        {"offset": 8 << 20, "length": 1 << 20, "end": 9 << 20, "disk_offset": 9 << 20}]
CUT = {"volume_size": 64 << 20, "volume_disk_offset": 1 << 20, "scanned_from": 0, "scanned_to": 20 << 20, "runs": 2,
       "run_bytes": 4 << 20, "small_runs": 0, "small_bytes": 0, "nonzero_blocks": 1024, "truncated": True,
       "next_offset": 20 << 20, "min_run": 1 << 20, "granularity": 4096, "max_runs": 2, "notes": []}
WHOLE = {**CUT, "truncated": False, "next_offset": None, "scanned_to": 64 << 20}


def _scan_on(start, **numbers):
    return {"tool": "cdexp_run_analysis", "arguments": {"disk": "pc", "volume": "2", "kind": "nonzero-map", "options": {
        "start": start, "min_run": 1 << 20, "granularity": 4096, "max_runs": 2, **numbers}}}


async def test_a_finished_map_names_the_raw_tools_and_reads_its_first_run(monkeypatch):
    _job(monkeypatch, ROWS, "nonzero-map", ["nonzero-map"], summary=WHOLE)
    out = await srv._finished(_done("nonzero-map"))
    assert out["nonzero_note"] == srv.NONZERO_NOTE
    for words in ("cdexp_read_bytes", "cdexp_search_bytes with start its offset and length its length",
                  "can hold zeros", "disk_offset", "cdexp_file_types"):
        assert words in srv.NONZERO_NOTE, words
    assert out["read_first"] == {"tool": "cdexp_read_bytes", "arguments": {
        "disk": "pc", "volume": "2", "offset": 1 << 20, "length": 4096, "encoding": "hexdump"}}
    assert "scan_on" not in out and "scan_on_note" not in out and not out.get("next_calls")


async def test_a_map_cut_at_max_runs_gives_the_call_that_scans_on(monkeypatch):
    _job(monkeypatch, ROWS, "nonzero-map", ["nonzero-map"], summary=CUT)
    out = await srv._finished(_done("nonzero-map"))
    assert out["scan_on"] == _scan_on(20 << 20)
    assert out["scan_on_note"] == srv.NONZERO_ON_NOTE and "none repeated" in srv.NONZERO_ON_NOTE


@pytest.mark.parametrize("disk, volume, rows, summary, expected", [
    ("pc", "2", [{"offset": "9007199254740993", "length": 100}], WHOLE,
     {"read_first": {"tool": "cdexp_read_bytes", "arguments": {
         "disk": "pc", "volume": "2", "offset": 9007199254740993, "length": 100, "encoding": "hexdump"}}}),
    ("pc", "2", [], WHOLE, {}),
    ("pc", "2", [{"length": 100}], WHOLE, {}),  # columns that leave offset out
    ("pc", "2", [{"offset": 0, "length": 0}], WHOLE, {}),
    ("pc", "2", [{"offset": -1, "length": 10}], WHOLE, {}),
    ("pc", "2", ["x"], WHOLE, {}),
    (None, "2", ROWS, CUT, {"scan_on_note": srv.NONZERO_ON_UNKNOWN}),  # the place not known
    ("pc", "", ROWS, CUT, {"scan_on_note": srv.NONZERO_ON_UNKNOWN}),
    ("pc", "2", [], {**CUT, "max_runs": None}, {"scan_on_note": srv.NONZERO_ON_UNKNOWN}),
    ("pc", "2", [], {**CUT, "next_offset": None}, {"scan_on_note": srv.NONZERO_ON_UNKNOWN}),
    ("pc", "2", [], {**CUT, "granularity": True}, {"scan_on_note": srv.NONZERO_ON_UNKNOWN}),
    ("pc", "2", [], {**CUT, "min_run": -1}, {"scan_on_note": srv.NONZERO_ON_UNKNOWN}),
    ("pc", "2", [], {**CUT, "next_offset": str(1 << 60)},
     {"scan_on": _scan_on(1 << 60), "scan_on_note": srv.NONZERO_ON_NOTE}),
    ("pc", "2", [], {**CUT, "truncated": "true"}, {}),
    ("pc", "2", [], None, {}),
])
def test_what_the_first_page_gives(disk, volume, rows, summary, expected):
    assert srv._nonzero_next(disk, volume, rows, summary) == {"nonzero_note": srv.NONZERO_NOTE, **expected}


async def test_scan_on_rides_on_the_started_result(call, monkeypatch):
    _job(monkeypatch, ROWS, "nonzero-map", ["nonzero-map"], summary=CUT)
    started_job = {"id": "1-1", "kind": "analysis", "status": "done", "analysis": "nonzero-map", "disk": "pc",
                   "volume": "2", "result": {"rows": 2}}

    async def post(*segments, body=None):
        return {"job": {**started_job, "id": 1}}

    async def with_job(started):
        return {"job": started_job}

    async def local(disk):
        return "local"

    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv, "_with_job", with_job)
    monkeypatch.setattr(srv, "_disk_place", local)
    out = await call("cdexp_run_analysis", disk="pc", volume="2", kind="nonzero-map", options={"max_runs": 2})
    assert list(out)[1:3] == ["scan_on", "scan_on_note"]
    assert out["scan_on"] == _scan_on(20 << 20) and out["job"]["nonzero_note"] == srv.NONZERO_NOTE


@pytest.mark.parametrize("known", [True, False])
async def test_the_first_results_page_gives_them_too_and_later_pages_do_not(call, monkeypatch, known):
    _job(monkeypatch, ROWS, "nonzero-map", ["nonzero-map"], summary=CUT, place=("pc", "2"))
    if known:  # started here: its place from what this server kept, without asking cdexp's job list
        srv._runs["1-1"] = ("pc", "2", "nonzero-map", {})

        async def place(job_id):
            raise AssertionError("the job list is not asked for a job this server started")

        monkeypatch.setattr(srv, "_job_place", place)

    async def generation():
        return 1

    monkeypatch.setattr(srv.client, "generation", generation)
    first = await call("cdexp_job_results", job_id="1-1")
    assert first["nonzero_note"] == srv.NONZERO_NOTE and first["scan_on"] == _scan_on(20 << 20)
    assert first["read_first"]["arguments"]["offset"] == 1 << 20
    later = await call("cdexp_job_results", job_id="1-1", offset=1)
    assert not {"nonzero_note", "scan_on", "scan_on_note", "read_first"} & set(later)


async def test_a_first_page_whose_place_cannot_be_read_still_gets_the_note(call, monkeypatch):
    _job(monkeypatch, ROWS, "nonzero-map", ["nonzero-map"], summary=CUT)

    async def place(job_id):
        raise CdexpApiError(500, "internal", "no")

    async def generation():
        return 1

    monkeypatch.setattr(srv, "_job_place", place)
    monkeypatch.setattr(srv.client, "generation", generation)
    out = await call("cdexp_job_results", job_id="1-1")
    assert out["nonzero_note"] == srv.NONZERO_NOTE and out["scan_on_note"] == srv.NONZERO_ON_UNKNOWN
    assert "scan_on" not in out and "read_first" not in out


# -- no index needed, triage ---------------------------------------------------------------------------------------------

def test_the_index_first_words_except_nonzero_map():
    assert "but nonzero-map" in srv.AT_INDEX_FIRST and "no index" in srv.AT_INDEX_FIRST
    assert srv.CLI_WORDS["-v at:"].endswith(srv.AT_INDEX_FIRST)


async def test_the_run_analysis_description_names_it():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_run_analysis")
    assert "nonzero-map (non-zero ranges of any volume, no index)" in tool.description


@pytest.mark.parametrize("declared", [True, False])
async def test_triage_suggests_it_where_declared(call, monkeypatch, declared):
    _cdexp(monkeypatch, LOCAL, volumes=[{"label": "1", "offset": 0, "size": GIB, "fs_type": "hfs"}],
           features=("nonzero-map",) if declared else ())
    out = await call("cdexp_triage", disk="pc", volume="1")
    assert (srv.TRIAGE_NONZERO in out["suggested_analyses"]) is declared
