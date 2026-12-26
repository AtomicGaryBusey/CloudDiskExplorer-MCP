"""Overlapping and repeated opens of one name: each URL that cdexp may hold stays scrubbed. Every URL here is made up."""

from __future__ import annotations

import asyncio
import itertools

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

A = "https://one.example.net/shareAAAAAAAA/first-disk.vhd?sv=2024&sig=SIGAAAAAAAAAAAA"
B = "https://two.example.net/shareBBBBBBBB/second-disk.vhd?sv=2024&sig=SIGBBBBBBBBBBBB"
REAL_APPROVED = srv._approved_secret
URLS = {"op://V/a/url": A, "op://V/b/url": B}
PIECES = {A: ("shareAAAAAAAA", "first-disk", "SIGAAAA"), B: ("shareBBBBBBBB", "second-disk", "SIGBBBB")}


def _shown(url: str) -> list[str]:
    text = srv._scrub(f"job 3: request to {url} failed; {url.partition('?')[0]} was reset")
    return [piece for piece in PIECES[url] if piece in text]


class Cdexp:
    """A cdexp whose list, approval and POST each wait where a test says."""

    def __init__(self):
        self.disks: list[dict] = []
        self.posts: list[str] = []
        self.gates: dict[str, asyncio.Event] = {}
        self.fail: dict[str, Exception] = {}
        self.makes_it = True

    async def pause(self, where: str) -> None:
        if where in self.gates:
            await self.gates[where].wait()

    async def require(self, *_a):
        await self.pause("require")

    async def get(self, *segments, **_kw):
        await self.pause("list")
        return ([] if segments == ("jobs",) else list(self.disks)), {}

    async def approved(self, _operation, ref, _purpose):
        await self.pause("approve " + ref)
        if ref in self.fail:
            raise self.fail[ref]
        return URLS[ref]

    async def post(self, *_segments, body=None):
        self.posts.append(body["url"])
        await self.pause("post")
        if self.makes_it:
            self.disks.append({"name": body["name"], "transient": True})
        if body["url"] in self.fail:
            raise self.fail[body["url"]]
        return {"name": body["name"]}

    async def request(self, _method, *segments, **_kw):
        self.disks = [d for d in self.disks if d["name"] != segments[-1]]
        return {"removed": segments[-1]}, {}


@pytest.fixture
def cdexp(monkeypatch):
    fake = Cdexp()
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)
    monkeypatch.setenv(srv.vault.PREFIX_ENV, "op://V/")
    monkeypatch.setattr(srv, "_require", fake.require)
    monkeypatch.setattr(srv, "_approved_secret", fake.approved)
    for name in ("get", "post", "request"):
        monkeypatch.setattr(srv.client, name, getattr(fake, name))
    monkeypatch.setattr(srv.client.server, "generation", 7)

    async def generation():
        return srv.client.server.generation
    monkeypatch.setattr(srv.client, "generation", generation)
    return fake


def _open(ref: str, disk: str = "web01"):
    return asyncio.create_task(srv.cdexp_open_secret_disk(disk, ref, "a test"))


async def _settle():
    for _ in range(20):
        await asyncio.sleep(0)


@pytest.mark.parametrize("held", ["require", "list", "approve op://V/a/url", "post"])
async def test_a_second_open_of_a_name_is_refused_wherever_the_first_waits(cdexp, held):
    cdexp.gates[held] = asyncio.Event()
    first = _open("op://V/a/url")
    await _settle()
    second = _open("op://V/b/url")
    await _settle()
    assert second.done()
    with pytest.raises(srv.ToolError, match="another call is opening"):
        await second
    cdexp.gates[held].set()
    assert (await first)["transient"] and cdexp.posts == [A] and _shown(A) == []
    assert srv._secret_disks == {"web01": "op://V/a/url"} and not getattr(srv, "_secret_opening", None)


@pytest.mark.parametrize("order", list(itertools.permutations(URLS)))
async def test_opens_of_two_names_at_once_both_go_on(cdexp, order):
    for ref in URLS:
        cdexp.gates["approve " + ref] = asyncio.Event()
    tasks = {ref: _open(ref, disk) for ref, disk in zip(URLS, ("web01", "web02"))}
    await _settle()
    for ref in order:
        cdexp.gates["approve " + ref].set()
        await tasks[ref]
    assert _shown(A) == _shown(B) == [] and sorted(cdexp.posts) == [A, B]


@pytest.mark.parametrize("how", ["denied", "cancelled"])
async def test_a_name_whose_open_ended_can_be_opened(cdexp, how):
    if how == "denied":
        cdexp.fail["op://V/a/url"] = srv.ToolError("not approved")
    else:
        cdexp.gates["approve op://V/a/url"] = asyncio.Event()
    first = _open("op://V/a/url")
    await _settle()
    if how == "cancelled":
        first.cancel()
    with pytest.raises((srv.ToolError, asyncio.CancelledError)):
        await first
    assert not getattr(srv, "_secret_opening", None) and not srv._secret_urls
    assert (await _open("op://V/b/url"))["transient"] and srv._secret_disks == {"web01": "op://V/b/url"}


@pytest.mark.parametrize("ends", ["ok", "timeout"])
async def test_an_open_after_one_whose_end_is_not_known_keeps_both_urls(cdexp, ends):
    cdexp.makes_it = False
    cdexp.fail[A] = CdexpApiError(0, "timeout", "cdexp did not answer in time")
    with pytest.raises(srv.ToolError):
        await _open("op://V/a/url")
    if ends == "timeout":
        cdexp.fail[B] = CdexpApiError(0, "timeout", "cdexp did not answer in time")
    second = _open("op://V/b/url")
    if ends == "ok":
        await second
        assert srv._source("web01", "x") == srv.SECRET_SOURCE.format(ref="op://V/b/url")
    else:
        with pytest.raises(srv.ToolError):
            await second
        assert "op://V/a/url or op://V/b/url" in srv._source("web01", "x")  # either can be the disk's
    assert _shown(A) == _shown(B) == []


async def test_a_cancelled_post_keeps_its_url_and_frees_the_name(cdexp):
    cdexp.gates["post"] = asyncio.Event()
    first = _open("op://V/a/url")
    await _settle()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert _shown(A) == [] and not getattr(srv, "_secret_opening", None)


async def test_a_name_closed_and_opened_again_keeps_every_url(cdexp):
    for ref in URLS:
        await _open(ref)
        await srv.cdexp_close_inner("web01")
    assert srv._secret_urls == {} and _shown(A) == _shown(B) == []
    srv.client.server.generation = 8  # another cdexp gui: the jobs that could quote them are gone
    assert _shown(A) and _shown(B)
    await _open("op://V/a/url")
    await srv.cdexp_close_inner("web01")
    assert list(srv._retired_secrets) == [("web01", A)]


async def test_a_disk_closed_while_its_open_waits_for_the_answer_leaves_its_name_free(cdexp):
    cdexp.gates["post"] = asyncio.Event()
    first = _open("op://V/a/url")
    await _settle()
    cdexp.disks.append({"name": "web01", "transient": True})  # made; the answer is on its way
    await srv.cdexp_close_inner("web01")
    cdexp.makes_it = False
    cdexp.gates["post"].set()
    await first
    assert srv._secret_disks == {} and _shown(A) == []


def test_the_disks_name_stays_readable(cdexp):
    srv._secret_urls["first-disk"], srv._secret_disks["first-disk"] = A, "op://V/a/url"
    assert srv._scrub("cannot open disk 'first-disk'") == "cannot open disk 'first-disk'"


@pytest.mark.parametrize("before, after", [("", "\n"), ("", "\r\n"), ("", "\r"), ("\r\n", ""), ("\n", " \n"), (" ", "\t")])
async def test_white_space_round_a_reference_is_in_no_placeholder(cdexp, monkeypatch, tmp_path, call, before, after):
    """The form that a person approves is the one kept (security review, acf_c5848ad1: a line break split a CSV's row)."""
    import csv
    import io
    import os

    from test_round23 import _report
    asked = []
    monkeypatch.setattr(srv, "_approved_secret", REAL_APPROVED)
    monkeypatch.setattr(srv.vault, "approve", lambda _operation, ref, _purpose: asked.append(ref) or True)
    monkeypatch.setattr(srv.vault, "read", lambda ref: URLS[ref].encode())
    await _open(before + "op://V/a/url" + after)
    assert asked == ["op://V/a/url"] and srv._secret_disks == {"web01": "op://V/a/url"}
    text = io.StringIO()
    csv.writer(text).writerows([["1", A, "x"], ["2", f"said, {A}", "y"]])
    raw = text.getvalue().encode()
    hidden = srv.SECRET_SOURCE.format(ref="op://V/a/url")
    rows = [["1", hidden, "x"], ["2", f"said, {hidden}", "y"]]

    async def chunks(*_a, **_kw):
        yield raw

    monkeypatch.setattr(srv.client, "chunks", chunks)
    fd = os.open(tmp_path / "x.csv", os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    try:  # the file that cdexp_export_results saves
        await srv._write_results("1", "t", fd, {"bytes": 0, "written": 0}, srv._window_scrubber(), srv.time.monotonic() + 60)
    finally:
        os.close(fd)
    assert list(csv.reader(io.StringIO((tmp_path / "x.csv").read_bytes().decode(), newline=""))) == rows
    _report(monkeypatch, raw.decode(), "timeline")
    page = await call("cdexp_job_result_text", job_id="1-1", format="csv")  # and the text as a page
    assert list(csv.reader(io.StringIO(page["data"], newline=""))) == rows


async def test_a_reference_that_may_not_be_used_asks_nobody_and_keeps_nothing(cdexp):
    for ref in ("op://Other/a/url", "op://V/a\n/url", "nothing"):
        with pytest.raises(srv.ToolError, match="reference"):
            await _open(ref)
    assert not srv._secret_disks and not srv._secret_urls and not cdexp.posts
