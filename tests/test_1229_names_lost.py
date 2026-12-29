"""cdexp 9a0b0611: names that a FAT or exFAT folder lost with its last sector are in no listing, and the index's problems alone said so: a
search for one answered "0 matches", complete. Wherever the volume's files are listed, it is said first."""

from __future__ import annotations

import subprocess

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv

TAIL = ": what named the clusters that nothing reaches can have been in 1 folder(s) whose entries end where ...: /EVIDENCE"
FAT = "1,234 chain(s) of clusters are in use, and nothing that is listed names them, so names can be missing" + TAIL
EXFAT = "2 cluster(s) are in use, and nothing that is listed names them, so names can be missing" + TAIL
TOO_MANY = "whether clusters are in use that nothing listed names was not looked at, as the volume has more than 16,777,216: ..."
SHARED = "whether clusters are in use that nothing listed names is not known, as entries share clusters, ..."
UNREAD = "whether names are missing is not known, as which clusters are in use could not all be read (EIO): ..."
MAKE = """
import sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/tests"]
import test_fat_damage as made
data = made._fat32()
if sys.argv[3] == "lost":
    at = made._cluster(made.BIG[3])
    data[at:at + 512] = bytes(512)
open(sys.argv[2], "wb").write(data)
"""


def _volume(*problems):
    return {"label": "0", "fs_type": "fat", "indexed": True, "problems": list(problems), "problem_count": len(problems)}


@pytest.mark.parametrize("said, state", [
    ([FAT], True), ([EXFAT], True), ([TOO_MANY], False), ([SHARED], False), ([UNREAD], False), ([UNREAD, FAT], True), ([], None),
    (["/a folder: " + FAT], None), (["/a folder: " + UNREAD], None), ([None, 3], None)])  # a name from the evidence can say anything
def test_the_volume_s_problems_tell(said, state):
    srv._problems_listed("d", [_volume(*said)])
    assert srv._names_lost.get(("d", "0")) is state
    fields = srv._index_warning("d", "0")
    assert fields.get("names_lost_warning") == (srv.NAMES_LOST_WARNING if state else None)
    assert fields.get("names_lost_unknown") == (srv.NAMES_LOST_UNKNOWN if state is False else None)
    assert "EVIDENCE" not in str(fields)


def test_only_a_whole_list_takes_it_off_and_no_answer_makes_it_less():
    srv._problems_listed("d", [_volume(FAT)])
    srv._problems_listed("d", [_volume(UNREAD)], waiting={"seconds": 3})
    assert srv._names_lost == {("d", "0"): True}
    srv._problems_listed("d", [_volume()])
    assert not srv._names_lost
    srv._problems_listed("d", [_volume(FAT)])
    srv._forget_disk_facts("d")
    assert not srv._names_lost


@pytest.mark.parametrize("said, key", [(FAT, "names_lost_warning"), (UNREAD, "names_lost_unknown")])
async def test_an_analysis_of_no_rows_says_it(monkeypatch, said, key):
    async def looked(*_a):
        srv._problems_listed("d", [_volume(said)])
    monkeypatch.setattr(srv, "_journal_look", looked)
    assert key in await srv._journal_no_rows("d", "0", 0)
    assert await srv._journal_no_rows("d", "0", 1) == {}


@pytest.mark.parametrize("how", ["lost", "whole"])
async def test_a_search_for_a_lost_name_says_it(call, cdexp_env, tmp_path, how):
    if not (CDEXP_SRC / "cdexp" / "unnamed.py").exists():
        pytest.skip("this cdexp does not compare the clusters in use with those that the listing names")
    image = tmp_path / "x.img"
    subprocess.run([str(CDEXP_PYTHON), "-c", MAKE, str(CDEXP_SRC), str(image), how], env=cdexp_env, check=True)
    subprocess.run([str(CDEXP), "add", "nameslost" + how, str(image)], env=cdexp_env, check=True, capture_output=True)
    [volume] = [v["label"] for v in (await call("cdexp_disk_info", disk="nameslost" + how))["volumes"] if v["fs_type"]]
    on = {"disk": "nameslost" + how, "volume": volume}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    for memory in (srv._names_lost, srv._journal_looked):  # as a server started after the index was built
        memory.clear()
    found = await call("cdexp_find", **on, pattern="F61*")
    assert found["matched"] == (how == "whole")
    listed = await call("cdexp_ls", **on, path="/BIG")
    for out in (found, listed):
        assert out.get("names_lost_warning") == (srv.NAMES_LOST_WARNING if how == "lost" else None) and "names_lost_unknown" not in out
