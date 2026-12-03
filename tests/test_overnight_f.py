"""Overnight item f (2026-12-03, from Cloud Disk Explorer (Windows x86)): a client for the plain-http loopback cdexp gui
builds no verifying SSL context (0.3 s a request under OpenSSL 3.0 on Windows x64) and reads no proxy from the
environment; and the symbolic-link tests skip where Windows refuses the privilege."""

from __future__ import annotations

import errno

import pytest

from clouddiskexplorer_mcp import client


def test_a_loopback_client_has_no_tls_or_proxy(monkeypatch):
    made = []
    real = client.httpx.AsyncClient

    def spy(**kw):
        made.append(kw)
        return real(**kw)

    monkeypatch.setattr(client.httpx, "AsyncClient", spy)
    client._http("http://127.0.0.1:5000")
    client._http("https://example.invalid")
    assert made[0]["verify"] is False and made[0]["trust_env"] is False
    assert made[1]["verify"] is True and made[1]["trust_env"] is True  # TLS, were there any, is verified


def test_a_loopback_client_is_cheap():
    import time
    started = time.perf_counter()
    for _ in range(20):
        client._http("http://127.0.0.1:5000")
    assert (time.perf_counter() - started) / 20 < 0.005  # was about 13 ms here, 300 ms on Windows x64


def test_a_symlink_refused_by_windows_skips(tmp_path, monkeypatch):
    import test_export
    from pathlib import Path

    def refuse(self, target, target_is_directory=False):
        exc = OSError(errno.EPERM, "A required privilege is not held by the client")
        exc.winerror = 1314
        raise exc

    monkeypatch.setattr(Path, "symlink_to", refuse)
    with pytest.raises(pytest.skip.Exception):
        test_export._symlink(tmp_path / "l", tmp_path / "t")

    def other(self, target, target_is_directory=False):
        raise OSError(errno.EACCES, "denied")

    monkeypatch.setattr(Path, "symlink_to", other)
    try:  # caught here, not by pytest.raises: a skip raised inside would skip this test instead of failing it
        test_export._symlink(tmp_path / "l", tmp_path / "t")
    except BaseException as exc:  # noqa: BLE001
        caught = exc
    assert isinstance(caught, OSError) and caught.errno == errno.EACCES


class _Refused(Exception):
    pass


@pytest.mark.parametrize("path", ["request", "stream"])
async def test_every_request_goes_through_the_loopback_client(monkeypatch, path):
    from clouddiskexplorer_mcp import server as srv

    async def connection():
        return "http://127.0.0.1:1", "token", 1

    def refused(base):
        raise _Refused(base)

    monkeypatch.setattr(srv.client, "_connection", connection)
    monkeypatch.setattr(client, "_http", refused)
    with pytest.raises(_Refused):
        if path == "request":
            await srv.client.request("GET", "info")
        else:
            async for _ in srv.client._stream(("disks",), "ticket"):
                pass
