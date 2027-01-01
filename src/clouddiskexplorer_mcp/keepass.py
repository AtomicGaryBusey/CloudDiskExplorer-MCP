"""Secrets from a KeePass database, read with KeePassXC's own keepassxc-cli (the owner's decision of 2026-12-31: a database for
these secrets alone, opened with a key file, no password). Each use is approved first, as a 1Password one is (vault.approve).

keepassxc-cli cannot use a database that is open in the KeePassXC app, so the key file is what opens it: whoever can read both
files has every secret in them. A key file that another account can read is refused (not checked on Windows, where its folder's
permissions decide). Nothing secret is on the command line: it names the two files, the entry and the field.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from pathlib import Path

DB_ENV, KEY_ENV, CLI_ENV = "CDEXP_MCP_KEEPASS_DB", "CDEXP_MCP_KEEPASS_KEY", "CDEXP_MCP_KEEPASS_CLI"
START = "keepass://"
# keepass://[GROUP/...]ENTRY/FIELD; no part starts with "-", which keepassxc-cli would take for an option
REF = re.compile(r"keepass://(?:[A-Za-z0-9_.][A-Za-z0-9_. -]*/){1,8}[A-Za-z0-9_.][A-Za-z0-9_. -]*")
PREFIX = re.compile(r"keepass://(?:[A-Za-z0-9_.][A-Za-z0-9_. -]*/)*(?:[A-Za-z0-9_.][A-Za-z0-9_. -]*)?")
CLI_PLACES = ("/Applications/KeePassXC.app/Contents/MacOS/keepassxc-cli", "/usr/bin/keepassxc-cli")
SECONDS = 60


class KeePassError(Exception):
    pass


def _file(name: str, what: str) -> Path:
    path = Path(os.environ.get(name) or "")
    if not path.is_absolute():
        raise KeePassError(f"{name} must give the full path of {what}")
    return path


def _cli() -> str:
    """The program, never searched for along PATH."""
    if os.environ.get(CLI_ENV):
        return str(_file(CLI_ENV, "keepassxc-cli"))
    for place in CLI_PLACES:
        if sys.platform != "win32" and os.access(place, os.X_OK):
            return place
    raise KeePassError(f"{CLI_ENV} must give the full path of keepassxc-cli, which comes with KeePassXC")


def command(ref: str) -> list[str]:
    """What reads `ref` (already checked), once everything it needs is there."""
    db, key = _file(DB_ENV, "the KeePass database"), _file(KEY_ENV, "the database's key file")
    try:
        for path, name in ((db, DB_ENV), (key, KEY_ENV)):
            found = path.stat()
            if not stat.S_ISREG(found.st_mode):
                raise KeePassError(f"{name} does not name a file")
    except OSError as exc:
        raise KeePassError(f"{name}'s file cannot be read ({type(exc).__name__})") from None
    if sys.platform != "win32" and found.st_mode & 0o077:  # the key's, the last one looked at
        raise KeePassError("the key file can be read or changed by other accounts of this computer: make it yours alone (chmod 600)")
    entry, _, field = ref.removeprefix(START).rpartition("/")
    return [_cli(), "show", "-q", "-s", "--no-password", "-k", str(key), "-a", field, str(db), entry]


def read(ref: str) -> bytes:
    """The field's value. keepassxc-cli ends it with one line end, which is not the secret's. Its errors are not passed on."""
    try:
        done = subprocess.run(command(ref), stdin=subprocess.DEVNULL, capture_output=True, timeout=SECONDS)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise KeePassError(f"keepassxc-cli could not be run ({type(exc).__name__})") from None
    value = done.stdout
    for end in (b"\r\n", b"\n"):
        if value.endswith(end):
            value = value[:-len(end)]
            break
    if done.returncode != 0 or not value:
        raise KeePassError(f"KeePassXC did not give {ref} (keepassxc-cli exited {done.returncode}): check the entry and the field, "
                           "and that the key file alone opens the database")
    return value
