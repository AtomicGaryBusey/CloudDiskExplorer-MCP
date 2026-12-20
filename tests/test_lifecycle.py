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

if WINDOWS:
    # The process table from a Toolhelp snapshot (by Cloud Disk Explorer (RTX), 2026-12-02): no process is started
    # to read it. Every function declares argtypes and restype (a handle left to ctypes' default int conversion
    # overflows on 64-bit Windows).
    import ctypes
    from ctypes import wintypes

    class _ProcessEntry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    for _name in ("Process32FirstW", "Process32NextW"):
        getattr(_k32, _name).argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
        getattr(_k32, _name).restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(ctypes.c_uint64)] * 4
    _k32.GetProcessTimes.restype = wintypes.BOOL
    _TH32CS_SNAPPROCESS = 0x2
    _INVALID_HANDLE = wintypes.HANDLE(-1).value


def _snapshot_win() -> dict[int, tuple[int, str]]:
    """{pid: (parent pid, image name)} of every process now."""
    snapshot = _k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snapshot in (None, _INVALID_HANDLE):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(_ProcessEntry)
        table = {}
        more = _k32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            table[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
            more = _k32.Process32NextW(snapshot, ctypes.byref(entry))
        return table
    finally:
        _k32.CloseHandle(snapshot)


def _image_win(pid: int) -> str:
    """The program a pid runs (its image name), or "" when it is gone."""
    return _snapshot_win().get(pid, (0, ""))[1]


def _processes_win() -> dict[int, int]:
    """{pid: parent pid} of every process now."""
    return {pid: parent for pid, (parent, _) in _snapshot_win().items()}


def _created_win(pid: int) -> int | None:
    """A process's creation time (100 ns units), or None where it cannot be read (gone, or not ours to query)."""
    handle = _k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        created, exited, kernel, user = (ctypes.c_uint64() for _ in range(4))
        if not _k32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel),
                                    ctypes.byref(user)):
            return None
        return created.value
    finally:
        _k32.CloseHandle(handle)


def _children_win(pid: int, existed: frozenset[tuple[int, int]] = frozenset()) -> list[int]:
    """Every descendant of `pid` now, children first. On Windows the server is a tree (the console script's
    trampoline, the venv's redirector, the interpreter), and so is its cdexp gui (cdexp.exe, redirector,
    interpreter): what must be gone is all of it, not one pid.

    Windows keeps a process's parent pid after the parent has exited, and reuses pids, so a process whose recorded
    parent is a recycled pid of the tree is not its child (RTX, 2026-12-05: under load its own check script's
    bash.exe and conhost.exe were counted as the server's). A child is taken only where it was created after the
    parent it names; where either time cannot be read it is taken (a survivor is never hidden), unless the same pid
    with the same parent pid was in the process table before the server started (`existed`): RTX, 2026-12-19, a
    SYSTEM process (MicrosoftEdgeUpdate.exe, a day old, not ours to query) whose dead parent's pid the server reused.
    A process of the tree cannot be one: its pid was held by that older process all along."""
    table = _processes_win()
    created = {}

    def when(p):
        if p not in created:
            created[p] = _created_win(p)
        return created[p]

    found, frontier = [], [pid]
    while frontier:
        frontier = [child for child, parent in table.items() if parent in frontier and child not in found
                    and child != pid and (child, parent) not in existed
                    and not (when(child) is not None and when(parent) is not None and when(child) < when(parent))]
        found += frontier
    return found


def _alive_win(pid: int) -> bool:
    """Whether `pid` is still in the process table. (Windows reuses pids; within a test's 10 s that is rare.)"""
    return pid in _processes_win()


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
    if WINDOWS:
        return _alive_win(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _end(pid: int) -> None:
    """Stop a process the test left running: TerminateProcess on Windows (os.kill's SIGTERM there), else SIGKILL."""
    try:
        os.kill(pid, signal.SIGTERM if WINDOWS else signal.SIGKILL)
    except OSError:
        pass  # gone meanwhile


def _start_with_cdexp(env) -> tuple[subprocess.Popen, list[int]]:
    """The server over raw stdio, after a call that starts its cdexp gui; and the pids that must be gone once the
    server stops: the gui's pid on POSIX, every descendant of the server on Windows."""
    if WINDOWS:  # its own process group: a CTRL_BREAK_EVENT reaches only the server
        existed = frozenset(_processes_win().items())  # what ran before the server (RTX, 2026-12-19)
        proc = subprocess.Popen([str(SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=env,
                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    else:  # its own group: a signal reaches only the server
        proc = subprocess.Popen([str(SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=env, start_new_session=True)

    def send(message):
        proc.stdin.write((json.dumps(message) + "\n").encode())
        proc.stdin.flush()

    send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}})
    assert json.loads(proc.stdout.readline())["result"]
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    send({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "cdexp_list_disks", "arguments": {}}})
    assert not json.loads(proc.stdout.readline())["result"].get("isError")
    if WINDOWS:
        tree = _children_win(proc.pid, existed)
        # the server's own redirector and interpreter, and the gui's three: cdexp.exe among them
        assert len(tree) >= 3, tree
        return proc, tree
    children = subprocess.run(["pgrep", "-P", str(proc.pid)], capture_output=True, text=True).stdout.split()
    assert len(children) == 1, children
    return proc, [int(children[0])]


def _stop(proc: subprocess.Popen, how: str) -> None:
    if how == "stdin-eof":
        proc.stdin.close()
    elif not WINDOWS:
        os.kill(proc.pid, getattr(signal, how))
    elif how == "SIGTERM":
        proc.terminate()  # TerminateProcess: no handler runs, as SIGKILL
        proc.stdin.close()  # a client that stops a server so also closes its end of the pipe
    else:  # SIGINT and SIGHUP: a console's Ctrl+Break, which the server handles as SIGBREAK
        os.kill(proc.pid, signal.CTRL_BREAK_EVENT)


def _describe(pids: list[int]) -> str:
    """Each pid's parent and program, for a failure message (RTX, 2026-12-03: an intermittent 3 of 8 left after a
    kill on Windows ARM64 under load, whose programs were not known)."""
    if WINDOWS:
        table = _snapshot_win()
        return ", ".join(f"{pid} (parent {table[pid][0]}, {table[pid][1]})" if pid in table else f"{pid} (gone)"
                         for pid in pids)
    out = subprocess.run(["ps", "-o", "pid=,ppid=,command=", "-p", ",".join(map(str, pids))], capture_output=True,
                         text=True).stdout
    return "; ".join(" ".join(line.split()) for line in out.splitlines()) or "none"


def _wait_gone(pids: list[int], how: str, seen: str = "") -> None:
    deadline = time.monotonic() + 10
    while any(_alive(pid) for pid in pids) and time.monotonic() < deadline:
        time.sleep(0.1)
    left = [pid for pid in pids if _alive(pid)]
    if not left:
        return
    named = _describe(left)
    # RTX's run of 499a407 named one survivor: cdexp's own git.exe (its build stamp's `git status`), gone 1 s after
    # the 10 s wait. A short-lived helper cdexp started is not a cdexp gui left running: on Windows, where every
    # survivor is git.exe, they have the 60 s more to end by themselves, and the test fails only if one outlives that.
    helpers = WINDOWS and all(_image_win(pid).lower() == "git.exe" for pid in left)
    # Still a failure at 10 s; for the record only, whether they go by themselves within another 60 s.
    later = time.monotonic() + 60
    while any(_alive(pid) for pid in left) and time.monotonic() < later:
        time.sleep(0.5)
    after = [pid for pid in left if _alive(pid)]
    if helpers and not after:
        import warnings
        warnings.warn(f"cdexp's git.exe outlived the 10 s wait after {how} and then ended: {named}")
        return
    went = (f"still running 60 s later: {after}" if after else
            f"all gone {60 - max(0.0, later - time.monotonic()):.0f} s after the 10 s wait")
    pytest.fail(f"still running after {how}: {left} of {pids}: {named}; {went}"
                + (f"; at the start, under the server: {seen}" if seen else ""))


@pytest.mark.parametrize("how", ["stdin-eof", "SIGTERM", "SIGHUP", "SIGINT"])
def test_cdexp_gui_is_not_left_running(server_env, how):
    proc, pids = _start_with_cdexp(server_env)
    seen = _describe(pids)  # what each pid was, while all ran: for a failure's message
    try:
        _stop(proc, how)
        proc.wait(timeout=15)
        _wait_gone(pids, how, seen)
    finally:
        for pid in [proc.pid, *pids]:
            if _alive(pid):
                _end(pid)


@pytest.mark.skipif(not process.exits_on_stdin_eof(str(CDEXP)), reason="cdexp before ff519d1 has no "
                                                                      "--exit-on-stdin-eof")
def test_cdexp_gui_stops_even_when_the_server_is_killed(server_env):
    proc, pids = _start_with_cdexp(server_env)
    seen = _describe(pids)
    try:
        if WINDOWS:
            # TerminateProcess of the console script only: no handler runs. uv's trampoline then ends its own
            # children (RTX: a mutant keeping the pipe open still passed); the pipe goes too, as with a dying client
            proc.kill()
            proc.stdin.close()
            proc.stdout.close()
        else:
            os.kill(proc.pid, signal.SIGKILL)  # no handler runs: only the closed pipe can tell cdexp
        proc.wait(timeout=15)
        _wait_gone(pids, "kill", seen)
    finally:
        for pid in pids:
            if _alive(pid):
                _end(pid)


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
    with pytest.raises(process.CdexpStartError) as raised:
        server.connection()
    if WINDOWS and "status 3221225794" in str(raised.value):  # 0xC0000142: Windows could not start the stand-in
        pytest.skip("Windows could not start the stand-in under load (0xC0000142, DLL initialization failed): "
                    "nothing about the timeout was tested (RTX, 2026-12-05)")
    assert "no session URL" in str(raised.value)
    assert time.monotonic() - started < 3


def test_a_process_that_ran_before_the_server_is_not_its_child(monkeypatch):
    """RTX, 2026-12-19: a SYSTEM process whose creation time cannot be read, naming as parent a pid the server reused,
    was counted as the server's. Its pid and parent were in the table before the server started."""
    server, ours, stranger = 29956, 31000, 27260
    monkeypatch.setattr(sys.modules[__name__], "_processes_win", lambda: {server: 1, ours: server, stranger: server})
    monkeypatch.setattr(sys.modules[__name__], "_created_win", lambda pid: None)
    assert _children_win(server, frozenset({(stranger, server)})) == [ours]
    assert sorted(_children_win(server)) == sorted([ours, stranger])  # without the earlier table: taken, as before
