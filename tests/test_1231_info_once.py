"""GET info is asked once of each cdexp gui process: each question was a connection, and Windows holds a closed one's port
for two minutes, of about 15,000 (2026-12-31)."""
import httpx
import pytest

import clouddiskexplorer_mcp.client as client_module
import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError, CdexpClient, answered_by


class _Server:
    running, generation = True, 1

    def connection(self):
        return "http://127.0.0.1:1", "token", self.generation


@pytest.fixture
def made(monkeypatch):
    """A client, its server, what it was asked, and the answers it gives in turn (the last one again and again)."""
    def make(*answers):
        asked, left = [], list(answers)

        async def handle(request):
            asked.append(request.url.path)
            status, body = left.pop(0) if len(left) > 1 else left[0]
            return httpx.Response(status, json=body() if callable(body) else body)
        monkeypatch.setattr(client_module, "_http", lambda base: httpx.AsyncClient(
            base_url=base, transport=httpx.MockTransport(handle)))
        server = _Server()
        return CdexpClient(server), server, asked
    return make


ONE, TWO = (200, {"version": "1", "features": ["a"]}), (200, {"version": "2", "features": ["b"]})


async def test_one_process_is_asked_once_and_the_next_one_again(made):
    client, server, asked = made(ONE, TWO)
    for _ in range(3):
        assert (await client.get("info"))[0]["features"] == ["a"]
    assert asked == ["/api/info"]
    server.generation = 2
    answered_by.set(None)
    assert (await client.get("info"))[0]["features"] == ["b"] and answered_by.get() == 2
    answered_by.set(None)
    assert (await client.get("info"))[0]["features"] == ["b"] and answered_by.get() == 2  # held: said to be its answer
    assert len(asked) == 2


async def test_what_a_caller_changes_is_not_the_next_ones(made):
    client, _, _ = made(ONE)
    (await client.get("info"))[0]["features"].append("x")
    (await client.get("info"))[0]["features"].append("y")
    assert (await client.get("info"))[0]["features"] == ["a"]


@pytest.mark.parametrize("bad", [(200, {"features": None}), (200, {}), (200, ["features"])])
async def test_an_answer_with_no_feature_list_is_not_kept(made, bad):
    client, _, asked = made(bad, ONE)
    assert (await client.get("info"))[0] == bad[1]
    assert (await client.get("info"))[0]["features"] == ["a"] and len(asked) == 2


async def test_an_error_is_not_kept(made):
    client, _, asked = made((500, {"error": "x", "code": "y"}), ONE)
    with pytest.raises(CdexpApiError):
        await client.get("info")
    assert (await client.get("info"))[0]["features"] == ["a"] and len(asked) == 2


async def test_other_routes_and_a_query_are_asked_each_time(made):
    client, _, asked = made(ONE)
    for _ in range(2):
        await client.get("disks")
        await client.get("info", params={"x": 1})
    assert len(asked) == 4


async def test_a_process_that_started_meanwhile_is_the_one_held(made):
    def restart():
        server.generation = 2  # another call started the next cdexp while the first one's answer was on its way
        return ONE[1]
    client, server, asked = made((200, restart), TWO)
    assert (await client.get("info"))[0]["features"] == ["a"]
    assert (await client.get("info"))[0]["features"] == ["b"] and len(asked) == 2


async def test_server_info_asks_again(call, monkeypatch):
    asked, real = [], srv.client.request

    async def request(method, *segments, **kwargs):
        asked.append(segments)
        return await real(method, *segments, **kwargs)
    monkeypatch.setattr(srv.client, "request", request)
    await srv._features()
    await srv._features()
    assert asked.count(("info",)) == 1
    await call("cdexp_server_info")
    assert asked.count(("info",)) == 2
