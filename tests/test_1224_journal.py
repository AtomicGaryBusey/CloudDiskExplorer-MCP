"""A volume whose journal was not replayed lacks files in its listing (cdexp 71a30f1a: features journal-not-replayed and
index-problems): said first, wherever its files are listed. The images are cdexp's own, of Linux cut off while it wrote."""

from __future__ import annotations

import json
import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

FIXTURES = CDEXP_SRC / "tests" / "fixtures"
XFS = ("the log was not replayed: the volume was not unmounted cleanly (or was in use when imaged). 9 transactions in it "
       "would be replayed by Linux at its next mount, 4 blocks and 5 inodes of them not in place on the volume")
IN_PLACE = ("the journal needs recovery: the volume was not unmounted cleanly (or was in use when imaged), but all that Linux "
            "would replay (2 transactions) is in place already: the files read as Linux would show them")
OLDER = ("the journal needs recovery: the volume was not unmounted cleanly (or was in use when imaged); files changed in the "
         "last transactions may be read as they were before them")  # cdexp before 71a30f1a
ELSEWHERE = ("the journal is on another device: whether it holds changes not yet in place on this volume is not known from "
             "here")


@pytest.fixture
def saved(tmp_path_factory, cdexp_env):
    """A fixture of cdexp's saved as a disk, by its name; skipped where this cdexp has none of it."""
    def save(name: str) -> str:
        source = FIXTURES / f"kernel-{name}.img.xz"
        if not source.is_file():
            pytest.skip(f"this cdexp has no kernel-{name} fixture")
        disk = "jr-" + name
        image = tmp_path_factory.mktemp("journal") / f"{disk}.img"
        image.write_bytes(lzma.decompress(source.read_bytes()))
        subprocess.run([str(CDEXP), "remove", disk], env=cdexp_env, capture_output=True)
        subprocess.run([str(CDEXP), "add", disk, str(image)], env=cdexp_env, check=True, capture_output=True)
        return disk
    return save


def _lead(out: dict) -> bool:
    return list(out)[:2] == ["_untrusted", "journal_warning"] and out["journal_warning"] == srv.JOURNAL_WARNING


@pytest.mark.parametrize("name", ["xfs-cut", "ext4-cut"])
async def test_a_volume_cut_off_is_said_first_wherever_its_files_are_listed(call, saved, name, monkeypatch):
    disk = saved(name)
    before = await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    assert before["job"]["status"] == "done" and _lead(before)
    assert before["problem_count"] >= 1 and srv._journal_said(before["problems"]) and before["problems_note"]
    kept = await call("cdexp_index_volume", disk=disk, volume="0")
    assert kept["reused"] and _lead(kept) and srv._journal_said(kept["problems"])
    info = await call("cdexp_volume_info", disk=disk, volume="0")
    assert _lead(info) and info["fields"]["journal_clean"] is False
    for tool, more in (("cdexp_ls", {}), ("cdexp_find", {"pattern": "no-such-name"})):  # another session, straight to it
        monkeypatch.setattr(srv, "_journal_behind", set())
        monkeypatch.setattr(srv, "_journal_looked", set())
        assert (await call(tool, disk=disk, volume="0", **more))["journal_warning"] == srv.JOURNAL_WARNING, tool
    monkeypatch.setattr(srv, "_journal_behind", set())  # or one which starts with the disk
    listed = await call("cdexp_disk_info", disk=disk)
    assert _lead(listed) and listed["journal_warning_volumes"] == ["0"] and srv._journal_said(listed["volumes"][0]["problems"])
    assert (await call("cdexp_ls", disk=disk, volume="0"))["journal_warning"] == srv.JOURNAL_WARNING
    none = await call("cdexp_find", disk=disk, volume="0", pattern="no-such-name")
    assert _lead(none) and not none["entries"]
    monkeypatch.setattr(srv, "_journal_behind", set())  # or with the triage
    first = await call("cdexp_triage", disk=disk, volume="0")
    assert _lead(first) and srv._journal_said(first["problems"]) and first["problem_count"] >= 1


@pytest.mark.parametrize("name", ["xfs-v5", "ext4-metadata"])
async def test_a_volume_unmounted_cleanly_gets_no_warning(call, saved, name):
    disk = saved(name)
    for tool, more in (("cdexp_index_volume", {"volume": "0", "wait_seconds": 60}), ("cdexp_disk_info", {}),
                       ("cdexp_volume_info", {"volume": "0"}), ("cdexp_triage", {"volume": "0"}),
                       ("cdexp_ls", {"volume": "0"})):
        assert "journal_warning" not in await call(tool, disk=disk, **more), tool


def test_which_of_cdexps_words_are_a_warning():
    assert all(srv._journal_said(["another note", text]) for text in (XFS, OLDER, ELSEWHERE, ELSEWHERE.replace("journal", "log")))
    assert not srv._journal_said([IN_PLACE]) and not srv._journal_said([]) and not srv._journal_said(None)
    assert not srv._journal_said(["a file named " + XFS, 5])  # at the start only: a note can name evidence


def test_a_later_answer_of_a_clean_journal_takes_the_warning_away():
    for notes, behind in (([OLDER], True), ([IN_PLACE], False), ([ELSEWHERE], True), ([], False)):
        assert srv._journal_metadata("d", "0", {"fs_type": "ext", "notes": notes}) is behind
        assert ("journal_warning" in srv._index_warning("d", "0")) is behind
    srv._journal_metadata("d", "0", {"fs_type": "xfs", "notes": [XFS]})
    assert not srv._journal_metadata("d", "0", {"fs_type": "ntfs", "notes": [XFS]})  # not a journal of these
    assert not srv._journal_metadata("d", "0", None) and "journal_warning" in srv._index_warning("d", "0")
    assert "journal_warning" not in srv._index_warning("d", "1") and "journal_warning" not in srv._index_warning("e", "0")
    srv._forget_disk_facts("d")
    assert "journal_warning" not in srv._index_warning("d", "0")


async def test_a_failed_look_at_the_journal_never_fails_the_call(monkeypatch):
    async def fs(*_a):
        return "xfs"

    async def broken(*_a, **_k):
        raise srv.CdexpApiError(500, "error", "no answer")
    monkeypatch.setattr(srv, "_fs_type", fs)
    monkeypatch.setattr(srv.client, "get", broken)
    assert await srv._journal_read("d", "0") is False
    await srv._journal_look("d", "0")
    assert not srv._journal_looked  # asked again before the next listing
    assert await srv._index_problems("d", "0") == {} and not srv._journal_behind


def test_problems_are_scrubbed_and_cut_with_a_journals_first(monkeypatch):
    monkeypatch.setattr(srv, "_scrub", lambda s: s.replace("sig=SECRET", "sig=..."))
    many = [f"note {n} sig=SECRET \x1b[2J" for n in range(19)] + [XFS]
    volumes = [{"label": str(n), "problem_count": 40, "problems": list(many)} for n in range(3)] + [{"label": "9"}, "odd"]
    assert srv._cut_problems(volumes)
    assert len(volumes[0]["problems"]) == srv.PROBLEMS_SHOWN and volumes[0]["problems"][0] == XFS
    assert volumes[0]["problems"][1] == "note 0 sig=... \\x1b[2J" and volumes[0]["problem_count"] == 40
    long = [{"label": str(n), "problems": ["x" * 5000] * 20} for n in range(9)]
    assert srv._cut_problems(long) and len(json.dumps(long)) < srv.PROBLEMS_ROOM + 1000
    assert long[0]["problems"][0] == "x" * srv.PROBLEM_CHARS + " ..." and long[-1]["problems"] == []
    assert not srv._cut_problems([{"label": "0"}]) and not srv._cut_problems(None)
    out = srv._problems_of({"volumes": [{"label": "0", "problem_count": 1, "problems": ["p"]}, {"label": "1"}]}, "0")
    assert out == {"problem_count": 1, "problems": ["p"], "problems_note": srv.PROBLEMS_NOTE}
    assert srv._problems_of({"volumes": [{"label": "1"}]}, "1") == {} and srv._problems_of(None, "0") == {}


async def test_another_file_systems_problem_is_no_journal_of_these(call, monkeypatch):
    async def get(*segments, **_kw):
        return {"size": 1 << 20, "volumes": [
            {"label": n, "fs_type": fs, "offset": 0, "size": 1 << 20, "problem_count": 1, "problems": [XFS]}
            for n, fs in (("0", "archive"), ("1", "xfs"))]}, {}
    monkeypatch.setattr(srv.client, "get", get)
    out = await call("cdexp_disk_info", disk="mock")
    assert _lead(out) and out["journal_warning_volumes"] == ["1"] and out["problems_note"] == srv.PROBLEMS_NOTE


async def test_the_help_of_both_kinds_says_what_it_is_for(call):
    for kind in ("xfs-log", "ext-journal"):
        out = await call("cdexp_analysis_help", kind=kind)
        assert "journal_warning" in out["help"] + out.get("more", ""), kind


async def test_such_volumes_lead_the_flags(call, monkeypatch):
    assert not any(f["flag"] == "journal_not_replayed" for f in (await call("cdexp_flagged"))["flagged"])
    srv._keep_tool_flag(("accounts", "pc", "0"), {"flag": "sudo_accounts", "disk": "pc", "volume": "0", "count": 1})
    for disk, volume in (("z", "0"), ("b", "1"), ("b", "0")):
        srv._journal_metadata(disk, volume, {"fs_type": "xfs", "notes": [XFS]})
    out = await call("cdexp_flagged")
    assert out["flagged"][:3] == [{"flag": "journal_not_replayed", "disk": d, "volume": v}
                                  for d, v in (("b", "0"), ("b", "1"), ("z", "0"))]
    assert out["flagged"][-1]["flag"] == "sudo_accounts" and srv.JOURNAL_WARNING in out["notes"]["journal_not_replayed"]
    assert [f["disk"] for f in (await call("cdexp_flagged", offset=2))["flagged"]][0] == "z"
    srv._forget_disk_facts("b")
    assert [f["disk"] for f in srv._journal_flags()] == ["z"]


@pytest.mark.parametrize("volume, warned", [
    ({"journal_not_replayed": True}, True), ({"journal_not_replayed": None}, True),  # null: cdexp does not know
    ({"journal_not_replayed": False, "problems": [XFS]}, False), ({"problems": [OLDER]}, True),
    ({"problems": ["another"]}, None), ({}, None)])
def test_cdexps_own_verdict_goes_before_its_words(volume, warned):
    srv._journal_behind.add(("d", "1"))
    listed = {"label": "0", "fs_type": "xfs", **volume}
    assert srv._journal_told("d", listed) is warned
    assert (("d", "0") in srv._journal_behind) is bool(warned) and ("d", "1") in srv._journal_behind
    assert srv._journal_told("d", {**listed, "fs_type": "ntfs"}) is None
    if warned:
        srv._journal_told("d", {**listed, "journal_not_replayed": False})
        assert ("d", "0") not in srv._journal_behind


async def test_a_listing_asks_once_and_asks_the_metadata_only_where_the_list_does_not_tell(monkeypatch):
    asked: list[tuple] = []
    volumes = [{"label": "0", "fs_type": "xfs", "journal_not_replayed": True}, {"label": "1", "fs_type": "ext"},
               {"label": "2", "fs_type": "ntfs"}, {"label": "3", "fs_type": "ext", "journal_not_replayed": False}]

    async def get(*segments, **_kw):
        asked.append(segments)
        return ({"fs_type": "ext", "notes": [OLDER]} if segments[-1] == "metadata" else {"volumes": volumes}), {}

    async def features():
        return ["volume-metadata"]
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", features)
    for label in ("0", "1", "2", "3", "at:512") * 2:
        await srv._journal_look("d", label)
    assert [s[3] for s in asked if s[-1] == "metadata"] == ["1", "at:512", "at:512"]  # at:512: its fs_type, then its notes
    assert sorted(srv._journal_behind) == [("d", "0"), ("d", "1"), ("d", "at:512")] and len(srv._journal_looked) == 5
    srv._forget_disk_facts("d")
    assert not srv._journal_looked


async def test_a_volume_whose_metadata_failed_is_asked_again(monkeypatch):
    fails = [True]

    async def get(*segments, **_kw):
        if segments[-1] == "metadata" and fails:
            raise srv.CdexpApiError(500, "error", "no answer")
        return ({"fs_type": "xfs", "notes": [XFS]} if segments[-1] == "metadata"
                else {"volumes": [{"label": "0", "fs_type": "xfs"}]}), {}

    async def features():
        return ["volume-metadata"]
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", features)
    await srv._journal_look("d", "0")
    assert not srv._journal_looked and not srv._journal_behind
    fails.clear()
    await srv._journal_look("d", "0")
    assert srv._journal_looked == srv._journal_behind == {("d", "0")}


@pytest.mark.parametrize("kind", ["diff", "mail-diff"])
async def test_each_side_of_a_comparison_is_asked(call, saved, kind, monkeypatch):
    a, b = saved("xfs-cut"), saved("ext4-cut")
    for disk in (a, b):
        await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    monkeypatch.setattr(srv, "_journal_behind", set())
    monkeypatch.setattr(srv, "_journal_looked", set())
    out = await call("cdexp_run_analysis", disk=a, volume="0", kind=kind, options={"other_disk": b, "other_volume": "0"})
    assert {side: w["journal_warning"] for side, w in out["index_warning"].items()} == dict.fromkeys("ab", srv.JOURNAL_WARNING)


async def test_a_systems_summary_asks_too(call, saved, monkeypatch):
    disk = saved("xfs-cut")
    await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    monkeypatch.setattr(srv, "_journal_behind", set())
    monkeypatch.setattr(srv, "_journal_looked", set())
    assert (await call("cdexp_system", disk=disk, volume="0"))["journal_warning"] == srv.JOURNAL_WARNING
