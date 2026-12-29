"""cdexp d58244f1: a Btrfs volume whose log tree was not replayed lacks the files that programs synced last, and says so first."""

from __future__ import annotations

import json
import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_1224_journal import saved  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv

SAID = ("the log tree was not replayed: the volume was not unmounted cleanly (or was in use when imaged). Linux would write 6 files and "
        "folders from it at its next mount: what programs made sure of (fsync) last. cdexp reads the volume as it lies. Not listed "
        "here: 1 name ({})")
KEY = ("d", "0")


def _state() -> str | None:
    return next((n for n in ("behind", "unknown", "clean") if KEY in getattr(srv, f"_journal_{n}")), None)


@pytest.mark.parametrize("name", ["new.txt", "x" + srv._JOURNAL_IN_PLACE])  # a name from the volume cannot take the warning away
def test_its_words_are_a_warning_whatever_the_names_in_them(name):
    assert srv._journal_said([SAID.format(name)])
    assert srv._journal_metadata(*KEY, {"fs_type": "btrfs", "notes": [SAID.format(name)], "fields": {"journal_clean": False}})
    assert srv._index_warning(*KEY)["journal_warning"] == srv.JOURNAL_WARNING


@pytest.mark.parametrize("fields, state", [({"journal_clean": True}, "clean"), ({"journal_clean": None}, None), ({}, None)])
def test_only_an_answer_makes_it_clean(monkeypatch, fields, state):
    """No field: a cdexp before d58244f1, which reads ext's and XFS's journals and says nothing of Btrfs."""
    monkeypatch.setattr(srv, "_features_seen", ["journal-not-replayed"])
    assert not srv._journal_metadata(*KEY, {"fs_type": "btrfs", "notes": [], "fields": fields})
    assert _state() == state


@pytest.mark.parametrize("said, state", [({"journal_not_replayed": True}, "behind"), ({"journal_not_replayed": None}, "behind"),
                                         ({"journal_not_replayed": False}, "clean"), ({}, "unknown")])
def test_the_volume_list_tells(said, state):
    srv._journal_told("d", {"label": "0", "fs_type": "btrfs", "indexed": True, **said})
    assert _state() == state


def test_the_texts_name_it_and_offer_no_kind_of_it():
    assert "of Btrfs, whose journal here is its log tree, no kind does: those notes give the first names" in srv.JOURNAL_WARNING
    assert "ext, XFS or Btrfs" in srv.JOURNAL_UNKNOWN_WARNING and "d58244f1+" in srv.JOURNAL_UNKNOWN_WARNING


@pytest.mark.parametrize("name", ["btrfs-log", "kernel-btrfs"])
async def test_volumes_that_linux_wrote(call, cdexp_env, tmp_path, monkeypatch, name):
    fixtures = CDEXP_SRC / "tests" / "fixtures"
    if not (fixtures / "btrfs-log.img.xz").is_file():
        pytest.skip("this cdexp does not read a Btrfs log tree")
    behind = name == "btrfs-log"
    (tmp_path / "b.img").write_bytes(lzma.open(fixtures / f"{name}.img.xz").read())
    on = {"disk": f"log-{name}", "volume": "0"}
    subprocess.run([str(CDEXP), "add", on["disk"], str(tmp_path / "b.img")], env=cdexp_env, check=True, capture_output=True)
    built = await call("cdexp_index_volume", **on, wait_seconds=60)
    assert built["job"]["status"] == "done"
    calls = [("cdexp_index_volume", on), ("cdexp_disk_info", {"disk": on["disk"]}), ("cdexp_volume_info", on), ("cdexp_triage", on),
             ("cdexp_ls", on), ("cdexp_find", {**on, "pattern": "no-such-name"})]
    for tool, given in calls:
        for memory in ("_journal_behind", "_journal_unknown", "_journal_clean", "_journal_looked"):  # each as another session's first
            monkeypatch.setattr(srv, memory, set())
        out = await call(tool, **given)
        assert (out.get("journal_warning") == srv.JOURNAL_WARNING) is behind and "journal_unknown" not in out, tool
        assert ("replayed_volume" in json.dumps(out)) is (behind and "replayed-btrfs" in (await srv._features() or [])), tool
    flags = [f for f in (await call("cdexp_flagged"))["flagged"] if f.get("disk") == on["disk"]]
    for flag in flags:  # cdexp 69e06b41 makes a view of it
        assert flag.pop("replayed_volume", "0@replayed") == "0@replayed"
    assert ({"flag": "journal_not_replayed", **on} in flags) is behind and not [f for f in flags if f["flag"] == "volume_problems"]
    if behind:
        listed = json.loads((fixtures / "btrfs-log.json").read_text(encoding="utf-8"))
        gone = {row[0] for row in listed["after"]} - {row[0] for row in listed["before"]}
        info = json.dumps((await call("cdexp_volume_info", **on))["notes"])
        assert len(gone) == 4 and all(path.rsplit("/", 1)[-1] in info for path in gone)


async def test_one_that_linux_would_not_mount_is_warned_of_and_has_no_view(call, saved):  # noqa: F811
    if "replayed-btrfs" not in (await srv._features() or []):
        pytest.skip("this cdexp makes no view of Btrfs")
    disk = saved("btrfs-cut-140")
    listed = await call("cdexp_disk_info", disk=disk)
    assert listed["journal_warning_volumes"] == ["0"] and "replayed_volumes" not in listed
    assert "Linux would not mount the volume" in listed["volumes"][0]["not_replayed"]
    built = await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    assert built["journal_warning"] == srv.JOURNAL_WARNING and "replayed_volume" not in built
    assert "There is no 0@replayed view of it" in " ".join(built["problems"])
