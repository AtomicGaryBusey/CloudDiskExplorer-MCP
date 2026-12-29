"""cdexp d94194c1 (index-never-read): a volume whose list of files was made from sectors that the image's acquisition could not read
can lack files, and says so first wherever its files are listed; an index made before cdexp looked is not known to be whole."""

from __future__ import annotations

import struct
import subprocess
import zlib

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_1223_counts import _listed

import clouddiskexplorer_mcp.server as srv

FEATURE = "index-never-read"
KEY = ("d", "0")
SAID = srv._LIST_UNREAD_SAID + "up to 512 of the bytes read for it lie on sectors the acquisition could not read: disk bytes 0-511"


def _volume(label="0", problems=(), **more):
    return {"label": label, "fs_type": "ntfs", "indexed": True, "problems": list(problems), "problem_count": len(problems), **more}


@pytest.mark.parametrize("said, state", [
    ({"never_read_bytes": 512}, True), ({"never_read_bytes": None}, False), ({"never_read_bytes": 0}, None), ({}, None),
    ({"never_read_bytes": True}, None), ({"never_read_bytes": "x"}, None)])
@pytest.mark.parametrize("label", ["0", "0" + srv.REPLAYED_SUFFIX])  # a replayed view's index has its own
def test_the_volume_list_tells(said, state, label):
    srv._problems_listed("d", [_volume(label, **said)])
    assert srv._list_unread.get(("d", label)) is state
    fields = srv._index_warning("d", label)
    assert fields.get("list_unread_warning") == (srv.LIST_UNREAD_WARNING if state else None)
    assert fields.get("list_unread_unknown") == (srv.LIST_UNREAD_UNKNOWN if state is False else None)


def test_only_a_whole_list_takes_it_off_and_no_answer_makes_it_less():
    srv._problems_listed("d", [_volume(never_read_bytes=512)])
    srv._problems_listed("d", [_volume(never_read_bytes=None)], waiting={"seconds": 3})
    srv._problems_listed("d", None)
    assert srv._list_unread == {KEY: True}
    srv._problems_listed("e", [_volume(never_read_bytes=None)])
    srv._problems_listed("d", [_volume(never_read_bytes=0)])
    assert srv._list_unread == {("e", "0"): False}
    srv._forget_disk_facts("e")
    assert not srv._list_unread


async def test_flagged_names_it_first_and_counts_it_once(call, monkeypatch):
    _listed(monkeypatch, [])
    srv._problems_listed("d", [_volume("1", never_read_bytes=None), _volume(problems=[SAID, "EVIDENCE"], never_read_bytes=512)])
    out = await call("cdexp_flagged")
    assert out["flagged"] == [{"flag": "list_unread", "disk": "d", "volume": "0"}, {"flag": "list_unread_unknown", "disk": "d", "volume": "1"},
                              {"flag": "volume_problems", "disk": "d", "volume": "0", "count": 1}]
    assert srv.LIST_UNREAD_WARNING in out["notes"]["list_unread"] and srv.LIST_UNREAD_UNKNOWN in out["notes"]["list_unread_unknown"]
    assert "EVIDENCE" not in str(out)


def test_a_cdexp_that_says_it_in_words_alone_keeps_it_among_the_problems():
    """d5c532e6 to before d94194c1: the sentence without the field."""
    srv._problems_listed("d", [_volume(problems=[SAID])])
    assert srv._volume_problems == {KEY: 1} and not srv._list_unread


def test_its_words_are_not_cut_off_by_other_problems():
    journal = "the journal needs recovery: x"
    volume = _volume(problems=[*(f"odd {n}" for n in range(9)), SAID, journal])
    assert srv._cut_problems([volume]) and volume["problems"][:3] == [journal, SAID, "odd 0"]


def test_an_image_files_name_in_its_words_is_hidden_in_a_blind_examination(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_scrubber", lambda _secrets: (None, {}))
    volume = _volume(problems=[srv._LIST_UNREAD_SAID + "up to 9 of the bytes read for it lie on sectors the acquisition could not read, so are not "
                               "the evidence's: bytes 512-520 of base disk.vmdk. Files can be missing from it"])
    srv._cut_problems([volume])
    assert "base disk" not in volume["problems"][0] and srv.PARTS_HIDDEN in volume["problems"][0]


@pytest.mark.parametrize("state, key", [(True, "list_unread_warning"), (False, "list_unread_unknown")])
async def test_a_job_of_no_rows_says_it(monkeypatch, state, key):
    monkeypatch.setattr(srv, "_journal_looked", {KEY})
    monkeypatch.setattr(srv, "_list_unread", {KEY: state})
    assert key in await srv._journal_no_rows(*KEY, 0) and await srv._journal_no_rows(*KEY, 1) == {}


def _summed(body: bytes) -> bytes:
    return body + struct.pack("<I", zlib.adler32(body))


def _with_unread(raw: bytes, first: int, count: int) -> bytes:
    """The E01 with an error2 section, before its last one, that lists `count` sectors from `first` as not read."""
    def head(kind: bytes, after: int, size: int) -> bytes:
        return _summed((kind.ljust(16, b"\0") + struct.pack("<QQ", after, size)).ljust(72, b"\0"))

    body = _summed(struct.pack("<I", 1) + bytes(512)) + _summed(struct.pack("<II", first, count))
    at, size = len(raw) - 76, 76 + len(body)
    assert raw[at:at + 5] == b"done\0"
    return raw[:at] + head(b"error2", at + size, size) + body + head(b"done", at + size, 76)


@pytest.fixture
async def image(cdexp_env, tmp_path, request):
    """A real FAT12 image as an E01 whose record says that some sectors were not read."""
    if FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp does not say what an index was made from")
    raw = (CDEXP_SRC / "tests" / "fixtures" / "ewf" / "encase6-best.E01").read_bytes()
    first, count = request.param
    (tmp_path / "x.E01").write_bytes(_with_unread(raw, first, count))
    name = f"unread{first}"
    subprocess.run([str(CDEXP), "add", name, str(tmp_path / "x.E01")], env=cdexp_env, check=True, capture_output=True)
    return {"disk": name, "volume": "0"}


def _as_another_session(monkeypatch):
    for memory, empty in (("_list_unread", {}), ("_volume_problems", {}), ("_journal_looked", set())):
        monkeypatch.setattr(srv, memory, empty)


@pytest.mark.parametrize("image, lost", [((1, 40), True), ((2879, 1), False)], indirect=["image"])  # FATs and root folder; the last sector
async def test_a_real_image_says_it_wherever_its_files_are_listed(call, monkeypatch, image, lost):
    disk = {"disk": image["disk"]}
    assert (await call("cdexp_index_volume", **image, wait_seconds=60))["job"]["status"] == "done"
    for tool, given in [("cdexp_index_volume", image), ("cdexp_disk_info", disk), ("cdexp_volume_info", image), ("cdexp_triage", image),
                        ("cdexp_ls", image), ("cdexp_find", {**image, "pattern": "no-such-name"}),
                        ("cdexp_search_files", {**image, "pattern": "no-such-text", "name": "*"})]:
        _as_another_session(monkeypatch)
        out = await call(tool, **given)
        assert out.get("list_unread_warning") == (srv.LIST_UNREAD_WARNING if lost else None) and "list_unread_unknown" not in out, tool
        if tool == "cdexp_disk_info":
            assert out.get("list_unread_volumes") == (["0"] if lost else None)
            assert out["volumes"][0].get("problems", [""])[0].startswith(srv._LIST_UNREAD_SAID) is lost
    flags = [f for f in (await call("cdexp_flagged"))["flagged"] if f.get("disk") == image["disk"]]
    assert flags == ([{"flag": "list_unread", **image}] if lost else [])


@pytest.mark.parametrize("image", [(1, 40)], indirect=True)
async def test_an_index_built_again_is_asked_about_again(call, monkeypatch, image):
    """The build of a call that did not wait: no tool saw its volume after it ended, and an earlier look said otherwise."""
    await call("cdexp_index_volume", **image, wait_seconds=60)
    key = (image["disk"], image["volume"])
    monkeypatch.setattr(srv, "_list_unread", {key: False})  # as an index of before
    assert key in srv._journal_looked
    out = await call("cdexp_ls", **image)
    assert "list_unread_unknown" in out  # looked at already: not asked again
    job = (await call("cdexp_index_volume", **image, rebuild=True))["job"]
    await call("cdexp_job_status", job_id=job["id"], wait_seconds=60)
    out = await call("cdexp_ls", **image)
    assert out["list_unread_warning"] == srv.LIST_UNREAD_WARNING and "list_unread_unknown" not in out


@pytest.mark.parametrize("image", [(1, 40)], indirect=True)
async def test_disk_info_names_the_volumes_whose_index_does_not_say(call, monkeypatch, image):
    real = srv.client.get

    async def older(*segments, **more):
        data, headers = await real(*segments, **more)
        if segments == ("disks", image["disk"]):
            data["volumes"][0]["never_read_bytes"] = None  # as cdexp says of an index made before
        return data, headers

    await call("cdexp_index_volume", **image, wait_seconds=60)
    _as_another_session(monkeypatch)
    monkeypatch.setattr(srv.client, "get", older)
    out = await call("cdexp_disk_info", disk=image["disk"])
    assert out["list_unread_unknown"] == srv.LIST_UNREAD_UNKNOWN and out["list_unread_unknown_volumes"] == ["0"]
    assert "list_unread_warning" not in out


def test_the_readme_names_the_feature():
    from pathlib import Path
    text = (Path(__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    assert FEATURE in text and "list_unread_unknown" in text
