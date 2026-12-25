"""An index that does not say what the volume's journal holds (built before cdexp 4c822ad3, and used on): not known, which is
neither clean nor behind, and said each time the volume's files are listed or searched, until cdexp has answered."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from conftest import CDEXP_SRC
from test_1224_journal import IN_PLACE, XFS, saved  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

STATES = ("_journal_behind", "_journal_unknown", "_journal_clean")


def _state(key=("d", "0")) -> str | None:
    held = [name for name in STATES if key in getattr(srv, name, ())]
    assert len(held) < 2
    return held[0].removeprefix("_journal_") if held else None


def _another_session() -> None:
    for name in (*STATES, "_journal_looked", "_replayed_views"):
        getattr(srv, name, set()).clear()


def _older_index(cdexp_env, disk: str) -> None:
    """Make the disk's index what an older cdexp left: whole, with no word of the journal."""
    changed = 0
    for path in Path(cdexp_env["CDEXP_CACHE"]).rglob("*"):
        if not path.is_file() or path.open("rb").read(15) != b"SQLite format 3":
            continue
        db = sqlite3.connect(path)
        try:
            meta = dict(db.execute("SELECT key, value FROM meta WHERE key IN ('journal_not_replayed', 'fs_type')"))
            if meta.get("fs_type") in srv.JOURNAL_FS and "journal_not_replayed" in meta:
                db.execute("DELETE FROM meta WHERE key IN ('journal_not_replayed', 'problems')")
                db.commit()
                changed += 1
        except sqlite3.Error:
            pass
        finally:
            db.close()
    assert changed, disk


@pytest.mark.parametrize("name, truth", [("xfs-cut", "behind"), ("ext4-cut", "behind"), ("xfs-v5", "clean"), ("ext4-metadata", "clean")])
async def test_an_older_index_is_said_to_be_unknown_until_cdexp_answers(call, saved, cdexp_env, name, truth):  # noqa: F811
    disk = saved(name)
    where = {"disk": disk, "volume": "0"}
    await call("cdexp_index_volume", **where, rebuild=True, wait_seconds=60)
    _older_index(cdexp_env, disk)
    listed = [v for v in (await srv.client.get("disks", disk))[0]["volumes"] if v["label"] == "0"][0]
    assert listed["indexed"] and "journal_not_replayed" not in listed  # cdexp uses it on, and says nothing
    if listed.get("not_replayed"):
        pytest.skip("cdexp says of this one why there is no view of it")
    seen = any(v["label"] == "0@replayed" for v in (await srv.client.get("disks", disk))[0]["volumes"])
    for tool, more in (("cdexp_ls", {}), ("cdexp_ls", {}), ("cdexp_find", {"pattern": "no-such-name"}),
                       ("cdexp_search_files", {"pattern": "no-such-text", "name": "*"}), ("cdexp_system", {}), ("cdexp_disk_info", {})):
        _another_session() if tool != "cdexp_ls" else None
        if tool == "cdexp_ls" and not getattr(srv, "_journal_unknown", ()):
            _another_session()
        out = await call(tool, **(where if tool != "cdexp_disk_info" else {"disk": disk}), **more)
        if seen:  # the replayed view is given only where the journal is behind
            assert out["journal_warning"] == srv.JOURNAL_WARNING and "journal_unknown" not in out, tool
        else:
            assert out["journal_unknown"] == srv.JOURNAL_UNKNOWN_WARNING and "journal_warning" not in out, tool
            assert list(out).index("journal_unknown") <= 1 or tool == "cdexp_ls" or tool == "cdexp_system"
    if not seen:
        assert out["journal_unknown_volumes"] == ["0"]
        assert {"flag": "journal_unknown", "disk": disk, "volume": "0"} in (await call("cdexp_flagged"))["flagged"]
    settled = await call("cdexp_volume_info", **where)
    assert _state((disk, "0")) == truth and "journal_unknown" not in settled
    after = await call("cdexp_ls", **where)
    assert ("journal_warning" in after) is (truth == "behind") and "journal_unknown" not in after


async def test_a_diff_says_it_of_the_side_it_is_so_of(call, saved, cdexp_env):  # noqa: F811
    a, b = saved("xfs-v5"), saved("ext4-metadata")
    await call("cdexp_index_volume", disk=a, volume="0", rebuild=True, wait_seconds=60)
    _older_index(cdexp_env, a)
    await call("cdexp_index_volume", disk=b, volume="0", rebuild=True, wait_seconds=60)
    _another_session()
    out = await call("cdexp_run_analysis", disk=a, volume="0", kind="diff", options={"other_disk": b, "other_volume": "0"})
    sides = out["index_warning"]
    assert len(sides) == 1 and next(iter(sides.values()))["journal_unknown"] == srv.JOURNAL_UNKNOWN_WARNING


@pytest.fixture
def listing(monkeypatch):
    volume, fail = {"label": "0", "fs_type": "ext", "indexed": True}, []

    async def get(*_segments, **_kw):
        if fail:
            raise CdexpApiError(500, "error", "no answer")
        return {"volumes": [dict(volume)]}, {}

    async def features():
        return ["index-problems"]
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", features)
    return volume, fail


@pytest.mark.parametrize("fs", ["ext", "xfs"])
@pytest.mark.parametrize("said, state", [({}, "unknown"), ({"journal_not_replayed": True}, "behind"), ({"journal_not_replayed": None}, "behind"),
                                         ({"journal_not_replayed": False}, "clean"), ({"problems": [XFS]}, "behind"), ({"problems": ["another"]}, "unknown")])
async def test_each_answer_has_its_own_state(listing, fs, said, state):
    listing[0].update(fs_type=fs, **said)
    for _ in range(2):
        await srv._journal_look("d", "0")
        assert _state() == state
        fields = srv._index_warning("d", "0")
        assert ("journal_unknown" in fields, "journal_warning" in fields) == (state == "unknown", state == "behind")


async def test_a_look_that_fails_or_says_nothing_takes_no_warning_away(listing):
    volume, fail = listing
    await srv._journal_look("d", "0")
    fail.append(1)
    await srv._journal_look("d", "0")
    assert _state() == "unknown"
    for metadata in (None, {}, {"fs_type": "ext"}, {"fs_type": "ext", "notes": []}, {"fs_type": "ext", "notes": [], "fields": {}},
                     {"fs_type": "ext", "notes": [], "fields": {"journal_clean": None}}):  # none from a cdexp known to read journals
        srv._journal_metadata("d", "0", metadata)
        assert _state() == "unknown", metadata
    fail.clear()
    volume["journal_not_replayed"] = False  # the index was built again
    await srv._journal_look("d", "0")
    assert _state() == "clean" and not srv._index_warning("d", "0")


@pytest.mark.parametrize("metadata, state", [
    ({"notes": [], "fields": {"journal_clean": True}}, "clean"), ({"notes": [IN_PLACE], "fields": {"journal_clean": False}}, "clean"),
    ({"notes": [XFS], "fields": {"journal_clean": False}}, "behind"), ({"notes": [], "fields": {}}, "clean"),  # a volume without a journal
    ({"notes": [], "fields": {"journal_clean": None}}, "unknown"), ({"fields": {}}, "unknown"), ({"notes": []}, "unknown")])
async def test_what_the_metadata_says_settles_it_and_stays(listing, monkeypatch, metadata, state):
    monkeypatch.setattr(srv, "_features_seen", ["journal-not-replayed"])
    await srv._journal_look("d", "0")
    srv._journal_metadata("d", "0", {"fs_type": "xfs", **metadata})
    assert _state() == state
    await srv._journal_look("d", "0")  # the index still says nothing
    assert _state() == state
    srv._forget_disk_facts("d")
    assert _state() is None


@pytest.mark.parametrize("volume, state", [({"indexed": False}, None), ({"fs_type": "ntfs"}, None)])
async def test_what_is_not_an_index_of_these_is_not_warned_of(listing, volume, state):
    listing[0].update(volume)
    await srv._journal_look("d", "0")
    assert _state() is state


@pytest.mark.parametrize("label, state", [("at:512", "unknown"), ("at:512:4096", "unknown"), ("at:512:apfs0", None), ("7", None)])
async def test_a_volume_by_its_place_is_in_no_list(listing, monkeypatch, label, state):
    await srv._journal_look("d", label)
    assert _state(("d", label)) == state
    async def fs(*_a):
        return "ntfs"
    monkeypatch.setattr(srv, "_fs_type", fs)
    await srv._journal_read("d", label)
    await srv._journal_look("d", label)
    assert _state(("d", label)) == "clean"


async def test_a_view_of_a_replayed_journal_is_not_one_of_them(listing):
    listing[0]["label"] = "0@replayed"
    await srv._journal_look("d", "0@replayed")
    assert _state(("d", "0@replayed")) is None


def test_the_words_name_no_absence_and_fit():
    text = json.dumps(srv.JOURNAL_UNKNOWN_WARNING)
    assert "not known" in text and "not the same as none" in text and "cdexp_volume_info" in text and len(text) < 900
    assert (CDEXP_SRC / "cdexp").is_dir()
