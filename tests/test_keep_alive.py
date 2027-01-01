"""Connections to cdexp kept between requests (2026-12-31; cdexp's feature keep-alive), against a small HTTP server here."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from clouddiskexplorer_mcp import client as cl


class Server:
    """Answers each request with its connection's number; `drop` closes that many kept connections unanswered, `cut` breaks an
    answer after its headers, `refuse` closes a new connection unanswered."""

    def __init__(self):
        self.connections, self.asked, self.drop, self.cut, self.refuse = 0, [], 0, False, False
        self.features = ["keep-alive"]

    async def serve(self, reader, writer):
        self.connections += 1
        number, first = self.connections, True
        try:
            while head := await reader.readuntil(b"\r\n\r\n"):
                text = head.decode()
                length = next((int(h.split(":")[1]) for h in text.split("\r\n") if h.lower().startswith("content-length")), 0)
                await reader.readexactly(length)
                assert "transfer-encoding" not in text.lower()
                method, path = text.split()[:2]
                self.asked.append((method, path, number))
                if (self.drop and not first) or self.refuse:
                    self.drop = max(0, self.drop - 1)
                    return
                first = False
                body = json.dumps({"features": self.features} if path == "/api/info" else {"connection": number}).encode()
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body))
                if self.cut:
                    await writer.drain()
                    return
                writer.write(body)
                await writer.drain()
        except asyncio.IncompleteReadError:
            pass
        finally:
            writer.close()


class Process:
    running, generation, started_at = True, 1, None

    def connection(self):
        return self.base, "token", self.generation


@pytest.fixture
async def cdexp():
    here = Server()
    listening = await asyncio.start_server(here.serve, "127.0.0.1", 0)
    here.process = Process()
    here.process.base = f"http://127.0.0.1:{listening.sockets[0].getsockname()[1]}"
    here.client = cl.CdexpClient(here.process)
    yield here
    if here.client._kept:
        await here.client._kept[2].aclose()
    listening.close()


async def _number(answer) -> int:
    return (await answer)[0]["connection"]


async def test_gets_share_one_connection_once_cdexp_says_it_keeps_them(cdexp):
    before = [await _number(cdexp.client.get("disks")) for _ in range(2)]
    await cdexp.client.get("info")
    assert before == [1, 2] and [await _number(cdexp.client.get("disks")) for _ in range(5)] == [4] * 5


@pytest.mark.parametrize("features", [[], ["keep-alive-other"]])
async def test_an_older_cdexp_gets_a_new_connection_each_time(cdexp, features):
    cdexp.features = features
    await cdexp.client.get("info")
    assert [await _number(cdexp.client.get("disks")) for _ in range(3)] == [2, 3, 4] and cdexp.client._kept is None


async def test_what_changes_something_never_uses_a_kept_connection_and_a_ticket_may(cdexp):
    await cdexp.client.get("info")
    kept = await _number(cdexp.client.get("disks"))
    assert (await cdexp.client.post("disks", "d", "raw-ticket", body={"length": 5}))["connection"] == kept
    assert (await cdexp.client.post("disks", "d", "index", body={"rebuild": True}))["connection"] != kept
    assert (await cdexp.client.request("DELETE", "disks", "d"))[0]["connection"] != kept
    assert await _number(cdexp.client.get("disks")) == kept


async def test_a_kept_connection_that_closed_is_asked_again_on_a_new_one_once(cdexp):
    await cdexp.client.get("info")
    await cdexp.client.get("disks")
    cdexp.drop = 1
    assert await _number(cdexp.client.get("disks", "a")) == 3
    assert [a for a in cdexp.asked if a[1] == "/api/disks/a"] == [("GET", "/api/disks/a", 2), ("GET", "/api/disks/a", 3)]
    await cdexp.client.get("disks")
    cdexp.drop, cdexp.refuse = 1, True
    with pytest.raises(cl.CdexpApiError, match="cannot reach"):
        await cdexp.client.get("disks", "b")
    assert len([a for a in cdexp.asked if a[1] == "/api/disks/b"]) == 2


@pytest.mark.parametrize("fault", ["cut", "refuse"])
async def test_an_answer_that_broke_off_or_a_new_connection_that_closed_is_not_asked_again(cdexp, fault):
    await cdexp.client.get("info")
    if fault == "cut":
        await cdexp.client.get("disks")
    setattr(cdexp, fault, True)
    with pytest.raises(cl.CdexpApiError):
        await cdexp.client.get("disks", "c")
    assert len([a for a in cdexp.asked if a[1] == "/api/disks/c"]) == 1


async def test_another_cdexp_process_gets_its_own_connections(cdexp):
    await cdexp.client.get("info")
    await cdexp.client.get("disks")
    old = cdexp.client._kept[2]
    cdexp.process.generation = 2
    await cdexp.client.get("disks")  # not asked yet what the new one offers
    assert cdexp.client._kept[2] is old
    await cdexp.client.get("info")
    assert await _number(cdexp.client.get("disks")) == await _number(cdexp.client.get("disks"))  # kept from its first request on
    assert old.is_closed and cdexp.client._kept[0][0] == 2 and not cdexp.client._kept[2].is_closed


async def test_another_address_with_the_same_number_gets_its_own_connections(cdexp):
    """The suite of 2026-12-31: 119 tests failed, as a second cdexp with the first one's number was asked on the first's connection."""
    other = Server()
    listening = await asyncio.start_server(other.serve, "127.0.0.1", 0)
    await cdexp.client.get("info")
    await cdexp.client.get("disks")
    old = cdexp.client._kept[2]
    cdexp.process.base = f"http://127.0.0.1:{listening.sockets[0].getsockname()[1]}"
    asked = len(cdexp.asked)
    await cdexp.client.get("disks")
    assert old.is_closed and len(cdexp.asked) == asked and [a[:2] for a in other.asked] == [("GET", "/api/disks")]
    listening.close()


def test_another_event_loop_gets_its_own_connections(monkeypatch):
    process, made = Process(), []
    process.base = "http://127.0.0.1:9"
    client = cl.CdexpClient(process)
    client._info = (1, {"features": ["keep-alive"]}, httpx.Headers())

    async def one():
        made.append(await client._keeping("GET", ("disks",), process.base, 1))
        assert await client._keeping("GET", ("disks",), process.base, 1) is made[-1]
    asyncio.run(one())

    async def closed():
        raise RuntimeError("Event loop is closed")
    monkeypatch.setattr(made[0], "aclose", closed)  # what its connections would say: not to be tried
    asyncio.run(one())
    assert made[0] is not made[1]


async def test_many_at_once_all_get_a_connection_and_eight_are_kept(cdexp):
    await cdexp.client.get("info")
    await asyncio.gather(*(cdexp.client.get("disks") for _ in range(30)))
    after = {await _number(cdexp.client.get("disks")) for _ in range(5)}
    pool = cdexp.client._kept[2]._transport._pool
    assert len(after) == 1 and len(pool.connections) <= cl.KEPT_MOST and pool._keepalive_expiry == cl.KEPT_SECONDS < 30
    assert pool._max_connections > 10_000  # those in use: no limit, as before


async def test_a_request_is_never_sent_to_a_cdexp_that_started_while_the_old_connections_were_closed(cdexp):
    """Process 2's request closes process 1's connections; process 3 starts meanwhile, and its client takes their place."""
    third = Server()
    listening = await asyncio.start_server(third.serve, "127.0.0.1", 0)
    await cdexp.client.get("info")
    await cdexp.client.get("disks")
    key, loop, first = cdexp.client._kept
    closing, go_on = asyncio.Event(), asyncio.Event()

    class Slow:
        async def aclose(self):
            closing.set()
            await go_on.wait()
            await first.aclose()

    cdexp.client._kept = key, loop, Slow()
    cdexp.process.generation = 2
    await cdexp.client.get("info")
    second = asyncio.create_task(_number(cdexp.client.get("disks", "second")))
    await closing.wait()
    cdexp.process.base, cdexp.process.generation = f"http://127.0.0.1:{listening.sockets[0].getsockname()[1]}", 3
    await cdexp.client.get("info")
    await cdexp.client.get("disks", "third")
    go_on.set()
    await second
    listening.close()
    assert [path for _, path, _ in third.asked] == ["/api/info", "/api/disks/third"]
    assert [path for _, path, _ in cdexp.asked].count("/api/disks/second") == 1
