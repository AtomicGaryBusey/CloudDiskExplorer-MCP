"""cdexp 5c343d33 (feature containers): what Docker, Podman and containerd recorded, as an analysis."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC, ToolFailed
from test_round26 import _features, _post

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize(("given", "sent"), [
    ({}, None), ({"root": "docker:/"}, ["docker:/"]), ({"root": ["podman:/storage", "containerd:/c"]}, ["podman:/storage", "containerd:/c"])])
async def test_root_goes_as_a_list(call, monkeypatch, given, sent):
    posted = _post(monkeypatch)
    _features(monkeypatch, ["containers"])
    await call("cdexp_run_analysis", disk="d", volume="0", kind="containers", options=given)
    [(where, body)] = posted
    assert "containers" in where or "containers" in body.values()
    assert body.get("root") == sent


@pytest.mark.parametrize("root", ["lxc:/", "docker", "docker:var", "/var/lib/docker", ["docker:/", "Docker:/"], [7], ""])
async def test_a_root_cdexp_would_refuse_is_refused_here(call, monkeypatch, root):
    posted = _post(monkeypatch)
    _features(monkeypatch, ["containers"])
    with pytest.raises(ToolFailed, match="containers root: ENGINE:PATH"):
        await call("cdexp_run_analysis", disk="d", volume="0", kind="containers", options={"root": root})
    assert posted == []


async def test_an_older_cdexp_gets_no_such_job(call, monkeypatch):
    posted = _post(monkeypatch)
    _features(monkeypatch, ["webapps"])
    with pytest.raises(ToolFailed, match="5c343d33"):
        await call("cdexp_run_analysis", disk="d", volume="0", kind="containers")
    assert posted == []


def test_a_run_with_root_covers_one_without():
    assert "containers" in srv.COVERING_EXTRAS["root"] and "root" in srv.NOT_NARROWING


def test_its_results_come_as_csv_and_json():
    assert srv.RESULT_FORMATS["containers"] == ["csv", "json"]


def test_the_help_says_what_a_row_does_not_prove():
    text = srv.ANALYSIS_HELP["containers"]
    for words in ("no stop was written", "NOT READ WHOLE", "without its value", "can write those", "Not read: Kubernetes", "untrusted"):
        assert words in text, words


@pytest.mark.parametrize("which", ["classic", "containerd"])
async def test_the_rows_of_volumes_that_the_engines_wrote(call, cdexp_env, tmp_path, which):
    source = CDEXP_SRC / "tests" / "fixtures" / f"containers-{which}.img.xz"
    if "containers" not in (await srv._features() or []) or not source.is_file():
        pytest.skip("this cdexp has no containers analysis (before 5c343d33)")
    (tmp_path / "c.img").write_bytes(lzma.decompress(source.read_bytes()))
    disk = f"containers{which}"
    subprocess.run([str(CDEXP), "add", disk, str(tmp_path / "c.img")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    triage = await call("cdexp_triage", disk=disk, volume="0")
    assert any(isinstance(line, str) and line.startswith("containers (") for line in triage["suggested_analyses"])
    job = await call("cdexp_run_analysis", disk=disk, volume="0", kind="containers", wait_seconds=60)
    rows, offset = [], 0
    while offset is not None:
        page = await call("cdexp_job_results", job_id=job["job"]["id"], offset=offset)
        rows += page["rows"]
        offset = page.get("next_offset")
    assert len(rows) == page["total"] > 20
    assert sum((r["engine"], r["record"]) == ("docker", "container") for r in rows) == 8
    assert not any("not-a-real-one" in str(r) for r in rows)  # the fixture's secret
    wrote = next(r["upper_path"] for r in rows if r.get("upper_path"))
    assert (await call("cdexp_stat", disk=disk, volume="0", path=wrote))["entry"]["kind"] == "dir"
