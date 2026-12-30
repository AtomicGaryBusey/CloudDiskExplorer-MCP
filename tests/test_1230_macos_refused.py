"""A disk whose file macOS's privacy settings refuse: the error says who can allow it, not that the network failed."""

from __future__ import annotations

import subprocess
import sys

import pytest
from conftest import CDEXP, ToolFailed

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError
from clouddiskexplorer_mcp.process import CdexpServer

OLD = "cannot open disk 'a': [Errno 1] Operation not permitted: '/cases/a.dd'"
NEW = "cannot open disk 'a': [Errno 1] Operation not permitted (macOS refused it, most likely by its privacy settings"


@pytest.mark.parametrize("platform, code, message, refused", [
    ("darwin", "open_failed", OLD, True),
    ("darwin", "open_failed", NEW, True),
    ("darwin", "read_failed", "a.E02: macOS refused it", True),                               # a part refused while the disk is open
    ("darwin", "open_failed", "cannot open disk 'a': [Errno 13] Permission denied: '/a'", False),    # the file's own permissions
    ("darwin", "open_failed", "cannot open disk 'a': x reset the connection", False),
    ("linux", "open_failed", OLD, False),
    ("win32", "open_failed", OLD, False),
])
def test_only_macos_own_refusal_is_said_to_be_one(monkeypatch, platform, code, message, refused):
    monkeypatch.setattr(srv.sys, "platform", platform)
    text = srv._describe(CdexpApiError(502, code, message))
    assert (srv.MACOS_REFUSED_NOTE in text) == refused
    assert (srv.OPEN_FAILED_NOTE in text) == (code == "open_failed" and not refused)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS's own refusal, made with its sandbox")
async def test_a_real_refusal(call, cdexp_env, tmp_path, monkeypatch):
    folder = (tmp_path / "refused").resolve()
    folder.mkdir()
    (folder / "d.img").write_bytes(bytes(1 << 20))
    (tmp_path / "config").mkdir(mode=0o700)
    env = {**cdexp_env, "CDEXP_CONFIG": str(tmp_path / "config")}
    subprocess.run([str(CDEXP), "add", "refused", str(folder / "d.img")], env=env, check=True, capture_output=True)
    wrapper = tmp_path / "cdexp"
    wrapper.write_text(f"""#!/bin/sh
exec /usr/bin/sandbox-exec -p '(version 1)(allow default)(deny file-read-data (subpath "{folder}"))' '{CDEXP}' "$@"
""")
    wrapper.chmod(0o700)
    server = CdexpServer(executable=str(wrapper), env=env)
    monkeypatch.setattr(srv.client, "server", server)
    try:
        with pytest.raises(ToolFailed) as failed:
            await call("cdexp_disk_info", disk="refused")
    finally:
        server.stop()
    assert "Operation not permitted" in str(failed.value) and srv.MACOS_REFUSED_NOTE in str(failed.value)
    assert srv.OPEN_FAILED_NOTE not in str(failed.value)
