"""Secrets from 1Password (or a KeePass database: keepass.py), each use approved by a person: in a dialog on macOS, with Windows Hello, or with polkit on Linux.

An agent names a secret only by its 1Password reference (op://VAULT/cdexp-disk1/password). The value never
reaches the agent: this server reads it with `op-agents read`, hands it to cdexp in a request body (never on a
command line, which other local users can see), and removes it from anything cdexp answers. cdexp holds it in
memory only (a transient disk, an unsaved unlock), so 1Password stays the one place it is stored.

Every read is approved first in the system's own prompt, which shows the operation, the reference and the agent's stated
purpose. The model cannot see or answer it, and no MCP client setting can. On the Mac Deny is the default button; on Windows
the person gives their PIN, finger or face (hello.py; the owner's decision of 2026-12-31, as another program can click a
message box there); on a Linux desktop, their account's password in polkit's prompt (the owner's decision of the same day, as
another program can click an ordinary dialog there too). Nobody answering within two minutes is a Deny. Elsewhere, refused.

Off unless a person sets CDEXP_MCP_SECRET_PREFIX, the start every usable reference must have (for example
op://VAULT/cdexp-), so an agent can never ask for a secret outside it.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote, unquote

from . import keepass, textutil

PREFIX_ENV = "CDEXP_MCP_SECRET_PREFIX"
OP_ENV = "CDEXP_MCP_OP"
OP_DEFAULT = "~/.local/bin/op-agents"
APPROVAL_SECONDS = 120
DENY_COOLDOWN = 30.0  # after a Deny, no dialog for this long: an agent cannot wear a person down with prompts
# vault/item/field, or vault/item/section/field; 1Password's own characters, no query (?attribute=otp)
_REF = re.compile(r"op://[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(/[A-Za-z0-9_. -]+){1,2}")
_TITLE = re.compile(r"[A-Za-z0-9_.-]{1,100}")

# A part of only dots (and spaces) is no name: a program that reads ".." as "the folder above" would leave the prefix. keepassxc-cli
# 2.8.0 takes it as it stands and finds nothing (tried, 2027-01-01); what may be used is not left to that (the outside review).
_DOTS = re.compile(r"(?:^|/)[. ]+(?:/|$)")

_ask_platform = sys.platform  # which prompt asks (the tests set it)
_denied_at: float | None = None  # review D-302: no denial yet (0.0 had refused within 30 s of the clock's zero)


class SecretError(Exception):
    pass


def prefix() -> str:
    value = os.environ.get(PREFIX_ENV, "")
    if not value:
        raise SecretError(f"secrets are off: a person turns them on by setting {PREFIX_ENV} (for example "
                          "op://VAULT/cdexp-) in this MCP server's configuration")
    if _DOTS.search(value):
        raise SecretError(f"{PREFIX_ENV} has a part of only dots, which names nothing")
    if value.startswith(keepass.START):
        if not keepass.PREFIX.fullmatch(value):
            raise SecretError(f"{PREFIX_ENV} must be the start of a KeePass reference, such as keepass://cdexp-")
        return value
    if not re.fullmatch(r"op://[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]*", value):
        raise SecretError(f"{PREFIX_ENV} must be the start of a 1Password or KeePass reference, such as op://VAULT/cdexp- or "
                          "keepass://cdexp-")
    return value


def check_ref(ref: str) -> str:
    ref = ref.strip()
    if not _REF.fullmatch(ref) and not keepass.REF.fullmatch(ref):
        raise SecretError("not a 1Password reference of the form op://VAULT/ITEM/FIELD, nor a KeePass one of the form "
                          "keepass://ENTRY/FIELD (letters, digits, _ . - only)")
    if _DOTS.search(ref):
        raise SecretError("not a reference: a part of only dots names nothing")
    start = prefix()
    # A KeePass entry may lie in groups, so its own part must have the start: keepass://cases/cdexp-a is a field of "cases".
    if not (ref.rpartition("/")[0] if ref.startswith(keepass.START) else ref).startswith(start):
        raise SecretError(f"only references starting with {start} may be used")
    return ref


def _quoted(purpose: str, limit: int = 600) -> str:
    """The agent's purpose in quotation marks that it cannot close itself, with any other mark that looks like one made plain."""
    return "\u201c" + _shown(_QUOTES.sub('"', purpose), limit) + "\u201d"


_QUOTES = re.compile("[\u201c-\u201f\u00ab\u00bb\u2033\u2036\u275d\u275e\u2760\u301d-\u301f\uff02\u02ba\u02ee\u05f4\u2039\u203a\u300a-\u300f\ufe41-\ufe44\uff62\uff63]")


def _shown(text: str, limit: int = 600) -> str:
    """Agent text for the dialog: what draws nothing, moves the text or draws over its neighbours is escaped, and it is cut short
    (ZGX's review: spaces but the plain one, letters with no ink, a third mark on one letter, lone surrogates; and a mark with no
    letter before it, which would be drawn on the quotation mark). An escape is never cut in two."""
    out, marks, room = [], 2, limit
    for c in text:
        kind = unicodedata.category(c)
        marks = marks + 1 if kind in ("Mn", "Me") else 0
        hidden = kind in ("Cc", "Cf", "Cs", "Zl", "Zp") or kind == "Zs" and c != " " or textutil.BLANK.match(c) or marks > 2
        piece = c.encode("unicode_escape").decode("ascii") if hidden else c
        room -= len(piece)
        if room < 0:
            return "".join(out) + "…"
        out.append(piece)
    return "".join(out)


_DIALOG = """on run argv
  set answer to display dialog (item 1 of argv) with title "Cloud Disk Explorer MCP: use a secret?" ¬
    buttons {"Deny", "Approve"} default button "Deny" cancel button "Deny" with icon caution ¬
    giving up after (item 2 of argv as integer)
  if gave up of answer then return "timeout"
  return button returned of answer
end run"""


def approve(operation: str, ref: str | list[str], purpose: str) -> bool:
    """Ask the person at the computer. True only where they approve."""
    global _denied_at
    if _denied_at is not None and time.monotonic() - _denied_at < DENY_COOLDOWN:
        raise SecretError("a secret was just denied: wait half a minute before asking again")
    # Owner decision 2026-12-03 (unlock-passwords): several references, each already checked (check_ref), in one dialog.
    refs = [ref] if isinstance(ref, str) else list(ref)
    try:  # what the reading needs is looked at before the person is asked
        for one in refs:
            if one.startswith(keepass.START):
                keepass.command(one)
            elif _ask_platform == "win32":
                _op()
    except keepass.KeePassError as exc:
        raise SecretError(str(exc)) from None
    keeper = "KeePass" if refs[0].startswith(keepass.START) else "1Password"  # one prefix, so one keeper
    named = (f"the {keeper} secret" if len(refs) == 1 else f"these {len(refs)} {keeper} secrets, in order")
    message = (f"An AI agent asks to {_shown(operation, 300)}, using {named}:\n" + "\n".join(refs) + "\n\n"
               f"Its stated purpose (its own words, not verified):\n{_quoted(purpose)}\n\n"
               "Approve only if you expected this.")
    if _ask_platform == "win32":
        approved = _ask_hello(message)
    elif _ask_platform == "darwin":
        approved = _ask_mac(message)
    elif _ask_platform == "linux":
        if len(", ".join(refs)) > POLKIT_REFS_MAX:
            raise SecretError(TOO_LONG)
        approved = _ask_polkit({"operation": _shown(operation, 300), "secret": ", ".join(refs),
                                "purpose": f"\n\n{_quoted(purpose, 200)}\n\n"})
    else:
        raise SecretError("secrets are refused on this system: a person approves each use, and this server can ask one on "
                          "macOS, Windows and Linux only")
    if not approved:
        _denied_at = time.monotonic()
    return approved


def _ask_mac(message: str) -> bool:
    try:
        done = subprocess.run(["/usr/bin/osascript", "-e", _DIALOG, message, str(APPROVAL_SECONDS)],
                              capture_output=True, text=True, timeout=APPROVAL_SECONDS + 15)
    except (OSError, subprocess.TimeoutExpired):
        raise SecretError("the approval dialog could not be shown (someone must be logged in at this Mac)") from None
    return done.returncode == 0 and done.stdout.strip() == "Approve"


HELLO_CANNOT = {"DeviceNotPresent": "this computer has no Windows Hello", "NotConfiguredForUser": "Windows Hello is not set up "
                "for this account (Settings, Accounts, Sign-in options: a PIN is enough)", "DisabledByPolicy": "a policy turns "
                "Windows Hello off here", "DeviceBusy": "Windows Hello is busy: try again shortly"}


HELLO = [sys.executable, "-I", "-m", "clouddiskexplorer_mcp.hello"]
HELLO_MORE = 30  # past the two minutes: its 10 s for what Windows Hello can do here, and a slow start
HELLO_BUSY = ("not asked: Windows' prompt for another request is still on the screen (one whose two minutes were up stays there, "
              "refused). The person at the computer must close it first (Cancel)")
_leftover: list[subprocess.Popen[bytes]] = []  # each hello.py with such a prompt: it ends when the prompt is gone


def _hello_process(sent: bytes, seconds: float) -> tuple[int, bytes]:
    """hello.py's exit code and what it printed. After its "timeout" it is left running; hello.MUTEX says so to the next."""
    _leftover[:] = [one for one in _leftover if one.poll() is None]
    process = subprocess.Popen(HELLO, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert process.stdin and process.stdout
    pipe, said = process.stdout, []

    def read() -> None:
        with pipe:
            first = pipe.readline()
            said.append(first if first.strip() == b"timeout" else first + pipe.read())
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        with process.stdin as stdin:
            stdin.write(sent)
    except OSError:  # it ended without reading: what it printed, or nothing, says the rest
        pass
    reader.join(seconds)
    if said and said[0].strip() == b"timeout":
        _leftover.append(process)
        return 1, said[0]
    try:
        if not said:
            raise subprocess.TimeoutExpired(HELLO, seconds)
        return process.wait(10), said[0]
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise


def _ask_hello(message: str) -> bool:
    """Windows Hello's prompt, in a process of its own; the agent's words go to it on stdin. Only its "Verified", with exit
    code 0, approves. Where nobody could be asked, that is said (SecretError) and is no denial."""
    try:
        code, out = _hello_process(json.dumps({"message": message, "seconds": APPROVAL_SECONDS}).encode(),
                                   APPROVAL_SECONDS + HELLO_MORE)
    except subprocess.TimeoutExpired:
        return False
    except OSError:
        raise SecretError("Windows Hello's prompt could not be started") from None
    answer = out.decode("ascii", "replace").strip()
    if answer == "TooLong":
        raise SecretError(TOO_LONG)
    if answer == "Busy":
        raise SecretError(HELLO_BUSY)
    if answer in HELLO_CANNOT:
        raise SecretError(f"nobody could be asked to approve: {HELLO_CANNOT[answer]}")
    if answer == "failed" or not answer:
        raise SecretError("Windows Hello's prompt could not be shown: this needs Windows 11, with someone signed in at its screen")
    return code == 0 and answer == "Verified"


TOO_LONG = ("not asked: the request is too long to be shown whole to the person who approves it. Ask for fewer secrets at a time, "
            "or for one with a shorter name, or give a shorter purpose")
POLKIT_REFS_MAX = 400
POLKIT_ACTION = "io.github.atomicgarybusey.clouddiskexplorer-mcp.use-secret"
# The text is fixed here and the agent's words are values put into it: polkit expands no $(name) inside a value. The message is one
# line with no entity: polkit's reader keeps only the last piece that its XML parser gives it (ZGX). Values can hold line ends.
POLKIT_POLICY = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <action id="{action}">
    <description>Let an AI agent use a secret through Cloud Disk Explorer MCP</description>
    <message>An AI agent asks to $(operation), using the secret $(secret). Its stated purpose (its own words, not verified):$(purpose)Give your password only if you expected this.</message>
    <defaults>
      <allow_any>no</allow_any>
      <allow_inactive>no</allow_inactive>
      <allow_active>auth_self</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.owner">unix-user:{uid}</annotate>
  </action>
</policyconfig>
"""
POLKIT_SETUP = ("run `clouddiskexplorer-mcp polkit-policy` as the account that runs this server; an administrator puts what it "
                f"prints in /usr/share/polkit-1/actions/{POLKIT_ACTION}.policy")


# For busctl and pkcheck: DBUS_SYSTEM_BUS_ADDRESS would send them to another bus, where a false service could say yes.
POLKIT_ENV = {"LC_ALL": "C.UTF-8"}


def _password_asked() -> bool:
    """Whether this account has a password to ask for. Without one, GNOME's prompt is a button, which a program can click."""
    service = "org.freedesktop.Accounts"
    busctl = ["/usr/bin/busctl", "--system", "--timeout=10"]
    try:
        found = subprocess.run([*busctl, "call", service, "/org/freedesktop/Accounts", service, "FindUserById", "x",
                                str(os.getuid())], capture_output=True, text=True, timeout=15, env=POLKIT_ENV)
        path = re.fullmatch(r'o "(/org/freedesktop/Accounts/User[0-9]+)"', found.stdout.strip())
        if found.returncode or path is None:
            return False
        mode = subprocess.run([*busctl, "get-property", service, path[1], f"{service}.User", "PasswordMode"],
                              capture_output=True, text=True, timeout=15, env=POLKIT_ENV)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return mode.returncode == 0 and mode.stdout.strip() == "i 0"


def _ask_polkit(details: dict[str, str]) -> bool:
    """polkit's prompt, which takes this account's password. Asked first without leave to prompt: only "a password is needed"
    goes on, so a rule or a remembered answer that approves with nobody asked is refused."""
    if not _password_asked():
        raise SecretError("nobody can be asked to approve: whether this account has a password could not be read from the "
                          "system's accounts service, or it has none")
    try:
        start = Path("/proc/self/stat").read_text().rpartition(")")[2].split()[19]  # field 22: this process, not a later one
        ask = ["/usr/bin/pkcheck", "--action-id", POLKIT_ACTION, "--process", f"{os.getpid()},{start},{os.getuid()}"]
        for name, value in details.items():
            ask += ["--detail", name, value]
        needed = subprocess.run(ask, capture_output=True, text=True, timeout=15, env=POLKIT_ENV).returncode
        if needed == 0:
            raise SecretError("refused: polkit approves this here with nobody asked (a rule of this computer's, or the server runs "
                              "as root)")
        if needed != 2:
            raise SecretError(f"nobody could be asked to approve: this needs polkit, its policy file, and someone signed in at "
                              f"this computer's desktop. For the file, {POLKIT_SETUP}")
        done = subprocess.run([*ask, "--allow-user-interaction"], capture_output=True, text=True, timeout=APPROVAL_SECONDS,
                              env=POLKIT_ENV)
    except subprocess.TimeoutExpired:
        return False  # pkcheck is ended, and polkit closes its prompt (seen on GNOME; on a locked screen, only after it is unlocked)
    except (OSError, IndexError):
        raise SecretError("polkit's prompt could not be started") from None
    if done.returncode == 2:
        raise SecretError("nobody could be asked to approve: no desktop here can show polkit's prompt (a server started over SSH "
                          "has none)")
    if done.returncode in (126, 127):
        raise SecretError("nobody could be asked to approve: polkit's prompt failed")
    return done.returncode == 0


def policy_main(argv: list[str] | None = None) -> int:
    """`polkit-policy`: print the policy file for the account that runs this."""
    argparse.ArgumentParser(prog="clouddiskexplorer-mcp polkit-policy", description="Print the polkit policy file that lets this "
                            "account's server ask for approval of a secret on a Linux desktop.").parse_args(argv)
    if _ask_platform != "linux":
        print("polkit-policy is for Linux only", file=sys.stderr)
        return 1
    print(POLKIT_POLICY.format(action=POLKIT_ACTION, uid=os.getuid()), end="")
    return 0


def _op() -> str:
    given = os.environ.get(OP_ENV)
    if _ask_platform == "win32" and not (given and Path(given).is_absolute()):  # no search: it looks in the current folder too
        raise SecretError(f"{OP_ENV} must give the full path of 1Password's op.exe, or of a script that runs it")
    return str(Path(given or OP_DEFAULT).expanduser())


def read(ref: str) -> bytes:
    """The secret's value, read by op-agents (or keepassxc-cli). Its stderr is not passed on: only that the read failed."""
    if ref.startswith(keepass.START):
        try:
            return keepass.read(ref)
        except keepass.KeePassError as exc:
            raise SecretError(str(exc)) from None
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
    import base64

    parser = argparse.ArgumentParser(prog="clouddiskexplorer-mcp store-secret", description=store_main.__doc__)
    parser.add_argument("title", help="item title, for example cdexp-disk1 (letters, digits, _ . - only)")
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
