"""The console script as an MCP client runs it: over stdio, and stopped the ways clients stop servers."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import CDEXP
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from clouddiskexplorer_mcp import process

WINDOWS = sys.platform == "win32"
SCRIPT = Path(sys.executable).parent / ("clouddiskexplorer-mcp.exe" if WINDOWS else "clouddiskexplorer-mcp")
# These find the server's cdexp child with pgrep and test it with signal 0. On Windows the gui is a tree of three
# processes (cdexp.exe, the venv's redirector, the interpreter) with no such tools: Cloud Disk Explorer (RTX)
# checked every way of stopping by hand on Windows 11 ARM64 (2026-12-02), and none left a cdexp gui running.
POSIX_TREE = pytest.mark.skipif(WINDOWS, reason="finds the cdexp child with pgrep and signal 0 (POSIX only)")


@pytest.fixture
def server_env(cdexp_env) -> dict[str, str]:
    return {**cdexp_env, "CDEXP_MCP_CDEXP": str(CDEXP)}


async def test_stdio_session_end_to_end(server_env):
    params = StdioServerParameters(command=str(SCRIPT), env=server_env)
    async with Client(params) as client:
        assert client.instructions and "untrusted" in client.instructions
        started = (await client.call_tool("cdexp_index_volume", {"disk": "ntfs", "volume": "0"})).structured_content
        if started.get("job"):
            job = await client.call_tool("cdexp_job_status", {"job_id": started["job"]["id"], "wait_seconds": 60})
            assert job.structured_content["status"] == "done"
        read = await client.call_tool("cdexp_read_file", {"disk": "ntfs", "volume": "0",
                                                          "path": "/big/renamed-201.txt"})
        assert not read.is_error and read.structured_content["data"] == "file 201"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _start_with_cdexp(env) -> tuple[subprocess.Popen, int]:
    """The server over raw stdio, after a call that starts its cdexp gui; and the gui's pid."""
    proc = subprocess.Popen([str(SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            env=env, start_new_session=True)  # its own group: a signal reaches only the server

    def send(message):
        proc.stdin.write((json.dumps(message) + "\n").encode())
        proc.stdin.flush()

    send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}})
    assert json.loads(proc.stdout.readline())["result"]
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "cdexp_list_disks", "arguments": {}}})
    assert not json.loads(proc.stdout.readline())["result"].get("isError")
    children = subprocess.run(["pgrep", "-P", str(proc.pid)], capture_output=True, text=True).stdout.split()
    assert len(children) == 1, children
    return proc, int(children[0])


@POSIX_TREE
@pytest.mark.parametrize("how", ["stdin-eof", "SIGTERM", "SIGHUP", "SIGINT"])
def test_cdexp_gui_is_not_left_running(server_env, how):
    proc, gui = _start_with_cdexp(server_env)
    try:
        if how == "stdin-eof":
            proc.stdin.close()
        else:
            os.kill(proc.pid, getattr(signal, how))
        proc.wait(timeout=15)
        deadline = time.monotonic() + 10
        while _alive(gui) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not _alive(gui), f"cdexp gui {gui} still running after {how}"
    finally:
        for pid in (proc.pid, gui):
            if _alive(pid):
                os.kill(pid, signal.SIGKILL)


@POSIX_TREE
@pytest.mark.skipif(not process.exits_on_stdin_eof(str(CDEXP)), reason="cdexp before ff519d1 has no "
                                                                      "--exit-on-stdin-eof")
def test_cdexp_gui_stops_even_when_the_server_is_killed(server_env):
    proc, gui = _start_with_cdexp(server_env)
    try:
        os.kill(proc.pid, signal.SIGKILL)  # no handler runs: only the closed pipe can tell cdexp
        proc.wait(timeout=15)
        deadline = time.monotonic() + 10
        while _alive(gui) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not _alive(gui), f"cdexp gui {gui} still running after SIGKILL"
    finally:
        if _alive(gui):
            os.kill(gui, signal.SIGKILL)


def test_startup_timeout_is_a_total_not_per_line(tmp_path, monkeypatch):
    if WINDOWS:  # a .cmd, which Popen runs through cmd.exe (as RTX suggested)
        chatty = tmp_path / "cdexp.cmd"
        chatty.write_text("@echo off\r\n:loop\r\necho starting\r\nping -n 1 -w 200 127.0.0.1 >nul\r\n"
                          "goto loop\r\n")
    else:
        chatty = tmp_path / "cdexp"
        chatty.write_text("#!/bin/sh\nwhile true; do echo starting; sleep 0.2; done\n")
        chatty.chmod(0o755)
    monkeypatch.setattr(process, "STARTUP_SECONDS", 1.0)
    server = process.CdexpServer(executable=str(chatty), watch_parent=False)
    started = time.monotonic()
    with pytest.raises(process.CdexpStartError, match="no session URL"):
        server.connection()
    assert time.monotonic() - started < 3
