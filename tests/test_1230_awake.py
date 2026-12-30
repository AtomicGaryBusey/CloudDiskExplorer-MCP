"""A call that works for more than a minute holds off the computer's idle sleep, and only while it works."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import awake


class _Holder:
    """Stands for subprocess.Popen: what was started, killed and collected."""
    made: list["_Holder"] = []

    def __init__(self, argv, **kwargs):
        self.argv, self.kwargs, self.did = argv, kwargs, []
        _Holder.made.append(self)

    def kill(self):
        self.did.append("killed")

    def wait(self):
        self.did.append("collected")


@pytest.fixture
def holders(monkeypatch):
    _Holder.made = []
    monkeypatch.setattr(awake.subprocess, "Popen", _Holder)
    monkeypatch.setattr(awake, "PLATFORM", "darwin")
    monkeypatch.delenv("CDEXP_ALLOW_SLEEP", raising=False)
    monkeypatch.setattr(awake, "AFTER", 0.05)
    assert (awake._calls, awake._timer, awake._holder) == (0, None, None)
    yield _Holder.made
    assert (awake._calls, awake._timer, awake._holder) == (0, None, None)


def _tool(seconds, error=None):
    @srv.cdexp_errors
    async def cdexp_any(disk="any"):
        await asyncio.sleep(seconds)
        if error:
            raise error
        return {"held": [h.did for h in _Holder.made]}
    return cdexp_any


async def test_a_long_call_holds_and_lets_go(holders):
    assert (await _tool(0.2)())["held"] == [[]]  # started during the call, and not ended before it
    (one,) = holders
    assert one.argv == ["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())] and one.did == ["killed", "collected"]
    assert set(one.kwargs.values()) == {subprocess.DEVNULL} and set(one.kwargs) == {"stdin", "stdout", "stderr"}


async def test_a_short_call_starts_nothing_then_or_later(holders):
    await _tool(0)()
    await asyncio.sleep(0.15)
    assert holders == []


@pytest.mark.parametrize("error", [ValueError("a bug"), srv.CdexpApiError(502, "source", "gone"), asyncio.CancelledError()])
async def test_a_call_that_fails_or_is_cancelled_lets_go(holders, error):
    with pytest.raises(BaseException):
        await _tool(0.2, error)()
    assert [h.did for h in holders] == [["killed", "collected"]]


async def test_calls_at_once_share_one_and_the_last_lets_go(holders):
    long, short = asyncio.create_task(_tool(0.4)()), asyncio.create_task(_tool(0.15)())
    await short
    assert [h.did for h in holders] == [[]]
    await long
    assert [h.did for h in holders] == [["killed", "collected"]]


async def test_a_call_after_it_begins_its_own_minute(holders):
    await _tool(0.1)()
    await _tool(0)()
    assert len(holders) == 1
    await _tool(0.1)()
    assert [h.did for h in holders] == [["killed", "collected"]] * 2


async def test_a_tool_that_calls_a_tool_is_one_call(holders):
    @srv.cdexp_errors
    async def cdexp_outer(disk="any"):
        await _tool(0.1)()
        return {"calls": awake._calls, "held": [h.did for h in holders]}

    assert await cdexp_outer() == {"calls": 1, "held": [[]]}


async def test_a_hold_that_cannot_start_costs_nothing(holders, monkeypatch):
    def gone(*_args, **_kwargs):
        raise FileNotFoundError(2, "no such file")

    monkeypatch.setattr(awake.subprocess, "Popen", gone)
    said = []
    asyncio.get_running_loop().set_exception_handler(lambda _loop, context: said.append(context))
    assert await _tool(0.15)() == {"held": []} and said == []


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
async def test_nothing_is_asked_for_on_linux_or_where_a_person_allows_sleep(holders, monkeypatch, platform):
    asked = []
    monkeypatch.setattr(awake, "PLATFORM", platform)
    monkeypatch.setattr(awake, "_ask_windows", asked.append)
    if platform != "linux":
        monkeypatch.setenv("CDEXP_ALLOW_SLEEP", "1")
    await _tool(0.15)()
    assert holders == [] and asked == []


@pytest.mark.parametrize("value", ["0", "", "no"])
async def test_only_1_allows_sleep(holders, monkeypatch, value):
    monkeypatch.setenv("CDEXP_ALLOW_SLEEP", value)
    await _tool(0.15)()
    assert len(holders) == 1


async def test_windows_is_asked_and_told_when_it_is_over(holders, monkeypatch):
    asked = []
    monkeypatch.setattr(awake, "PLATFORM", "win32")
    monkeypatch.setattr(awake, "_ask_windows", lambda state: asked.append((state, threading.get_ident())))
    me = threading.get_ident()
    await _tool(0)()
    await _tool(0.2)()
    await _tool(0)()
    assert asked == [(0x80000001, me), (0x80000000, me)] and holders == []


@pytest.mark.skipif(sys.platform != "win32", reason="SetThreadExecutionState is Windows'")
async def test_windows_itself_keeps_the_state_while_the_call_works(monkeypatch):
    monkeypatch.setattr(awake, "AFTER", 0.05)
    monkeypatch.delenv("CDEXP_ALLOW_SLEEP", raising=False)
    held = awake.ES_CONTINUOUS | awake.ES_SYSTEM_REQUIRED

    @srv.cdexp_errors
    async def cdexp_any(disk="any"):
        await asyncio.sleep(0.3)
        return {"was": awake._ask_windows(held)}  # Windows answers with the state asked for before

    assert (await cdexp_any())["was"] == held
    assert awake._ask_windows(awake.ES_CONTINUOUS) == awake.ES_CONTINUOUS


def test_a_minute_is_a_minute():
    assert awake.AFTER == 60.0 and awake.PLATFORM == sys.platform


@pytest.mark.skipif(sys.platform != "darwin", reason="caffeinate is macOS's")
async def test_macos_itself_lists_the_hold_while_the_call_works(monkeypatch):
    monkeypatch.delenv("CDEXP_ALLOW_SLEEP", raising=False)
    monkeypatch.setattr(awake, "AFTER", 0.05)

    def held(pid):
        shown = subprocess.run(["/usr/bin/pmset", "-g", "assertions"], capture_output=True, text=True, check=True).stdout
        return any(f"pid {pid}(caffeinate)" in line and "PreventUserIdleSystemSleep" in line for line in shown.splitlines())

    @srv.cdexp_errors
    async def cdexp_any(disk="any"):
        for _ in range(100):
            await asyncio.sleep(0.05)
            if awake._holder is not None and held(awake._holder.pid):
                return {"pid": awake._holder.pid}
        return {}

    pid = (await cdexp_any())["pid"]
    assert not held(pid)
