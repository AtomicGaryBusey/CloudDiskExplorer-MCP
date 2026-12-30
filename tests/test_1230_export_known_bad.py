"""An export names the copies that match a known-bad hash set (cdexp 32b1b0c5, export-known-bad): a read of such a file is refused, and an
export copies it with no question, so its answer must say it first."""

from __future__ import annotations

import gzip
import hashlib
import json
import subprocess

import pytest
from conftest import CDEXP, CDEXP_SRC
from test_export import export_root  # noqa: F401

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize("listed", [None, [], "text", [5, None], {"a": 1}])
def test_nothing_is_said_without_names(listed):
    assert srv._known_bad_copies(listed) == {}


def test_a_long_list_is_cut_with_its_count(monkeypatch):
    said = srv._known_bad_copies([f"/{n}/{'x' * 500}: set" for n in range(100)])
    assert said["known_bad_copies_count"] == 100 and said["known_bad_copies_at_least"] is True and 0 < len(said["known_bad_copies"]) < 5
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("secret", "[hidden]"))  # what it hides is tested elsewhere
    said = srv._known_bad_copies(["/a: set", "/b\x1b[2J: secret"])
    assert said["known_bad_copies_count"] == 2 and "known_bad_copies_at_least" not in said and "secret" not in str(said) and "\x1b" not in "".join(said["known_bad_copies"])


def test_one_name_longer_than_the_room_is_cut_and_never_fails():
    long = "/" + "\u4e2d" * 4000
    assert srv._fit_names([long, "/b"], 2000) == [long[:250] + srv.CELL_CUT_MARK]
    assert srv._fit_names(["/a", long], 2000) == ["/a"] and srv._fit_names(["/a", "/b"], 2000) == ["/a", "/b"]
    said = srv._export_summary("done", "", [], [], [], [], [long])
    assert said["nothing_from_count"] == 1 and said["nothing_from"][0].endswith(srv.CELL_CUT_MARK)


@pytest.mark.parametrize("value, warned", [("no", True), ("part", True), ("live", False), ("all", False), ("new", True), (5, True)])
def test_what_was_compared_is_said_in_words(value, warned):
    job = srv._job_out({"id": "1", "status": "done", "known_bad_compared": value}, 1)
    assert ("no sign that the copies are harmless" in job["known_bad_compared_note"]) is warned and job["known_bad_compared"] == value


def test_an_older_cdexp_is_not_spoken_for():
    assert not any(k.startswith("known_bad") for k in srv._job_out({"id": "1", "status": "done"}, 1))


@pytest.fixture
def badones(cdexp_env, tmp_path):
    """A known-bad hash set, forgotten afterwards: the tests share cdexp's settings, and a registered set makes triage offer hashset."""
    (tmp_path / "bad.txt").write_text(hashlib.sha256(b"masked").hexdigest() + "  masked\n")
    subprocess.run([str(CDEXP), "hashsets", "add", "badones", str(tmp_path / "bad.txt"), "--known-bad"], env=cdexp_env, check=True, capture_output=True)
    yield "badones"
    subprocess.run([str(CDEXP), "hashsets", "remove", "badones"], env=cdexp_env, check=True, capture_output=True)


async def test_a_real_export_says_it_first(call, cdexp_env, tmp_path, export_root, badones):  # noqa: F811
    if "export-known-bad" not in (await srv._features() or []):
        pytest.skip("this cdexp does not say it")
    (tmp_path / "x.img").write_bytes(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "hfs-finder.img.gz").read_bytes()))
    subprocess.run([str(CDEXP), "add", "exportbad", str(tmp_path / "x.img")], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk="exportbad"))["volumes"][0]["label"]
    on = {"disk": "exportbad", "volume": volume}
    await call("cdexp_index_volume", **on, wait_seconds=60)
    paths = ["/masked", "/name-000.txt"]
    before = await call("cdexp_export", **on, paths=paths, folder="before", purpose="a test", wait_seconds=30)
    assert "known_bad_copies_count" not in json.dumps(before)
    said = "export-known-bad-compared" in await srv._features()
    assert before["export"].get("known_bad_compared") == ("no" if said else None)
    if said:
        assert before["job"]["known_bad_compared_note"] == srv.KNOWN_BAD_COMPARED["no"]
    await call("cdexp_run_analysis", **on, kind="hashset", options={"sets": [badones]}, wait_seconds=60)
    after = await call("cdexp_export", **on, paths=paths, folder="after", purpose="a test", wait_seconds=30)
    done = after["export"]
    assert done["files"] >= 2 and done["known_bad_copies_count"] == 1 and done["known_bad_copies"][0].startswith("/masked: badones")
    assert after["job"]["known_bad_copies_note"] == srv.KNOWN_BAD_COPIES_NOTE and list(after["job"])[0] == "known_bad_copies_count"
    assert "job.known_bad_copies_note" in done["known_bad_copies_note"] and list(done)[1].startswith("known_bad_copies")  # after its status
    if said:
        assert done["known_bad_compared"] in ("part", "live") and "known_bad_compared_note" in done
    lines = [json.loads(line) for line in (export_root / "after" / "cdexp-mcp-provenance.jsonl").read_text(encoding="utf-8").splitlines()]
    assert lines[-1]["record"] == "end" and lines[-1]["known_bad_copies_count"] == 1 and "known_bad_copies_note" not in lines[-1]
    assert lines[-1].get("known_bad_compared") == done.get("known_bad_compared") and "known_bad_compared_note" not in lines[-1]
    noted = {r["source"]["path"]: "known-bad" in (r["notes"] or "") for r in lines if r["record"] == "file"}
    assert [p for p, bad in noted.items() if bad] == ["/masked"] and "/name-000.txt" in noted
    status = await call("cdexp_job_status", job_id=after["job"]["id"])
    assert status["export"]["known_bad_copies_count"] == 1 if "export" in status else status["known_bad_copies_count"] == 1
    assert '"known_bad":' not in json.dumps([after, status, await call("cdexp_list_jobs")])  # cdexp's own list, up to 100 paths a job
