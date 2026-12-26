"""The numbers that job IDs start with, each block of them reserved for one server.

Two MCP servers must never give one job ID: a job of the one would be taken for the other's (security review, acf_acfabb6a).
Time and random digits made that unlikely; the owner decided on 2026-12-25 to rule it out. So each server reserves its numbers
in a record that outlasts it, one for each account on a computer, and starts no cdexp gui where it cannot. The record holds one
number, the end of the last block given out, and nothing of a case.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Callable

from . import privateroot

STATE_ENV = "CDEXP_MCP_STATE_DIR"
RECORD = "job-numbers.sqlite"
WAIT_SECONDS = 10.0  # for another server that is reserving its own: that takes milliseconds


class NumbersError(RuntimeError):
    """No numbers were reserved, so none may be used."""


def folder() -> Path:
    """$CDEXP_MCP_STATE_DIR, else one directly in the account's home. Not where a program's data goes on each system: on Windows a
    packaged app (MSIX) can be given an AppData of its own, and a server started by one would keep another record (RTX); on
    Linux the folders above it are often writable by a group, as a umask of 0002 makes them, which reserve() refuses."""
    configured = os.environ.get(STATE_ENV)
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute():  # it would be another record for each folder that a server is started in
            raise NumbersError(f"{STATE_ENV} is not an absolute path")
        return path
    return Path.home().resolve() / ".clouddiskexplorer-mcp"  # some systems' /home is a link, and reserve() refuses links


def reserve(first: Callable[[], int], room: int) -> tuple[int, int]:
    """(start, end): the numbers past start, up to end, are this caller's alone. start is first(), or the end of the last
    block reserved where that is higher, as after the clock was set back. NumbersError where it cannot be recorded."""
    try:
        where = folder()
        where.mkdir(mode=0o700, exist_ok=True)
        # Another account that could change the record could have a block given out again, or hold its lock. mkdir makes a new
        # folder private, and says nothing of one that is there (ASUS).
        privateroot.check(where, [RECORD])
        record = sqlite3.connect(where / RECORD, timeout=WAIT_SECONDS, isolation_level=None)
        try:
            record.execute("PRAGMA fullfsync = ON")  # macOS: on the disk itself before the numbers are used
            record.execute("PRAGMA synchronous = FULL")
            record.execute("BEGIN IMMEDIATE")  # one server at a time, from the look to the commit
            record.execute("CREATE TABLE IF NOT EXISTS reserved (one INTEGER PRIMARY KEY CHECK (one = 1), until TEXT NOT NULL)")
            row = record.execute("SELECT until FROM reserved").fetchone()
            start = max(first(), int(row[0]) if row else 0)
            record.execute("INSERT OR REPLACE INTO reserved VALUES (1, ?)", (str(start + room),))
            record.execute("COMMIT")
        finally:
            record.close()  # without a COMMIT, nothing is kept
    except privateroot.NotPrivate as exc:
        raise NumbersError(f"the record of job numbers must be where no other account can change it: {exc}") from None
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        if isinstance(exc, NumbersError):
            raise
        why = getattr(exc, "strerror", None) or (str(exc) if isinstance(exc, sqlite3.Error) else type(exc).__name__)
        raise NumbersError(f"the record of job numbers cannot be used ({why})") from None
    return start, start + room
