"""cdexp_flagged names the volumes whose index has problems: their number, never their text."""

from __future__ import annotations

import subprocess
import tarfile

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_1223_counts import _listed

import clouddiskexplorer_mcp.server as srv

JOURNAL = "the journal needs recovery: EVIDENCE"
FLAG = "volume_problems"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_flag_checked", "_flag_failed", "_volume_problems"):
        monkeypatch.setattr(srv, name, {})
    for name in ("_journal_behind", "_journal_unknown"):
        monkeypatch.setattr(srv, name, set())


def _volume(label="0", problems=("EVIDENCE/a.txt could not be read",), count=1):
    return {"label": label, "problems": list(problems), "problem_count": count}


async def test_flagged_gives_the_count_and_no_text(call, monkeypatch):
    _listed(monkeypatch, [])
    srv._problems_listed("d", [_volume(count=7), _volume("1", (), 0)])
    out = await call("cdexp_flagged")
    assert out["flagged"] == [{"flag": FLAG, "disk": "d", "volume": "0", "count": 7}]
    assert out["notes"] == {FLAG: srv.FLAG_NOTES[FLAG]} and "EVIDENCE" not in str(out)


@pytest.mark.parametrize("volume, count", [
    (_volume(count=25), 25),  # cdexp lists the first 20
    (_volume(problems=[JOURNAL], count=1), None),  # it has a flag of its own
    (_volume(problems=[JOURNAL, "x"], count=2), 1),
    (_volume(problems=["x", "y"], count=None), 2), (_volume(problems=["x"], count=True), 1), (_volume(problems=[3], count=1), 1),
    (_volume("0@replayed"), None), ({"label": "0"}, None), ({"label": "0", "problems": "x"}, None),
    ({"problems": ["x"]}, None), ("odd", None)])
def test_what_counts(volume, count):
    assert srv._JOURNAL_SAID.match(JOURNAL)
    srv._problems_listed("d", [volume])
    assert list(srv._volume_problems.values()) == ([count] if count else [])


def test_an_index_built_again_without_problems_has_no_flag():
    srv._problems_listed("d", [_volume(), _volume("1")])
    srv._problems_listed("d", None)
    srv._problems_listed("d", [{"label": "0", "problems": []}, _volume("1")])
    assert srv._volume_problems == {("d", "1"): 1}


def test_another_disk_of_that_name_does_not_keep_them():
    srv._volume_problems.update({("d", "0"): 1, ("e", "0"): 2})
    srv._forget_disk_facts("d")
    assert srv._volume_problems == {("e", "0"): 2}


@pytest.fixture
def damaged(cdexp_env, tmp_path):
    """An APFS container whose first block is overwritten."""
    with tarfile.open(CDEXP_SRC / "tests" / "fixtures" / "apfs-times.tar.xz") as tar:
        image = bytearray(tar.extractfile("apfs-times.dmg").read())
    start = image.index(b"NXSB") - 32
    image[start:start + 4096] = b"\xff" * 4096
    path = tmp_path / "apfs.img"
    path.write_bytes(image)
    subprocess.run([str(CDEXP), "add", "apfsdamaged", str(path)], env=cdexp_env, check=True, capture_output=True)
    return "apfsdamaged"


@pytest.mark.parametrize("seen_by", ["cdexp_index_volume", "cdexp_disk_info", "cdexp_ls"])
async def test_a_volume_opened_by_a_copy_is_flagged(call, damaged, seen_by):
    volumes = [v["label"] for v in (await call("cdexp_disk_info", disk=damaged))["volumes"] if v["fs_type"] == "apfs"]
    if not volumes:
        pytest.skip("this cdexp does not open a container by its checkpoints")
    place = {"disk": damaged, "volume": volumes[0]}
    await call("cdexp_index_volume", **place, wait_seconds=60)
    if seen_by != "cdexp_index_volume":  # another session, on an index built before
        srv._volume_problems.clear()
        srv._journal_looked.clear()
        await call(seen_by, **({"disk": damaged} if seen_by == "cdexp_disk_info" else {**place, "path": "/"}))
    else:  # built again, in a session that has looked at the volume already
        srv._volume_problems.clear()
        assert (damaged, volumes[0]) in srv._journal_looked
        await call("cdexp_index_volume", **place, rebuild=True, wait_seconds=60)
    flags = [f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == FLAG]
    assert flags == [{"flag": FLAG, **place, "count": 1}]
