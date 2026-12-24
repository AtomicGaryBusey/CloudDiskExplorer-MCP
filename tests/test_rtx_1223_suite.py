"""Found while shortening the suite on Windows 11 ARM64 (2026-12-23)."""
from __future__ import annotations

import subprocess
import sys

from httpcore._synchronization import current_async_library

import clouddiskexplorer_mcp.client  # noqa: F401  (what a server process imports before its first request)


async def test_httpcores_missing_sniffio_is_not_searched_for_at_every_request(monkeypatch):
    # httpcore asks for sniffio several times a request; a module not found is searched for again each time.
    # Async: where sniffio is installed it answers only inside a running loop.
    searched = []

    class Watch:
        def find_spec(self, name, path=None, target=None):
            if name == "sniffio":
                searched.append(name)

    monkeypatch.setattr(sys, "meta_path", [Watch(), *sys.meta_path])
    for _ in range(3):
        assert current_async_library() == "asyncio"
    assert searched == []


def test_an_installed_sniffio_is_not_hidden(tmp_path):
    # None in sys.modules would deny it to everything in the process (trio needs it). A stand-in on the path of a new
    # process is "installed" there, whatever this environment holds.
    (tmp_path / "sniffio.py").write_text("STAND_IN = True\n")
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import clouddiskexplorer_mcp.client; import sniffio; "
            "assert sniffio.STAND_IN")
    run = subprocess.run([sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr
