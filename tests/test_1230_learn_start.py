"""Round r1230: in a blind examination cdexp's list of disks has LEARN_SECONDS to come; cdexp's own start is not counted in it."""

import asyncio
import sys
import time

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.process import CdexpServer, CdexpStartError

DISKS = [{"name": "pc", "description": "https://images.example.org/quokka/case.E01"}]


class Server:
    generation, starting = 3, False


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "LEARN_SECONDS", 0.2)
    monkeypatch.setattr(srv.client, "server", Server())
    return srv.client.server


def _get(monkeypatch, server, start, answer, fails=None):
    async def get(*segments, params=None):
        assert segments == ("disks",)
        if start:
            server.starting = True
            await asyncio.sleep(start)
            if fails:
                server.starting = False
                raise fails
            server.generation += 1
            server.starting = False
        await asyncio.sleep(answer)
        return DISKS, {}
    monkeypatch.setattr(srv.client, "get", get)


@pytest.mark.parametrize("start, answer, known", [
    (0.7, 0, True), (0.7, 0.1, True), (0.1, 0.15, True),  # the start alone, or with the answer, takes longer than the limit
    (0, 0.05, True), (0, 0.9, False), (0.3, 1.5, False)])  # an answer that takes longer is still not waited for
async def test_only_the_answer_is_limited(monkeypatch, server, start, answer, known):
    _get(monkeypatch, server, start, answer)
    began = time.monotonic()
    await srv._learn_sources()
    assert srv._sources_unread == ("" if known else "failed")
    assert (srv._saved_sources == {"pc": DISKS[0]["description"]}) is known
    if not known:
        assert time.monotonic() - began < start + 0.75


async def test_a_start_that_fails_is_said_as_before(monkeypatch, server):
    _get(monkeypatch, server, 0.5, 0, CdexpStartError("no"))
    await srv._learn_sources()
    assert srv._sources_unread == "not started"


async def test_the_limit_leaves_no_timer_behind(monkeypatch, server):
    _get(monkeypatch, server, 0, 0)
    timers = []
    loop = asyncio.get_running_loop()
    later = loop.call_later

    def call_later(*args, **kwargs):
        timers.append(later(*args, **kwargs))
        return timers[-1]
    monkeypatch.setattr(loop, "call_later", call_later)
    await srv._learn_sources()
    assert timers and all(t.cancelled() for t in timers)


@pytest.mark.parametrize("fails", [False, True])
def test_a_server_says_that_it_is_starting_only_while_it_is(monkeypatch, fails):
    server, seen = CdexpServer(sys.executable), []

    def start():
        seen.append(server.starting)
        if fails:
            raise CdexpStartError("no")
    monkeypatch.setattr(server, "_start", start)
    assert server.starting is False
    if fails:
        with pytest.raises(CdexpStartError):
            server.connection()
    else:
        server.connection()
    assert seen == [True] and server.starting is False
