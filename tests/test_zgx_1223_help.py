"""The analysis help against cdexp's source: names it gave that cdexp does not have, or gave wrongly."""

import pytest

from clouddiskexplorer_mcp import server as srv


@pytest.mark.parametrize("kind", ["fat-orphans", "udf-history"])
def test_the_recovery_kinds_say_their_hash_option(kind):
    assert "hash" in srv.ANALYSIS_OPTIONS[kind]
    assert "hash: bool (default true; false skips sha256)" in srv.ANALYSIS_HELP[kind]
    assert "No options" not in srv.ANALYSIS_HELP[kind]


def test_a_document_with_no_preview_says_why_in_its_note():
    # cdexp's doc-meta rows have no text_note: what its readers put there is added to the note column
    assert "text_note" not in srv.ANALYSIS_HELP["doc-meta"]
    assert "the row's note says why a document gives none" in srv.ANALYSIS_HELP["doc-meta"]


def test_ext_journals_block_types_are_spelled_as_cdexp_writes_them():
    text = srv.ANALYSIS_HELP["ext-journal"]
    assert "group descriptors, block bitmap, inode bitmap" in text and "rows of block_type revoked" in text
    assert "GDT" not in text and "bitmaps" not in text


@pytest.mark.parametrize("kind, commit", [("zipscan", "a6b8952e"), ("launched", "221bf915")])
def test_the_help_names_the_commit_that_brought_it(kind, commit):
    assert commit in srv.ANALYSIS_HELP[kind] and "cdexp after" not in srv.ANALYSIS_HELP[kind]
