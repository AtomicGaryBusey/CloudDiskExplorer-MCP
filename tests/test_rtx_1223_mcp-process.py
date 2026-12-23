"""How the server runs its cdexp gui: started, lost, started again and stopped (RTX, 2026-12-23). Each case drives a
real process: cdexp itself, or a small stand-in where cdexp must misbehave on command."""

from __future__ import annotations

import pytest

from clouddiskexplorer_mcp import process


# -- a cdexp that cannot be started -----------------------------------------------------------------------------------

def test_a_file_that_is_no_program_is_named_as_the_reason(tmp_path):
    broken = tmp_path / "cdexp.exe"
    broken.write_bytes(b"\x00not a program")
    broken.chmod(0o755)
    server = process.CdexpServer(executable=str(broken), watch_parent=True)
    with pytest.raises(process.CdexpStartError) as raised:
        server.connection()
    assert "cannot run" in str(raised.value) and str(broken) in str(raised.value)
    assert not server.running and server.generation == 0
