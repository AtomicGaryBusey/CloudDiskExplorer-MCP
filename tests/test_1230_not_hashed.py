"""hashset counts the files it could not read among those in no set. "No match" was read as an answer for them."""

from __future__ import annotations

import hashlib
import subprocess

import pytest
from conftest import CDEXP
from test_1230_contents_not_known import damaged  # noqa: F401

import clouddiskexplorer_mcp.server as srv

READ = "{} file(s) not read, so not hashed and looked up in no set, though counted among those in no set: /a"
CUT = "{} file(s) not hashed, so in no set: cut short, not the whole file, as their archive ends inside them: /b"
OVER = "{} file(s) not hashed, so in no set: each is over --max-size 100"
SECTORS = "{} file(s) not hashed, so in no set: they lie partly on sectors the image's acquisition could not read: /c"


@pytest.mark.parametrize("notes, said", [
    ([READ.format(7)], {"not_read": 7}), ([CUT.format(2)], {"cut_short": 2}), ([SECTORS.format(3)], {"unread_sectors": 3}),
    ([READ.format(1), None, CUT.format(2), SECTORS.format(3)], {"not_read": 1, "cut_short": 2, "unread_sectors": 3}),
    ([OVER.format(4)], {"over_max_size": 4}), ([READ.format(0)], {}), (["/x: " + READ.format(7)], {}), (["27 file(s), 27 hashed"], {}), ("7 file(s)", {}), (7, {}), (None, {})])
def test_the_counts_come_from_cdexps_own_words(notes, said):
    assert srv._hashset_not_hashed({"notes": notes}) == said and srv._hashset_not_hashed(None) == {}
    assert srv._unread_note("hashset", {"notes": notes}) == ({"not_hashed": said, "not_hashed_note": srv.HASHSET_NOT_HASHED_NOTE} if said else {})
    assert srv._unread_note("check-image", {"notes": notes}) == {}


@pytest.mark.parametrize("fields, notes, said", [
    ({"not_read": 7, "cut_short": 2, "never_read": 3, "over_max_size": 4}, ["in other words"],
     {"not_read": 7, "cut_short": 2, "unread_sectors": 3, "over_max_size": 4}),
    ({"not_read": 0, "cut_short": 0, "never_read": 0, "over_max_size": 0}, [READ.format(7)], {}),  # a field is read before the words
    ({"not_read": True, "never_read": "3", "over_max_size": None, "cut_short": -1}, [READ.format(7), OVER.format(1)], {"not_read": 7, "over_max_size": 1}),
    ({"over_max_size": 5}, [SECTORS.format(2)], {"unread_sectors": 2, "over_max_size": 5})])
def test_cdexps_own_fields_are_read_before_its_words(fields, notes, said):
    """cdexp b8714124 (feature hashset-not-hashed)."""
    assert srv._hashset_not_hashed({**fields, "notes": notes}) == said and srv._hashset_not_hashed({**fields}) == {
        k: v for k, v in said.items() if {"unread_sectors": "never_read"}.get(k, k) in fields and type(fields[{"unread_sectors": "never_read"}.get(k, k)]) is int}


def test_the_note_names_each_reason():
    assert all(f"{key}: " in srv.HASHSET_NOT_HASHED_NOTE for key in srv._HASHSET_NOT_HASHED) and len(srv._HASHSET_NOT_HASHED) == 4


@pytest.fixture
def zeros(cdexp_env, tmp_path):
    """The hashes of files of zeros, as a known-bad set: a read that gave zeros would match it."""
    (tmp_path / "z.txt").write_text("".join(f"{hashlib.sha256(bytes(n)).hexdigest()}  zeros{n}\n" for n in (50000, 60000)))
    subprocess.run([str(CDEXP), "hashsets", "add", "zeros", str(tmp_path / "z.txt"), "--known-bad"], env=cdexp_env, check=True, capture_output=True)
    yield "zeros"
    subprocess.run([str(CDEXP), "hashsets", "remove", "zeros"], env=cdexp_env, check=True, capture_output=True)


async def test_a_real_job_says_it_first_and_flags_it(call, damaged, zeros):  # noqa: F811
    where, paths = damaged
    out = await call("cdexp_run_analysis", kind="hashset", options={"sets": [zeros], "under": "/"}, wait_seconds=60, **where)
    assert list(out).index("not_hashed") < list(out).index("options_read_as")  # a finding leads
    job = out["job"]["id"]
    assert {r["path"] for r in out["job"]["rows_here"]} == {"/lower/hole.bin"}  # a real hole, and none of the refused ones
    count = out["not_hashed"]["not_read"]
    assert count >= len(paths) and out["not_hashed_note"] == srv.HASHSET_NOT_HASHED_NOTE
    for again in (await call("cdexp_job_status", job_id=job), await call("cdexp_job_results", job_id=job)):
        assert again["not_hashed"] == {"not_read": count}
    flagged = await call("cdexp_flagged")
    flags = [f for item in flagged["flagged"] if item["job_id"] == job for f in item.get("flags", [item])]
    assert any({"flag": "files_not_hashed", "not_read": count}.items() <= f.items() for f in flags) and any(f["flag"] == "known_bad" for f in flags)


async def test_files_over_max_size_are_counted_in_a_real_job(call, damaged, zeros):  # noqa: F811
    where, _ = damaged
    out = await call("cdexp_run_analysis", kind="hashset", options={"sets": [zeros], "under": "/lower", "max_size": 1}, wait_seconds=60, **where)
    assert out["not_hashed"]["over_max_size"] >= 1 and "over_max_size" in out["not_hashed_note"]


def test_the_largest_of_two_notes_is_taken():
    """The engineering review of 2027-01-01: a later note's 0 hid an earlier one's 7."""
    for counts in ((7, 0), (0, 7), (3, 7)):
        notes = [f"{n} file(s) not read, so not hashed and looked up in no set, as said" for n in counts]
        assert srv._hashset_not_hashed({"notes": notes}) == {"not_read": 7}
    assert srv._hashset_not_hashed({"not_read": 0, "notes": ["3 file(s) not read, so not hashed and looked up in no set, as said"]}) == {}  # cdexp's own field is the one believed
