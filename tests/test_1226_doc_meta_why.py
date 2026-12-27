"""A doc-meta page that asks for a document's text, dates or people brings why one is null, or not its own (round r1230)."""

import pytest
from test_r1216 import _job
from test_round28 import _generation

import clouddiskexplorer_mcp.server as srv

WHY = "no text preview: the document's main text is only pictures"
REUSED = "clusters in use again"
ROWS = [{"file": "/a.pdf", "deleted": False, "title": None, "author": "x", "last_saved_by": None, "created": "2", "last_saved": "1",
         "text_preview": None, "note": WHY, "recovery": None},
        {"file": "/b.doc", "deleted": True, "title": "t", "author": "y", "last_saved_by": "z", "created": "1", "last_saved": "2",
         "text_preview": "words", "note": None, "recovery": REUSED}]


@pytest.mark.parametrize("asked, brings", [
    ("text_preview", ["note", "recovery"]), ("created", ["note"]), ("last_saved", ["note"]), ("title", ["recovery"]),
    ("author", ["recovery"]), ("last_saved_by", ["recovery"])])
async def test_a_column_brings_what_says_how_far_it_goes(call, monkeypatch, asked, brings):
    _job(monkeypatch, ROWS, "doc-meta", ["doc-meta"])
    _generation(monkeypatch)
    page = await call("cdexp_job_results", job_id="1-1", columns=["file", asked])
    assert page["columns_added"] == brings and page["columns_added_note"] == srv.COLUMNS_ADDED_NOTES["doc-meta"]
    if "note" in brings:
        assert page["rows"][0]["note"] == WHY and "notes_left_out" not in page
    if "recovery" in brings:
        assert page["rows"][1]["recovery"] == REUSED


async def test_a_page_of_other_columns_gets_none(call, monkeypatch):
    _job(monkeypatch, ROWS, "doc-meta", ["doc-meta"])
    _generation(monkeypatch)
    page = await call("cdexp_job_results", job_id="1-1", columns=["file"])
    assert "columns_added" not in page and page["notes_left_out"] == 1


def test_the_note_never_calls_a_null_text_empty():
    assert "null is not an empty document" in srv.COLUMNS_ADDED_NOTES["doc-meta"]
