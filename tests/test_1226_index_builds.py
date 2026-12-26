"""What a volume's index showed is forgotten once another program built that index again (cdexp's index-build)."""

import subprocess
import tarfile

import pytest
from conftest import CDEXP

import clouddiskexplorer_mcp.server as srv


def _facts(monkeypatch):
    for name in ("_has_cache", "_has_facts"):
        monkeypatch.setattr(srv, name, {(1, "pc", "2", "x"): True, (1, "pc", "3", "x"): True, (1, "other", "2", "x"): True})
    monkeypatch.setattr(srv, "_index_builds", {}, raising=False)


def _told(disk="pc", **builds):
    volumes = [{"label": label[1:], **({"index_build": build} if build else {})} for label, build in builds.items()]
    srv._layout_after(("disks", disk), {"data": {"size": 9, "volumes": volumes}})


def _left():
    assert set(srv._has_cache) == set(srv._has_facts)
    return {key[1:3] for key in srv._has_cache}


ALL = {("pc", "2"), ("pc", "3"), ("other", "2")}


def test_another_build_of_one_volume_forgets_that_volume_only(monkeypatch):
    _facts(monkeypatch)
    _told(v2="a", v3="b")
    _facts_again = {(1, "pc", v, "x"): True for v in "23"}
    srv._has_cache.update(_facts_again)
    srv._has_facts.update(_facts_again)
    _told(v2="a", v3="b")
    assert _left() == ALL  # the same builds
    _told(v2="c", v3="b")
    assert _left() == ALL - {("pc", "2")}


def test_the_first_build_named_and_an_index_that_is_gone_forget_too(monkeypatch):
    _facts(monkeypatch)
    _told(v2="a", v3=None)
    assert _left() == ALL - {("pc", "2")}
    srv._has_cache[(1, "pc", "2", "x")] = srv._has_facts[(1, "pc", "2", "x")] = True
    _told(v2=None, v3=None)
    assert _left() == ALL - {("pc", "2")}


def test_a_cdexp_that_names_no_build_and_an_odd_answer_change_nothing(monkeypatch):
    _facts(monkeypatch)
    _told(v2=None, v3=None)
    for volumes in (None, [], ["x", None, {"index_build": "a"}, {"label": 2, "index_build": "a"}, {"label": "2", "index_build": 7}]):
        srv._layout_after(("disks", "pc"), {"data": {"size": 9, "volumes": volumes}})
    assert _left() == ALL


def test_the_builds_kept_are_bounded(monkeypatch):
    _facts(monkeypatch)
    monkeypatch.setattr(srv, "INDEX_BUILDS_KEPT", 2)
    _told(v4="a", v5="a", v6="a")
    assert list(srv._index_builds) == [("pc", "5"), ("pc", "6")]


async def test_an_index_the_command_line_built_again_is_seen(call, cdexp_env, tmp_path):
    if srv.INDEX_BUILD_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp names no index build")
    disk = f"builds-{tmp_path.name}"
    with tarfile.open(tmp_path / "a.tar", "w") as tar:
        tar.addfile(tarfile.TarInfo("a.txt"))
    subprocess.run([str(CDEXP), "add", disk, str(tmp_path / "a.tar")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    await call("cdexp_disk_info", disk=disk)
    key = (1, disk, "0", "x")
    srv._has_cache[key] = True
    await call("cdexp_disk_info", disk=disk)
    assert key in srv._has_cache
    subprocess.run([str(CDEXP), "index", disk, "-v", "0"], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_disk_info", disk=disk)
    assert key not in srv._has_cache
