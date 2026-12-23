"""How the server runs its cdexp gui: started, lost, started again and stopped (RTX, 2026-12-23). Each case drives a
real process: cdexp itself, or a small stand-in where cdexp must misbehave on command."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from conftest import CDEXP, _gunzip

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import process
from clouddiskexplorer_mcp.client import CdexpApiError


# -- a cdexp that cannot be started -----------------------------------------------------------------------------------

def test_a_file_that_is_no_program_is_named_as_the_reason(tmp_path):
    broken = tmp_path / "cdexp.exe"
    broken.write_bytes(b"\x00not a program")
    broken.chmod(0o755)
    server = process.CdexpServer(executable=str(broken), watch_parent=True)
    with pytest.raises(process.CdexpStartError) as raised:
        server.connection()
    assert "cannot run" in str(raised.value) and str(broken) in str(raised.value)
    assert not server.running and server.generation == 0


# -- a cdexp that starts slowly ---------------------------------------------------------------------------------------

STAND_IN = """import pathlib, sys, time
here = pathlib.Path(__file__).parent
(here / "args.txt").write_text(" ".join(sys.argv[1:]))
if "--help" in sys.argv:
    print("--exit-on-stdin-eof")
    sys.exit()
if not (here / "silent").exists():
    print("cdexp gui running at http://127.0.0.1:9/#token=abc", flush=True)
sys.stdin.read()  # as gui --exit-on-stdin-eof: until the pipe closes
if (here / "slow-end").exists():  # as cdexp does while a read of the source is under way
    time.sleep(1.5)
(here / "ended").write_text("")
"""


def _stand_in(folder: Path) -> str:
    """A cdexp behind a wrapper script, so that killing the process started leaves the program itself (as a .cmd or
    a shell script in front of cdexp does)."""
    (folder / "standin.py").write_text(STAND_IN)
    if sys.platform == "win32":
        wrapper = folder / "cdexp.cmd"
        wrapper.write_text(f'@"{sys.executable}" "{folder / "standin.py"}" %*\n')
    else:
        wrapper = folder / "cdexp"
        wrapper.write_text(f'#!/bin/sh\n"{sys.executable}" "{folder / "standin.py"}" "$@"\n')
        wrapper.chmod(0o755)
    return str(wrapper)


def _comes(path: Path, seconds: float = 15.0) -> bool:
    deadline = time.monotonic() + seconds
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    return path.exists()


def test_a_slow_help_does_not_leave_cdexp_without_its_stop_for_good(tmp_path, monkeypatch):
    """One `gui --help` past its time was read as "no such option": every cdexp gui of the session then ran without
    --exit-on-stdin-eof, and outlived a server that was killed."""
    run, slow = subprocess.run, [True]

    def once_slow(command, **kwargs):
        if "--help" in command and slow:
            slow.clear()
            raise subprocess.TimeoutExpired(command, kwargs.get("timeout"))
        return run(command, **kwargs)

    monkeypatch.setattr(process.subprocess, "run", once_slow)
    server = process.CdexpServer(executable=_stand_in(tmp_path))
    try:
        with pytest.raises(process.CdexpStartError, match="did not answer"):
            server.connection()
        server.connection()  # asked again, not remembered as an older cdexp
        assert server.watches_parent
        assert "--exit-on-stdin-eof" in (tmp_path / "args.txt").read_text()
    finally:
        server.stop()
    assert _comes(tmp_path / "ended")


def test_a_start_given_up_leaves_no_cdexp_behind(tmp_path, monkeypatch):
    (tmp_path / "silent").write_text("")  # it runs, and never says where
    monkeypatch.setattr(process, "STARTUP_SECONDS", 3.0)
    server = process.CdexpServer(executable=_stand_in(tmp_path), watch_parent=True)
    with pytest.raises(process.CdexpStartError, match="no session URL"):
        server.connection()
    assert _comes(tmp_path / "args.txt")
    assert _comes(tmp_path / "ended")


# -- a cdexp that dies, and the one started after it ------------------------------------------------------------------

@pytest.fixture
def own_cdexp(tmp_path, monkeypatch):
    """A cdexp gui of this test's own, to be killed, over one small disk saved under two names."""
    env = {**os.environ, "CDEXP_CONFIG": str(tmp_path / "config"), "CDEXP_CACHE": str(tmp_path / "cache")}
    image = _gunzip("ntfs-slack.img.gz", tmp_path)
    for name in ("one", "two"):
        subprocess.run([str(CDEXP), "add", name, str(image)], env=env, check=True, capture_output=True)
    server = process.CdexpServer(executable=str(CDEXP), env=env)
    monkeypatch.setattr(srv.client, "server", server)
    yield server
    server.stop()


def _crash(server: process.CdexpServer) -> None:
    server._proc.kill()
    server._proc.wait()


def _index(disk: str):
    return srv.client.post("disks", disk, "volumes", "0", "index")


async def test_a_started_job_keeps_the_generation_of_the_cdexp_that_started_it(own_cdexp):
    response = await _index("one")
    _crash(own_cdexp)
    started = await srv._with_job(response)  # was 2-1: the ID the next cdexp gives another job
    assert started["job"]["id"] == "1-1"
    with pytest.raises(srv.ToolError, match="earlier cdexp gui"):
        await srv._job("1-1")


async def test_a_job_number_is_never_asked_of_another_cdexp(own_cdexp, monkeypatch):
    await _index("one")
    number = await srv._job_in("1-1")
    _crash(own_cdexp)  # between a call's look at the ID and its request (or between two pages of rows)
    other = await srv._with_job(await _index("two"))
    assert other["job"]["id"] == "2-1" and number == "1"
    with pytest.raises(CdexpApiError) as raised:
        await srv.client.post("jobs", number, "cancel")
    assert raised.value.code == "server_exited"

    async def looked_at_before(_job_id):
        return number

    monkeypatch.setattr(srv, "_job_in", looked_at_before)
    with pytest.raises(srv.ToolError, match="earlier cdexp gui"):
        await srv._job("1-1")  # was disk two's job, under the ID 2-1
    # A request that failed as its cdexp died, another being up already: gone, not out of reach.
    assert srv.client._unreachable(httpx.ConnectError("x"), 1).code == "server_exited"
    assert srv.client._unreachable(httpx.ConnectError("x"), 2).code == "unreachable"
