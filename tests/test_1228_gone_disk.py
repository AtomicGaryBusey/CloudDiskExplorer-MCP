"""An image opened inside a disk is in cdexp's memory only: after a restart its name is unknown, and the error says how to open it again."""

from __future__ import annotations

import io
import json
import os
import subprocess
import tarfile

import pytest
from conftest import CDEXP, ToolFailed, _gunzip

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import process
from clouddiskexplorer_mcp.client import CdexpApiError

NAME = "inner-0123456789ab"
OPENED = {"disk": "case", "volume": "0", "path": "/a/\u202eusb é.img"}


@pytest.fixture(autouse=True)
def _own_memory(monkeypatch):
    monkeypatch.setattr(srv, "_inner_opened", {NAME: OPENED})
    monkeypatch.setattr(srv, "_secret_disks", {"vaulted": "op://V/a/url"})


def _unknown(name, code="no_disk"):
    return CdexpApiError(404, code, f"unknown disk {name!r}")


@pytest.mark.parametrize("kwargs", [{"disk": NAME}, {"disk": "pc", "other_disk": NAME}, {"disk": "pc", "options": {"other_disk": NAME}}])
def test_the_error_says_how_to_open_it_again(kwargs):
    said = srv._gone_note(_unknown(NAME), kwargs)
    assert said == srv.INNER_GONE.format(call=json.dumps(OPENED)) and "\u202e" not in said
    assert json.loads(said[said.index("{"):said.rindex("}") + 1]) == OPENED


@pytest.mark.parametrize("exc, kwargs", [
    (_unknown("pc"), {"disk": "pc"}),  # a name this server never opened
    (_unknown("pc"), {"disk": "pc", "other_disk": NAME}),  # the other of the call's disks is the unknown one
    (_unknown(NAME, "not_found"), {"disk": NAME}),
    (_unknown(NAME), {"job_id": "1-1", "options": "x"}), (_unknown(NAME), {"disk": 7}),
    (_unknown([NAME]), {"disk": "pc", "options": {"other_disk": [NAME]}})])  # an option of any type
def test_nothing_is_added_for_another_disk(exc, kwargs):
    assert srv._gone_note(exc, kwargs) == ""


def test_a_disk_from_the_vault_names_no_reference():
    said = srv._gone_note(_unknown("vaulted"), {"disk": "vaulted"})
    assert said == srv.SECRET_GONE and "op://" not in said


async def test_after_a_restart_the_same_call_opens_it_again(call, tmp_path, monkeypatch):
    """A real cdexp, killed: the error, then the call it gives, the same name, and the index still there."""
    env = {**os.environ, "CDEXP_CONFIG": str(tmp_path / "config"), "CDEXP_CACHE": str(tmp_path / "cache")}
    image = _gunzip("ntfs-slack.img.gz", tmp_path).read_bytes()
    with tarfile.open(tmp_path / "case.tar", "w") as tar:
        member = tarfile.TarInfo("evidence/pc.img")
        member.size = len(image)
        tar.addfile(member, io.BytesIO(image))
    subprocess.run([str(CDEXP), "add", "box", str(tmp_path / "case.tar")], env=env, check=True, capture_output=True)
    server = process.CdexpServer(executable=str(CDEXP), env=env)
    monkeypatch.setattr(srv.client, "server", server)
    monkeypatch.setattr(srv, "INNER_OPENED_KEPT", 1)
    try:
        await call("cdexp_index_volume", disk="box", volume="0", wait_seconds=60)
        given = {"disk": "box", "volume": "0", "path": "/evidence/pc.img"}
        name = (await call("cdexp_open_inner", **given))["name"]
        assert srv._inner_opened == {name: given}  # the oldest dropped
        await call("cdexp_index_volume", disk=name, volume="0", wait_seconds=60)
        before = await call("cdexp_ls", disk=name, volume="0", path="/")
        server._proc.kill()
        server._proc.wait()
        with pytest.raises(ToolFailed) as raised:
            for _ in range(2):  # the first call can meet the cdexp that exited
                try:
                    await call("cdexp_ls", disk=name, volume="0", path="/")
                except ToolFailed as exc:
                    if "unknown disk" in str(exc):
                        raise
        said = str(raised.value)
        again = json.loads(said[said.index("{"):said.rindex("}") + 1])
        assert again == given and (await call("cdexp_open_inner", **again))["name"] == name
        after = await call("cdexp_ls", disk=name, volume="0", path="/")
        assert [e["name"] for e in after["entries"]] == [e["name"] for e in before["entries"]]
    finally:
        server.stop()
