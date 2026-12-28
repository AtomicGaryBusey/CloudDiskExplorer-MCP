"""Windows images (WIM, cdexp 36d4cbba): named in the texts, pointed at by cdexp_ls, opened and checked. The files are DISM's own."""

from __future__ import annotations

import io
import json
import subprocess
import tarfile

import pytest
from conftest import CDEXP, CDEXP_SRC

from test_round26 import _job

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
    ("a.WIM", True, True), ("a.swm", True, True), ("a.wim", False, False), ("a.swm", False, False), ("a.zip", False, True), ("a.esd", False, False)])
async def test_an_older_cdexp_gets_no_pointer_to_what_it_cannot_read(monkeypatch, name, features, pointed):
    async def declared():
        return [srv.CHECK_ARCHIVE_PATH_FEATURE, *([srv.WIM_SINCE_FEATURE] if features else [])]

    monkeypatch.setattr(srv, "_features", declared)
    out = await srv._archive_pointer("d", "1", "/" + name, [{"name": name, "kind": "file"}])
    assert bool(out) is pointed


@pytest.mark.parametrize("newest, pointed", [(srv.ESD_SINCE_FEATURE, True), (srv.WIM_SINCE_FEATURE, False)])
async def test_an_esd_is_pointed_at_where_it_is_read(monkeypatch, newest, pointed):
    async def declared():
        return [srv.CHECK_ARCHIVE_PATH_FEATURE, srv.WIM_SINCE_FEATURE, newest]

    monkeypatch.setattr(srv, "_features", declared)
    assert bool(await srv._archive_pointer("d", "1", "/a.ESD", [{"name": "a.ESD", "kind": "file"}])) is pointed


def _reads_esd():
    return (CDEXP_SRC / "cdexp" / "lzms.py").exists()  # a67968ff


async def test_an_esd_opens_and_checks_as_any_other(call, wims):
    if not _reads_esd():
        pytest.skip("this cdexp does not read them")
    place, want = wims
    inside = await _inside(call, place, "/solid.esd")
    wanted = {f["path"]: f["sha256"] for f in want["first"] if "sha256" in f}
    got = (await call("cdexp_hash_files", paths=list(wanted), **inside))["items"]
    assert len(wanted) == 8 and {item["path"]: item.get("sha256") for item in got} == wanted
    out = await call("cdexp_ls", path="/solid.esd", **place)
    job = await call("cdexp_run_analysis", wait_seconds=100, **out["check_archive_call"]["arguments"])
    assert {r["status"] for r in (await call("cdexp_job_results", job_id=job["job"]["id"], limit=100))["rows"]} == {"ok"}


def test_a_long_list_of_parts_is_cut_with_its_count():
    most = srv.ARCHIVE_PARTS_SHOWN
    kept = [{"path": "/a", "parts": ["x"] * most}, {"path": "/b"}, {"path": "/c", "parts": None}, "odd"]
    out = srv._archive_parts_cut({"counts": {"ok": 1}, "archives": [*kept, {"path": "/d", "parts": [f"/{i}" for i in range(most + 1)]}]})
    assert out == {"counts": {"ok": 1}, "archives": [*kept, {"path": "/d", "parts": [f"/{i}" for i in range(most)], "parts_total": most + 1}]}
    for other in (None, {}, {"archives": None}, {"archives": {}}):
        assert srv._archive_parts_cut(other) == other


async def test_a_page_of_check_archive_gives_the_cut_list(call, monkeypatch):
    _job(monkeypatch, [{"status": "ok", "archive": "/a.zip", "path": "/m"}], "check-archive", ["check-archive"],
               summary={"archives": [{"path": "/a.zip", "parts": ["/p"] * 9}]})
    assert (await call("cdexp_job_results", job_id="1-1"))["summary"]["archives"][0]["parts_total"] == 9


async def test_stat_gives_a_files_owner_and_access_list(call, cdexp_env):
    image = CDEXP_SRC / "tests" / "fixtures" / "wim-owners.wim"
    if not image.exists():
        pytest.skip("this cdexp does not read a file's owner there")  # cdexp 7920964d
    subprocess.run([str(CDEXP), "add", "wimowners", str(image)], env=cdexp_env, check=True, capture_output=True)
    place = {"disk": "wimowners", "volume": (await call("cdexp_disk_info", disk="wimowners"))["volumes"][0]["label"]}
    await call("cdexp_index_volume", wait_seconds=60, **place)
    denied = (await call("cdexp_stat", path="/denied.txt", **place))["entry"]
    said = dict(denied["archive"])
    assert said["owner"].startswith("S-1-5-18 ") and said["group"].startswith("S-1-5-32-544 ")
    assert said["access"].startswith("deny S-1-5-21-1111111111-2222222222-3333333333-1001: full control; allow ")
    assert "owner" not in denied and denied["owner_note"] == srv.ARCHIVE_OWNER_NOTE
    nobody, everybody, audited = [dict((await call("cdexp_stat", path=f"/{n}.txt", **place))["entry"]["archive"])
                                  for n in ("nobody", "everybody", "audited")]
    assert "nobody has access" in nobody["access"] and "everybody may do everything" in everybody["access"]
    assert "audited" in audited and "audited" not in nobody


async def test_stat_says_where_an_archive_members_owner_is(call, cdexp_env, tmp_path):
    with tarfile.open(tmp_path / "owned.tar", "w") as tar:
        info = tarfile.TarInfo("a.txt")
        info.uid, info.gid, info.uname, info.gname = 1000, 100, "ann", "users"
        tar.addfile(info)
    subprocess.run([str(CDEXP), "add", "ownedtar", str(tmp_path / "owned.tar")], env=cdexp_env, check=True, capture_output=True)
    place = {"disk": "ownedtar", "volume": (await call("cdexp_disk_info", disk="ownedtar"))["volumes"][0]["label"]}
    await call("cdexp_index_volume", wait_seconds=60, **place)
    entry = (await call("cdexp_stat", path="/a.txt", **place))["entry"]
    assert dict(entry["archive"])["owner"] == "ann (1000):users (100)"
    assert "owner" not in entry and entry["owner_note"] == srv.ARCHIVE_OWNER_NOTE


@pytest.mark.parametrize("entry", [
    {"owner": None}, {"owner": None, "archive": None}, {"owner": None, "archive": [["compression", "stored"], "owner", [], 7]},
    {"owner": {"uid": 0}, "archive": [["owner", "ann"]]}, None])
def test_an_owner_is_left_as_it_is_where_the_archive_names_none(entry):
    assert srv._stat_archive(entry) == entry


def test_a_very_long_archive_detail_is_cut_with_its_length():
    most = srv.ARCHIVE_DETAIL_SHOWN
    out = srv._stat_archive({"archive": [["access", "a" * most], ["audited", "b" * (most + 1)]]})
    assert out == {"archive": [["access", "a" * most], ["audited", "b" * most + f"... (cut: {most + 1} characters in all)"]]}


async def test_a_split_set_is_whole_as_a_disk_and_one_part_inside_one(call, wims, cdexp_env, tmp_path, monkeypatch):
    place, want = wims
    with tarfile.open(FIXTURE) as tar:
        for name in ("split.swm", "split2.swm"):
            (tmp_path / name).write_bytes(tar.extractfile(name).read())
    subprocess.run([str(CDEXP), "add", "swmset", str(tmp_path / "split.swm")], env=cdexp_env, check=True, capture_output=True)
    info = await call("cdexp_disk_info", disk="swmset")
    if "split into" not in info["image"]:
        pytest.skip("this cdexp reads the first part alone")  # before 134980be
    assert "split into 2 parts (split.swm ...)" in info["image"]
    whole = {"disk": "swmset", "volume": info["volumes"][0]["label"]}
    await call("cdexp_index_volume", wait_seconds=60, **whole)
    wanted = {f["path"]: f["sha256"] for f in want["split"] if "sha256" in f}
    got = (await call("cdexp_hash_files", paths=list(wanted), **whole))["items"]
    assert len(wanted) >= 9 and sum(item.get("sha256") == wanted[item["path"]] for item in got) == len(wanted)
    monkeypatch.setenv("CDEXP_MCP_HIDE_SOURCES", "1")
    hidden = await call("cdexp_disk_info", disk="swmset")
    assert "split into 2 parts" in hidden["image"] and "split.swm" not in json.dumps(hidden)


async def test_a_split_set_inside_a_disk_is_whole_and_its_parts_are_not_named_blind(call, wims, monkeypatch):
    place, want = wims
    opened = await call("cdexp_open_inner", path="/split.swm", **place)
    if "split into" not in opened["image"]:
        pytest.skip("this cdexp reads the first part alone")  # before f202c8b1
    assert "image_incomplete_note" not in opened
    whole = {"disk": opened["name"], "volume": opened["volumes"][0]["label"]}
    await call("cdexp_index_volume", wait_seconds=60, **whole)
    wanted = {f["path"]: f["sha256"] for f in want["split"] if "sha256" in f}
    got = (await call("cdexp_hash_files", paths=list(wanted), **whole))["items"]
    assert len(wanted) >= 9 and sum(item.get("sha256") == wanted[item["path"]] for item in got) == len(wanted)

    async def checked(options, **where):
        job = await call("cdexp_run_analysis", kind="check-archive", options=options, wait_seconds=100, **where)
        return {r["status"] for r in (await call("cdexp_job_results", job_id=job["job"]["id"], limit=100))["rows"]}

    assert await checked({}, **whole) == {"ok"}
    if _reads_esd():  # the same commit's: a path to the first part reads the others too
        assert await checked({"path": "/split.swm"}, **place) == {"ok"}
    monkeypatch.setenv("CDEXP_MCP_HIDE_SOURCES", "1")
    hidden = (await call("cdexp_open_inner", path="/split.swm", **place))["image"]
    assert "split into 2 parts (part names hidden" in hidden and "(split.swm" not in hidden


@pytest.mark.parametrize("blind", ["", "1"])
async def test_an_opened_set_that_lacks_a_part_says_so_at_once(call, cdexp_env, tmp_path, monkeypatch, blind):
    with tarfile.open(tmp_path / "gap.tar", "w") as tar:
        for n in (1, 2, 4):
            info = tarfile.TarInfo(f"img.00{n}")
            info.size = 65536
            tar.addfile(info, io.BytesIO(bytes([n]) * 65536))
    name = f"gapset{blind}"
    subprocess.run([str(CDEXP), "add", name, str(tmp_path / "gap.tar")], env=cdexp_env, check=True, capture_output=True)
    place = {"disk": name, "volume": (await call("cdexp_disk_info", disk=name))["volumes"][0]["label"]}
    await call("cdexp_index_volume", wait_seconds=60, **place)
    monkeypatch.setenv("CDEXP_MCP_HIDE_SOURCES", blind)
    opened = await call("cdexp_open_inner", path="/img.001", **place)
    if "split into" not in opened["image"]:
        pytest.skip("this cdexp reads the first part alone")
    assert opened["image_incomplete_note"] == srv.IMAGE_INCOMPLETE_NOTE and opened["size"] == 2 * 65536
    assert srv._images_cut[opened["name"]] == "image_incomplete"
    assert ("img.003" in opened["image"]) is not bool(blind)


@pytest.mark.parametrize("path", [r"C:\cases\a name (2)\split.swm", r"\\server\share\a ...b\split.swm"])
def test_a_whole_windows_path_in_the_image_line_is_hidden_blind(monkeypatch, path):
    """cdexp up to 93eaf2dd cut a split set's first part at / alone, so Windows showed its folder too (found by the x64 run)."""
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    text = f"Windows image (WIM) archive; split into 2 parts ({path} ...)"
    assert srv._blind_image(text) == srv._scrub(text) == f"Windows image (WIM) archive; split into 2 parts {srv.PARTS_HIDDEN}"
