"""An index build that cdexp really does not use (index-kept-before): folders of a FAT16 volume that its source does not give,
chosen by a file that a wrapper of cdexp reads. test_1224_kept_before.py has the shapes alone."""

from __future__ import annotations

import subprocess
import sys

import pytest
from conftest import CDEXP
from test_1223_system import _fat16

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.process import CdexpServer

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the wrapper that makes a folder's read fail is a script")

WRAPPER = """#!{python} -I
import pathlib, sys
from cdexp import blob, cli, index
real = index._children
def children(node):
    if str(getattr(node, "name", "")).upper() in pathlib.Path({bad!r}).read_text().split():
        raise blob.RemoteError("example.org did not answer in time")
    return real(node)
index._children, index.DIR_RETRY_WAITS = children, (0, 0)
sys.exit(cli.main())
"""


@pytest.fixture
def bad(cdexp_server, cdexp_env, tmp_path, monkeypatch):
    """The file naming the folders that are not given, beside a cdexp gui of its own that reads it."""
    python = (CDEXP.parent / "python").absolute()
    if not python.exists():
        pytest.skip("cdexp's Python is not beside its command")
    names, wrapper = tmp_path / "bad", tmp_path / "cdexp"
    names.write_text("")
    wrapper.write_text(WRAPPER.format(python=python, bad=str(names)))
    wrapper.chmod(0o700)
    server = CdexpServer(executable=str(wrapper), env=cdexp_env)
    monkeypatch.setattr(srv.client, "server", server)
    yield names
    server.stop()


@pytest.mark.parametrize("earlier", ["", "ALPHA"])
async def test_the_index_that_stays_is_the_one_described(call, cdexp_env, tmp_path, bad, earlier):
    if "index-kept-before" not in (await srv._features() or []):
        pytest.skip("this cdexp puts every finished build in the place of the one before")
    image, disk = tmp_path / "fat.img", "kept" + (earlier.lower() or "whole")
    image.write_bytes(_fat16({"ALPHA/A.TXT": b"a", "BETA/B.TXT": b"b", "GAMMA/C.TXT": b"c"}))
    subprocess.run([str(CDEXP), "add", disk, str(image)], env=cdexp_env, check=True, capture_output=True)

    async def build(names):
        bad.write_text(names)
        job = (await call("cdexp_index_volume", disk=disk, volume="0", rebuild=True, wait_seconds=60))["job"]
        assert job["status"] == "done"
        return job, await call("cdexp_ls", disk=disk, volume="0", path="/")

    async def files():
        return sorted(e["path"] for e in (await call("cdexp_find", disk=disk, volume="0", pattern="*.TXT"))["entries"])

    gaps = {"unreadable_dirs": 1, "unreadable_paths": ["/ALPHA"]} if earlier else {}
    listed = ["/BETA/B.TXT", "/GAMMA/C.TXT"] if earlier else ["/ALPHA/A.TXT", "/BETA/B.TXT", "/GAMMA/C.TXT"]
    first, _ = await build(earlier)
    assert "kept_before" not in first and await files() == listed

    job, ls = await build("ALPHA BETA")
    assert job["kept_before"] is True and job["kept_before_note"] == srv.KEPT_BEFORE_NOTE
    assert {k: job[k] for k in ("unreadable_dirs", "unreadable_paths") if k in job} == gaps
    assert ("index_warning" in ls) == bool(earlier) and ls.get("unreadable_dirs") == (1 if earlier else None)
    assert await files() == listed

    job, ls = await build("")
    assert "kept_before" not in job and "incomplete" not in job and "index_warning" not in ls
    assert len(await files()) == 3
