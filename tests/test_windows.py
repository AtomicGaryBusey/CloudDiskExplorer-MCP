"""Windows: the server must start (no SIGHUP there), stop cdexp (no SIGINT for a child), and refuse export
cleanly (no dir_fd, no statvfs). Run on macOS by standing in for what Windows lacks."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from clouddiskexplorer_mcp import export, process, server as srv

WINDOWS = sys.platform == "win32"
# These stand in for Windows on macOS and Linux by taking away what Windows lacks; on Windows it is already gone,
# and the twins at the end test the real thing there.
STAND_IN = pytest.mark.skipif(WINDOWS, reason="stands in for Windows on macOS and Linux")
ON_WINDOWS = pytest.mark.skipif(not WINDOWS, reason="Windows only")


@STAND_IN
def test_stop_signals_are_those_the_platform_has(monkeypatch):
    names = {signal.Signals(s).name for s in srv._stop_signals()}
    assert {"SIGTERM", "SIGHUP", "SIGINT"} <= names
    monkeypatch.delattr(signal, "SIGHUP")
    monkeypatch.setattr(signal, "SIGBREAK", 21, raising=False)
    assert srv._stop_signals() == [signal.SIGTERM, signal.SIGINT, 21]


@STAND_IN
def test_main_registers_no_missing_signal(monkeypatch):
    monkeypatch.delattr(signal, "SIGHUP")
    seen = []
    monkeypatch.setattr(signal, "signal", lambda signum, handler: seen.append(signum))
    monkeypatch.setattr(srv.mcp, "run", lambda transport: seen.append(transport))
    monkeypatch.setattr("sys.argv", ["clouddiskexplorer-mcp"])
    srv.main()
    assert seen == [signal.SIGTERM, signal.SIGINT, "stdio"]


class _Proc:
    """A child that ignores what Windows refuses, and stops on what Windows does."""
    def __init__(self, stops_on):
        self.calls, self.stops_on, self.done = [], stops_on, False
        self.stdin = self
    def poll(self):
        return 0 if self.done else None
    def close(self):
        self.calls.append("close_stdin")
        self.done = self.done or self.stops_on == "close_stdin"
    def send_signal(self, sig):
        self.calls.append("sigint")
        raise ValueError("Unsupported signal: 2")
    def terminate(self):
        self.calls.append("terminate")
        self.done = self.done or self.stops_on == "terminate"
    def kill(self):
        self.calls.append("kill")
        self.done = True
    def wait(self, timeout=None):
        if not self.done:
            raise subprocess.TimeoutExpired("cdexp", timeout)
        return 0


def _patch_popen(monkeypatch):
    monkeypatch.setattr(subprocess.Popen, "terminate", lambda p: p.terminate())
    monkeypatch.setattr(subprocess.Popen, "kill", lambda p: p.kill())


def test_end_on_windows_closes_stdin_first(monkeypatch):
    _patch_popen(monkeypatch)
    monkeypatch.setattr(os, "name", "nt")
    proc = _Proc("close_stdin")
    process._end(proc)
    assert proc.calls == ["close_stdin"]


def test_end_goes_on_past_a_step_the_platform_refuses(monkeypatch):
    _patch_popen(monkeypatch)
    monkeypatch.setattr(os, "name", "posix")
    proc = _Proc("terminate")
    process._end(proc)  # send_signal(SIGINT) raises ValueError, as on Windows: terminate still runs
    assert proc.calls == ["sigint", "terminate", "close_stdin"]  # last: for a cdexp behind a wrapper script


def test_end_on_windows_falls_back_to_terminate_then_kill(monkeypatch):
    _patch_popen(monkeypatch)
    monkeypatch.setattr(os, "name", "nt")
    proc = _Proc("kill")
    process._end(proc)
    assert proc.calls == ["close_stdin", "terminate", "kill"]


@STAND_IN
def test_free_space_without_statvfs(monkeypatch, tmp_path):
    usage = shutil.disk_usage(tmp_path)  # read before statvfs goes: on macOS disk_usage uses it
    monkeypatch.delattr(os, "statvfs")
    monkeypatch.setattr(export.shutil, "disk_usage", lambda where: usage if where == tmp_path else None)
    assert export.free_space(tmp_path) == usage.free
    assert export.free_space(0) is None  # an open file's filesystem is not known there


@STAND_IN
def test_export_refused_without_dir_fd_or_handles(monkeypatch, tmp_path):
    # Since the owner's decision of 2026-12-03 Windows exports by handle (winfs): only a platform with neither is
    # refused.
    monkeypatch.setenv(export.ROOT_ENV, str(tmp_path))
    assert export.root() == tmp_path.resolve()
    monkeypatch.setattr(export, "HANDLES_SUPPORTED", False)
    with pytest.raises(export.ExportError, match="not offered on this platform"):
        export.root()
    assert list(tmp_path.iterdir()) == []


@STAND_IN
def test_dir_fd_supported_here():
    assert export.DIR_FD_SUPPORTED and export.HANDLES_SUPPORTED  # macOS and Linux: export stays on, by dir_fd
    assert export._win is None


@ON_WINDOWS
def test_windows_stop_signals():
    assert srv._stop_signals() == [signal.SIGTERM, signal.SIGINT, signal.SIGBREAK]


@ON_WINDOWS
def test_windows_exports_by_handle(monkeypatch, tmp_path):
    assert not export.DIR_FD_SUPPORTED and export.HANDLES_SUPPORTED and export._win is not None
    monkeypatch.setenv(export.ROOT_ENV, str(tmp_path))
    assert export.root() == tmp_path.resolve()


@ON_WINDOWS
def test_windows_free_space_uses_disk_usage(tmp_path):
    assert not hasattr(os, "statvfs")
    assert export.free_space(tmp_path) == shutil.disk_usage(tmp_path).free
    assert export.free_space(0) is None
