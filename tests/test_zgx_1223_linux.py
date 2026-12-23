"""The server on Linux (ZGX, 2026-12-23): its end while an export runs, and the time of a scan of a large result."""

from __future__ import annotations

import json
import subprocess
import sys
import time

import pytest
from conftest import CDEXP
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
