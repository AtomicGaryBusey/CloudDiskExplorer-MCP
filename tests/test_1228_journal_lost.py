"""cdexp 6503d784: a journal that a job lists, lying partly on sectors the image's acquisition could not read, leads the job's status, its
results and cdexp_flagged. Those sectors read as zeros, so as no record: the job's 0 rows read as "nothing happened"."""

from __future__ import annotations

import gzip
import lzma
import mmap
import shutil
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_1228_second_copy import _e01

import clouddiskexplorer_mcp.server as srv

SOME = (" was not read whole: of it, up to 512 of the bytes read for it lie on sectors the acquisition could not read, disk bytes 0-511. "
        "What it recorded there is missing here, and nothing else says so")
NOT_KNOWN = ": not known without reading it: the image has sectors its acquisition could not read, and whether this is read from them is not known"
KINDS = {"journal": "the change journal", "logfile": "$LogFile", "ext-journal": "the journal", "ext-deleted": "the journal", "xfs-log": "the log",
         "check-times": "the change journal", "recycle-bin": "$LogFile", "burns": "the change journal"}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("notes, lost", [([SOME], "some"), ([NOT_KNOWN], "not known"), ([NOT_KNOWN, SOME], "some")])
async def test_it_leads_a_job_of_no_rows_and_is_flagged(call, monkeypatch, kind, notes, lost):
    from test_r1104 import _generation, _job
    from test_round25 import _done
    summary = {"notes": ["another", *(KINDS[kind] + n for n in notes)]}
    _job(monkeypatch, [], kind, [], summary=summary)
    _generation(monkeypatch)
    out = await srv._finished(_done(kind))
    assert out["journal_lost"] == lost and list(out).index("journal_lost") < list(out).index("id")
    assert out["journal_lost_note"] == srv.JOURNAL_LOST_NOTE == srv.FLAG_NOTES["journal_lost"]
    assert {"flag": "journal_lost", "lost": lost} in srv._flags_of(out, summary)
    assert {"journal_lost", "journal_lost_note"} <= set(srv.ROW_COUNTS_TOP)
    page = await call("cdexp_job_results", job_id="1-1")
    assert page["journal_lost"] == lost and page["journal_lost_note"] == srv.JOURNAL_LOST_NOTE


@pytest.mark.parametrize("name", ["the change journal of 0@vss1", "the $LogFile of 0@vss1", "the change journal of my disk:1"])
def test_another_copys_journal_counts_too(name):
    """check-times with history or also (cdexp 1b7eac5b)."""
    assert srv._journal_lost("check-times", {"notes": [name + SOME]})["journal_lost"] == "some"
    assert srv._journal_lost("check-times", {"notes": [name + " was read whole"]}) == {}
    assert "can be an ordinary change whose record was lost" in srv.JOURNAL_LOST_NOTE


def test_the_help_says_when_a_finding_is_firm():
    said = srv.ANALYSIS_HELP["check-times"]
    assert "inconsistent is the firm finding, note is not" in said and "reaches back to the file's creation" in said
    assert "before 26538a45 can call a logfile finding inconsistent without that" in said


@pytest.mark.parametrize("kind, summary", [
    ("timeline", {"notes": ["the journal" + SOME]}), ("journal", None), ("journal", {}), ("journal", {"notes": "the journal" + SOME}),
    ("journal", {"notes": [None, "a file named the journal" + SOME, "the journal was read whole"]})])
def test_nothing_is_said_of_a_journal_read_whole_or_of_another_kind(kind, summary):
    assert srv._journal_lost(kind, summary) == {}
    assert all(f["flag"] != "journal_lost" for f in srv._summary_flags(kind, summary))


@pytest.mark.parametrize("name, kind, all_lost", [("xfs-cut", "xfs-log", True), ("xfs-cut", "xfs-log", False), ("ext4-cut", "ext-journal", True)])
async def test_it_is_said_of_a_real_journal(call, cdexp_env, tmp_path, name, kind, all_lost):
    if not (CDEXP_SRC / "tests" / "test_journals_listed_never_read.py").is_file():
        pytest.skip("this cdexp says nothing of it")
    raw = lzma.decompress((CDEXP_SRC / "tests" / "fixtures" / f"kernel-{name}.img.xz").read_bytes())
    raw += bytes(-len(raw) % 32768)
    lost = range(0, len(raw), 512) if all_lost else [len(raw) - 512]
    (tmp_path / "x.E01").write_bytes(_e01(raw, list(lost)))
    disk = f"lost-{name}-{all_lost}".lower()
    subprocess.run([str(CDEXP), "add", disk, str(tmp_path / "x.E01")], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    out = await call("cdexp_run_analysis", disk=disk, volume="0", kind=kind, wait_seconds=60)
    job = out["job"]["id"]
    assert out["job"]["status"] == "done"
    page = await call("cdexp_job_results", job_id=job)
    assert page.get("journal_lost") == ("some" if all_lost else None)
    flagged = (await call("cdexp_flagged"))["flagged"]
    assert any(f["flag"] == "journal_lost" and f["job_id"] == job for f in flagged) is all_lost


async def test_it_is_said_of_the_journals_of_a_real_ntfs_volume(call, cdexp_env, tmp_path):
    if not (CDEXP_SRC / "tests" / "test_journals_listed_never_read.py").is_file():
        pytest.skip("this cdexp says nothing of it")
    tests = CDEXP_SRC / "tests" / "test_journals_listed_never_read.py"
    packed = next((CDEXP_SRC / "tests" / "fixtures").glob("history.*.?z"))
    unpacked = tmp_path / "unpacked"  # 800 MiB: on the disk, mapped, and never whole in memory
    with (lzma if packed.suffix == ".xz" else gzip).open(packed) as source, unpacked.open("wb") as target:
        shutil.copyfileobj(source, target, 1 << 20)
        target.write(bytes(-target.tell() % 32768))
    with unpacked.open("rb") as held, mmap.mmap(held.fileno(), 0, access=mmap.ACCESS_READ) as raw:
        images = {name: _e01(raw, list(lost)) for name, lost in (("all", range(0, len(raw), 512)), ("last", [len(raw) - 512]))}
    unpacked.unlink()
    for name, image in images.items():
        (tmp_path / f"{name}.E01").write_bytes(image)
        disk = f"lost-ntfs-{name}"
        subprocess.run([str(CDEXP), "add", disk, str(tmp_path / f"{name}.E01")], env=cdexp_env, check=True, capture_output=True)
        volume = next(v["label"] for v in (await call("cdexp_disk_info", disk=disk))["volumes"] if v["fs_type"] == "ntfs")
        await call("cdexp_index_volume", disk=disk, volume=volume, wait_seconds=60)
        for kind in ("journal", "logfile", *(("check-times",) if "test_check_times_says_it" in tests.read_text(encoding="utf-8") else ()),
                     *(("burns",) if "def test_burns_does" in tests.read_text(encoding="utf-8") else ())):
            out = await call("cdexp_run_analysis", disk=disk, volume=volume, kind=kind, wait_seconds=60)
            assert out["job"]["status"] == "done", kind
            page = await call("cdexp_job_results", job_id=out["job"]["id"])
            assert kind != "burns" or (page["total"] == 0 and page.get("no_rows") == ("not read" if name == "all" else None))
            assert page.get("journal_lost") == ("some" if name == "all" else None), kind
            assert any(n.startswith(KINDS[kind] + " was not read whole: ") for n in page["summary"]["notes"]) is (name == "all"), kind
