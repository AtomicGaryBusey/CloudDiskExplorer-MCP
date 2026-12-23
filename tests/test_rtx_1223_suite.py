"""Found while shortening the suite on Windows 11 ARM64 (2026-12-23)."""
from __future__ import annotations

import sys

from httpcore._synchronization import current_async_library

import clouddiskexplorer_mcp.client  # noqa: F401  (what a server process imports before its first request)


def test_httpcores_missing_sniffio_is_not_searched_for_at_every_request(monkeypatch):
    # httpcore asks for sniffio several times a request; a module not found is searched for again each time.
    searched = []

    class Watch:
        def find_spec(self, name, path=None, target=None):
            if name == "sniffio":
                searched.append(name)

    monkeypatch.setattr(sys, "meta_path", [Watch(), *sys.meta_path])
    for _ in range(3):
        assert current_async_library() == "asyncio"
    assert searched == []
