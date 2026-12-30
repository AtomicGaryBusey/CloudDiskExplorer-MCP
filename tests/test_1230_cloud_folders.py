"""APFS folders whose files are in iCloud or another cloud service (cdexp a6e7adb2, apfs-cloud-folders): cdexp counts them among the folders
not wholly read, and the words here for those speak of damage, or of a rebuild. Neither is right of these."""

from __future__ import annotations

import subprocess
from urllib.parse import quote

import pytest
from conftest import CDEXP, CDEXP_PYTHON, CDEXP_SRC, ToolFailed

import clouddiskexplorer_mcp.server as srv

END = "; indexing again would not bring them back: they are "
DAMAGED, AWAY, EITHER = (END + w for w in ("damaged or overwritten on the disk", "not on this disk", "damaged or overwritten on the disk, or not on it"))
ENDS = [(DAMAGED, srv._DAMAGED_END), (AWAY, srv._AWAY_END), (EITHER, srv._EITHER_END)]
JOB = {"id": "1-9", "kind": "index", "status": "done", "disk": "cloudjob", "volume": "1", "finished": 5.0, "incomplete": True, "unreadable_dirs": 3,
       "unreadable_paths": ["/a"], "unanswered_dirs": 0}
MARK = """
import lzma, struct, sys, tarfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from cdexp import cli, index
from cdexp.disk import volumes
folder = Path(sys.argv[2])
with lzma.open(Path(sys.argv[1]) / "tests" / "fixtures" / "apfs-times.tar.xz") as src, tarfile.open(fileobj=src) as tar:
    tar.extractall(folder, filter="data")
image = folder / "apfs-times.dmg"
disk = cli.open_any(str(image))
volume = next(v for v in volumes(disk) if "'TimeFix'" in v.description)
built = index.build_index(volume, disk, folder / "first.db", log=lambda *_: None)
data = bytearray(image.read_bytes())
for path in ("/sub1", "/sub2"):
    row = built.lookup(path)
    times = struct.pack("<4Q", *(int(row[k]) for k in ("btime", "mtime", "ctime", "atime")))
    at = data.find(times)
    assert at >= 0
    while at >= 0:
        struct.pack_into("<I", data, at + 52, struct.unpack_from("<I", data, at + 52)[0] | 0x40000000)
        at = data.find(times, at + 1)
(folder / "cloud.dmg").write_bytes(data)
print(volume.label)
"""


@pytest.mark.parametrize("said, end", ENDS)
def test_each_of_cdexps_endings_has_its_own_words(said, end):
    for given in ("x" + said, quote("x" + said), f"no such file (x{said})"):
        assert srv._all_damaged(given) and srv._no_rebuild(srv.FIND_NOT_READ_NOTE, given).endswith(end)
    assert "ebuild" not in end and "Report" in end
    assert not srv._all_damaged(said + " and more") and srv._ended("x" + srv._DAMAGED_END, said + " and more") == "x" + srv._DAMAGED_END


@pytest.mark.parametrize("more, note, beside, warning", [
    ({"partial_dirs": 3, "not_here_dirs": 3}, srv.INDEX_AWAY_NOTE, set(), srv.INDEX_AWAY_WARNING),
    ({"partial_dirs": 1, "not_here_dirs": 1}, srv.INDEX_DAMAGED_NOTE, {"not_here_dirs_note"}, srv.INDEX_DAMAGED_WARNING),
    ({"partial_dirs": 2, "not_here_dirs": 1}, srv.INDEX_DAMAGED_NOTE, {"not_here_dirs_note", "partial_dirs_note"}, srv.INDEX_DAMAGED_WARNING),
    ({"partial_dirs": 1, "not_here_dirs": 1, "unanswered_dirs": 1}, srv.INDEX_INCOMPLETE_NOTE, {"not_here_dirs_note"}, srv.INDEX_WARNING),
    ({"partial_dirs": 3, "not_here_dirs": 0}, srv.INDEX_PART_NOTE, {"partial_dirs_note"}, srv.INDEX_PART_WARNING),
    ({"partial_dirs": 3, "not_here_dirs": True}, srv.INDEX_PART_NOTE, {"partial_dirs_note"}, srv.INDEX_PART_WARNING)])
def test_an_index_job_says_which_are_not_damaged(monkeypatch, more, note, beside, warning):
    monkeypatch.setattr(srv, "_incomplete", {})
    monkeypatch.setattr(srv, "_index_newest", {})
    told = {"partial_dirs_note", "not_here_dirs_note"}
    said = srv._index_seen({**JOB, **more})
    assert said["incomplete_note"] == note and told & set(said) == beside
    warned = srv._index_gaps_warning("cloudjob", "1")
    assert warned["index_warning"] == warning and told & set(warned) == beside
    assert warned.get("not_here_dirs", 0) == (more["not_here_dirs"] if more["not_here_dirs"] is not True else 0)


@pytest.mark.parametrize("said, end", ENDS)
async def test_a_diff_and_a_missing_path_say_it(monkeypatch, said, end):
    notes = ["warning: 2 directories could not be read, or not whole, of A" + said]
    assert srv._diff_unread("diff", {"not_compared": 2, "notes": notes})["not_compared_note"].endswith(end)
    missing = srv.CdexpApiError(404, "not_found", f"not found: /x (/x was read in part ...{said})", {"unread": True})
    assert srv._describe(missing).endswith(end)

    async def get(*_a, **_k):
        raise missing

    monkeypatch.setattr(srv.client, "get", get)
    assert (await srv._empty_under("d", "0", "/x"))["under_note"].endswith(end)


@pytest.mark.parametrize("said, end", ENDS)
async def test_a_system_not_found_says_it(monkeypatch, said, end):
    async def get(*_a, **_k):
        raise srv.CdexpApiError(404, "not_found", f"not found: /x (/x was read in part ...{said})", {"unread": True})

    async def answer(value):
        return value

    monkeypatch.setattr(srv, "_etc_doubt", lambda *_: answer({}))
    monkeypatch.setattr(srv, "_journal_look", lambda *_: answer(None))
    monkeypatch.setattr(srv, "_fs_type", lambda *_: answer("ntfs"))
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setitem(srv._incomplete, ("cloudsys", "1"), {"index_job": "1-1", "unreadable_dirs": 1, "paths": []})
    route = next(iter(srv.WINDOWS_HIVES))
    assert (await srv._unread_doubt("cloudsys", "1", route, []))["not_read_note"].endswith(end)


@pytest.fixture
async def cloud(call, cdexp_env, tmp_path):
    if srv.CLOUD_FOLDERS_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp lists them as empty")
    subprocess.run([str(CDEXP_PYTHON), "-c", MARK, str(CDEXP_SRC), str(tmp_path)], env=cdexp_env, check=True, capture_output=True)
    subprocess.run([str(CDEXP), "add", "cloudfolders", str(tmp_path / "cloud.dmg")], env=cdexp_env, check=True, capture_output=True)
    volume = next(v["label"] for v in (await call("cdexp_disk_info", disk="cloudfolders"))["volumes"] if "'TimeFix'" in v["description"])
    return {"disk": "cloudfolders", "volume": volume}


async def test_on_a_real_volume_nothing_speaks_of_damage_or_a_rebuild(call, cloud, monkeypatch):
    async def asked(*_a):
        raise AssertionError("cdexp's note has said it: the folder's entry is not read again")

    monkeypatch.setattr(srv, "_dataless_folder", asked)
    job = (await call("cdexp_index_volume", **cloud, wait_seconds=60))["job"]
    assert job["unreadable_dirs"] == job["not_here_dirs"] == 2 and job["incomplete_note"] == srv.INDEX_AWAY_NOTE and "partial_dirs_note" not in job
    for path, count in (("/sub1", 0), ("/sub2", 1)):
        out = await call("cdexp_ls", path=path, **cloud)
        assert len(out["entries"]) == count and out["not_read"] is True and "not_read_note" not in out
        assert out["dataless"] is True and out["dataless_note"] == srv.DATALESS_FOLDER_NOTE and out["index_warning"] == srv.INDEX_AWAY_WARNING
    monkeypatch.undo()
    other = await call("cdexp_ls", path="/tarx", **cloud)
    assert "dataless" not in other and "not_read" not in other
    none = await call("cdexp_find", pattern="nothing-named-so*", **cloud)
    assert none["not_read"] is True and none["not_read_note"].endswith(srv._AWAY_END)
    with pytest.raises(ToolFailed) as missing:
        await call("cdexp_stat", path="/sub1/a.txt", **cloud)
    assert srv._AWAY_END in str(missing.value)
    assert "macOS marks it dataless" in (await call("cdexp_stat", path="/sub1", **cloud))["entry"]["entry_note"]
    triage = await call("cdexp_triage", **cloud)
    assert triage["not_read_note"].endswith(srv._AWAY_END)
    searched = await call("cdexp_search_files", pattern="zzz", under="/sub1", **cloud)
    assert searched["not_read"] is True and searched["not_read_note"].endswith(srv._AWAY_END)
