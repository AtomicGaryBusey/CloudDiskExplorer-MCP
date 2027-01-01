"""A small async client for the `cdexp gui` HTTP API (AzureVhdExplorer/docs/reference/gui-api.md).

- Each disk name, volume label and job ID is percent-encoded as one path segment: labels hold `:`,
  `@`, `+` and even `/` (`lvm:vg/lv`), and the server splits the path before decoding it. A segment of
  `.` or `..` (cdexp accepts both as disk names) is encoded too, or httpx would resolve it away and the
  request would reach another route.
- JSON integers beyond 2^53 arrive as decimal strings. They are passed on exactly as received.
- Error messages come from cdexp already scrubbed of SAS tokens and are passed through unchanged.
  Transport errors are reported by type only: their text can quote a URL with a download ticket.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import copy
import importlib.util
import logging
import sys
import time
from typing import Any, AsyncContextManager, AsyncIterator, Callable
from urllib.parse import quote

import httpx

from .process import CdexpServer

# httpcore runs `import sniffio` several times in every request, and Python does not remember a module it did not find:
# each one searched all of sys.path again (8.6 ms each on a busy Windows ARM64, most of a chained search's test time).
# Nothing this project installs brings it in. None in sys.modules answers "not there" at once, which httpcore reads as asyncio, as before.
if importlib.util.find_spec("sniffio") is None:
    sys.modules["sniffio"] = None  # type: ignore[assignment]

# Long reads: the first request on a remote image opens it (an E01 over HTTPS can take minutes).
TIMEOUT = httpx.Timeout(600.0, connect=10.0)

# httpx logs each request's URL at INFO: a download ticket, and disk names and paths from the evidence.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

log = logging.getLogger(__name__)


class _Stalls:
    """The longest the event loop did not run while inside, in `longest` (seconds past the tick it was due). A connect
    can time out because this process stood still, with a server that answers (2026-12-30)."""

    STEP = 0.1

    def __enter__(self) -> "_Stalls":
        self.loop = asyncio.get_running_loop()
        self.last, self.longest = self.loop.time(), 0.0
        self.handle = self.loop.call_later(self.STEP, self._tick)
        return self

    def _gap(self) -> None:
        now = self.loop.time()
        self.longest, self.last = max(self.longest, now - self.last - self.STEP), now

    def _tick(self) -> None:
        self._gap()
        self.handle = self.loop.call_later(self.STEP, self._tick)

    def __exit__(self, *exc: object) -> None:
        self._gap()
        self.handle.cancel()


# Backlog (2026-11-12), items 18 and 22: cdexp a8fe9d0 (raw-lock-per-chunk) and a9865a5 (volume-source-waiting) answer
# 503 source_waiting within about a second where a call would queue behind a read waiting out an outage of the disk's
# source. A caller deciding something on cdexp's answers (an offer) sets a list here, and each such error made in its
# context is added to it, however deep the helper that met it swallowed it.
waiting_seen: contextvars.ContextVar[list["CdexpApiError"] | None] = contextvars.ContextVar("cdexp_waiting_seen",
                                                                                           default=None)


# The generation (CdexpServer) of the cdexp gui that answered this context's last request: what tags a job ID in that
# answer. Asking for the connection again could start another cdexp, whose number would then name another job.
answered_by: contextvars.ContextVar[int | None] = contextvars.ContextVar("cdexp_answered_by", default=None)


class JobNumber(str):
    """A job's number in one cdexp gui (`generation`): a request with it goes to no other, whose job of that number is
    another job."""

    generation: int

    def __new__(cls, number: str, generation: int) -> "JobNumber":
        made = super().__new__(cls, number)
        made.generation = generation
        return made


class CdexpApiError(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}
        seen = waiting_seen.get()
        if seen is not None and code == "source_waiting":
            seen.append(self)


def _segment(value: str) -> str:
    encoded = quote(str(value), safe="")
    return encoded.replace(".", "%2E") if encoded in (".", "..") else encoded


def api_path(*segments: str) -> str:
    return "/api/" + "/".join(_segment(s) for s in segments)


class CdexpClient:
    def __init__(self, server: CdexpServer):
        self.server = server
        # Backlog item 56: what the server watches each route request with (an async context manager for METHOD and
        # the path's segments, around the request, or around a download as long as it streams); None watches nothing.
        # Backlog item 61: it is given the query too, and may yield a dict, which a GET fills with cdexp's answer
        # ("data") once it came, so the watch can tell what the request did (GET disks/{disk}'s layout_skipped).
        self.watch: Callable[[str, tuple[str, ...], dict[str, Any] | None],
                             AsyncContextManager[dict[str, Any] | None]] | None = None
        # GET info's answer and the generation that gave it: what cdexp offers cannot change while its process runs, and
        # nearly every tool asks. Each question was a connection, which Windows holds for two minutes after it closed,
        # of about 15,000 (2026-12-31).
        self._info: tuple[int, Any, httpx.Headers] | None = None
        # The client whose connections are kept (_keeping), for one cdexp process (by its number and its address) and one event loop.
        self._kept: tuple[tuple[int, str], Any, httpx.AsyncClient] | None = None

    def _watching(self, method: str, segments: tuple[str, ...],
                  params: dict[str, Any] | None = None) -> AsyncContextManager[Any]:
        return self.watch(method, segments, params) if self.watch is not None else contextlib.nullcontext()

    async def _connection(self) -> tuple[str, str, int]:
        return await asyncio.to_thread(self.server.connection)

    async def generation(self) -> int:
        """Which cdexp gui process answers now (it is started if needed)."""
        return (await self._connection())[2]

    def _unreachable(self, exc: Exception, generation: int | None = None) -> CdexpApiError:
        # Where the request's own generation is given: another call may have started the next cdexp already.
        gone = not self.server.running or generation not in (None, self.server.generation)
        if isinstance(exc, httpx.ReadTimeout) and not gone:
            return CdexpApiError(0, "timeout", f"cdexp gui did not answer within {TIMEOUT.read:.0f} s; it is still "
                                 "running, probably still opening or reading a remote image: try again shortly, "
                                 "one disk at a time")
        if gone:
            return _exited()
        if isinstance(exc, httpx.ConnectTimeout):
            return CdexpApiError(0, "unreachable", _no_connection())
        return CdexpApiError(0, "unreachable", f"cannot reach the cdexp gui server ({type(exc).__name__})")

    async def _once_more(self, send: Callable[[], Any], generation: int) -> Any:
        """send(), tried a second time after a ConnectTimeout while the same cdexp still runs: no connection was made,
        so nothing was sent and nothing is done twice. No other failure is tried again. Each timeout is written to this
        server's log, so that a second try that works does not hide it."""
        for attempt in (1, 2):
            with _Stalls() as stalls:
                try:
                    return await send()
                except httpx.ConnectTimeout as exc:
                    failed = exc
            running = self.server.running and self.server.generation == generation
            started = getattr(self.server, "started_at", None)
            causes, cause = [], failed.__cause__ or failed.__context__
            while cause is not None and len(causes) < 4:  # types alone: a transport error's text can quote a URL
                causes.append(type(cause).__name__)
                cause = cause.__cause__ or cause.__context__
            log.warning("no connection to cdexp gui (try %d of 2): %s after the cdexp server started, process %s, "
                        "event loop stood still %.1f s at the longest, cause %s", attempt,
                        "?" if started is None else f"{time.monotonic() - started:.0f} s",
                        "running" if running else "not running", stalls.longest, " < ".join(causes) or "?")
            if attempt == 2 or not running:
                raise failed

    async def _keeping(self, method: str, segments: tuple[str, ...], base: str, generation: int) -> httpx.AsyncClient | None:
        """The client that keeps its connections, where this cdexp does too (feature keep-alive) and the request may be sent
        again: a kept connection can close just as it is used. So never for one that changes something; a ticket may be
        asked for twice. None: a new connection."""
        if self._info is None or self._info[0] != generation or KEEP_ALIVE_FEATURE not in self._info[1]["features"]:
            return None
        if method != "GET" and not (method == "POST" and segments[-1] in TICKETS):
            return None
        loop = asyncio.get_running_loop()
        if self._kept is None or self._kept[:2] != ((generation, base), loop):  # never another cdexp's connection
            old, mine = self._kept, ((generation, base), loop, _http(base, httpx.Limits(
                max_connections=None, max_keepalive_connections=KEPT_MOST, keepalive_expiry=KEPT_SECONDS)))
            self._kept = mine
            if old is not None and old[1] is loop:  # the cdexp it spoke to is gone
                await old[2].aclose()
                if self._kept is not mine:  # one more cdexp started meanwhile: what is kept now speaks to that one
                    return None
        return self._kept[2]

    async def _send_kept(self, http: httpx.AsyncClient, send: Callable[..., Any], generation: int) -> httpx.Response | None:
        """send() on `http`; None where a connection kept from an earlier request closed before its answer began: to be sent
        on a new one."""
        seen: set[str] = set()

        async def trace(event: str, _: Any) -> None:
            seen.add(event)
        try:
            return await self._once_more(lambda: send(http, {"trace": trace}), generation)
        except (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError, httpx.CloseError):
            if "connection.connect_tcp.started" in seen or "http11.receive_response_headers.complete" in seen:
                raise
            return None

    async def request(self, method: str, *segments: str, params: dict[str, Any] | None = None,
                      body: dict[str, Any] | None = None) -> tuple[Any, httpx.Headers]:
        base, token, generation = await self._connection()
        _same_cdexp(segments, generation)
        headers = {"X-Cdexp-Token": token}
        try:
            def send(http: httpx.AsyncClient, extensions: dict[str, Any] | None = None) -> Any:
                return http.request(method, api_path(*segments), params=_query(params), headers=headers, json=body,
                                    extensions=extensions)
            kept = await self._keeping(method, segments, base, generation)
            response = await self._send_kept(kept, send, generation) if kept is not None else None
            if response is None:
                async with _http(base) as http:
                    response = await self._once_more(lambda: send(http), generation)
        except httpx.HTTPError as exc:
            raise self._unreachable(exc, generation) from None
        answered_by.set(generation)
        if response.status_code >= 400:
            raise _error(response)
        try:
            return response.json(), response.headers
        except ValueError:
            raise CdexpApiError(response.status_code, "bad_response", "cdexp gui answered with something other "
                                "than JSON") from None

    def ask_info_again(self) -> None:
        """Before a caller that shows what can change while cdexp runs (the optional readers, the build's files)."""
        self._info = None

    async def get(self, *segments: str, params: dict[str, Any] | None = None) -> tuple[Any, httpx.Headers]:
        if segments != ("info",) or params:
            return await self._get(segments, params)
        if self._info is None or self._info[0] != await self.generation():
            data, headers = await self._get(segments, params)
            if not isinstance(data, dict) or not isinstance(data.get("features"), list):
                return data, headers
            self._info = answered_by.get(), data, headers  # the one that answered: another can have started meanwhile
        generation, data, headers = self._info
        answered_by.set(generation)
        return copy.deepcopy(data), headers

    async def _get(self, segments: tuple[str, ...], params: dict[str, Any] | None) -> tuple[Any, httpx.Headers]:
        async with self._watching("GET", segments, params) as seen:
            data, headers = await self.request("GET", *segments, params=params)
            if isinstance(seen, dict):
                seen["data"] = data
            return data, headers

    async def post(self, *segments: str, body: dict[str, Any] | None = None) -> Any:
        async with self._watching("POST", segments):
            data, _ = await self.request("POST", *segments, body=body if body is not None else {})
        return data

    async def chunks(self, segments: tuple[str, ...], ticket: str, params: dict[str, Any] | None = None,
                     headers: dict[str, str] | None = None) -> AsyncIterator[bytes]:
        """_stream's bytes, watched for as long as they stream (backlog item 56)."""
        async with self._watching("GET", segments, params):
            async with contextlib.aclosing(self._stream(segments, ticket, params, headers)) as stream:
                async for chunk in stream:
                    yield chunk

    async def _stream(self, segments: tuple[str, ...], ticket: str, params: dict[str, Any] | None = None,
                      headers: dict[str, str] | None = None) -> AsyncIterator[bytes]:
        """A ticketed download's bytes as they arrive (params: more query parameters, such as a range). Stopping early closes the connection, which ends the
        download server-side. The response has no Content-Length by design: the end is known only by
        reading to it, and a reset after the headers is an error, never a short file."""
        base, _, generation = await self._connection()
        _same_cdexp(segments, generation)
        try:
            async with _http(base) as http:
                response = await self._once_more(lambda: http.send(http.build_request(
                    "GET", api_path(*segments), params={**(_query(params) or {}), "ticket": ticket}), stream=True),
                    generation)
                async with contextlib.aclosing(response):
                    if response.status_code >= 400:
                        await response.aread()
                        raise _error(response)
                    if headers is not None:  # the response's headers, for a caller that reads one (X-Cdexp-Slack)
                        headers.update(response.headers.items())
                    async for chunk in response.aiter_bytes():
                        yield chunk
        except httpx.HTTPError as exc:
            if not self.server.running or self.server.generation != generation or isinstance(exc, httpx.ReadTimeout):
                raise self._unreachable(exc, generation) from None
            if isinstance(exc, httpx.ConnectTimeout):  # nothing came: not a download cut off
                raise CdexpApiError(0, "read_failed", _no_connection()) from None
            raise CdexpApiError(0, "read_failed", f"the download was cut off ({type(exc).__name__})") from None

    async def download(self, segments: tuple[str, ...], ticket: str, offset: int, max_bytes: int,
                       params: dict[str, Any] | None = None,
                       headers: dict[str, str] | None = None,
                       passed: Callable[[bytes], None] | None = None) -> tuple[bytes, bool]:
        """Bytes [offset, offset + max_bytes) of a ticketed download (offset counted from the first byte it
        sends), and whether more followed; headers, if given, gets the response's headers, and passed the bytes
        before offset, a piece at a time."""
        skipped, kept = 0, bytearray()
        stream = self.chunks(segments, ticket, params, **({"headers": headers} if headers is not None else {}))
        try:
            async for chunk in stream:
                if skipped < offset:
                    take = min(len(chunk), offset - skipped)
                    skipped += take
                    if passed is not None:
                        passed(chunk[:take])
                    chunk = chunk[take:]
                if not chunk:
                    continue
                room = max_bytes - len(kept)
                kept += chunk[:room]
                if len(chunk) > room:
                    return bytes(kept), True
        finally:
            await stream.aclose()
        return bytes(kept), False


def _no_connection() -> str:
    return (f"no connection to the cdexp gui server within {TIMEOUT.connect:.0f} s, twice; its process is still "
            "running. This program standing still that long (a machine asleep or very busy) can cause this, and so can "
            "something between the two: try again")


def _exited() -> CdexpApiError:
    return CdexpApiError(0, "server_exited", "the cdexp gui server exited; it is started again on the next call, and "
                         "its jobs are gone")


def _same_cdexp(segments: tuple[str, ...], generation: int) -> None:
    if any(isinstance(s, JobNumber) and s.generation != generation for s in segments):
        raise _exited()


# Kept connections (2026-12-31; cdexp's feature keep-alive): Windows holds the port of each closed connection for two minutes,
# of about 15,000, and a test run reached 14,952 with a new connection for every request. cdexp closes one that waits 30 s.
KEEP_ALIVE_FEATURE = "keep-alive"
KEPT_MOST, KEPT_SECONDS = 8, 5.0  # those waiting; those in use have no limit here
TICKETS = frozenset({"download-ticket", "raw-ticket", "result-ticket"})


def _http(base: str, limits: httpx.Limits | None = None) -> httpx.AsyncClient:
    """A client for the cdexp gui, for one request unless `limits` says what to keep. Its base is the plain-http loopback URL cdexp prints, so no TLS is
    used: verify=False keeps httpx from building a verifying SSL context (certifi's whole bundle) for every request,
    about 0.3 s each under OpenSSL 3.0 on Windows x64, which had used up a 1 s budget before any byte was read
    (Cloud Disk Explorer (Windows x86), 2026-12-03). trust_env=False: a loopback request never goes through a proxy
    or .netrc taken from the environment. An https base, were cdexp ever to print one, keeps verification."""
    plain = base.startswith("http://")
    return httpx.AsyncClient(base_url=base, timeout=TIMEOUT, verify=not plain, trust_env=not plain,
                             **({"limits": limits} if limits is not None else {}))


def _query(params: dict[str, Any] | None) -> dict[str, str | list[str]] | None:
    if not params:
        return None
    out: dict[str, str | list[str]] = {}
    for key, value in params.items():
        if value is None:
            continue
        if isinstance(value, (list, tuple)):  # repeated: KEY=a&KEY=b (find's exclude, cdexp find-excludes)
            out[key] = [str(item) for item in value]
            continue
        out[key] = ("1" if value else "0") if isinstance(value, bool) else str(value)
    return out


def _error(response: httpx.Response) -> CdexpApiError:
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict) or "error" not in data:
        return CdexpApiError(response.status_code, "http_error", f"cdexp gui answered HTTP {response.status_code}")
    extra = {k: v for k, v in data.items() if k not in ("error", "code")}
    return CdexpApiError(response.status_code, str(data.get("code", "")), str(data["error"]), extra)
