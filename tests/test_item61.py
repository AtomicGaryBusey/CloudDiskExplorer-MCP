"""Backlog items 61 and 62.

61 (b), cdexp's answer to item 56's question: GET /api/disks/{disk} parses (cdexp reads the disk's layout) on its first
call for a disk in a cdexp gui, and again after an unlock, refresh=1, a volume opened at an offset (at:OFFSET), or a
disk closed and opened again. Those calls join item 56's parsing set (client.watch); the calls cdexp answers from the
layout it keeps do not.

62: _file_state and _sticky_files are multisets: two identical deleted copies of a file are not one.

(61 (a), the opt-in test pin, is conftest's CDEXP_TEST_CDEXP_SRC; its checks are at the end.)"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC, FIXTURES, _imported_from, _pin_mismatch
from test_concur56 import RUNNING, SAFE, Cdexp, _job
from test_lists1 import LIVE, RAN, STICKY, _place

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

VOLUMES = {"volumes": [{"label": "1", "fs_type": "ntfs"}]}


class Disks(Cdexp):
    """test_concur56's cdexp, with GET disks/{disk} answering `answers[disk]` (a dict, or an exception to raise) for
    any disk, so a test can make it fail or leave the volumes out. Every GET disks/{disk} moves the clock, so a parse
    there is a span of its own."""

    def __init__(self, monkeypatch, *args, answers=None, generation=1, **kwargs):
        super().__init__(monkeypatch, *args, **kwargs)
        self.answers = dict(answers or {})
        monkeypatch.setattr(srv.client, "server", SimpleNamespace(generation=generation, running=True))

    async def request(self, method, *segments, params=None, body=None):
        if len(segments) == 2 and segments[0] == "disks" and method == "GET":
            self.asked.append((method, segments))
            self.clock += self.step
            answer = self.answers.get(segments[1], VOLUMES)
            if isinstance(answer, Exception):
                raise answer
            return answer, {}
        return await super().request(method, *segments, params=params, body=body)


async def _in_call(*requests, tool="cdexp_disk_info"):
    """Each (method, segments, params) request made in one tool call of its own; the calls' spans, in order."""
    spans = []
    for method, segments, params in requests:
        call = srv._ParseCall(tool, None, None)
        token = srv._parse_call.set(call)
        try:
            if method == "GET":
                await srv.client.get(*segments, params=params)
            else:
                await srv.client.post(*segments, body={})
        except CdexpApiError:
            pass
        finally:
            srv._parse_call.reset(token)
        spans.append(bool(call.spans))
    return spans


GET_PC = ("GET", ("disks", "pc"), None)


# -- 61 (b): which GET disks/{disk} parse ------------------------------------------------------------------------------

async def test_the_first_get_of_a_disk_parses_and_the_cached_ones_do_not(monkeypatch):
    Disks(monkeypatch, RUNNING)
    assert await _in_call(GET_PC, GET_PC, GET_PC) == [True, False, False]
    assert await _in_call(("GET", ("disks", "other"), None)) == [True]  # each disk has its own layout


async def test_a_parse_of_the_layout_is_a_span_with_the_disk_as_its_place(monkeypatch):
    Disks(monkeypatch, RUNNING)
    call = srv._ParseCall("cdexp_disk_info", None, None)
    token = srv._parse_call.set(call)
    try:
        await srv.client.get("disks", "pc")
    finally:
        srv._parse_call.reset(token)
    assert call.spans and call.spans[0][1] is not None and (call.disk, call.volume) == ("pc", None)
    assert call in srv._route_parses


@pytest.mark.parametrize("refresh, parses", [(True, True), (1, True), ("1", True), ("yes", True), (False, False),
                                             (0, False), ("0", False), ("", False), (None, False)])
async def test_refresh_parses_every_time(monkeypatch, refresh, parses):
    Disks(monkeypatch, RUNNING)
    assert await _in_call(GET_PC) == [True]
    assert await _in_call(("GET", ("disks", "pc"), {"refresh": refresh})) == [parses]
    assert await _in_call(GET_PC) == [False]  # read again by the refresh, then kept


@pytest.mark.parametrize("dropping", [
    ("POST", ("disks", "pc", "volumes", "1", "unlock"), None),
    ("POST", ("disks", "pc", "unlock-image"), None),
    ("GET", ("disks", "pc", "volumes", "at:1048576", "find"), {"pattern": "x"}),
    ("GET", ("disks", "pc", "volumes", "at:1048576@vss1", "entry"), {"path": "/"}),
])
async def test_an_unlock_or_a_volume_at_an_offset_drops_the_layout(monkeypatch, dropping):
    Disks(monkeypatch, RUNNING)
    assert (await _in_call(GET_PC, dropping, GET_PC, GET_PC))[::2] == [True, True]
    assert await _in_call(GET_PC) == [False]


async def test_a_failed_unlock_drops_the_layout_too(monkeypatch):
    fake = Disks(monkeypatch, RUNNING, routes={"unlock": CdexpApiError(422, "bad_key", "no")})
    assert await _in_call(GET_PC, ("POST", ("disks", "pc", "volumes", "1", "unlock"), None), GET_PC) == \
        [True, True, True]
    assert fake.count("disks", "pc", "volumes", "1", "unlock") == 1


@pytest.mark.parametrize("other", [
    ("GET", ("disks", "pc", "volumes", "1", "find"), {"pattern": "x"}),
    ("GET", ("disks", "pc", "volumes", "1", "entry"), {"path": "/"}),
    ("GET", ("disks", "pc", "volumes", "unlock", "entry"), {"path": "/"}),  # a volume named so is no unlock
    ("GET", ("disks", "pc", "volumes", "1@vss1", "find"), {"pattern": "x"}),
    ("POST", ("disks", "pc", "volumes", "1", "unlock", "x"), None),
    ("POST", ("disks", "pc", "unlock-image", "x"), None),
    ("GET", ("disks", "other"), None),
    ("GET", ("disks",), None),
    ("POST", ("disks", "pc", "jobs", "1", "unlock"), None),  # an unlock is a volume's
])
async def test_other_requests_keep_the_layout(monkeypatch, other):
    Disks(monkeypatch, RUNNING)
    assert (await _in_call(GET_PC, other, GET_PC))[::2] == [True, False]


async def test_a_get_that_failed_or_left_the_volumes_out_is_not_kept(monkeypatch):
    fake = Disks(monkeypatch, RUNNING, answers={"pc": CdexpApiError(502, "open_failed", "cannot open disk 'pc'")})
    assert await _in_call(GET_PC, GET_PC) == [True, True]
    fake.answers["pc"] = {"name": "pc", "layout_skipped": True, "source_waiting": {"seconds": 5}}
    assert await _in_call(GET_PC, GET_PC) == [True, True]  # waiting: cdexp read nothing
    fake.answers["pc"] = {"name": "pc", "layout_skipped": False, **VOLUMES}
    assert await _in_call(GET_PC, GET_PC) == [True, False]
    fake.answers["pc"] = ["not", "a", "layout"]
    srv._layouts_read.clear()
    assert await _in_call(GET_PC, GET_PC) == [True, True]


async def test_a_new_cdexp_gui_reads_every_layout_again(monkeypatch):
    Disks(monkeypatch, RUNNING)
    assert await _in_call(GET_PC, GET_PC) == [True, False]
    srv.client.server.generation = 2
    assert await _in_call(GET_PC, GET_PC) == [True, False]
    srv.client.server.generation = 1
    assert await _in_call(GET_PC) == [False]  # (an old generation's own state, never asked again in practice)


async def test_closing_a_disk_drops_its_layout(monkeypatch):
    fake = Disks(monkeypatch, RUNNING, routes={"disks": [{"name": "inner1", "transient": True}]})
    assert await _in_call(("GET", ("disks", "inner1"), None)) == [True]
    out = await srv.cdexp_close_inner("inner1")
    assert ("DELETE", ("disks", "inner1")) in fake.asked and out["children_note"] == srv.CLOSED_CHILDREN_NOTE
    assert await _in_call(("GET", ("disks", "inner1"), None)) == [True]  # opened again: read again


async def test_a_lost_close_answer_still_drops_the_layout(monkeypatch):
    fake = Disks(monkeypatch, RUNNING, routes={"disks": [{"name": "inner1", "transient": True}]})
    assert await _in_call(("GET", ("disks", "inner1"), None)) == [True]
    real = fake.request

    async def request(method, *segments, params=None, body=None):
        if method == "DELETE":
            raise CdexpApiError(0, "timeout", "no answer")
        return await real(method, *segments, params=params, body=body)

    monkeypatch.setattr(srv.client, "request", request)
    with pytest.raises(Exception):
        await srv.cdexp_close_inner("inner1")
    assert await _in_call(("GET", ("disks", "inner1"), None)) == [True]


async def test_requests_outside_a_tool_call_keep_the_layout_too(monkeypatch):
    Disks(monkeypatch, RUNNING)
    await srv.client.get("disks", "pc")
    assert await _in_call(GET_PC) == [False]
    await srv.client.post("disks", "pc", "volumes", "1", "unlock", body={})
    assert await _in_call(GET_PC) == [True]


async def test_on_a_cdexp_with_the_fix_nothing_is_timed_but_the_layout_is_kept(monkeypatch):
    fake = Disks(monkeypatch, RUNNING, features=SAFE)
    assert await _in_call(GET_PC) == [False]
    assert (1, "pc") in srv._layouts_read and fake.count("jobs") == 0


async def test_the_layouts_kept_are_bounded(monkeypatch):
    Disks(monkeypatch, RUNNING)
    monkeypatch.setattr(srv, "LAYOUTS_KEPT", 2)
    assert await _in_call(*[("GET", ("disks", d), None) for d in ("a", "b", "a", "c")]) == [True, True, False, True]
    assert list(srv._layouts_read) == [(1, "a"), (1, "c")]  # "a", read again, is the newer of the two
    assert await _in_call(("GET", ("disks", "b"), None)) == [True]


async def test_disk_info_beside_a_job_is_cautioned_on_its_first_read_only(monkeypatch):
    Disks(monkeypatch, [_job(7, 900.0, None, analysis="journal")])
    first = await srv.cdexp_disk_info("pc")
    assert first.get("parsed_beside_jobs") == ["1-7"] and first["parsed_beside_note"] == srv.PARSED_BESIDE_NOTE
    again = await srv.cdexp_disk_info("pc")
    assert "parsed_beside_jobs" not in again
    refreshed = await srv.cdexp_disk_info("pc", refresh=True)
    assert refreshed.get("parsed_beside_jobs") == ["1-7"]
    flag = srv._tool_flags[("parsed_beside", "cdexp_disk_info", "pc", None)]
    assert flag["count"] == 2 and flag["job_ids"] == ["1-7"]


async def test_a_first_read_with_no_job_running_is_not_cautioned(monkeypatch):
    Disks(monkeypatch, [_job(7, 900.0, 950.0, analysis="journal")])
    assert "parsed_beside_jobs" not in await srv.cdexp_disk_info("pc")


def test_the_routes_kept_apart():
    assert srv._parse_route(("disks", "pc")) is None  # decided by _disk_get_parses, not the static routes
    assert not srv._disk_get_parses("POST", ("disks", "pc"), None)
    assert not srv._disk_get_parses("GET", ("disks",), None)
    assert not srv._disk_get_parses("GET", ("jobs", "pc"), None)
    assert not srv._disk_get_parses("GET", ("disks", "pc", "volumes"), None)
    assert srv._disk_get_parses("GET", ("disks", "pc"), None)


# -- 62: multisets -----------------------------------------------------------------------------------------------------

LOG = {"path": srv.VISTA_LOGS + "/System.evtx", "kind": "file", "size": 5, "mtime": "t", "deleted": True}
SNT = LIVE[0]["path"]


def _by_volume(monkeypatch, answers: dict):
    async def get(*segments, params=None):
        assert segments[-1] == "find", segments
        return answers[segments[3]], {}

    monkeypatch.setattr(srv.client, "get", get)


@pytest.mark.parametrize("copy, live, same", [
    ([LOG, LOG], [LOG], False),  # two identical deleted copies are not one
    ([LOG], [LOG, LOG], False),
    ([LOG, LOG], [LOG, LOG], True),
    ([LOG, {**LOG, "deleted": False}], [{**LOG, "deleted": False}, LOG], True),  # order does not matter
    ([LOG, {**LOG, "deleted": False}], [LOG, LOG], False),
    ([], [], True),
])
async def test_file_states_count_each_copy(monkeypatch, copy, live, same):
    _by_volume(monkeypatch, {"1@vss1": copy, "1": live})
    one = await srv._file_state("pc", "1@vss1", LOG["path"])
    two = await srv._file_state("pc", "1", LOG["path"])
    assert (one == two) is same and len(one) == len(copy)
    sticky = lambda rows: [{**r, "path": SNT} for r in rows]  # noqa: E731
    _by_volume(monkeypatch, {"1@vss1": sticky(copy), "1": sticky(live)})
    assert (await srv._sticky_files("pc", "1@vss1") == await srv._sticky_files("pc", "1")) is same


async def test_a_state_with_a_time_not_known_still_sorts_and_differs(monkeypatch):
    unknown = {**LOG, "mtime": None}
    _by_volume(monkeypatch, {"1@vss1": [LOG, unknown, {**LOG, "size": 9}], "1": [{**LOG, "size": 9}, unknown, LOG]})
    one = await srv._file_state("pc", "1@vss1", LOG["path"])
    assert len(one) == 3 and one != await srv._file_state("pc", "1", LOG["path"])


async def test_a_copy_with_two_identical_sticky_files_is_still_offered(monkeypatch):
    _place(monkeypatch, sticky={"1": LIVE, "1@vss1": LIVE + LIVE}, runs=RAN)
    assert await srv._not_worth_offering(STICKY) is False
    _place(monkeypatch, sticky={"1": LIVE, "1@vss1": LIVE}, runs=RAN)
    assert await srv._not_worth_offering(STICKY) is True


# -- 61 (a): the test pin ----------------------------------------------------------------------------------------------

def test_cdexps_source_is_where_the_tests_read_it():
    assert (CDEXP_SRC / "cdexp" / "gui" / "server.py").is_file()
    assert (CDEXP_SRC / "tests" / "hivewriter.py").is_file()


def test_a_pin_whose_python_imports_another_cdexp_is_refused(tmp_path):
    pin = tmp_path / "pin"
    pin.mkdir()
    assert _pin_mismatch(pin, pin.resolve()) is None
    assert "imports cdexp from" in _pin_mismatch(pin, Path("/elsewhere"))
    assert "cannot import cdexp" in _pin_mismatch(pin, None)


def test_the_python_the_helpers_run_with_imports_the_cdexp_tested():
    assert _imported_from(CDEXP_PYTHON) == CDEXP_SRC.resolve()


def _collect(tmp_path, **env):
    """conftest loaded by a pytest of its own, with these variables (the others as this run has them)."""
    base = {k: v for k, v in os.environ.items()
            if k not in ("CDEXP_TEST_CDEXP_SRC", "CDEXP_TEST_CDEXP_PYTHON", "CDEXP_MCP_CDEXP", "CDEXP_FIXTURES")}
    root = Path(__file__).resolve().parents[1]
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "--collect-only",
                           str(root / "tests" / "test_item61.py")], cwd=root, capture_output=True, text=True,
                          env={**base, "PYTHONPATH": str(root / "src"), **env}, timeout=300)


def test_a_pin_run_that_would_test_another_cdexp_stops(tmp_path):
    out = _collect(tmp_path, CDEXP_TEST_CDEXP_SRC=str(tmp_path), CDEXP_MCP_CDEXP=str(CDEXP),
                   CDEXP_FIXTURES=str(FIXTURES))
    assert out.returncode == 4 and f"CDEXP_TEST_CDEXP_SRC is {tmp_path}, but" in out.stdout + out.stderr
    out = _collect(tmp_path, CDEXP_TEST_CDEXP_SRC=str(tmp_path), CDEXP_MCP_CDEXP=str(CDEXP),
                   CDEXP_FIXTURES=str(FIXTURES), CDEXP_TEST_CDEXP_PYTHON=str(tmp_path / "python"))
    assert out.returncode == 4 and f"{tmp_path / 'python'} cannot import cdexp" in out.stdout + out.stderr


def test_a_pin_finds_its_own_cdexp_by_default(tmp_path):
    out = _collect(tmp_path, CDEXP_TEST_CDEXP_SRC=str(tmp_path))
    assert out.returncode != 0 and str(tmp_path / ".venv" / "bin" / "cdexp") in out.stdout + out.stderr


async def test_only_a_get_of_the_disk_itself_marks_its_layout_read(monkeypatch):
    # A volume route's answer (a dict, as entry's) is not the layout's: the GET of the disk after it is still counted
    # (cdexp may have read the layout for it, but this server does not claim so: an overcount, never a missed parse).
    Disks(monkeypatch, RUNNING)
    entry = ("GET", ("disks", "pc", "volumes", "1", "entry"), {"path": "/"})
    assert await _in_call(entry, GET_PC, GET_PC) == [True, True, False]
