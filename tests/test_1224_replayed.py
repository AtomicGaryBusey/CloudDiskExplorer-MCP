"""LABEL@replayed (cdexp 4c15fc47, feature replayed-view): a volume with its journal replayed in memory is offered beside the
volume, and what is read of it is said to be computed."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_1224_journal import saved  # noqa: F401 - the fixture
from test_round26 import _job

import clouddiskexplorer_mcp.server as srv

VIEW = {"label": "0@replayed", "fs_type": "ext", "indexed": False, "replayed": {"of": "0", "note": "n"}}


@pytest.fixture(params=["ext4-cut", "ext4-cut-fast", "xfs-cut", "xfs-cut-v4", "btrfs-cut"])
def cut(saved, request):  # noqa: F811
    module = {"xfs-cut": "xfsreplay.py", "xfs-cut-v4": "xfsreplay.py", "btrfs-cut": "btrfsreplay.py"}.get(request.param, "replayed.py")
    if not (CDEXP_SRC / "cdexp" / module).is_file():
        pytest.skip(f"this cdexp makes no view of {request.param}")
    if request.param == "xfs-cut-v4" and "is made of XFS version 5 only" in (CDEXP_SRC / "cdexp" / module).read_text(encoding="utf-8"):
        pytest.skip("this cdexp makes no view of an XFS version 4 volume")
    if request.param == "ext4-cut-fast" and '"replayed-fast-commits"' not in (
            CDEXP_SRC / "cdexp" / "gui" / "server.py").read_text(encoding="utf-8"):
        pytest.skip("this cdexp does not replay fast commits")
    return saved("btrfs-cut-2" if request.param == "btrfs-cut" else request.param)


async def test_the_view_is_offered_with_the_volume_and_marked_when_read(call, cut, monkeypatch):
    srv._views_listed("another", [{"label": "7@replayed", "replayed": {"of": "7"}}])  # not this disk's
    listed = await call("cdexp_disk_info", disk=cut)
    assert list(listed)[1:4] == ["journal_warning", "journal_warning_volumes", "replayed_volumes"]
    assert listed["replayed_volumes"] == {"0": "0@replayed"} and listed["journal_warning_volumes"] == ["0"]  # not indexed yet
    for volume in ("0", "0@replayed"):
        out = await call("cdexp_index_volume", disk=cut, volume=volume, wait_seconds=60)
        assert out["job"]["status"] == "done"
    names, refs = {}, {}
    for volume in ("0", "0@replayed"):
        for tool, more in (("cdexp_ls", {}), ("cdexp_find", {"pattern": "*"}), ("cdexp_volume_info", {}),
                           ("cdexp_index_volume", {}), ("cdexp_triage", {})):
            for memory in ("_journal_behind", "_journal_looked"):  # each as a session's first call
                monkeypatch.setattr(srv, memory, set())
            monkeypatch.setattr(srv, "_replayed_views", {})
            out = await call(tool, disk=cut, volume=volume, **more)
            if volume == "0":
                assert out["journal_warning"] and out["replayed_volume"] == "0@replayed", tool
                assert out["replayed_volume_note"] == srv.REPLAYED_OFFERED and "replayed_note" not in out, tool
            else:
                assert out["replayed_note"] == srv.REPLAYED_NOTE, tool
                assert "journal_warning" not in out and "replayed_volume" not in out, tool
            if tool == "cdexp_find":
                assert list(out)[1] == ("journal_warning" if volume == "0" else "replayed_note")
                names[volume] = {e["path"] for e in out["entries"]}
                refs[volume] = {e["ref"]: e["path"] for e in out["entries"]}
    assert names["0"] != names["0@replayed"]
    # The same number is another file in the view: both notes say to go by path
    moved = [ref for ref, path in refs["0"].items() if refs["0@replayed"].get(ref, path) != path]
    if cut == "jr-ext4-cut-fast":  # its fast commits only made files
        assert not moved and names["0@replayed"] - names["0"] == {f"/d/made{n}.txt" for n in range(3)}
    else:
        assert moved
    assert "go from one to the other by path" in srv.REPLAYED_OFFERED and "another file: go by path" in srv.REPLAYED_NOTE


async def test_the_flag_names_the_view(call):
    srv._journal_behind.update({("d", "0"), ("d", "1")})
    srv._views_listed("d", [VIEW, "odd", {"label": "2", "replayed": "odd"}, {"label": "3"}, {"replayed": {"of": "9"}}])
    out = await call("cdexp_flagged")
    assert [f.get("replayed_volume") for f in out["flagged"][:2]] == ["0@replayed", None]
    assert "replayed_volume" in out["notes"]["journal_not_replayed"] and srv._replayed_views == {("d", "0"): "0@replayed"}
    srv._forget_disk_facts("d")
    assert not srv._replayed_views


def test_a_view_or_the_reason_for_none_shows_what_the_journal_holds_before_an_index_does():
    volume = {"label": "0", "fs_type": "ext", "indexed": False}
    assert srv._journal_told("d", volume) is None
    assert srv._journal_told("d", {**volume, "not_replayed": "its journal's checksums are wrong"}) is True
    srv._journal_behind.clear()
    srv._views_listed("d", [volume, VIEW])
    assert srv._journal_told("d", volume) is True and srv._journal_told("d", VIEW) is None


async def test_a_view_that_left_out_fast_commits_warns_too(monkeypatch):
    view = {**VIEW, "indexed": True, "journal_not_replayed": True}

    async def get(*_a, **_k):
        return {"volumes": [view]}, {}

    async def features():
        return ["index-problems"]
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", features)
    await srv._journal_look("d", "0@replayed")
    assert list(srv._journal_fields("d", "0@replayed")) == ["journal_warning", "replayed_note"]


async def test_what_is_read_from_a_view_says_so_too(call, cut):
    for volume in ("0", "0@replayed"):
        await call("cdexp_index_volume", disk=cut, volume=volume, wait_seconds=60)
        for tool, more in (("cdexp_stat", {"path": "/"}), ("cdexp_read_bytes", {"offset": 1024, "length": 64}),
                           ("cdexp_hash_range", {"offset": 0, "length": 1024}),
                           ("cdexp_run_analysis", {"kind": "timeline", "wait_seconds": 30})):
            out = await call(tool, disk=cut, volume=volume, **more)
            assert out.get("replayed_note") == (srv.REPLAYED_READ if volume != "0" else None), tool
            if "replayed_note" in out:
                assert "replayed_note" in list(out)[:2], tool


async def test_a_jobs_own_pages_say_that_it_read_a_view(call, cut):
    for volume in ("0", "0@replayed"):
        await call("cdexp_index_volume", disk=cut, volume=volume, wait_seconds=60)
        job = (await call("cdexp_run_analysis", disk=cut, volume=volume, kind="timeline", wait_seconds=30))["job"]["id"]
        for tool, more in (("cdexp_job_results", {}), ("cdexp_job_status", {}),
                           ("cdexp_job_result_text", {"format": "bodyfile"})):
            out = await call(tool, job_id=job, **more)
            assert out.get("replayed_note") == (srv.REPLAYED_READ if volume != "0" else None), (tool, more)
        later = await call("cdexp_job_results", job_id=job, offset=1, limit=1)
        assert "replayed_note" not in later  # as every note that the job's first page gave
        counted = await call("cdexp_job_results", job_id=job, count_only=True)
        assert ("replayed_note" in counted.get("notes_given_on_job", [])) is (volume != "0")


@pytest.mark.parametrize("job, view", [(("d", "0@replayed", "grep", {}), True), (("d", "0", "diff", {"other_volume": "0@replayed"}), True),
                                       (("d", "0", "grep", {}), False), (None, False)])
async def test_a_job_is_known_by_what_it_was_started_on(call, monkeypatch, job, view):
    _job(monkeypatch, [{"path": "/" + "x" * 150, "n": n} for n in range(2000)], "grep", [])
    monkeypatch.setattr(srv, "_runs", {"1-1": job} if job else {})
    out = await call("cdexp_job_results", job_id="1-1")
    assert ("replayed_note" in out) is view and out["next_offset"]  # a full page
    assert srv._sent_bytes(out) <= srv.PAGE_BUDGET


def test_either_side_of_a_comparison_can_be_a_view():
    said = srv._replayed_said
    assert said({"volume": "0", "options": {"other_volume": "0@replayed"}}) == said({"volume": "1@replayed"}) == srv.REPLAYED_READ
    assert said({"volume": "0@vss1", "options": None}) is said({}) is said({"volume": 5, "options": {"other_volume": "0"}}) is None


async def test_the_view_of_a_file_system_opened_by_its_place_is_offered(call, cdexp_env, tmp_path):
    if not (CDEXP_SRC / "cdexp" / "replayed.py").is_file():
        pytest.skip("this cdexp has no replayed-view")
    image = tmp_path / "place.img"
    image.write_bytes(bytes(1 << 20) + lzma.decompress(
        (CDEXP_SRC / "tests" / "fixtures" / "kernel-ext4-cut.img.xz").read_bytes()) + bytes(1 << 20))
    subprocess.run([str(CDEXP), "add", "rv-place", str(image)], env=cdexp_env, check=True, capture_output=True)
    at, view = f"at:{1 << 20}", f"at:{1 << 20}@replayed"
    for tool, more in (("cdexp_volume_info", {}), ("cdexp_index_volume", {"wait_seconds": 60}), ("cdexp_ls", {}),
                       ("cdexp_triage", {})):
        out = await call(tool, disk="rv-place", volume=at, **more)
        assert out["journal_warning"] and out["replayed_volume"] == view, tool
    for tool, more in (("cdexp_index_volume", {"wait_seconds": 60}), ("cdexp_ls", {}), ("cdexp_triage", {})):
        out = await call(tool, disk="rv-place", volume=view, **more)
        assert out["replayed_note"] and "replayed_volume" not in out, tool
    if "index-warnings-kept" in (await srv._features() or []):  # the cdexp after the fix: before it, an internal error
        out = await call("cdexp_volume_info", disk="rv-place", volume=view)
        assert out["fs_type"] == "ext" and out["replayed_note"] and "replayed_volume" not in out


def test_only_cdexps_note_on_this_volumes_own_view_names_one():
    told = " is the volume with its journal replayed in memory (-v x)"
    for notes in (["see 1at:5@replayed" + told], ["at:6@replayed" + told, " at:6@replayed" + told], ["at:5@replayed"], [None], None):
        srv._journal_metadata("d", "at:5", {"fs_type": "ext", "notes": notes})
        assert not srv._replayed_views
    srv._journal_metadata("d", "at:5", {"fs_type": "ext", "notes": ["x. at:5@replayed" + told]})
    assert srv._replayed_views == {("d", "at:5"): "at:5@replayed"}
