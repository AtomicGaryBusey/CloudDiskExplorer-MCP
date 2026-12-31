"""A connection that times out is tried once more, and is written to the server's log (2026-12-30: groups of
ConnectTimeout on a Windows ARM64 laptop, cause not known)."""
import asyncio
import logging
import time

import httpx
import pytest

import clouddiskexplorer_mcp.client as client_module
from clouddiskexplorer_mcp.client import CdexpApiError, CdexpClient


class _Server:
    running, generation = True, 1

    def __init__(self):
        self.started_at = time.monotonic() - 65

    def connection(self):
        return "http://127.0.0.1:1", "token", 1


@pytest.fixture
def made(monkeypatch):
    """A client whose transport does, in turn, what `plan` lists: an exception to raise, or None to answer."""
    def make(*plan):
        plan, got = list(plan), []

        async def handle(request):
            got.append(request.content)
            step = plan.pop(0) if plan else None
            if callable(step):
                step = step()
            if step is not None:
                raise step
            return httpx.Response(200, json={"ok": True}) if "ticket" not in str(request.url) else httpx.Response(200, content=b"bytes")

        monkeypatch.setattr(client_module, "_http", lambda base: httpx.AsyncClient(
            base_url=base, transport=httpx.MockTransport(handle)))
        return CdexpClient(_Server()), got
    return make


def _timeout():
    exc = httpx.ConnectTimeout("")
    exc.__cause__ = TimeoutError("http://127.0.0.1:1/api/x?ticket=SECRET")
    exc.__cause__.__cause__ = OSError("ticket=SECRET")
    return exc


def _lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "clouddiskexplorer_mcp.client"]


async def _stream(client):
    return b"".join([chunk async for chunk in client._stream(("disks",), "one")])


async def test_the_second_try_answers_and_the_first_is_logged(made, caplog):
    client, got = made(_timeout())
    assert await client.post("disks", body={"a": 1}) == {"ok": True}
    assert len(got) == 2 and got[0] == got[1] and got[0]
    [line] = _lines(caplog)
    assert "try 1 of 2" in line and "65 s after" in line and "process running" in line and "stood still 0.0 s" in line
    assert line.endswith("cause TimeoutError < OSError") and "SECRET" not in line
    assert caplog.records[-1].levelno == logging.WARNING


async def test_two_timeouts_say_what_is_known(made, caplog):
    client, got = made(_timeout(), _timeout())
    with pytest.raises(CdexpApiError) as raised:
        await client.get("info")
    assert raised.value.code == "unreachable" and len(got) == 2
    assert "within 10 s, twice; its process is still running" in str(raised.value) and "cannot reach" not in str(raised.value)
    assert [("try 1" in a, "try 2" in b) for a, b in [_lines(caplog)]] == [(True, True)]


@pytest.mark.parametrize("failure", [httpx.ReadTimeout(""), httpx.ConnectError(""), httpx.ReadError("")])
async def test_no_other_failure_is_tried_again(made, caplog, failure):
    client, got = made(failure)
    with pytest.raises(CdexpApiError):
        await client.post("disks", body={})
    assert len(got) == 1 and not _lines(caplog)


@pytest.mark.parametrize("gone", ["stopped", "another"])
async def test_no_second_try_of_a_cdexp_that_is_gone(made, caplog, gone):
    client, got = made()

    def lose():
        if gone == "stopped":
            client.server.running = False
        else:
            client.server.generation = 2
        return _timeout()

    client, got = made(lose)
    with pytest.raises(CdexpApiError) as raised:
        await client.get("info")
    assert raised.value.code == "server_exited" and len(got) == 1 and "process not running" in _lines(caplog)[0]


async def test_a_download_gets_the_second_try(made, caplog):
    client, got = made(_timeout())
    assert await _stream(client) == b"bytes" and len(got) == 2 and len(_lines(caplog)) == 1


async def test_a_download_with_no_connection_twice_is_not_called_cut_off(made):
    client, got = made(_timeout(), _timeout())
    with pytest.raises(CdexpApiError) as raised:
        await _stream(client)
    assert raised.value.code == "read_failed" and "twice" in str(raised.value) and "cut off" not in str(raised.value)


async def test_a_download_stopped_early_closes_its_answer(monkeypatch):
    closed = []

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"one"
            yield b"two"

        async def aclose(self):
            closed.append(True)

    async def handle(request):
        return httpx.Response(200, stream=Body())

    monkeypatch.setattr(client_module, "_http", lambda base: httpx.AsyncClient(base_url=base, transport=httpx.MockTransport(handle)))
    stream = CdexpClient(_Server())._stream(("disks",), "one")
    assert await anext(stream) == b"one" and not closed
    await stream.aclose()
    assert closed


async def test_the_log_says_how_long_the_loop_stood_still(made, caplog):
    def block():
        time.sleep(0.6)
        return _timeout()

    client, _ = made(block)
    await client.get("info")
    stood = float(_lines(caplog)[0].split("stood still ")[1].split(" s")[0])
    assert 0.4 <= stood < 5


async def test_a_wait_that_lets_the_loop_run_is_no_stall(made, caplog):
    client, _ = made(None)
    real = client_module._http

    def slow(base):
        async def handle(request):
            handle.count += 1
            if handle.count == 1:
                await asyncio.sleep(0.6)
                raise _timeout()
            return httpx.Response(200, json={})
        handle.count = 0
        slow.handle = getattr(slow, "handle", handle)
        return httpx.AsyncClient(base_url=base, transport=httpx.MockTransport(slow.handle))

    client_module._http = slow
    try:
        await client.get("info")
    finally:
        client_module._http = real
    assert float(_lines(caplog)[0].split("stood still ")[1].split(" s")[0]) < 0.3


def test_a_started_server_keeps_when(cdexp_server):
    cdexp_server.connection()
    assert 0 <= time.monotonic() - cdexp_server.started_at < 36000
