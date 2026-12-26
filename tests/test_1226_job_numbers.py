"""No two servers of one account give one job ID: each reserves its numbers in a record that outlasts it (security review,
acf_acfabb6a; the owner's decision of 2026-12-25 to rule it out)."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import jobnumbers, process


@pytest.fixture
def state(monkeypatch, tmp_path):
    (tmp_path / "a").mkdir(mode=0o700)
    monkeypatch.setenv(jobnumbers.STATE_ENV, str(tmp_path / "a" / "state"))
    return tmp_path / "a" / "state"


def test_the_same_moment_and_the_same_draw_give_other_numbers(state):
    blocks = [jobnumbers.reserve(lambda: 5000, 10) for _ in range(3)]
    assert blocks == [(5000, 5010), (5010, 5020), (5020, 5030)]


def test_a_clock_set_back_and_one_that_went_on(state):
    assert jobnumbers.reserve(lambda: 9000, 10) == (9000, 9010)
    assert jobnumbers.reserve(lambda: 100, 10) == (9010, 9020)
    assert jobnumbers.reserve(lambda: 10 ** 31, 10) == (10 ** 31, 10 ** 31 + 10)  # more than SQLite's own integers hold
    assert jobnumbers.reserve(lambda: 100, 10) == (10 ** 31 + 10, 10 ** 31 + 20)


def test_many_servers_at_once_each_get_their_own(state):
    code = ("import sys\nfrom clouddiskexplorer_mcp import jobnumbers\nsys.stdin.readline()\n"
            "for _ in range(20): print(jobnumbers.reserve(lambda: 7000, 10)[0])")
    running = [subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
               for _ in range(6)]
    for one in running:
        one.stdin.write("\n")
        one.stdin.flush()
    starts = [int(line) for one in running for line in one.communicate(timeout=60)[0].split()]
    assert sorted(starts) == [7000 + 10 * n for n in range(120)]


@pytest.mark.parametrize("how", ["a file in the way", "not a record", "an odd number", "a relative folder"])
def test_without_a_record_no_cdexp_is_started(state, monkeypatch, tmp_path, how):
    if how == "a file in the way":
        state.write_text("x")
    elif how == "a relative folder":
        monkeypatch.setenv(jobnumbers.STATE_ENV, "state")
        monkeypatch.chdir(tmp_path)
    else:
        state.mkdir(mode=0o700)
        if how == "not a record":
            (state / jobnumbers.RECORD).write_bytes(b"not a database at all" * 100)
        else:
            jobnumbers.reserve(lambda: 1, 1)
            with sqlite3.connect(state / jobnumbers.RECORD) as record:
                record.execute("UPDATE reserved SET until = 'x'")
            record.close()
    monkeypatch.setattr(process.subprocess, "Popen", lambda *_a, **_k: pytest.fail("started"))
    server = process.CdexpServer(executable="cdexp", watch_parent=False)
    server.numbers = lambda: jobnumbers.reserve(lambda: 5, 10)
    with pytest.raises(process.CdexpStartError, match="cdexp is not started: .*CDEXP_MCP_STATE_DIR") as told:
        server.connection()
    assert ("is not an absolute path" in str(told.value)) is (how == "a relative folder")
    assert server.generation == 0 and server.last_generation is None


def test_another_servers_lock_is_waited_for_and_then_refused(state, monkeypatch):
    jobnumbers.reserve(lambda: 1, 1)
    monkeypatch.setattr(jobnumbers, "WAIT_SECONDS", 0.2)
    held = sqlite3.connect(state / jobnumbers.RECORD, isolation_level=None)
    held.execute("BEGIN IMMEDIATE")
    with pytest.raises(jobnumbers.NumbersError, match="locked"):
        jobnumbers.reserve(lambda: 1, 1)
    held.execute("ROLLBACK")
    held.close()
    assert jobnumbers.reserve(lambda: 1, 1) == (2, 3)


def test_numbers_are_kept_only_once_they_are_drawn(state):
    jobnumbers.reserve(lambda: 50, 10)
    with pytest.raises(jobnumbers.NumbersError):
        jobnumbers.reserve(lambda: int("x"), 10)
    assert jobnumbers.reserve(lambda: 50, 10) == (60, 70)


def test_mains_server_reserves_its_numbers(state, monkeypatch):
    server = process.CdexpServer(executable="/nowhere/cdexp", watch_parent=False)
    monkeypatch.setattr(srv, "server_process", server)
    monkeypatch.setattr(srv.signal, "signal", lambda *_: None)
    monkeypatch.setattr("sys.argv", ["x"])
    monkeypatch.setattr(srv.mcp, "run", lambda *_: None)
    monkeypatch.setattr(srv, "_first_generation", lambda: 77)
    assert jobnumbers.reserve(lambda: 77, 5) == (77, 82)
    srv.main()
    with pytest.raises(process.CdexpStartError, match="cannot run"):
        server._start()
    assert (server.generation, server.last_generation) == (82, 82 + srv.GENERATION_ROOM)


def test_the_folder_is_in_the_home_folder(monkeypatch):
    monkeypatch.delenv(jobnumbers.STATE_ENV)
    assert jobnumbers.folder() == Path.home().resolve() / ".clouddiskexplorer-mcp"


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_a_home_that_is_a_link_and_a_group_writable_umask_are_no_hindrance(monkeypatch, tmp_path):
    (tmp_path / "real").mkdir(mode=0o700)
    (tmp_path / "home").symlink_to(tmp_path / "real")
    monkeypatch.delenv(jobnumbers.STATE_ENV)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    before = os.umask(0o002)
    try:
        assert [jobnumbers.reserve(lambda: 1, 1) for _ in range(2)] == [(1, 2), (2, 3)]
    finally:
        os.umask(before)
    assert (tmp_path / "real" / ".clouddiskexplorer-mcp" / jobnumbers.RECORD).is_file()


def test_no_folder_is_made_above_it(monkeypatch, tmp_path):
    monkeypatch.setenv(jobnumbers.STATE_ENV, str(tmp_path / "none" / "state"))
    with pytest.raises(jobnumbers.NumbersError, match="cannot be used"):
        jobnumbers.reserve(lambda: 1, 1)
    assert not (tmp_path / "none").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
@pytest.mark.parametrize("what", ["the folder", "the record", "a link to a folder", "a link to a record"])
def test_a_record_that_another_account_could_change_is_not_used(state, tmp_path, what):
    if what == "a link to a folder":
        (tmp_path / "real").mkdir(mode=0o700)
        state.symlink_to(tmp_path / "real")
    else:
        jobnumbers.reserve(lambda: 1, 1)
        if what == "a link to a record":
            (state / jobnumbers.RECORD).rename(tmp_path / "real")
            (state / jobnumbers.RECORD).symlink_to(tmp_path / "real")
        else:
            (state if what == "the folder" else state / jobnumbers.RECORD).chmod(0o770)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(jobnumbers.NumbersError, match="no other account can change it: .*(writable by its group|symbolic link)"):
        jobnumbers.reserve(lambda: 1, 1)
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


@pytest.mark.skipif(os.name != "nt", reason="Windows' access lists")
@pytest.mark.parametrize("what", ["the folder", "the record"])
def test_a_record_that_others_could_change_on_windows_is_not_used(state, what):
    jobnumbers.reserve(lambda: 1, 1)
    path = state if what == "the folder" else state / jobnumbers.RECORD
    subprocess.run(["icacls", str(path), "/grant", "*S-1-5-32-545:(M)"], check=True, capture_output=True)  # Users
    with pytest.raises(jobnumbers.NumbersError, match="another principal change it"):
        jobnumbers.reserve(lambda: 1, 1)


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_a_folder_it_makes_is_the_accounts_alone(state):
    jobnumbers.reserve(lambda: 1, 1)
    assert state.stat().st_mode & 0o777 == 0o700


@pytest.mark.skipif(os.name != "nt", reason="Windows' access lists")
def test_a_folder_it_makes_on_windows_is_the_accounts_alone(state):
    from clouddiskexplorer_mcp import winfs
    from clouddiskexplorer_mcp.privateroot import NotPrivate
    subprocess.run(["icacls", str(state.parent), "/grant", "*S-1-5-32-545:(OI)(CI)(M)"], check=True, capture_output=True)  # Users
    (plain := state.parent / "plain").mkdir()
    jobnumbers.reserve(lambda: 1, 1)
    with pytest.raises(NotPrivate):  # what a folder there gets from its parent
        winfs._private_component(str(plain), inside=True, me=winfs.user_sid(), error=NotPrivate)
    winfs._private_component(str(state), inside=True, me=winfs.user_sid(), error=NotPrivate)
    # False: nobody else had anything in the list, reading included
    assert not winfs.make_private(str(state), True) and not winfs.make_private(str(state / jobnumbers.RECORD), False)
