"""cdexp 9c84d85d (partial-dirs): folders an index build read in part are told apart from those it did not read."""

from __future__ import annotations

from urllib.parse import quote

import pytest

import clouddiskexplorer_mcp.server as srv

GAPS = {"id": "1-4", "kind": "index", "status": "done", "disk": "pc", "volume": "1", "finished": 5.0, "incomplete": True,
        "unreadable_dirs": 3, "unreadable_paths": ["/a"]}


@pytest.mark.parametrize("unanswered, partial, note, warning, said", [
    (0, 3, srv.INDEX_PART_NOTE, srv.INDEX_PART_WARNING, 3), (0, 9, srv.INDEX_PART_NOTE, srv.INDEX_PART_WARNING, 3),
    (0, 2, srv.INDEX_DAMAGED_NOTE, srv.INDEX_DAMAGED_WARNING, 2), (1, 2, srv.INDEX_INCOMPLETE_NOTE, srv.INDEX_WARNING, 2),
    (1, 3, srv.INDEX_INCOMPLETE_NOTE, srv.INDEX_WARNING, 3),
    (0, 0, srv.INDEX_DAMAGED_NOTE, srv.INDEX_DAMAGED_WARNING, None), (0, None, srv.INDEX_DAMAGED_NOTE, srv.INDEX_DAMAGED_WARNING, None),
    (0, True, srv.INDEX_DAMAGED_NOTE, srv.INDEX_DAMAGED_WARNING, None)])
def test_the_job_and_later_answers_say_how_many(unanswered, partial, note, warning, said):
    job = srv._index_seen({**GAPS, "unanswered_dirs": unanswered, "partial_dirs": partial})
    assert job["incomplete_note"] == note and job["unreadable_dirs"] == 3
    assert job.get("partial_dirs_note") == (srv.PARTIAL_DIRS_NOTE if said else None)
    later = srv._index_gaps_warning("pc", "1")
    assert later["index_warning"] == warning and later.get("partial_dirs") == said
    assert later.get("partial_dirs_note") == (srv.PARTIAL_DIRS_NOTE if said else None)


def test_the_words_do_not_say_that_all_is_missing():
    for words in (srv.INDEX_PART_NOTE, srv.INDEX_PART_WARNING):
        assert "can be missing or wrong" in words and "is missing" not in words and "rebuild: true" not in words


@pytest.mark.parametrize("words, count", [
    ("3 folder(s) under the volume could not be read when the index was built (/a): x", 3),
    ("3 folder(s) under the volume could not be read and 2 were read in part when the index was built", 5),
    ("2 folder(s) under the volume were read in part when the index was built", 2),
    ("2 folder(s) under /a were read in part when the index was built", None), ("2 were read in part when the index was built", None)])
def test_cdexps_count_on_a_find_has_both(words, count):
    srv._incomplete.pop(("pc", "9"), None)
    assert srv._unread_count("pc", "9", {"X-Cdexp-Note": quote(words)}) == count
