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
import logging
from typing import Any
from urllib.parse import quote

import httpx

from .process import CdexpServer

TIMEOUT = httpx.Timeout(120.0, connect=10.0)

# httpx logs each request's URL at INFO: a download ticket, and disk names and paths from the evidence.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)


class CdexpApiError(Exception):
    def __init__(self, status: int, code: str, message: str, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra or {}


def _segment(value: str) -> str:
    encoded = quote(str(value), safe="")
    return encoded.replace(".", "%2E") if encoded in (".", "..") else encoded


def api_path(*segments: str) -> str:
    return "/api/" + "/".join(_segment(s) for s in segments)


class CdexpClient:
    def __init__(self, server: CdexpServer):
        self.server = server

    async def _connection(self) -> tuple[str, str, int]:
        return await asyncio.to_thread(self.server.connection)

    async def generation(self) -> int:
        """Which cdexp gui process answers now (it is started if needed)."""
        return (await self._connection())[2]

    def _unreachable(self, exc: Exception) -> CdexpApiError:
        if not self.server.running:
            return CdexpApiError(0, "server_exited", "the cdexp gui server exited; it is started again on the "
                                 "next call, and its jobs are gone")
        return CdexpApiError(0, "unreachable", f"cannot reach the cdexp gui server ({type(exc).__name__})")

    async def request(self, method: str, *segments: str, params: dict[str, Any] | None = None,
                      body: dict[str, Any] | None = None) -> tuple[Any, httpx.Headers]:
        base, token, _ = await self._connection()
        headers = {"X-Cdexp-Token": token}
        try:
            async with httpx.AsyncClient(base_url=base, timeout=TIMEOUT) as http:
                response = await http.request(method, api_path(*segments), params=_query(params), headers=headers,
                                              json=body)
        except httpx.HTTPError as exc:
            raise self._unreachable(exc) from None
        if response.status_code >= 400:
            raise _error(response)
        try:
            return response.json(), response.headers
        except ValueError:
            raise CdexpApiError(response.status_code, "bad_response", "cdexp gui answered with something other "
                                "than JSON") from None

    async def get(self, *segments: str, params: dict[str, Any] | None = None) -> tuple[Any, httpx.Headers]:
        return await self.request("GET", *segments, params=params)

    async def post(self, *segments: str, body: dict[str, Any] | None = None) -> Any:
        data, _ = await self.request("POST", *segments, body=body if body is not None else {})
        return data

    async def download(self, segments: tuple[str, ...], ticket: str, offset: int, max_bytes: int) -> tuple[bytes, bool]:
        """Bytes [offset, offset + max_bytes) of a ticketed download, and whether more followed.

        The response has no Content-Length by design, so the end is only known by reading to it. Reading
        stops once max_bytes are held and the connection is closed, which ends the download server-side.
        """
        base, _, _ = await self._connection()
        skipped, kept = 0, bytearray()
        more = False
        try:
            async with httpx.AsyncClient(base_url=base, timeout=TIMEOUT) as http:
                async with http.stream("GET", api_path(*segments), params={"ticket": ticket}) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        raise _error(response)
                    async for chunk in response.aiter_bytes():
                        if skipped < offset:
                            take = min(len(chunk), offset - skipped)
                            skipped += take
                            chunk = chunk[take:]
                        if not chunk:
                            continue
                        room = max_bytes - len(kept)
                        kept += chunk[:room]
                        if len(chunk) > room:
                            more = True
                            break
        except httpx.HTTPError as exc:
            # A reset after the headers means cdexp could not read further: never hand back a short read
            # as if it were the whole file.
            if not self.server.running:
                raise self._unreachable(exc) from None
            raise CdexpApiError(0, "read_failed", f"the download was cut off ({type(exc).__name__})") from None
        return bytes(kept), more


def _query(params: dict[str, Any] | None) -> dict[str, str] | None:
    if not params:
        return None
    out = {}
    for key, value in params.items():
        if value is None:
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
