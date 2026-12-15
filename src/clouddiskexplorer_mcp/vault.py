"""Secrets from 1Password, each use approved by a person in a macOS dialog.

An agent names a secret only by its 1Password reference (op://Agents/cdexp-web01/password). The value never
reaches the agent: this server reads it with `op-agents read`, hands it to cdexp in a request body (never on a
command line, which other local users can see), and removes it from anything cdexp answers. cdexp holds it in
memory only (a transient disk, an unsaved unlock), so 1Password stays the one place it is stored.

Every read is approved first in a native dialog on the Mac, which shows the operation, the reference and the
agent's stated purpose. The model cannot see or answer it, and no MCP client setting can: Deny is the default
button, and nobody answering within two minutes is a Deny.

Off unless a person sets CDEXP_MCP_SECRET_PREFIX, the start every usable reference must have (for example
op://Agents/cdexp-), so an agent can never ask for a secret outside it.
"""

from __future__ import annotations

import getpass
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote, unquote

PREFIX_ENV = "CDEXP_MCP_SECRET_PREFIX"
OP_ENV = "CDEXP_MCP_OP"
OP_DEFAULT = "~/.local/bin/op-agents"
APPROVAL_SECONDS = 120
DENY_COOLDOWN = 30.0  # after a Deny, no dialog for this long: an agent cannot wear a person down with prompts
# vault/item/field, or vault/item/section/field; 1Password's own characters, no query (?attribute=otp)
_REF = re.compile(r"op://[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(/[A-Za-z0-9_. -]+){1,2}")
_TITLE = re.compile(r"[A-Za-z0-9_.-]{1,100}")

_denied_at: float | None = None  # review D-302: no denial yet (0.0 had refused within 30 s of the clock's zero)


class SecretError(Exception):
    pass


def prefix() -> str:
    value = os.environ.get(PREFIX_ENV, "")
    if not value:
        raise SecretError(f"secrets are off: a person turns them on by setting {PREFIX_ENV} (for example "
                          "op://Agents/cdexp-) in this MCP server's configuration")
    if not re.fullmatch(r"op://[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]*", value):
        raise SecretError(f"{PREFIX_ENV} must be the start of a 1Password reference, such as op://Agents/cdexp-")
    return value


def check_ref(ref: str) -> str:
    ref = ref.strip()
    if not _REF.fullmatch(ref):
        raise SecretError("not a 1Password reference of the form op://VAULT/ITEM/FIELD (letters, digits, _ . - only)")
    start = prefix()
    if not ref.startswith(start):
        raise SecretError(f"only references starting with {start} may be used")
    return ref


def _shown(text: str, limit: int = 600) -> str:
    """Agent text for the dialog: control and format characters escaped, and cut short."""
    text = "".join(c.encode("unicode_escape").decode("ascii") if unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp")
                   else c for c in text)
    return text if len(text) <= limit else text[:limit] + "…"


_DIALOG = """on run argv
  set answer to display dialog (item 1 of argv) with title "Cloud Disk Explorer MCP: use a secret?" ¬
    buttons {"Deny", "Approve"} default button "Deny" cancel button "Deny" with icon caution ¬
    giving up after (item 2 of argv as integer)
  if gave up of answer then return "timeout"
  return button returned of answer
end run"""


def approve(operation: str, ref: str | list[str], purpose: str) -> bool:
    """Ask the person at the Mac. True only for a click on Approve."""
    global _denied_at
    if _denied_at is not None and time.monotonic() - _denied_at < DENY_COOLDOWN:
        raise SecretError("a secret was just denied: wait half a minute before asking again")
    # Owner decision 2026-12-03 (unlock-passwords): several references, each already checked (check_ref), in one dialog.
    refs = [ref] if isinstance(ref, str) else list(ref)
    named = ("the 1Password secret" if len(refs) == 1 else f"these {len(refs)} 1Password secrets, tried in order")
    message = (f"An AI agent asks to {_shown(operation, 300)}, using {named}\n\n" + "\n".join(refs) + "\n\n"
               f"Its stated purpose (its own words, not verified):\n{_shown(purpose)}\n\n"
               "Approve only if you expected this. The agent never sees the secret.")
    try:
        done = subprocess.run(["/usr/bin/osascript", "-e", _DIALOG, message, str(APPROVAL_SECONDS)],
                              capture_output=True, text=True, timeout=APPROVAL_SECONDS + 15)
    except (OSError, subprocess.TimeoutExpired):
        raise SecretError("the approval dialog could not be shown (this needs macOS, with someone logged in)") from None
    approved = done.returncode == 0 and done.stdout.strip() == "Approve"
    if not approved:
        _denied_at = time.monotonic()
    return approved


def _op() -> str:
    return str(Path(os.environ.get(OP_ENV, OP_DEFAULT)).expanduser())


def read(ref: str) -> bytes:
    """The secret's value, read by op-agents. Its stderr is not passed on: only that the read failed."""
    try:
        done = subprocess.run([_op(), "read", "--no-newline", ref], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SecretError(f"op-agents could not be run ({type(exc).__name__})") from None
    if done.returncode != 0 or not done.stdout:
        raise SecretError(f"1Password did not give {ref} (op-agents exited {done.returncode}): check the reference")
    return done.stdout


def redact(text: str, secret: str) -> str:
    """`text` with the secret removed, whatever its length, and each longer piece of it (a URL's query, path or
    signature), also percent-decoded."""
    if not secret:
        raise SecretError("an empty secret")
    # Engineering review D-302: also percent-encoded, as a URL carrying it would write it.
    forms = {secret, unquote(secret), quote(secret, safe=""), quote(secret)}
    pieces = {p for form in forms for p in re.split(r"[?&#=]", form) if len(p) >= 8}
    for piece in sorted(forms | pieces, key=len, reverse=True):
        text = text.replace(piece, "[secret]")
    return text


def redact_all(value, secret: str):
    """Every string in a decoded JSON value (keys too) redacted: redacting its JSON text would miss a secret
    that JSON escapes (a quote, a backslash, a non-ASCII character)."""
    if isinstance(value, str):
        return redact(value, secret)
    if isinstance(value, list):
        return [redact_all(v, secret) for v in value]
    if isinstance(value, dict):
        return {redact(str(k), secret): redact_all(v, secret) for k, v in value.items()}
    return value


# -- storing a secret: `clouddiskexplorer-mcp store-secret TITLE`, run by a person in a terminal --------------

def store_main(argv: list[str]) -> int:
    """Read a secret at a hidden prompt (or a file's bytes, base64, for a BEK or LUKS key file) and save it in
    the Agents vault. The value goes to op-agents on its stdin, in an item template, never on a command line."""
    import argparse
    import base64

    parser = argparse.ArgumentParser(prog="clouddiskexplorer-mcp store-secret", description=store_main.__doc__)
    parser.add_argument("title", help="item title, for example cdexp-web01 (letters, digits, _ . - only)")
    parser.add_argument("--file", help="store this file's bytes, base64 (BitLocker .BEK, LUKS key file)")
    parser.add_argument("--vault", default="Agents")
    args = parser.parse_args(argv)
    if not _TITLE.fullmatch(args.title):
        parser.error("the title may hold only letters, digits, _ . and -")
    if args.file:
        value = base64.b64encode(Path(args.file).read_bytes()).decode("ascii")
    else:
        value = getpass.getpass("Secret (SAS URL, password or recovery key; not shown): ")
        if not value or value != getpass.getpass("Again, to confirm: "):
            print("not stored: empty, or the two did not match", file=sys.stderr)
            return 1
    template = {"title": args.title, "category": "PASSWORD",
                "fields": [{"id": "password", "type": "CONCEALED", "purpose": "PASSWORD", "label": "password",
                            "value": value}]}
    done = subprocess.run([_op(), "item", "create", "--vault", args.vault, "--format", "json", "-"],
                          input=json.dumps(template).encode(), capture_output=True)
    del value, template
    if done.returncode != 0:
        print(f"op-agents could not store it (exit {done.returncode})", file=sys.stderr)
        return done.returncode
    print(f"stored. Agents name it as op://{args.vault}/{args.title}/password")
    return 0
