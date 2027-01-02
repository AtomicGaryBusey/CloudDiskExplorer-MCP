"""Secrets from a KeePass database through keepassxc-cli (the owner's decision of 2026-12-31): a stand-in for the program, no
prompt, no real secret."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

from clouddiskexplorer_mcp import keepass, vault

REF = "keepass://cases/cdexp-disk1/password"
posix = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")


@pytest.fixture
def files(tmp_path, monkeypatch):
    db, key = tmp_path / "secrets.kdbx", tmp_path / "secrets.keyx"
    for path in (db, key):
        path.write_bytes(b"x")
        path.chmod(0o600)
    monkeypatch.setenv(keepass.DB_ENV, str(db))
    monkeypatch.setenv(keepass.KEY_ENV, str(key))
    monkeypatch.setenv(keepass.CLI_ENV, str(tmp_path / "keepassxc-cli"))
    monkeypatch.setenv(vault.PREFIX_ENV, "keepass://cases/cdexp-")
    monkeypatch.setattr(vault, "_denied_at", None)
    monkeypatch.setattr(vault, "_ask_platform", "darwin")
    return db, key, tmp_path


def _run(monkeypatch, out=b"pw\n", code=0, error=None) -> list:
    ran: list = []

    def run(argv, **more):
        ran.append((argv, more))
        if error:
            raise error
        return subprocess.CompletedProcess(argv, code, stdout=out, stderr=b"the value is hunter2")
    monkeypatch.setattr(keepass.subprocess, "run", run)
    return ran


@pytest.mark.parametrize("prefix, refs", [
    ("keepass://cases/cdexp-", ["keepass://cases/cdexp-disk1/" + end for end in (
        "../other/password", "./password", "../../other/password", "../password", "..", ".", "sub/../password", ".. /password", ". ./password", "...")]),
    ("op://Vault/cdexp-", ["op://Vault/cdexp-disk1/" + end for end in ("../password", "./password", "..", ".", "section/..", ".. ")])])
def test_a_part_of_only_dots_never_leaves_the_prefix(files, monkeypatch, prefix, refs):
    """The outside review of 13744f45."""
    monkeypatch.setenv(vault.PREFIX_ENV, prefix)
    for ref in refs:
        with pytest.raises(vault.SecretError, match="only dots"):
            vault.check_ref(ref)
    for end in (".hidden", "a..b", "..x", "x.."):
        assert vault.check_ref(f"{prefix}disk1/{end}") == f"{prefix}disk1/{end}"


@pytest.mark.parametrize("prefix", ["keepass://.", "keepass://cases/cdexp-x/..", "keepass://../cases/cdexp-", "keepass://cases/./cdexp-", "op://../cdexp-", "op://Vault/.."])
def test_a_prefix_with_a_part_of_only_dots_is_refused(files, monkeypatch, prefix):
    monkeypatch.setenv(vault.PREFIX_ENV, prefix)
    with pytest.raises(vault.SecretError, match="only dots"):
        vault.prefix()


def test_only_keepass_references_under_the_prefix(files, monkeypatch):
    assert vault.check_ref(f" {REF} ") == REF
    for ref in ("keepass://cases/other/password", "keepass://cdexp-disk1/password", "keepass://cases/cdexp-a", "op://Vault/cdexp-a/password",
                "keepass://cases/cdexp-a/-k", "keepass://cases/cdexp-a/p\nx", "keepass://cases/cdexp-a//x", "keepass://-k/cdexp-a/p"):
        with pytest.raises(vault.SecretError):
            vault.check_ref(ref)
    for prefix in ("keepass:/x", "keepass://-k", "keepass://a//b"):
        monkeypatch.setenv(vault.PREFIX_ENV, prefix)
        with pytest.raises(vault.SecretError, match="must be the start"):
            vault.check_ref(REF)


@pytest.mark.parametrize("out, value", [(b"pw\n", b"pw"), (b"pw\r\n", b"pw"), (b"pw\n\n", b"pw\n"), (b"pw\n\r\n", b"pw\n"), (b" p w ", b" p w "), (b"\xc3\xa9\n", b"\xc3\xa9")])
def test_the_value_is_read_with_the_key_file_and_nothing_secret_is_an_argument(files, monkeypatch, out, value):
    db, key, folder = files
    ran = _run(monkeypatch, out)
    assert vault.read(REF) == value
    (argv, more), = ran
    assert argv == [str(folder / "keepassxc-cli"), "show", "-q", "-s", "--no-password", "-k", str(key), "-a", "password", str(db),
                    "cases/cdexp-disk1"]
    assert more["stdin"] == subprocess.DEVNULL and more["timeout"] == keepass.SECONDS


@pytest.mark.parametrize("more, words", [({"code": 1}, "exited 1"), ({"out": b"\n"}, "exited 0"), ({"out": b""}, "exited 0"),
                                         ({"error": OSError("x")}, "could not be run"), ({"error": subprocess.TimeoutExpired("x", 1)}, "could not be run")])
def test_a_failed_read_gives_no_value_and_no_words_of_the_program(files, monkeypatch, more, words):
    _run(monkeypatch, **more)
    with pytest.raises(vault.SecretError) as told:
        vault.read(REF)
    assert words in str(told.value) and "hunter2" not in str(told.value)


@pytest.mark.parametrize("name", [keepass.DB_ENV, keepass.KEY_ENV, keepass.CLI_ENV])
@pytest.mark.parametrize("value", ["some/file", "x"])
def test_full_paths_are_needed_before_anybody_is_asked(files, monkeypatch, name, value):
    ran = _run(monkeypatch)
    monkeypatch.setenv(name, value)
    with pytest.raises(vault.SecretError, match=f"{name} must give the full path"):
        vault.approve("open a disk", REF, "p")
    assert not ran


@pytest.mark.parametrize("name", [keepass.DB_ENV, keepass.KEY_ENV])
def test_a_missing_file_or_a_folder_is_refused_first(files, monkeypatch, name):
    ran = _run(monkeypatch)
    for path, words in ((files[2] / "none", "cannot be read"), (files[2], "does not name a file")):
        monkeypatch.setenv(name, str(path))
        with pytest.raises(vault.SecretError, match=words):
            vault.approve("open a disk", REF, "p")
    assert not ran


@posix
@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620])
def test_a_key_file_others_can_reach_is_refused(files, monkeypatch, mode):
    files[1].chmod(mode)
    ran = _run(monkeypatch)
    with pytest.raises(vault.SecretError, match="chmod 600"):
        vault.approve("open a disk", REF, "p")
    with pytest.raises(vault.SecretError, match="chmod 600"):
        vault.read(REF)
    assert not ran


def test_the_person_is_asked_about_a_keepass_secret(files, monkeypatch):
    asked = []
    monkeypatch.setattr(vault, "_ask_mac", lambda message: asked.append(message) or True)
    assert vault.approve("open a disk", REF, "p") and vault.approve("unlock it", [REF, REF + "2"], "p")
    assert "the KeePass secret" in asked[0] and REF in asked[0] and "these 2 KeePass secrets" in asked[1]


def test_the_program_is_looked_for_in_its_own_places_only(files, monkeypatch):
    monkeypatch.delenv(keepass.CLI_ENV)
    program = files[2] / "here"
    program.write_text("")
    program.chmod(0o700)
    monkeypatch.setattr(keepass, "CLI_PLACES", (str(files[2] / "absent"), str(program)))
    if sys.platform != "win32":
        assert keepass.command(REF)[0] == str(program)
    monkeypatch.setattr(keepass, "CLI_PLACES", ())
    monkeypatch.setenv("PATH", str(files[2]) + os.pathsep + os.environ["PATH"])
    with pytest.raises(keepass.KeePassError, match=keepass.CLI_ENV):
        keepass.command(REF)


# -- the real keepassxc-cli, where it is installed ------------------------------------------------------------------------------

# On Windows the product looks in no place by itself: there the test names KeePassXC's usual one in the setting.
# CDEXP_TEST_KEEPASSXC: the full path of another keepassxc-cli for this test, such as an unpacked one.
GIVEN = os.environ.get("CDEXP_TEST_KEEPASSXC")
PLACES = (GIVEN,) if GIVEN else (os.path.join(os.environ.get("ProgramFiles", "C:\\Program Files"), "KeePassXC", "keepassxc-cli.exe"),) if sys.platform == "win32" else keepass.CLI_PLACES
REAL = next((place for place in PLACES if os.access(place, os.X_OK)), None)
MADE_UP = {"cdexp-plain": "made-up 1", "cdexp-spaces": "  two  spaces ", "cdexp-letters": "pässwörd-日本",
           "cdexp-url": "https://acct.blob.core.windows.net/c/d.vhd?sv=1&sig=MADEUP%3D", "cdexp-dash": "-k"}


@pytest.mark.skipif(REAL is None, reason=f"no keepassxc-cli at {' or '.join(PLACES)}")
def test_the_real_program_gives_each_value_exactly(tmp_path, monkeypatch):
    db, key = tmp_path / "s.kdbx", tmp_path / "s.keyx"

    def cli(*args, given=""):
        done = subprocess.run([REAL, *args], input=given.encode(), capture_output=True, timeout=60)
        assert done.returncode == 0, done.stderr
    cli("db-create", "-q", "--set-key-file", str(key), "-t", "100", str(db))
    key.chmod(0o600)
    opened = ("-q", "--no-password", "-k", str(key))
    cli("mkdir", *opened, str(db), "cases")
    for entry, value in MADE_UP.items():
        cli("add", *opened, "-p", "--url", "https://example.com/u", str(db), f"cases/{entry}", given=f"{value}\n{value}\n")
    for name, value in ((keepass.DB_ENV, db), (keepass.KEY_ENV, key), (vault.PREFIX_ENV, "keepass://cases/cdexp-")):
        monkeypatch.setenv(name, str(value))
    monkeypatch.delenv(keepass.CLI_ENV, raising=False)
    if GIVEN or sys.platform == "win32":
        monkeypatch.setenv(keepass.CLI_ENV, REAL)
    for entry, value in MADE_UP.items():
        assert vault.read(vault.check_ref(f"keepass://cases/{entry}/password")) == value.encode()
    assert vault.read("keepass://cases/cdexp-plain/url") == b"https://example.com/u"
    for ref in ("keepass://cases/cdexp-none/password", "keepass://cases/cdexp-plain/none", "keepass://cases/cdexp-plain/username"):
        with pytest.raises(vault.SecretError, match="did not give"):
            vault.read(ref)
    other = tmp_path / "other.keyx"
    cli("db-create", "-q", "--set-key-file", str(other), "-t", "100", str(tmp_path / "other.kdbx"))
    other.chmod(0o600)
    monkeypatch.setenv(keepass.KEY_ENV, str(other))
    with pytest.raises(vault.SecretError, match="did not give"):
        vault.read("keepass://cases/cdexp-plain/password")
