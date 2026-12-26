"""What the reviewer left open on 2026-12-26: a hash computed and dropped at a page's end, and a part's name that a page of a blind
report starts or ends in."""

from __future__ import annotations

import pytest

import clouddiskexplorer_mcp.server as srv
from test_round23 import _report


@pytest.mark.parametrize("payload", [b"\0", b"x", b""])
async def test_no_file_is_hashed_and_then_left_out(monkeypatch, payload):
    hashed = []

    async def declared(*_a, **_k):
        return False

    async def get(*_a, **_k):
        return {"size": len(payload)}, {}

    async def post(*_a, **_k):
        return {"ticket": "t"}

    async def download(*_a, **_k):
        hashed.append(1)
        yield payload

    async def later(*_a, **_k):
        return None

    for where, name, fn in ((srv, "_declared", declared), (srv.client, "get", get), (srv.client, "post", post),
                            (srv, "_download_resumed", download), (srv, "_damage_later", later)):
        monkeypatch.setattr(where, name, fn)
    for count, length in [(98, 100), *((n, size) for n in (96, 97, 98, 99, 100) for size in range(85, 125, 4))]:  # the page's edge
        hashed.clear()
        out = await srv.cdexp_hash_files("d", "0", [f"/{n:03}{'a' * length}" for n in range(count)], max_seconds=60)
        assert len(hashed) == len(out["items"]) and out["next_index"] == (len(hashed) if len(hashed) < count else None), (count, length)


REPORT = ("image: EWF, split into 3 parts (a\nquokka one\nquokka two\nb.001 ...)\nchunks: 12\nINCOMPLETE: part quokka\nx is missing and "
          "quokka is here, so only the 1 part before it is read\nINCOMPLETE: part of it\nmodel: Cruzer\nlast line\n")


@pytest.mark.parametrize("step", range(1, 60))
async def test_a_blind_report_read_in_pages_of_any_size_shows_no_part_name(call, monkeypatch, step):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    _report(monkeypatch, REPORT)
    shown, at = "", 0
    while at is not None:
        page = await call("cdexp_job_result_text", job_id="1-1", format="txt", offset=at, max_bytes=step)
        shown, at = shown + page["data"], page["next_offset"]
    assert not [word for word in ("quokka", "uokka", "kka", "b.001", "one", "two") if word in shown.replace(srv.HIDDEN_LABEL, "")], shown
    assert "last line" in shown and "Cruzer" in shown


def test_a_line_that_the_piece_cuts_is_judged_by_what_is_around_it():
    # a name on one line, its end past the piece; and one whose start is before it
    assert srv._blind_lines(b"x\n", b"INCOMPLETE: part quok", b"ka.001 is missing and it is here, so only the 1 part before it is read") == (
        b"INCOMPLETE: part " + srv.PARTS_HIDDEN.encode())
    assert srv._blind_lines(b"x\n", b"INCOMPLETE: part of", b" it\n") == b"INCOMPLETE: part of"
    # a label's line begun before the piece: the placeholder alone, not the line again from its start
    assert srv._blind_lines(b"x\ndescript", b"ion: quokka\nmodel: y", b"") == srv.HIDDEN_LABEL.encode() + b"\nmodel: y"
    assert srv._blind_lines(b"x\nmod", b"el: y\nz", b"") == b"el: y\nz"


@pytest.mark.parametrize("start, end", [("INCOMPLETE: part ", " is missing and quokka is here, so only the 1 part before it is read"),
                                        ("image: split into 3 parts (", " ...)"), ("note: split into 3 parts (", " ...)")])
@pytest.mark.parametrize("fill", ["x" * 70000, "x\n" * 40000])
async def test_a_name_whose_end_is_not_in_what_was_read_is_hidden(call, monkeypatch, start, end, fill):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_window_scrubber", lambda: None)
    _report(monkeypatch, "first\n" + start + "quokka" + fill + end + "\nlast\n")
    for offset, size in ((0, 40), (0, 200), (20, 30), (30, 9), (50, 30), (300, 40), (0, None)):
        page = await call("cdexp_job_result_text", job_id="1-1", format="txt", offset=offset, **({"max_bytes": size} if size else {}))
        assert "quo" not in page["data"] and "kka" not in page["data"] and "x" not in page["data"].replace("explorer", ""), (offset, size, page["data"][:200])


async def test_a_blind_page_looks_past_its_end_far_enough_to_hide_no_more(call, monkeypatch):
    """Other words can follow "INCOMPLETE: part": where the report's end is seen, and no end of a name is there, they stay."""
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_window_scrubber", lambda: None)
    _report(monkeypatch, "INCOMPLETE: part of it\nmodel: Cruzer\n" + "row\n" * 10000)
    assert (await call("cdexp_job_result_text", job_id="1-1", format="txt", max_bytes=40))["data"] == "INCOMPLETE: part of it\nmodel: Cruzer\n"


async def test_a_blind_page_sees_a_name_that_goes_on_over_many_lines(call, monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_window_scrubber", lambda: None)
    _report(monkeypatch, "INCOMPLETE: part quokka" + "\n".join("n" * 90 for _ in range(300)) + " is missing and quokka is here, so only the 1 part before it is read\n")
    page = await call("cdexp_job_result_text", job_id="1-1", format="txt", max_bytes=20)
    assert "quo" not in page["data"]


async def test_a_blind_report_is_not_read_as_text_past_where_all_before_can_be_looked_at(call, monkeypatch):
    from conftest import ToolFailed
    monkeypatch.setattr(srv, "BLIND_BACK", 50)
    _report(monkeypatch, REPORT)
    with monkeypatch.context() as blind:
        blind.setenv(srv.HIDE_SOURCES_ENV, "1")
        for offset, size in ((40, 20), (49, 20), (0, 200), (0, None)):
            page = await call("cdexp_job_result_text", job_id="1-1", format="txt", offset=offset, **({"max_bytes": size} if size else {}))
            assert page["truncated"] and offset < page["next_offset"] <= 50  # nothing past it is given
        with pytest.raises(ToolFailed, match="up to byte 50 only"):
            await call("cdexp_job_result_text", job_id="1-1", format="txt", offset=50)
    assert (await call("cdexp_job_result_text", job_id="1-1", format="txt", offset=51))["data"] == REPORT[51:]
