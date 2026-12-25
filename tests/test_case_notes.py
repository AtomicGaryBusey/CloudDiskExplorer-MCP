"""The examiner's case record (cdexp cf346834, feature case-notes; owner decision, 2026-12-03): agents read the open case's
notes and bookmarks by default, and write them (cdexp_case_note, cdexp_bookmark) only where the examiner set
CDEXP_MCP_CASE_WRITE=1. Every line written here is marked as an agent's; a blind examination is not shown the record."""

from __future__ import annotations

import json
import subprocess

import pytest
from conftest import CDEXP

from clouddiskexplorer_mcp import server as srv


@pytest.fixture
def features(monkeypatch):
    async def features_():
        return [srv.CASE_NOTES_FEATURE, srv.SLACK_NAMESAKE_FEATURE]

    monkeypatch.setattr(srv, "_features", features_)


def _routes(monkeypatch, notes=None, answer=None):
    posted, got = [], []

    async def get(*segments, params=None, **_kw):
        got.append(segments)
        if segments == ("case", "notes"):
            if isinstance(notes, Exception):
                raise notes
            return notes, {}
        raise AssertionError(segments)

    async def post(*segments, body=None, **_kw):
        posted.append((segments, body))
        if isinstance(answer, Exception):
            raise answer
        return answer if answer is not None else {"seq": 7, "event": "note", "examiner": "ex", "host": "h",
                                                  "prev": "0" * 64, "case": "Smith", "text": (body or {}).get("text")}

    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv.client, "post", post)
    return posted, got


LINES = [{"seq": 3, "prev": "a" * 64, "event": "note", "case": "Smith v Jones", "authority": "warrant 7",
          "examiner": "alex", "host": "lab-1", "pid": 4, "build": "x", "at": "2026-12-03T12:00:00Z", "text": "seen"},
         {"seq": 5, "prev": "b" * 64, "event": "bookmark", "case": "Smith v Jones", "examiner": "alex",
          "at": "2026-12-03T12:01:00Z", "item": {"disk": "floppy", "path": "/A.TXT", "size": 3},
          "text": srv.CASE_AGENT_MARK + "relied on"}]


async def test_reading_is_on_by_default_and_hides_the_chain_and_the_machine(call, monkeypatch, features):
    monkeypatch.delenv(srv.CASE_WRITE_ENV, raising=False)
    _routes(monkeypatch, notes=LINES)
    out = await call("cdexp_case_notes")
    assert out["total"] == 2 and "next_offset" not in out and out["lines_note"] == srv.CASE_NOTES_NOTE
    assert [line["seq"] for line in out["lines"]] == [3, 5]
    for line in out["lines"]:
        assert not set(line) & srv.CASE_LINE_HIDDEN
    assert out["lines"][1]["item"] == LINES[1]["item"] and out["lines"][0]["text"] == "seen"


async def test_reading_pages_by_offset(call, monkeypatch, features):
    _routes(monkeypatch, notes=[{"seq": n, "event": "note", "text": "x"} for n in range(5)])
    out = await call("cdexp_case_notes", offset=1, limit=2)
    assert [line["seq"] for line in out["lines"]] == [1, 2] and out["next_offset"] == 3 and out["total"] == 5


async def test_reading_is_refused_in_a_blind_examination(call, monkeypatch, features):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {})  # read already: these routes have no list of disks
    _, got = _routes(monkeypatch, notes=LINES)
    with pytest.raises(Exception, match="blind examination"):
        await call("cdexp_case_notes")
    assert ("case", "notes") not in got  # (the error's scrub may list the disks; the record is never read)


async def test_reading_needs_the_feature(call, monkeypatch):
    async def none():
        return []

    monkeypatch.setattr(srv, "_features", none)
    _, got = _routes(monkeypatch, notes=LINES)
    with pytest.raises(Exception, match="case-notes"):
        await call("cdexp_case_notes")
    assert got == []


@pytest.mark.parametrize("env", [None, "", "0", "false", "no", "off", "true", "yes"])  # only "1" turns it on
async def test_writing_is_off_unless_the_examiner_turned_it_on(call, monkeypatch, features, env):
    if env is None:
        monkeypatch.delenv(srv.CASE_WRITE_ENV, raising=False)
    else:
        monkeypatch.setenv(srv.CASE_WRITE_ENV, env)
    posted, _ = _routes(monkeypatch)
    with pytest.raises(Exception, match=srv.CASE_WRITE_ENV):
        await call("cdexp_case_note", text="found it")
    with pytest.raises(Exception, match=srv.CASE_WRITE_ENV):
        await call("cdexp_bookmark", disk="floppy", volume="0", path="/A.TXT")
    assert posted == []


async def test_a_note_is_marked_as_an_agents(call, monkeypatch, features):
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    posted, _ = _routes(monkeypatch)
    out = await call("cdexp_case_note", text="the burn's staging files")
    assert posted == [(("case", "note"), {"text": srv.CASE_AGENT_MARK + "the burn's staging files"})]
    assert out["line"]["text"].startswith(srv.CASE_AGENT_MARK) and not set(out["line"]) & srv.CASE_LINE_HIDDEN
    assert out["written_note"] == srv.CASE_WRITTEN_NOTE


# Windows x64's tier-1 run of 937d8ed: without ids, the 65,536-character text was in the test's node ID, which pytest
# puts in PYTEST_CURRENT_TEST, and Windows refuses an environment variable over 32,767 characters.
@pytest.mark.parametrize("text, error", [(" \n", "empty"),
                                         ("x" * (srv.CASE_NOTE_MAX - len(srv.CASE_AGENT_MARK) + 1), "too long")],
                         ids=["empty", "too-long"])
async def test_an_empty_or_too_long_note_is_refused_here(call, monkeypatch, features, text, error):
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    posted, _ = _routes(monkeypatch)
    with pytest.raises(Exception, match=error):
        await call("cdexp_case_note", text=text)
    assert posted == []


async def test_the_longest_note_cdexp_takes_is_sent(call, monkeypatch, features):
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    posted, _ = _routes(monkeypatch)
    await call("cdexp_case_note", text="x" * (srv.CASE_NOTE_MAX - len(srv.CASE_AGENT_MARK)))
    assert len(posted[0][1]["text"]) == srv.CASE_NOTE_MAX


async def test_a_bookmark_is_marked_with_or_without_a_note(call, monkeypatch, features):
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    posted, _ = _routes(monkeypatch, answer={"seq": 9, "event": "bookmark", "host": "h", "item": {"path": "/A"}})
    await call("cdexp_bookmark", disk="floppy", volume="0", path="/A.TXT")
    await call("cdexp_bookmark", disk="floppy", volume="0", path="@5", ref="5", deleted=True, note=" why ", hash=True)
    assert posted[0] == (("disks", "floppy", "volumes", "0", "bookmark"),
                         {"path": "/A.TXT", "note": srv.CASE_AGENT_MARK, "hash": False})
    assert posted[1][1] == {"path": "@5", "note": srv.CASE_AGENT_MARK + "why", "hash": True, "ref": "5",
                            "deleted": True}


async def test_cdexps_refusal_passes_through(call, monkeypatch, features):
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    _routes(monkeypatch, answer=srv.CdexpApiError(409, "no_case", "no case is open (cdexp case open DIR, in a terminal)"))
    with pytest.raises(Exception, match="no case is open"):
        await call("cdexp_case_note", text="x")


# -- against cdexp itself -----------------------------------------------------------------------------------------------

def _cdexp_has_case_notes(cdexp_env) -> bool:
    run = subprocess.run([str(CDEXP), "case", "--help"], env=cdexp_env, capture_output=True, text=True)
    return "bookmark" in run.stdout


async def test_a_note_and_a_bookmark_land_in_a_real_case(call, monkeypatch, cdexp_env, tmp_path, indexed_ntfs):
    # The suite's shared, already indexed disk: indexing another (floppy) here broke a later test that expects it not.
    if not _cdexp_has_case_notes(cdexp_env):
        pytest.skip("this cdexp has no case bookmark")
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    disk, label = indexed_ntfs, "0"
    listing = await call("cdexp_ls", disk=disk, volume=label, path="/")
    path = next(e["path"] for e in listing["entries"] if e.get("kind") == "file" and not e.get("deleted"))
    with pytest.raises(Exception, match="no case is open"):
        await call("cdexp_case_notes")
    subprocess.run([str(CDEXP), "case", "open", str(tmp_path / "case"), "--name", "test"], env=cdexp_env, check=True,
                   capture_output=True)
    try:
        await call("cdexp_case_note", text="seen")
        marked = await call("cdexp_bookmark", disk=disk, volume=label, path=path, note="relied on", hash=True)
        assert marked["line"]["item"]["path"] == path and len(marked["line"]["item"]["sha256"]) == 64
        out = await call("cdexp_case_notes")
        assert [line["event"] for line in out["lines"]] == ["note", "bookmark"]
        assert [line["text"] for line in out["lines"]] == [srv.CASE_AGENT_MARK + "seen",
                                                           srv.CASE_AGENT_MARK + "relied on"]
        assert not any(set(line) & srv.CASE_LINE_HIDDEN for line in out["lines"])
    finally:
        subprocess.run([str(CDEXP), "case", "close"], env=cdexp_env, capture_output=True)
    verify = subprocess.run([str(CDEXP), "case", "verify", str(tmp_path / "case"), "--json"], env=cdexp_env,
                            capture_output=True, text=True)
    assert verify.returncode == 0, verify.stdout + verify.stderr
    record = [json.loads(line) for line in (tmp_path / "case" / "examination-record.jsonl").read_text().splitlines()]
    assert [r["text"] for r in record if r.get("event") in ("note", "bookmark")] == [
        srv.CASE_AGENT_MARK + "seen", srv.CASE_AGENT_MARK + "relied on"]
    declared = srv.CASE_WRITTEN_BY_FEATURE in (await srv._features() or [])  # cdexp a9970861+ records it
    written = [r.get("written_by") for r in record if r.get("event") in ("note", "bookmark")]
    assert written == ([srv.CASE_WRITTEN_BY] * 2 if declared else [None, None])
    assert [line.get("written_by") for line in out["lines"]] == written  # shown as recorded


async def test_writing_needs_the_feature_too(call, monkeypatch):
    async def none():
        return []

    monkeypatch.setattr(srv, "_features", none)
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    posted, _ = _routes(monkeypatch)
    for tool, args in (("cdexp_case_note", {"text": "x"}), ("cdexp_bookmark", {"disk": "d", "volume": "0", "path": "/a"})):
        with pytest.raises(Exception, match="case-notes"):
            await call(tool, **args)
    assert posted == []


async def test_the_last_line_left_gives_a_next_offset(call, monkeypatch, features):
    _routes(monkeypatch, notes=[{"seq": n, "event": "note", "text": "x"} for n in range(5)])
    out = await call("cdexp_case_notes", limit=4)
    assert out["next_offset"] == 4
    assert "next_offset" not in await call("cdexp_case_notes", offset=4)


async def test_every_line_written_starts_with_the_exact_mark(call, monkeypatch, features):
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    posted, _ = _routes(monkeypatch)
    await call("cdexp_case_note", text="a")
    for note in (None, "", "  ", "b"):
        await call("cdexp_bookmark", disk="d", volume="0", path="/a", **({} if note is None else {"note": note}))
    texts = [body.get("text", body.get("note")) for _, body in posted]
    assert len(texts) == 5 and all(t.startswith(srv.CASE_AGENT_MARK) for t in texts)


async def test_lines_shown_are_scrubbed(call, monkeypatch, features):
    monkeypatch.setattr(srv, "_scrub", lambda text: text.replace("SECRET", "(hidden)"))
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    line = {"seq": 1, "event": "bookmark", "text": "x SECRET", "item": {"disk": "https://h/SECRET.vhd"}}
    _routes(monkeypatch, notes=[line], answer=line)
    for out in (await call("cdexp_case_notes"), await call("cdexp_case_note", text="y"),
                await call("cdexp_bookmark", disk="d", volume="0", path="/a")):
        assert "SECRET" not in json.dumps(out)



async def test_written_by_is_sent_where_cdexp_records_it(call, monkeypatch):
    async def features_():
        return [srv.CASE_NOTES_FEATURE, srv.CASE_WRITTEN_BY_FEATURE]

    monkeypatch.setattr(srv, "_features", features_)
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    posted, _ = _routes(monkeypatch)
    await call("cdexp_case_note", text="a")
    await call("cdexp_bookmark", disk="d", volume="0", path="/a")
    assert [body["written_by"] for _, body in posted] == [srv.CASE_WRITTEN_BY] * 2
    assert all(body.get("text", body.get("note")).startswith(srv.CASE_AGENT_MARK) for _, body in posted)  # kept too


async def test_written_by_is_not_sent_to_an_older_cdexp(call, monkeypatch, features):
    monkeypatch.setenv(srv.CASE_WRITE_ENV, "1")
    posted, _ = _routes(monkeypatch)
    await call("cdexp_case_note", text="a")
    await call("cdexp_bookmark", disk="d", volume="0", path="/a")
    assert all("written_by" not in body for _, body in posted)


async def test_a_lines_written_by_is_shown(call, monkeypatch, features):
    _routes(monkeypatch, notes=[{"seq": 1, "event": "note", "text": "x", "written_by": "someone"}])
    out = await call("cdexp_case_notes")
    assert out["lines"][0]["written_by"] == "someone"
