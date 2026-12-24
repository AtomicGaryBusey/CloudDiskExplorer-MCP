"""The server on Linux (ZGX, 2026-12-23): its end while an export runs, and the time of a scan of a large result."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import threading
import time
import types
from concurrent.futures import ThreadPoolExecutor

import anyio
import pytest
from conftest import CDEXP, ToolFailed
from test_export import _records, export_root  # noqa: F401 - a fixture
from test_lifecycle import _alive, _end, _start_with_cdexp, server_env  # noqa: F401 - a fixture

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export
from clouddiskexplorer_mcp.process import CdexpServer, CdexpStartError

posix = pytest.mark.skipif(sys.platform == "win32", reason="reads the process table with pgrep")


# -- the cdexp gui is not started again once the server stops ---------------------------------------------------------

def _children(pid: int) -> list[int]:
    return [int(p) for p in subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()]


@posix
def test_an_export_under_way_starts_no_second_cdexp_when_the_client_is_gone(server_env, tmp_path):  # noqa: F811
    root = tmp_path / "root"
    root.mkdir(mode=0o700)
    proc, first = _start_with_cdexp({**server_env, export.ROOT_ENV: str(root)})
    left: list[int] = []
    n = 10

    def tool(name, **arguments):
        nonlocal n
        n += 1
        proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": n, "method": "tools/call",
                                      "params": {"name": name, "arguments": arguments}}) + "\n").encode())
        proc.stdin.flush()
        while (answer := json.loads(proc.stdout.readline())).get("id") != n:
            pass
        assert not answer["result"].get("isError"), answer
        return answer["result"]["structuredContent"]

    try:
        tool("cdexp_index_volume", disk="ntfs", volume="0", wait_seconds=60)
        out = tool("cdexp_export", disk="ntfs", volume="0", paths=["/big"], purpose="the client goes", folder="gone")
        assert out["job"]["status"] == "running" and "export" not in out
        proc.stdout.close()  # stdin stays open: nothing but the failed answer tells the server
        proc.stdin.write(b'{"jsonrpc": "2.0", "id": 99, "method": "tools/list", "params": {}}\n')
        proc.stdin.flush()
        deadline = time.monotonic() + 15
        while _alive(first[0]) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert not _alive(first[0])
        time.sleep(srv.EXPORT_POLL + 2)  # the follower's next look at the job
        left = _children(proc.pid)
        assert left == []
        end = _records(root / "gone" / export.LOG_NAME)[-1]
        assert end["record"] == "end" and end["status"] == "interrupted"
    finally:
        for pid in [proc.pid, *first, *left]:
            if _alive(pid):
                _end(pid)
        proc.wait(timeout=15)
        proc.stdin.close()


@pytest.mark.parametrize("how", ["stop", "stop_from_signal"])
def test_a_closing_server_starts_no_cdexp(cdexp_env, how):
    server = CdexpServer(executable=str(CDEXP), env=cdexp_env)
    try:
        server.connection()
        if how == "stop":
            server.closing = True
        getattr(server, how)()
        with pytest.raises(CdexpStartError, match="stopping"):
            server.connection()
        assert not server.running and server.generation == 1
    finally:
        server.closing = False
        server.stop()


async def test_the_lifespan_closes_before_it_stops_and_opens_again(monkeypatch):
    seen = []

    class Stand:
        closing = True

        def stop(self):
            seen.append(self.closing)
    stand = Stand()
    monkeypatch.setattr(srv, "server_process", stand)
    async with srv.lifespan(srv.mcp):
        seen.append(stand.closing)
    assert seen == [False, True]


# -- what the log says of an export the stop cut short ------------------------------------------------------------------

async def test_an_interrupted_exports_end_says_files_can_be_there_without_a_record(tmp_path, monkeypatch):
    """19 files were whole in the folder and one cut short, with none in the log, whose end said only "later files are
    missing"."""
    async def job(_job_id):
        return {"status": "running"}
    monkeypatch.setattr(srv, "_job", job)
    target = tmp_path / "x"
    target.mkdir()
    log = target / export.LOG_NAME
    monkeypatch.setattr(export, "append", lambda logs, records: [
        log.open("a").write("".join(json.dumps(r) + "\n" for r in records))])
    task = asyncio.create_task(srv._follow_export("1-1", "d", "0", target, [log], {"record": "export"}))
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    end = _records(log)[-1]
    assert end["status"] == "interrupted" and end["files"] == 0
    assert "can hold files with no record here" in end["message"] and "cut short" in end["message"]
    assert "cdexp-manifest.csv lists the files it finished" in end["message"]
    assert "files are missing" not in end["message"]


# -- an export is in the root's log before cdexp is asked for it -------------------------------------------------------

async def test_the_request_is_in_the_roots_log_before_cdexp_is_asked(call, indexed_ntfs, export_root,  # noqa: F811
                                                                      monkeypatch):
    """A server killed as cdexp wrote its first file left evidence in the folder and nothing in either log."""
    root_log = export_root / export.PRIVATE / export.LOG_NAME
    real_post, at_request = srv.client.post, []

    async def post(*segments, **kw):
        if segments[-1] == "export":
            at_request.append((_records(root_log), _records(export_root / "asked" / export.LOG_NAME)))
        return await real_post(*segments, **kw)
    monkeypatch.setattr(srv.client, "post", post)
    out = await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                     purpose="asked first", folder="asked", wait_seconds=30)
    ((in_root, in_folder),) = at_request
    (request,) = in_root
    assert request["record"] == "export_request" and request["purpose"] == "asked first" and request["at"]
    assert request["requested"]["paths"] == ["/big/renamed-201.txt"]
    assert request["folder"] == out["folder"] == str(export_root / "asked")
    assert "reason" not in request and "no_export_bytes_written" not in request and "write_state" not in request
    assert in_folder == []
    assert [r["record"] for r in _records(root_log)] == ["export_request", "export", "file", "end"]


async def test_a_request_that_cannot_be_logged_is_not_sent(call, indexed_ntfs, export_root, monkeypatch):  # noqa: F811
    asked = []

    async def post(*segments, **_kw):
        asked.append(segments)
        raise AssertionError("sent")

    def append(_logs, _records):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(export, "append", append)
    with pytest.raises(ToolFailed, match="the export was not sent; this could not be logged in the root's provenance"):
        await call("cdexp_export", disk=indexed_ntfs, volume="0", paths=["/big/renamed-201.txt"],
                   purpose="no room", folder="noroom")
    assert asked == []


# -- the time of a scan where sources are hidden -----------------------------------------------------------------------

SOURCES = {f"disk{i}": f"https://host{i}.example.org/cases/evidence-{i}/image-{i}.E01" for i in range(30)}


@pytest.fixture
def hidden_sources(monkeypatch):
    monkeypatch.setenv("CDEXP_MCP_HIDE_SOURCES", "1")
    monkeypatch.setattr(srv, "_saved_sources", dict(SOURCES))
    monkeypatch.setattr(srv, "_scrub_memo", {})


class _Counting(str):
    """A text that counts how often something is looked for in it."""
    looks = 0

    def casefold(self):
        return self

    def __contains__(self, part):
        type(self).looks += 1
        return super().__contains__(part)


@pytest.mark.parametrize("cells", [True, False])
def test_a_text_with_no_source_in_it_costs_few_looks(hidden_sources, monkeypatch, cells):
    """30 saved disks gave 1,026 forms, each looked for in every cell: 7 to 24 s of a scan of 50,000 rows."""
    pattern, _, _ = srv._scrubber_full({}, cells=cells)
    assert len(pattern.items) > 1000
    monkeypatch.setattr(_Counting, "looks", 0)
    assert pattern.for_text(_Counting("/users/user5/appdata/local/dir12/file-0000012.dat")) is None
    assert _Counting.looks < 100


@pytest.mark.parametrize("cells", [True, False])
def test_the_forms_found_are_those_looked_for_one_by_one(hidden_sources, cells):
    """The same items are chosen as by looking for each form alone: nothing hidden before is shown now."""
    pattern, _, _ = srv._scrubber_full({}, cells=cells)
    texts = [need for _, need, _ in pattern.items]
    texts += [f"x {a} y {b.upper()} z" for a, b in zip(texts, texts[7:] + texts[:7])]
    texts += [t[1:] for t in texts] + [t[:-1] for t in texts] + ["", "nothing here", "image-", "disk"]
    texts += [f"read of {url[:n]}: HTTP 500" for url in SOURCES.values() for n in (20, 30, len(url) - 2, len(url))]
    for text in texts:
        folded = text.casefold()
        present = [i for i, (_, need, _) in enumerate(pattern.items) if need in folded]
        got = pattern.for_text(text)
        assert (list(got.groupindex) if got is not None else []) == [f"g{i}" for i in present], text


async def test_cdexp_is_stopped_though_the_end_is_a_cancellation_and_every_worker_is_busy(monkeypatch):
    """A client that closes only the server's stdout ends it by a cancelled scope. The stop then waited in the loop's
    executor, and was cancelled there where no worker had taken it yet: cdexp stayed until stdin closed (1 of 24 runs on a
    busy Mac, 2026-12-23)."""
    stopped, free = [], threading.Event()
    monkeypatch.setattr(srv, "server_process", types.SimpleNamespace(closing=False, stop=lambda: stopped.append(True)))
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(1))
    busy = asyncio.get_running_loop().run_in_executor(None, free.wait, 5)
    try:
        async with anyio.create_task_group() as group:
            async with srv.lifespan(srv.mcp):
                group.cancel_scope.cancel()
        assert not busy.done(), "the stop waited for the loop's worker"
        assert stopped == [True] and srv.server_process.closing is True
    finally:
        free.set()
        await busy
