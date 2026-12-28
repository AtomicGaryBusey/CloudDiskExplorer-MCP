"""Windows images (WIM, cdexp 36d4cbba): named in the texts, pointed at by cdexp_ls, opened and checked. The files are DISM's own."""

from __future__ import annotations

import json
import subprocess
import tarfile

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

FIXTURE = CDEXP_SRC / "tests" / "fixtures" / "wim-dism.tar.xz"


@pytest.fixture
async def wims(call, cdexp_env):
    if srv.WIM_SINCE_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp does not read them")
    subprocess.run([str(CDEXP), "add", "wims", str(FIXTURE)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk="wims"))["volumes"][0]["label"]
    await call("cdexp_index_volume", disk="wims", volume=volume, wait_seconds=60)
    yield {"disk": "wims", "volume": volume}, json.load(tarfile.open(FIXTURE).extractfile("wim-files.json"))


async def _inside(call, wims, name):
    opened = await call("cdexp_open_inner", path=name, **wims)
    place = {"disk": opened["name"], "volume": opened["volumes"][0]["label"]}
    await call("cdexp_index_volume", wait_seconds=60, **place)
    return place


async def test_one_opens_with_its_files_and_the_data_of_a_deleted_image(call, wims):
    place, want = wims
    two = await _inside(call, place, "/two.wim")
    names = {e["name"] for e in (await call("cdexp_ls", path="/", **two))["entries"]}
    assert {"1", "2"} <= names
    first = {f["path"]: f for f in want["first"]}["/text.txt"]
    got = await call("cdexp_hash_files", paths=["/1/text.txt"], **two)
    assert first["sha256"] in json.dumps(got)
    left = {e["name"] for e in (await call("cdexp_ls", path="/", **await _inside(call, place, "/left.wim")))["entries"]}
    assert "[data of no image]" in left


async def test_ls_of_one_points_at_its_check_which_runs(call, wims):
    place, _ = wims
    out = await call("cdexp_ls", path="/two.wim", **place)
    pointer = out["check_archive_call"]
    assert pointer["arguments"]["options"] == {"path": "/two.wim"}
    job = await call(pointer["tool"], wait_seconds=100, **pointer["arguments"])
    assert job["job"].get("status") == "done", json.dumps(job)[:3000]
    rows = (await call("cdexp_job_results", job_id=job["job"]["id"], limit=100))["rows"]
    assert any(r["path"].endswith("text.txt") for r in rows)


@pytest.mark.parametrize("name, features, pointed", [
    ("a.WIM", True, True), ("a.swm", True, True), ("a.wim", False, False), ("a.swm", False, False), ("a.zip", False, True), ("a.esd", True, False)])
async def test_an_older_cdexp_gets_no_pointer_to_what_it_cannot_read(monkeypatch, name, features, pointed):
    async def declared():
        return [srv.CHECK_ARCHIVE_PATH_FEATURE, *([srv.WIM_SINCE_FEATURE] if features else [])]

    monkeypatch.setattr(srv, "_features", declared)
    out = await srv._archive_pointer("d", "1", "/" + name, [{"name": name, "kind": "file"}])
    assert bool(out) is pointed
