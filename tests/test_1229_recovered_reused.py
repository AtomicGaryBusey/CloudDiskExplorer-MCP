"""A search match placed in a deleted file whose blocks cdexp knows to be another's since says so (2026-12-29)."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv

PLACE = {"id": "1-1", "number": "1", "analysis": "f2fs-deleted", "volume": "0", "base": None}


def _row(path: str, at: int, **more):
    return {"path": path, "kind": "file", "size": 100, "data_runs": f"{at}+100", "data_map": f"0@{at}+100", "runs_complete": True,
            "live_overlap": False, "reused_by": None, **more}


ROWS = [_row("/fine", 0), _row("/over", 1000, live_overlap=True), _row("/later", 2000, reused_by="node 9 (secret.txt, deleted too)"),
        _row("/both", 3000, live_overlap=True, reused_by="not known: too many blocks to compare with those of the others")]


async def _placed(monkeypatch, rows, offsets, room=10 ** 6):
    async def get(*_segments, **_kw):
        return {"rows": rows, "total": len(rows)}, {}
    monkeypatch.setattr(srv.client, "get", get)
    matches = [{"offset": at} for at in offsets]
    return await srv._recovered_in(dict(PLACE), matches, room), matches


@pytest.mark.parametrize("kind", ["f2fs-deleted", "reiserfs-deleted"])
async def test_a_match_in_blocks_that_were_used_again_says_so(monkeypatch, kind):
    monkeypatch.setitem(PLACE, "analysis", kind)
    out, matches = await _placed(monkeypatch, ROWS, [5, 1005, 2005, 3005])
    marks = [{k: v for k, v in m["recovered"][0].items() if k in ("live_overlap", "reused")} for m in matches]
    assert marks == [{}, {"live_overlap": True}, {"reused": True}, {"live_overlap": True, "reused": True}]
    assert out["reused_note"] == srv.RECOVERED_REUSED_NOTE
    assert "secret" not in str(matches)  # another file's name stays in the job
    by_file = {f["path"]: (f.get("live_overlap"), f.get("reused")) for f in out["matches_by_file"]}
    assert by_file == {"/fine": (None, None), "/over": (True, None), "/later": (None, True), "/both": (True, True)}


async def test_no_word_of_it_where_no_match_is_in_such_a_file(monkeypatch):
    out, matches = await _placed(monkeypatch, ROWS, [5])
    assert matches[0]["recovered"][0]["path"] == "/fine" and "reused_note" not in out


async def test_the_note_is_given_where_only_the_list_by_file_has_room(monkeypatch):
    out, matches = await _placed(monkeypatch, ROWS, [1005], room=srv.RECOVERED_FILES_ROOM + 10)
    assert "recovered" not in matches[0] and out["matches_by_file"][0]["live_overlap"] is True
    assert out["reused_note"] == srv.RECOVERED_REUSED_NOTE


async def test_an_unknown_overlap_is_not_called_one(monkeypatch):
    out, matches = await _placed(monkeypatch, [_row("/x", 0, live_overlap=None), _row("/y", 1000, live_overlap="no")], [5, 1005])
    assert "reused_note" not in out and not any("live_overlap" in m["recovered"][0] for m in matches)
