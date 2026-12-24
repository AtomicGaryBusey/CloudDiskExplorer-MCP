"""LABEL@replayed (cdexp 4c15fc47, feature replayed-view): a volume with its journal replayed in memory is offered beside the
volume, and what is read of it is said to be computed."""

from __future__ import annotations

import pytest
from conftest import CDEXP_SRC
from test_1224_journal import saved  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv

VIEW = {"label": "0@replayed", "fs_type": "ext", "indexed": False, "replayed": {"of": "0", "note": "n"}}


@pytest.fixture
def cut(saved):  # noqa: F811
    if not (CDEXP_SRC / "cdexp" / "replayed.py").is_file():
        pytest.skip("this cdexp has no replayed-view")
    return saved("ext4-cut")


async def test_the_view_is_offered_with_the_volume_and_marked_when_read(call, cut, monkeypatch):
    srv._views_listed("another", [{"label": "7@replayed", "replayed": {"of": "7"}}])  # not this disk's
    listed = await call("cdexp_disk_info", disk=cut)
    assert list(listed)[1:4] == ["journal_warning", "journal_warning_volumes", "replayed_volumes"]
    assert listed["replayed_volumes"] == {"0": "0@replayed"} and listed["journal_warning_volumes"] == ["0"]  # not indexed yet
    for volume in ("0", "0@replayed"):
        out = await call("cdexp_index_volume", disk=cut, volume=volume, wait_seconds=60)
        assert out["job"]["status"] == "done"
    names = {}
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
    assert names["0"] != names["0@replayed"]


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
