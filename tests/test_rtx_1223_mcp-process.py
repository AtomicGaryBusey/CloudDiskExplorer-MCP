"""How the server runs its cdexp gui: started, lost, started again and stopped (RTX, 2026-12-23). Each case drives a
real process: cdexp itself, or a small stand-in where cdexp must misbehave on command."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from clouddiskexplorer_mcp import process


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

STAND_IN = """import pathlib, sys
here = pathlib.Path(__file__).parent
(here / "args.txt").write_text(" ".join(sys.argv[1:]))
if "--help" in sys.argv:
    print("--exit-on-stdin-eof")
    sys.exit()
if not (here / "silent").exists():
    print("cdexp gui running at http://127.0.0.1:9/#token=abc", flush=True)
sys.stdin.read()  # as gui --exit-on-stdin-eof: until the pipe closes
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
