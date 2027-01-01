"""How the server runs its cdexp gui: started, lost, started again and stopped (RTX, 2026-12-23). Each case drives a
real process: cdexp itself, or a small stand-in where cdexp must misbehave on command."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from conftest import CDEXP, _gunzip
from mcp import Client
from mcp.client.stdio import StdioServerParameters
from test_lifecycle import SCRIPT

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import process
from clouddiskexplorer_mcp.client import CdexpApiError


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

STAND_IN = """import pathlib, sys, time
here = pathlib.Path(__file__).parent
(here / "args.txt").write_text(" ".join(sys.argv[1:]))
if "--help" in sys.argv:
    slow = here / "slow-help"
    for _ in range(200 if slow.exists() else 0):  # until the test takes the file away, at most 20 s
        time.sleep(0.1 if slow.exists() else 0)
    if (here / "broken-help").exists():
        sys.exit(3)
    print("--exit-on-stdin-eof")
    sys.exit()
if not (here / "silent").exists():
    print("cdexp gui running at http://127.0.0.1:9/#token=abc", flush=True)
sys.stdin.read()  # as gui --exit-on-stdin-eof: until the pipe closes
if (here / "slow-end").exists():  # as cdexp does while a read of the source is under way
    time.sleep(1.5)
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


@pytest.mark.parametrize("fault, says", [("slow-help", "did not answer"), ("broken-help", "exited with status 3"),
                                         ("no-program", "cannot run")])
def test_a_help_without_an_answer_does_not_leave_cdexp_without_its_stop_for_good(tmp_path, monkeypatch, fault, says):
    """One `gui --help` past its time was read as "no such option": every cdexp gui of the session then ran without
    --exit-on-stdin-eof, and outlived a server that was killed. So was one that failed (review: a cdexp being
    replaced), and the time limit did not hold behind a wrapper on Windows, whose program kept the pipe open."""
    server = process.CdexpServer(executable=_stand_in(tmp_path))
    try:
        with monkeypatch.context() as patch:
            if fault == "slow-help":
                patch.setattr(process, "STARTUP_SECONDS", 1.0)
            if fault == "no-program":
                def refused(*_args, **_kwargs):
                    raise PermissionError(13, "Permission denied")

                patch.setattr(process.subprocess, "Popen", refused)
            else:
                (tmp_path / fault).write_text("")
            began = time.monotonic()
            with pytest.raises(process.CdexpStartError, match=says):
                server.connection()
            assert time.monotonic() - began < 12
        (tmp_path / fault).unlink(missing_ok=True)
        server.connection()  # asked again, not remembered as an older cdexp
        assert server.watches_parent
        assert "--exit-on-stdin-eof" in (tmp_path / "args.txt").read_text()
    finally:
        server.stop()
    assert _comes(tmp_path / "ended")


def test_the_question_for_the_option_has_the_servers_own_settings(monkeypatch):
    """The engineering review of 2027-01-01: `gui --help` ran without them, so cdexp read the user's own configuration folder."""
    asked = []

    def refused(command, **kwargs):
        asked.append((command[1:], kwargs.get("env")))
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(process.subprocess, "Popen", refused)
    own = {"CDEXP_CONFIG": "made-up"}
    for server in (process.CdexpServer(executable="cdexp", env=own), process.CdexpServer(executable="cdexp", env=own, watch_parent=True)):
        with pytest.raises(process.CdexpStartError, match="cannot run"):
            server.connection()
    assert asked[0] == (["gui", "--help"], own) and asked[1][0][:2] == ["gui", "--no-browser"] and asked[1][1] == own


STARTS = (3.0, 15.0, 45.0)


def test_a_start_given_up_leaves_no_cdexp_behind(tmp_path, monkeypatch):
    (tmp_path / "silent").write_text("")  # it runs, and never says where
    for seconds in STARTS:  # on a busy machine the stand-in can be given up before it has begun: then there is nothing to leave behind
        monkeypatch.setattr(process, "STARTUP_SECONDS", seconds)
        server = process.CdexpServer(executable=_stand_in(tmp_path), watch_parent=True)
        with pytest.raises(process.CdexpStartError, match="no session URL"):
            server.connection()
        if (tmp_path / "args.txt").exists():
            break
    assert _comes(tmp_path / "args.txt")
    assert _comes(tmp_path / "ended")


@pytest.mark.parametrize("first", ["running", "gone"])
def test_the_stop_reaches_a_cdexp_behind_a_wrapper(tmp_path, first):
    """The signals ended the wrapper, and cdexp stayed until this process did: so too where the wrapper had gone before."""
    server = process.CdexpServer(executable=_stand_in(tmp_path), watch_parent=True)
    server.connection()
    if first == "gone":
        server._proc.kill()
        server._proc.wait()
    server.stop()
    assert _comes(tmp_path / "ended")


# -- stopped for good -------------------------------------------------------------------------------------------------

async def test_a_poll_during_the_stop_does_not_start_cdexp_again(tmp_path, monkeypatch):
    """The follower of a running export asks for a connection every second: it waited for the stop's lock, and then
    started a second cdexp gui while the server shut down (3 of 3 times on Windows; test_zgx_1223_linux has it whole)."""
    (tmp_path / "slow-end").write_text("")
    server = process.CdexpServer(executable=_stand_in(tmp_path), watch_parent=True)
    server.connection()
    monkeypatch.setattr(srv.client, "server", server)
    monkeypatch.setattr(srv, "server_process", server)

    async def shut_down():
        async with srv.lifespan(srv.mcp):
            pass

    starts = []
    monkeypatch.setattr(server, "_start", lambda: starts.append(1))
    log = tmp_path / "log.jsonl"
    log.touch()
    try:
        stopping = asyncio.create_task(shut_down())
        await asyncio.sleep(0.3)
        assert not stopping.done()
        out = await srv._follow_export("1-1", "d", "0", tmp_path, [log], {"record": "export"})
        await stopping
        assert not starts and server.generation == 1 and not server.running
    finally:
        server.stop()
    end = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert out["status"] == end["status"] == "interrupted" and end["message"] == srv.EXPORT_INTERRUPTED


@pytest.mark.parametrize("fault", ["slow-help", "silent"])
def test_the_stop_does_not_wait_out_a_start_under_way(tmp_path, fault):
    """stop() takes the lock that a start holds, up to STARTUP_SECONDS for each of its two waits: a client that went
    away meanwhile left the server and the starting cdexp for up to a minute."""
    (tmp_path / fault).write_text("")
    server = process.CdexpServer(executable=_stand_in(tmp_path), watch_parent=None if fault == "slow-help" else True)
    said: list[str] = []

    def start():
        try:
            server.connection()
        except process.CdexpStartError as exc:
            said.append(str(exc))

    starting = threading.Thread(target=start)
    starting.start()
    try:
        assert _comes(tmp_path / "args.txt")  # the stand-in is running, and does not answer
        began = time.monotonic()
        server.closing = True
        server.stop()
        assert time.monotonic() - began < 5
        starting.join(5)
        assert said == [process.STOPPING] and not server.running
    finally:
        (tmp_path / fault).unlink()
        starting.join(30)
        server.stop()
    if fault == "silent":
        assert _comes(tmp_path / "ended")


# -- a cdexp that dies, and the one started after it ------------------------------------------------------------------

@pytest.fixture
def own_cdexp(tmp_path, monkeypatch):
    """A cdexp gui of this test's own, to be killed, over one small disk saved under two names."""
    env = {**os.environ, "CDEXP_CONFIG": str(tmp_path / "config"), "CDEXP_CACHE": str(tmp_path / "cache")}
    image = _gunzip("ntfs-slack.img.gz", tmp_path)
    for name in ("one", "two"):
        subprocess.run([str(CDEXP), "add", name, str(image)], env=env, check=True, capture_output=True)
    server = process.CdexpServer(executable=str(CDEXP), env=env)
    monkeypatch.setattr(srv.client, "server", server)
    yield server
    server.stop()


def _crash(server: process.CdexpServer) -> None:
    server._proc.kill()
    server._proc.wait()


def _index(disk: str):
    return srv.client.post("disks", disk, "volumes", "0", "index")


async def test_a_started_job_keeps_the_generation_of_the_cdexp_that_started_it(own_cdexp):
    response = await _index("one")
    _crash(own_cdexp)
    started = await srv._with_job(response)  # was 2-1: the ID the next cdexp gives another job
    assert started["job"]["id"] == "1-1"
    with pytest.raises(srv.ToolError, match="earlier cdexp gui"):
        await srv._job("1-1")


async def test_a_job_number_is_never_asked_of_another_cdexp(own_cdexp, monkeypatch, tmp_path):
    await _index("one")
    number = await srv._job_in("1-1")
    _crash(own_cdexp)  # between a call's look at the ID and its request (or between two pages of rows)
    # Both names are one image: an index that was done before the kill would serve "two" from the cache, with no job.
    for _ in range(50):  # Windows can hold a file of a process that was just killed
        shutil.rmtree(tmp_path / "cache", ignore_errors=True)
        if not (tmp_path / "cache").exists():
            break
        time.sleep(0.1)
    assert not (tmp_path / "cache").exists()
    other = await srv._with_job(await _index("two"))
    assert other["job"]["id"] == "2-1" and number == "1"
    with pytest.raises(CdexpApiError) as raised:
        await srv.client.post("jobs", number, "cancel")
    assert raised.value.code == "server_exited"

    async def looked_at_before(_job_id):
        return number

    monkeypatch.setattr(srv, "_job_in", looked_at_before)
    with pytest.raises(srv.ToolError, match="earlier cdexp gui"):
        await srv._job("1-1")  # was disk two's job, under the ID 2-1
    # A request that failed as its cdexp died, another being up already: gone, not out of reach.
    assert srv.client._unreachable(httpx.ConnectError("x"), 1).code == "server_exited"
    assert srv.client._unreachable(httpx.ConnectError("x"), 2).code == "unreachable"


async def test_a_text_read_as_cdexp_dies_marks_no_job_of_the_next_as_read(own_cdexp, monkeypatch):
    """cdexp_flagged's unread list then left out a job of the next cdexp gui that nothing had read."""
    await srv.cdexp_index_volume(disk="one", volume="0", wait_seconds=60)
    rows = await _started("one", "timeline")
    text = (await srv.cdexp_job_status(job_id=rows))["result"]["formats"][0]
    monkeypatch.setattr(srv, "_results_read", {})
    post = srv.client.post

    async def then_dies(*segments, **kwargs):
        out = await post(*segments, **kwargs)
        if segments[-1] == "result-ticket":
            _crash(own_cdexp)
        return out

    monkeypatch.setattr(srv.client, "post", then_dies)
    with pytest.raises(srv.ToolError):
        await srv.cdexp_job_result_text(job_id=rows, format=text)
    assert rows == "1-2" and list(srv._results_read) == [rows]


@pytest.mark.parametrize("dies_after", ["GET", "DELETE"])
async def test_a_clear_as_cdexp_dies_forgets_no_job(own_cdexp, monkeypatch, dies_after):
    """Between the list and the clear, the next cdexp gui answered for no job of the list, and all were called cleared."""
    monkeypatch.setattr(srv, "_index_followers", {})
    await srv.cdexp_index_volume(disk="one", volume="0", wait_seconds=60)
    rows = await _started("one", "timeline")
    request, deaths = srv.client.request, []

    async def dies(method, *segments, **kwargs):
        out = await request(method, *segments, **kwargs)
        if segments == ("jobs",) and method == dies_after and not deaths:
            deaths.append(1)
            _crash(own_cdexp)
        return out

    monkeypatch.setattr(srv.client, "request", dies)
    if dies_after == "GET":
        with pytest.raises(srv.ToolError, match="nothing was cleared"):
            await srv.cdexp_clear_jobs(even_unread=True)
        assert [j["job_id"] for j in (await srv.cdexp_list_jobs())["lost_jobs"]] == [rows]
    else:  # cleared first: the answer names the jobs by the cdexp gui that had them
        assert (await srv.cdexp_clear_jobs(even_unread=True))["cleared"] == ["1-1", rows]
        assert "lost_jobs" not in await srv.cdexp_list_jobs()


# -- the jobs a cdexp took with it ------------------------------------------------------------------------------------

async def _started(disk: str, kind: str) -> str:
    out = await srv.cdexp_run_analysis(disk=disk, volume="0", kind=kind, wait_seconds=60)
    assert out["job"]["status"] == "done"
    return out["job"]["id"]


async def test_jobs_lost_with_cdexp_are_named_where_jobs_are_listed(own_cdexp, monkeypatch):
    """After a crash the job list was empty and cdexp_flagged had nothing: read as nothing run, nothing found."""
    monkeypatch.setattr(srv, "_runs", {})
    index = (await srv.cdexp_index_volume(disk="one", volume="0", wait_seconds=60))["job"]["id"]
    rows, lnk = await _started("one", "timeline"), await _started("one", "lnk")
    assert (await srv.cdexp_job_results(job_id=rows))["total"]
    for listed in (await srv.cdexp_list_jobs(), await srv.cdexp_flagged()):
        assert "lost_jobs" not in listed
    _crash(own_cdexp)
    for listed in (await srv.cdexp_list_jobs(), await srv.cdexp_flagged()):
        assert listed["lost_jobs"] == [  # not the index build seen done: its index is in the cache
            {"job_id": rows, "kind": "timeline", "disk": "one", "volume": "0", "last_status": "done", "rows_read": True},
            {"job_id": lnk, "kind": "lnk", "disk": "one", "volume": "0", "last_status": "done", "rows_read": False}]
        assert listed["lost_jobs_note"] == srv.LOST_JOBS_NOTE and index not in str(listed)
    again = await _started("one", "timeline")
    listed = await srv.cdexp_list_jobs()
    assert again == "2-1" and [j["job_id"] for j in listed["lost_jobs"]] == [lnk]


async def test_a_running_job_that_was_lost_never_looks_finished(own_cdexp, monkeypatch):
    monkeypatch.setattr(srv, "_jobs_started", {
        "1-1": {"kind": "index", "disk": "one", "volume": "0", "status": "running"},
        "1-2": {"kind": "export", "disk": "one", "volume": "0", "status": "running"},
        "1-3": {"kind": "ads", "disk": "one", "volume": "0", "status": "error"},
        "1-4": {"kind": "ads", "disk": "one", "volume": "0", "status": "cancelled"},
        "1-5": {"kind": "export", "disk": "one", "volume": "0", "status": "done"}})
    await srv.client.generation()
    _crash(own_cdexp)
    listed = await srv.cdexp_list_jobs()
    assert [(j["job_id"], j["last_status"]) for j in listed["lost_jobs"]] == [("1-1", "running"), ("1-2", "running")]
    assert listed["jobs"] == []
    with pytest.raises(srv.ToolError, match="provenance log"):  # its files are there, whatever became of the job
        await srv.cdexp_job_status(job_id="1-2")
    await srv.cdexp_index_volume(disk="one", volume="0", wait_seconds=60)
    assert [j["job_id"] for j in (await srv.cdexp_list_jobs())["lost_jobs"]] == ["1-2"]
    srv._jobs_started["3-1"] = srv._jobs_started.pop("2-1") | {"status": "error"}  # had it failed, 1-1 is still wanting
    assert [j["job_id"] for j in (await srv.cdexp_list_jobs())["lost_jobs"]] == ["1-1", "1-2"]


async def test_an_index_whose_end_nobody_saw_is_not_lost_once_it_is_found_complete(own_cdexp, monkeypatch):
    """Its build finished unseen, so asking for it again starts no job: it stayed in lost_jobs for good."""
    monkeypatch.setattr(srv, "_index_followers", {})
    await srv.cdexp_index_volume(disk="one", volume="0", wait_seconds=60)
    srv._jobs_started["1-1"]["status"] = "running"  # as last seen
    srv._jobs_started["1-9"] = {"kind": "index", "disk": "two", "volume": "0", "status": "running"}
    _crash(own_cdexp)
    assert [j["job_id"] for j in (await srv.cdexp_flagged())["lost_jobs"]] == ["1-1", "1-9"]
    assert (await srv.cdexp_index_volume(disk="one", volume="0"))["reused"]
    assert [j["job_id"] for j in (await srv.cdexp_flagged())["lost_jobs"]] == ["1-9"]


async def test_a_cancelled_analysis_that_kept_rows_is_lost_with_them(own_cdexp, monkeypatch):
    monkeypatch.setattr(srv, "_jobs_started", {f"1-{n}": {"kind": "timeline", "disk": "one", "volume": "0",
                                                          "status": "running"} for n in (1, 2)})
    for number, kept in ((1, {"partial_rows": 7}), (2, {})):  # cdexp 2f07dd5's kept rows, listed by cdexp_flagged
        srv._job_out({"id": number, "kind": "analysis", "analysis": "timeline", "status": "cancelled", **kept}, 1)
    await srv.client.generation()
    _crash(own_cdexp)
    assert [(j["job_id"], j["last_status"]) for j in (await srv.cdexp_flagged())["lost_jobs"]] == [("1-1", "cancelled")]


def test_only_the_same_options_run_again_take_a_lost_job_off(monkeypatch):
    ran = {"kind": "timeline", "disk": "one", "volume": "0", "status": "done"}
    monkeypatch.setattr(srv, "_jobs_started", {
        "9-1": {**ran, "options": '{"deleted": true}'}, "9-2": {**ran, "options": "{}"},
        "9-3": {**ran, "kind": "export", "status": "running"},
        "10-1": {**ran, "options": "{}"}, "10-2": {**ran, "kind": "export", "status": "running"}})  # 10 after 9, as numbers
    assert [j["job_id"] for j in srv._lost_jobs(10)["lost_jobs"]] == ["9-1", "9-3"]


async def test_a_lost_carve_says_that_its_files_stay(own_cdexp, monkeypatch):
    monkeypatch.setattr(srv, "_jobs_started", {"0-1": {"kind": "carve", "disk": "one", "volume": "0", "status": "running"}})
    with pytest.raises(srv.ToolError, match="files it had written stay"):
        await srv.cdexp_job_status(job_id="0-1")


async def test_a_long_list_of_lost_jobs_is_cut_with_its_count(own_cdexp, monkeypatch):
    many = srv.LOST_JOBS_LISTED + 3
    monkeypatch.setattr(srv, "_jobs_started", {f"0-{n}": {"kind": "ads", "disk": "one", "volume": "0", "status": "done"}
                                               for n in range(1, many + 1)})
    listed = await srv.cdexp_list_jobs()
    assert len(listed["lost_jobs"]) == srv.LOST_JOBS_LISTED and listed["lost_jobs_left_out"] == 3


# -- a server that was itself started again ---------------------------------------------------------------------------

async def test_a_job_id_of_an_earlier_server_names_no_job_of_the_next(tmp_path):
    """A client that starts the server again keeps the conversation, with its job IDs: 1-1 was one disk's job before
    and another's after."""
    env = {**os.environ, "CDEXP_CONFIG": str(tmp_path / "config"), "CDEXP_CACHE": str(tmp_path / "cache"),
           "CDEXP_MCP_CDEXP": str(CDEXP)}
    image = _gunzip("ntfs-slack.img.gz", tmp_path)
    ids = []
    for disk in ("one", "two"):
        subprocess.run([str(CDEXP), "add", disk, str(image)], env=env, check=True, capture_output=True)
        async with Client(StdioServerParameters(command=str(SCRIPT), env=env)) as client:
            started = await client.call_tool("cdexp_index_volume", {"disk": disk, "volume": "0", "rebuild": True,
                                                                       "wait_seconds": 60})
            ids.append(started.structured_content["job"]["id"])
            if disk == "two":
                old = await client.call_tool("cdexp_job_status", {"job_id": ids[0]})
                assert old.is_error and "earlier cdexp gui" in old.content[0].text
    first, second = (int(i.partition("-")[0]) for i in ids)
    assert first < second


def test_a_later_servers_ids_always_count_on(monkeypatch):
    """A random start could fall on an earlier server's, and sorted a later server's jobs before an earlier one's."""
    now = 1798070400.0  # 2026-12-24
    monkeypatch.setattr(srv.time, "time", lambda: now)
    starts = []
    for _ in range(200):
        starts.append(srv._first_generation())
        now += 0.3  # shorter than any server that gave a job ID ran
    assert all(a + 2 < b + 1 for a, b in zip(starts, starts[1:]))  # past an earlier one that started cdexp twice
    assert srv._reading_key(f"{starts[0]}-12") == f"{starts[0]}-12"
    now = 0.0  # a clock that lost its date: still a number that an ID can carry, and seldom the same
    assert len({srv._first_generation() for _ in range(50)}) > 40 and srv._first_generation() >= 1000


def test_a_lost_job_of_an_image_whose_name_went_to_another_is_not_taken_off_by_a_run_there(monkeypatch):
    # Read from the code by RTX, 2026-12-23: a run on the second image had hidden the lost job of the first.
    ran = {"kind": "timeline", "disk": "one", "volume": "0", "status": "done", "options": "{}"}
    against = {**ran, "kind": "diff", "disk": "two", "options": '{"other_disk": "one"}'}
    also = {**ran, "kind": "check-times", "disk": "two", "options": '{"also": ["one:0"]}'}
    jobs = {"9-1": dict(ran), "9-2": dict(against), "9-3": dict(also), "9-4": {**ran, "disk": "two"},
            "10-1": dict(ran), "10-2": dict(against), "10-3": dict(also), "10-4": {**ran, "disk": "two"}}
    monkeypatch.setattr(srv, "_jobs_started", jobs)
    assert srv._lost_jobs(10) == {}  # each was run again
    now = {"generation": 9}
    monkeypatch.setattr(srv, "_generation_now", lambda: now["generation"])
    srv._know_disk("one", {"size": 1})
    now["generation"] = 10
    srv._know_disk("one", {"size": 2})  # the first answer after the crash: another image, on which 10-1 ran
    out = srv._lost_jobs(10)
    assert [(j["job_id"], j["disk"], j["disk_closed"]) for j in out["lost_jobs"]] == [
        ("9-1", "one", True), ("9-2", "two", True), ("9-3", "two", True)]
    assert out["disk_closed_note"] == srv.DISK_CLOSED_NOTE and "disk_closed" not in jobs["10-1"]
    monkeypatch.setattr(srv, "_jobs_started", {"9-4": jobs["9-4"]})
    out = srv._lost_jobs(10)
    assert "disk_closed_note" not in out and "disk_closed" not in out["lost_jobs"][0]
    srv._retire_runs("two")  # a close: every job of its name, this gui's too
    assert srv._lost_jobs(10)["lost_jobs"][0]["disk_closed"] is True


async def test_a_job_id_is_tagged_with_the_gui_its_number_names(monkeypatch):
    async def later():
        return 8

    monkeypatch.setattr(srv.client, "generation", later)
    assert await srv._tagged(srv.JobNumber("3", 7)) == "7-3" and await srv._tagged("3") == "8-3"
