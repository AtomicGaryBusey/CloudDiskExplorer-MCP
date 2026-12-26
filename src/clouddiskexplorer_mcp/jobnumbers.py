"""The numbers that job IDs start with, each block of them reserved for one server.

Two MCP servers must never give one job ID: a job of the one would be taken for the other's (security review, acf_acfabb6a).
Time and random digits made that unlikely; the owner decided on 2026-12-25 to rule it out. So each server reserves its numbers
in a record that outlasts it, one for each account on a computer, and starts no cdexp gui where it cannot. The record holds one
number, the end of the last block given out, and nothing of a case.
"""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Callable

from . import privateroot

STATE_ENV = "CDEXP_MCP_STATE_DIR"
RECORD = "job-numbers.sqlite"
WAIT_SECONDS = 10.0  # for another server that is reserving its own: that takes milliseconds

TABLE = "CREATE TABLE reserved (one INTEGER PRIMARY KEY CHECK (one = 1), until TEXT NOT NULL)"
UNTIL = re.compile("[1-9][0-9]{0,99}")  # as str() writes a number
DAMAGED = "(which numbers were given out is not known, so it is not begun again)"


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
        start = None if os.path.lexists(where / RECORD) else _begin(where, first, room)
        if start is None:
            start = _go_on(where / RECORD, first, room)
    except privateroot.NotPrivate as exc:
        raise NumbersError(f"the record of job numbers must be where no other account can change it: {exc}") from None
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        if isinstance(exc, NumbersError):
            raise
        why = getattr(exc, "strerror", None) or (str(exc) if isinstance(exc, sqlite3.Error) else type(exc).__name__)
        raise NumbersError(f"the record of job numbers cannot be used ({why})") from None
    return start, start + room


def _open(path: Path) -> sqlite3.Connection:
    record = sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True, timeout=WAIT_SECONDS, isolation_level=None)
    record.execute("PRAGMA fullfsync = ON")  # macOS: on the disk itself before the numbers are used
    record.execute("PRAGMA synchronous = FULL")
    return record


def _begin(where: Path, first: Callable[[], int], room: int) -> int | None:
    """Make the record, with this caller's block in it: its start. None where another server's came first. It gets its name
    only when it is whole, and never in another's place: so a record that is there and not whole was damaged, and is not one
    that a server was still making, or had stopped making."""
    if os.path.lexists(where / f"{RECORD}-journal"):  # SQLite's, beside a record that was there
        if os.path.lexists(where / RECORD):  # another server's, made since the look before this, which it is writing to
            return None
        raise NumbersError(f"the record of job numbers is gone, and what SQLite kept beside it is still there {DAMAGED}")
    new = where / f"{RECORD}.{os.urandom(8).hex()}.new"
    try:
        os.close(os.open(new, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))  # SQLite would let other accounts read it (ZGX)
        record = _open(new)
        try:
            start = first()
            record.execute("BEGIN IMMEDIATE")
            record.execute(TABLE)
            record.execute("INSERT INTO reserved VALUES (1, ?)", (str(start + room),))
            record.execute("COMMIT")
        finally:
            record.close()
        try:
            if os.name == "nt":
                os.rename(new, where / RECORD)  # Windows: fails where the name is taken
            else:
                os.link(new, where / RECORD)  # a rename would take the other's place
        except FileExistsError:
            return None
        if os.name != "nt":
            held = os.open(where, os.O_RDONLY)
            try:
                os.fsync(held)  # the name too is on the disk before the numbers are used
            finally:
                os.close(held)
        return start
    finally:
        new.unlink(missing_ok=True)


def _go_on(path: Path, first: Callable[[], int], room: int) -> int:
    """The start of the block after the last one in the record that is there. Nothing in it is mended or made anew: what it
    held is what keeps a block from being given out again."""
    record = _open(path)
    try:
        record.execute("BEGIN IMMEDIATE")  # one server at a time, from the look to the commit
        if record.execute("PRAGMA integrity_check").fetchall() != [("ok",)] \
                or record.execute("SELECT type, name, sql FROM sqlite_master").fetchall() != [("table", "reserved", TABLE)]:
            raise NumbersError(f"the record of job numbers is damaged or not one {DAMAGED}")
        row = record.execute("SELECT until FROM reserved").fetchone()  # the only one: integrity_check looks at the CHECK too
        if row is None or not isinstance(row[0], str) or not UNTIL.fullmatch(row[0]):
            raise NumbersError(f"the record of job numbers does not hold its one number {DAMAGED}")
        start = max(first(), int(row[0]))
        record.execute("UPDATE reserved SET until = ?", (str(start + room),))
        record.execute("COMMIT")
    finally:
        record.close()  # without a COMMIT, nothing is kept
    return start
