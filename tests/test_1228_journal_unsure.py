"""cdexp 35ad9518: a journal that lies partly on sectors the image's acquisition could not read is not taken for a clean one. Where it reads
as clean, whether the volume was unmounted cleanly is not known, so it has a warning of its own, which a rebuilt index does not end."""

from __future__ import annotations

import lzma
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_1223_counts import _listed
from test_1228_second_copy import _e01

import clouddiskexplorer_mcp.server as srv

KEY = ("d", "0")
LOST = "up to 512 of the bytes read for it lie on sectors the acquisition could not read"
CLEAN = "whether the {} holds what is not in place on the volume is not known: it reads as clean, but of what tells it, " + LOST
FAILED = "whether the journal holds what is not in place on the volume is not known: the source did not answer: it reads as clean, but no"
RECOVERY = "the journal needs recovery: whether files are missing is not known: of what tells it, " + LOST
STATES = ("behind", "unsure", "unknown", "clean")


def _state(key=KEY) -> str | None:
    held = [n for n in STATES if key in getattr(srv, f"_journal_{n}")]
    assert len(held) < 2
    return held[0] if held else None


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in STATES:
        monkeypatch.setattr(srv, f"_journal_{name}", set())


def _volume(verdict, *problems, label="0"):
    return {"label": label, "fs_type": "ext", "indexed": True, "journal_not_replayed": verdict, "problems": list(problems), "problem_count": len(problems)}


@pytest.mark.parametrize("volume, state", [
    *((_volume(None, CLEAN.format(name)), "unsure") for name in ("journal", "log", "log tree")),
    (_volume(None, RECOVERY), "behind"), (_volume(True, CLEAN.format("log")), "behind"), (_volume(False), "clean"), (_volume(None), "behind"),
    (_volume(None, FAILED), "unknown"), (_volume(None, FAILED, label="0" + srv.REPLAYED_SUFFIX), "unknown")])
def test_the_volume_list_tells(volume, state):
    key = ("d", volume["label"])
    assert srv._journal_told("d", volume) is {"clean": False, "unknown": None}.get(state, True) and _state(key) == state
    fields = srv._index_warning(*key)
    assert fields.get("journal_unsure") == (srv.JOURNAL_UNSURE_WARNING if state == "unsure" else None)
    assert ("journal_warning" in fields, "journal_unknown" in fields) == (state == "behind", state == "unknown")


@pytest.mark.parametrize("notes, fields, state", [([], {"journal_clean": True}, "clean"), ([RECOVERY], {}, "behind"),
                                                  ([CLEAN.format("journal")], {"journal_clean": None}, "unsure")])
def test_where_the_source_did_not_answer_cdexp_asked_again_tells(notes, fields, state):
    """Not "cannot be told": the index alone lacks it, for an error of its build. What the metadata says stays."""
    assert "the disk's source did not answer while it was built" in srv.JOURNAL_UNKNOWN_WARNING
    srv._journal_told("d", _volume(None, FAILED))
    assert _state() == "unknown" and not srv._journal_metadata(*KEY, {"fs_type": "ext", "notes": [FAILED], "fields": {"journal_clean": None}})
    srv._journal_metadata(*KEY, {"fs_type": "ext", "notes": notes, "fields": fields})
    assert _state() == state
    srv._journal_told("d", _volume(None, FAILED))
    assert _state() == state
    srv._problems_listed("d", [_volume(None, FAILED)])
    assert not srv._volume_problems  # it has a flag of its own


@pytest.mark.parametrize("verdict, state", [(None, "unsure"), (True, "behind"), (False, "clean")])
def test_a_view_made_from_such_a_journal(verdict, state):
    label = "0" + srv.REPLAYED_SUFFIX
    srv._journal_told("d", _volume(verdict, "0@replayed is a view: ...", label=label))
    assert _state(("d", label)) == state and "replayed_note" in srv._index_warning("d", label)


def test_the_metadata_tells_and_an_older_index_does_not_undo_it():
    assert srv._journal_metadata(*KEY, {"fs_type": "ext", "notes": [CLEAN.format("journal")], "fields": {"journal_clean": None}})
    assert _state() == "unsure"
    assert srv._journal_told("d", _volume(False)) and _state() == "unsure"  # the index took the lost sectors for the journal's end
    older = _volume(None)
    del older["journal_not_replayed"]
    srv._journal_told("d", older)
    assert _state() == "unsure"
    srv._forget_disk_facts("d")
    assert _state() is None


def test_a_later_answer_takes_its_place():
    srv._journal_told("d", _volume(None, CLEAN.format("log")))
    srv._journal_told("d", _volume(True))
    assert _state() == "behind"


@pytest.mark.parametrize("label", ["at:512", "0"])  # in no list; and listed, with an index that says nothing
async def test_a_look_keeps_what_the_metadata_said(monkeypatch, label):
    async def get(*_segments, **_kw):
        return {"volumes": [{"label": "0", "fs_type": "ext", "indexed": True}]}, {}

    async def features():
        return ["index-problems"]
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", features)
    key = ("d", label)
    srv._journal_metadata(*key, {"fs_type": "ext", "notes": [CLEAN.format("journal")], "fields": {}})
    await srv._journal_look(*key)
    assert _state(key) == "unsure" and key in srv._journal_looked
    assert "journal_unsure" in await srv._journal_no_rows(*key, 0)


async def test_its_flag_is_its_own(call, monkeypatch):
    _listed(monkeypatch, [])
    volume = _volume(None, "odd", CLEAN.format("journal"))
    srv._journal_told("d", volume)
    srv._problems_listed("d", [volume])
    out = await call("cdexp_flagged")
    assert out["flagged"] == [{"flag": "journal_unsure", "disk": "d", "volume": "0"},
                              {"flag": "volume_problems", "disk": "d", "volume": "0", "count": 1}]
    assert srv.JOURNAL_UNSURE_WARNING in out["notes"]["journal_unsure"]
    assert srv._cut_problems([volume]) and volume["problems"] == [CLEAN.format("journal"), "odd"]


def test_it_claims_no_more_than_is_known():
    assert "not unmounted cleanly" not in srv.JOURNAL_UNSURE_WARNING and "building the index again does not change that" in srv.JOURNAL_UNSURE_WARNING


@pytest.mark.parametrize("name, all_lost, state", [("xfs-v5", True, "unsure"), ("xfs-v5", False, "clean"), ("ext4-cut", True, "behind")])
async def test_volumes_that_linux_wrote(call, cdexp_env, tmp_path, name, all_lost, state):
    if not (CDEXP_SRC / "tests" / "test_journal_never_read.py").is_file():
        pytest.skip("this cdexp takes lost sectors for the journal's end")
    raw = lzma.decompress((CDEXP_SRC / "tests" / "fixtures" / f"kernel-{name}.img.xz").read_bytes())
    raw += bytes(-len(raw) % 32768)
    lost = range(0, len(raw), 512) if all_lost else [len(raw) - 512]
    (tmp_path / "x.E01").write_bytes(_e01(raw, list(lost)))
    disk = f"unsure-{name}-{all_lost}".lower()
    on = {"disk": disk, "volume": "0"}
    subprocess.run([str(CDEXP), "add", disk, str(tmp_path / "x.E01")], env=cdexp_env, check=True, capture_output=True)
    assert (await call("cdexp_index_volume", **on, wait_seconds=60))["job"]["status"] == "done"
    for tool, given in [("cdexp_index_volume", on), ("cdexp_disk_info", {"disk": disk}), ("cdexp_volume_info", on), ("cdexp_triage", on),
                        ("cdexp_ls", on), ("cdexp_find", {**on, "pattern": "no-such-name"})]:
        for each in STATES:
            getattr(srv, f"_journal_{each}").clear()
        srv._journal_looked.clear()
        out = await call(tool, **given)
        assert _state((disk, "0")) == state, tool
        assert (out.get("journal_unsure") == srv.JOURNAL_UNSURE_WARNING) is (state == "unsure"), tool
        assert ("journal_warning" in out) is (state == "behind") and "journal_unknown" not in out, tool
        if tool == "cdexp_disk_info":
            assert out.get("journal_unsure_volumes") == (["0"] if state == "unsure" else None)
    if state == "behind":  # its replayed view, made of the same journal
        view = {"disk": disk, "volume": "0" + srv.REPLAYED_SUFFIX}
        out = await call("cdexp_index_volume", **view, wait_seconds=60)
        assert out["journal_unsure"] == srv.JOURNAL_UNSURE_WARNING and "journal_warning" not in out and "replayed_note" in out
        assert any("Of what it was made from" in p for p in out["problems"])
