"""An index job whose folders are damaged on the volume says what cdexp found in them, not only their paths."""

from __future__ import annotations

import gzip
import struct
import subprocess
from urllib.parse import quote

import pytest
from conftest import CDEXP, CDEXP_SRC

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp.client import CdexpApiError

JOB = {"id": "1-4", "kind": "index", "status": "done", "disk": "pc", "volume": "1", "finished": 5.0, "incomplete": True,
       "unreadable_dirs": 1, "unreadable_paths": ["/a"], "unanswered_dirs": 0, "partial_dirs": 1}


def _notes(monkeypatch, notes, unread="1"):
    asked = []

    async def get(*segments, params=None):
        assert segments == ("disks", "pc", "volumes", "1", "ls") and params["limit"] == 1
        asked.append(params["path"])
        note = notes.get(params["path"])
        if note is None:
            raise CdexpApiError(404, "not_found", "no such path")
        return [], {"X-Cdexp-Note": quote(note), srv.UNREAD_HEADER: unread}

    async def declared(_feature):
        return True

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_declared", declared)
    return asked


async def _why(**more):
    job = {**JOB, **more}
    return await srv._unread_why({**job, **srv._index_seen(job)})


async def test_cdexps_note_is_given_for_the_first_folders(monkeypatch):
    asked = _notes(monkeypatch, {"/a": "it reads as zeros", "/c": "z" * 601, "/d": "not asked"})
    out = await _why(unreadable_dirs=4, partial_dirs=2, unreadable_paths=["/a", "/gone", "/c", "/d"])
    assert asked == ["/a", "/gone", "/c"]  # one that cannot be listed costs only its own note
    assert out == {"unreadable_why": [{"path": "/a", "note": "it reads as zeros"}, {"path": "/c", "note": "z" * 600 + "..."}],
                   "unreadable_why_note": srv.UNREAD_WHY_NOTE}


async def test_the_note_is_made_visible_and_scrubbed(monkeypatch):
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("sig=SECRET", "sig=..."))
    _notes(monkeypatch, {"/a": "ends at sig=SECRET \x1b[2J" + "z" * 600})
    (one,) = (await _why())["unreadable_why"]
    assert one["note"].startswith("ends at sig=... \\x1b[2Jzz") and len(one["note"]) == 603


@pytest.mark.parametrize("more", [{"unanswered_dirs": 1}, {"unanswered_dirs": None}, {"status": "running"}, {"incomplete": False}])
async def test_not_asked_where_a_rebuild_can_read_them_or_none_is_missing(monkeypatch, more):
    asked = _notes(monkeypatch, {"/a": "x"})
    assert await _why(**more) == await srv._unread_why(None) == {} and asked == []


async def test_a_note_on_a_folder_that_was_read_is_not_a_reason(monkeypatch):
    asked = _notes(monkeypatch, {"/a": "2 deleted names"}, unread="0")
    assert await _why() == {} and asked == ["/a"]


GIVEN = {"/a": "in part: it reads as zeros", "/b": "the source did not answer"}


async def _out(why, **more):
    """The job as cdexp_job_status has it, and what it says of why."""
    job = srv._job_out({**JOB, "id": 4, "unreadable_why": why, **more}, 1)
    return job, await srv._unread_why(job)


async def test_reasons_given_with_the_job_need_no_listing(monkeypatch):
    asked = _notes(monkeypatch, {"/a": "x"})
    job, out = await _out(GIVEN, unanswered_dirs=1)  # also of those that the source did not answer for
    assert out == {"unreadable_why": [{"path": p, "note": n} for p, n in GIVEN.items()], "unreadable_why_note": srv.UNREAD_WHY_NOTE}
    assert asked == [] and "unreadable_why" not in job  # the job itself, in a list of jobs too, does not hold cdexp's text


async def test_reasons_given_are_made_visible_scrubbed_and_cut(monkeypatch):
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("sig=SECRET", "sig=..."))
    _, out = await _out({"/\x1b sig=SECRET" + "p" * 2000: "sig=SECRET \x1b" + "z" * 600, "/odd": 3, **{f"/{n}": "x" for n in range(20)}})
    first = out["unreadable_why"][0]
    assert first["path"].startswith("/\\x1b sig=...pp") and len(first["path"]) == srv.UNREADABLE_PATH_CHARS
    assert first["note"].startswith("sig=... \\x1bzz") and len(first["note"]) == 603
    assert [w["path"] for w in out["unreadable_why"][1:]] == [f"/{n}" for n in range(7)]


@pytest.mark.parametrize("why", [{}, None, ["/a"], "x"])
async def test_no_reasons_given_are_looked_up(monkeypatch, why):
    asked = _notes(monkeypatch, {"/a": "it reads as zeros"})
    job, out = await _out(why)
    assert asked == ["/a"] and out["unreadable_why"] == [{"path": "/a", "note": "it reads as zeros"}] and "unreadable_why" not in job


async def test_an_index_that_has_no_gaps_gives_none(monkeypatch):
    _notes(monkeypatch, {})
    assert (await _out(GIVEN, incomplete=False))[1] == {}


@pytest.mark.parametrize("why, unanswered, looked_up", [(GIVEN, 1, []), (None, 0, ["/a"]), (None, 1, [])])
async def test_an_index_built_before_says_it_again(monkeypatch, why, unanswered, looked_up):
    asked = _notes(monkeypatch, {"/a": GIVEN["/a"]})
    assert await srv._known_unread_why("pc", "1") == {}  # none seen built with gaps
    srv._job_out({**JOB, "id": 4, "unreadable_why": why, "unanswered_dirs": unanswered}, 1)
    out = await srv._known_unread_why("pc", "1")
    assert asked == looked_up and [w["path"] for w in out.get("unreadable_why", [])] == (list(why) if why else looked_up)


@pytest.mark.parametrize("followed", [False, True])
async def test_a_wiped_root_is_said_where_the_index_is_built(call, cdexp_env, tmp_path, followed):
    image = bytearray(gzip.decompress((CDEXP_SRC / "tests" / "fixtures" / "floppy-1440.img.gz").read_bytes()))
    size, _, reserved, fats, entries, _, _, per_fat = struct.unpack_from("<HBHBHHBH", image, 11)
    root = (reserved + fats * per_fat) * size
    image[root:root + entries * 32] = bytes(entries * 32)
    path, disk = tmp_path / "wiped.img", f"wipedroot{followed:d}"
    path.write_bytes(image)
    subprocess.run([str(CDEXP), "add", disk, str(path)], env=cdexp_env, check=True, capture_output=True)
    volume = (await call("cdexp_disk_info", disk=disk))["volumes"][0]["label"]
    out = await call("cdexp_index_volume", disk=disk, volume=volume, wait_seconds=60)
    if followed:
        out = await call("cdexp_job_status", job_id=out["job"]["id"])
    (why,) = out["unreadable_why"]
    assert "unreadable_why" not in out.get("job", {})
    again = await call("cdexp_index_volume", disk=disk, volume=volume)
    assert again["reused"] is True and again["unreadable_why"] == out["unreadable_why"]
    assert why["path"] == "/" and "it reads as zeros" in why["note"] and "overwritten or wiped" in why["note"]
