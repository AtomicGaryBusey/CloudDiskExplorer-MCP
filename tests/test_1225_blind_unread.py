"""A blind examination in which cdexp's list of disks could not be read: what to hide is not known, so nothing of a disk or a job is
shown until it is (security review of 2026-12-25, acf_2cc0be34)."""

from __future__ import annotations

import asyncio

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

NAMED = "not read: HTTP 500 from https://images.example.org/quokka/case.E14"
DISKS = [{"name": "pc", "description": "https://images.example.org/quokka/case.E01"}]


@pytest.fixture
def cdexp(monkeypatch):
    """What GET disks gives (an exception is raised), and how often it was asked."""
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    state = {"disks": DISKS, "asked": 0}

    async def get(*segments, params=None):
        assert segments == ("disks",)
        state["asked"] += 1
        if isinstance(state["disks"], Exception):
            raise state["disks"]
        return state["disks"], {}
    monkeypatch.setattr(srv.client, "get", get)
    return state


def _tool(monkeypatch, says=NAMED, raises=None):
    ran = []

    @srv.cdexp_errors
    async def tool(disk=None, job_id=None, options=None):
        ran.append(1)
        if raises:
            raise raises
        return {"message": srv._scrub(says), "cell": (srv._cell_scrubber() or (lambda t: t))(says),
                "text": (srv._window_scrubber() or [lambda _b, d, _a: d])[0](b"", says.encode(), b"").decode()}
    return tool, ran


FAILURES = [CdexpApiError(500, "error", "x"), TimeoutError(), {"error": "no list"}, None]


@pytest.mark.parametrize("failure", FAILURES)
@pytest.mark.parametrize("asked", [{"disk": "pc"}, {"job_id": "1-1"}, {"options": {"other_disk": "pc"}}])
async def test_nothing_of_a_disk_or_a_job_is_shown_until_the_list_was_read(cdexp, monkeypatch, failure, asked):
    tool, ran = _tool(monkeypatch)
    cdexp["disks"] = failure
    for _ in range(2):
        with pytest.raises(srv.ToolError, match="what to hide is not known"):
            await tool(**asked)
    assert not ran and cdexp["asked"] == 2  # asked again by each call
    cdexp["disks"] = DISKS
    out = await tool(**asked)
    assert "quokka" not in str(out) and srv.HIDDEN_SOURCE in out["message"] and ran == [1]


async def test_a_disk_added_since_is_not_shown_where_the_new_list_fails(cdexp, monkeypatch):
    tool, ran = _tool(monkeypatch, says="cannot read https://other.example.net/numbat/b.E01")
    await tool(disk="pc")
    cdexp["disks"] = TimeoutError()
    with pytest.raises(srv.ToolError, match="what to hide is not known"):
        await tool(disk="new")
    with pytest.raises(srv.ToolError, match="what to hide is not known"):
        await tool(job_id="1-2")  # nor by a later call that names a disk known, or none
    cdexp["disks"] = [*DISKS, {"name": "new", "description": "https://other.example.net/numbat/b.E01"}]
    assert "numbat" not in str(await tool(job_id="1-2")) and len(ran) == 2


async def test_a_tool_that_names_neither_runs_with_its_texts_hidden(cdexp, monkeypatch):
    tool, ran = _tool(monkeypatch)
    cdexp["disks"] = None
    assert set((await tool()).values()) == {srv.SCRUB_FAILED} and ran
    tool, _ = _tool(monkeypatch, raises=CdexpApiError(500, "error", NAMED))
    with pytest.raises(srv.ToolError) as said:
        await tool()
    assert "quokka" not in str(said.value)


async def test_a_cdexp_that_does_not_start_says_why(cdexp, monkeypatch):
    cdexp["disks"] = srv.CdexpStartError("no such program")
    tool, _ = _tool(monkeypatch, raises=srv.CdexpStartError("no such program"))
    with pytest.raises(srv.ToolError, match="cannot start cdexp gui: no such program"):
        await tool(disk="pc")
    tool, ran = _tool(monkeypatch)  # it started after all, in the call: what it said was not checked
    for asked in ({"disk": "pc"}, {"job_id": "1-1"}):
        with pytest.raises(srv.ToolError, match="what to hide is not known"):
            await tool(**asked)
    assert len(ran) == 2


async def test_a_look_under_way_refuses_no_call_beside_it(cdexp, monkeypatch):
    tool, _ = _tool(monkeypatch)
    await tool(disk="pc")
    let, first = asyncio.Event(), srv.client.get

    async def slow(*segments, params=None):
        await let.wait()
        return await first(*segments)
    monkeypatch.setattr(srv.client, "get", slow)
    looking = asyncio.create_task(tool(disk="new"))
    await asyncio.sleep(0.01)
    assert srv.HIDDEN_SOURCE in (await tool(disk="pc"))["message"]
    let.set()
    await looking


async def test_without_a_blind_examination_nothing_is_asked_or_refused(cdexp, monkeypatch):
    cdexp["disks"] = None
    monkeypatch.setattr(srv, "_sources_unread", "failed", raising=False)
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV)
    tool, _ = _tool(monkeypatch)
    assert (await tool(disk="pc"))["message"] == NAMED and cdexp["asked"] == 0
