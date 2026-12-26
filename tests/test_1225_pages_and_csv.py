"""Security review of 2026-12-25: a saved CSV keeps its columns whatever is hidden in it (acf_c5848ad1), cdexp_flagged's pages are of
one list (acf_2384075c), a run that did not do all its work sets no pace (acf_9a173e42), and folders offered from a listing that was
cut say so (acf_f5d90632). Every URL here is made up."""

from __future__ import annotations

import csv
import io

import pytest

import clouddiskexplorer_mcp.server as srv
from test_1226_round import _dir, _offered, _wide
from test_tools import ToolFailed

HOST = "https://one.example.net"
URL = f"{HOST}/shareAAAAAAAA/first-disk.vhd?sv=2024&sig=SIGAAAAAAAAAAAA"
ROWS = [["path", "note", "size", "last"], ["/a", URL, "1", "end"], ["/b", URL.partition("?")[0], "2", "end"],
        ["/c", f"{HOST}/other?x=1", "3", "end"], ["/d", f"{HOST}/other", f"{HOST}/more", "end"], ["/e", f'said "{URL}", twice, {URL}', "5", "end"],
        ["/f", f"two\r\nlines, {HOST}/z", HOST, "end"], ["/g", "plain, text", "7", URL], ["/h", "no secret", f"{HOST}/é", "end"],
        ["/i", f"{HOST}/a,keptout/c", "9", "end"], ["/j", 'one " quote', f"{HOST}/d,keptout", "end"], ["/k", f"{HOST}/plain", "11", "end"]]


def _csv(rows) -> str:
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue()


def _once(text: str) -> str:
    """A match over the pieces' edges is replaced in each piece: its placeholder once."""
    hidden = srv.SECRET_SOURCE.format(ref="op://V/a/url")
    while hidden * 2 in text:
        text = text.replace(hidden * 2, hidden)
    return text


def _scrubbed(text: str, size: int) -> str:
    """text through the window in pieces of `size` bytes, as _write_results gives them."""
    scrub, margin = srv._window_scrubber()
    raw, out, quoted = text.encode(), b"", False
    for at in range(0, len(raw), size):
        data = raw[at:at + size]
        out += scrub(raw[max(0, at - margin):at], data, raw[at + size:at + size + margin], quoted)
        quoted ^= data.count(b'"') % 2 == 1
    return _once(out.decode())


@pytest.fixture
def secret(monkeypatch):
    monkeypatch.setitem(srv._secret_disks, "s", "op://V/a/url")
    monkeypatch.setitem(srv._secret_urls, "s", URL)


@pytest.mark.parametrize("size", [1 << 20, 97, 16, 5])
def test_every_row_keeps_its_columns(secret, size):
    text = _scrubbed(_csv(ROWS), size)
    rows = list(csv.reader(io.StringIO(text, newline="")))
    assert [len(r) for r in rows] == [4] * len(ROWS)
    assert [r[0] for r in rows] == [r[0] for r in ROWS] and all(r[3] == "end" for r in (rows[n] for n in (1, 2, 3, 4, 5, 6, 8, 9, 10, 11)))
    assert "one.example.net" not in text and "SIGA" not in text and "shareAAAA" not in text and "keptout" not in text
    assert [r[2] for r in rows if r[0] in ("/a", "/b", "/c", "/e", "/g", "/i", "/k")] == ["1", "2", "3", "5", "7", "9", "11"]
    hidden = srv.SECRET_SOURCE.format(ref="op://V/a/url")
    assert rows[1][1] == hidden and rows[4][1:3] == [hidden, hidden] and rows[5][1].startswith(f'said "{hidden}') and rows[7][1] == "plain, text"


async def test_a_saved_file_is_scrubbed_by_the_cell(secret, monkeypatch, tmp_path):
    import os
    raw = _csv(ROWS).encode()

    async def chunks(*_a, **_kw):
        for at in range(0, len(raw), 11):
            yield raw[at:at + 11]

    monkeypatch.setattr(srv.client, "chunks", chunks)
    monkeypatch.setattr(srv, "RANGE_BLOCK", 23)
    fd = os.open(tmp_path / "x.csv", os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    try:
        await srv._write_results("1", "t", fd, {"bytes": 0, "written": 0}, srv._window_scrubber(), srv.time.monotonic() + 60)
    finally:
        os.close(fd)
    assert _once((tmp_path / "x.csv").read_bytes().decode()) == _scrubbed(_csv(ROWS), 1 << 20)


def test_no_placeholder_can_move_a_column():
    for said in (srv.SECRET_SOURCE.format(ref="op://V/a b/url"), srv.HIDDEN_SOURCE, srv.HIDDEN_URL):
        assert not set(said) & set(',"\r\n')


# -- cdexp_flagged ------------------------------------------------------------------------------------------------------

def _flags(monkeypatch, n: int) -> list:
    flags = [{"flag": "journal_not_replayed", "disk": "d", "volume": f"{i:04}"} for i in range(n)]
    monkeypatch.setattr(srv, "_journal_flags", lambda: list(flags))
    return flags


async def test_a_flag_that_leaves_between_pages_hides_no_other(call, monkeypatch):
    flags = _flags(monkeypatch, 900)
    whole = [f["volume"] for f in flags]
    first = await call("cdexp_flagged")
    seen, page = [f["volume"] for f in first["flagged"]], first
    del flags[:5]  # five journals were replayed
    with pytest.raises(ToolFailed, match="an offset alone could skip"):
        await call("cdexp_flagged", offset=first["next_offset"])
    while "next_offset" in page:
        page = await call("cdexp_flagged", offset=page["next_offset"], flags_list=page["flags_list"])
        assert srv._sent_bytes(page) <= srv.PAGE_BUDGET
        assert page["flagged_total"] == 900 and page["flags_newer_note"] == srv.FLAGS_NEWER_NOTE
        seen += [f["volume"] for f in page["flagged"]]
    assert seen == whole
    now = await call("cdexp_flagged", flags_list=first["flags_list"])  # offset 0: the flags as they are now
    assert now["flagged"][0]["volume"] == "0005" and "flags_newer_note" not in now and now["flags_list"] != first["flags_list"]


async def test_pages_of_a_list_that_has_not_changed_need_no_name(call, monkeypatch):
    _flags(monkeypatch, 900)
    first = await call("cdexp_flagged")
    alone = await call("cdexp_flagged", offset=first["next_offset"])
    named = await call("cdexp_flagged", offset=first["next_offset"], flags_list=first["flags_list"])
    assert alone["flagged"] == named["flagged"] and "flags_newer_note" not in named


async def test_a_list_no_longer_kept_is_refused(call, monkeypatch):
    monkeypatch.setattr(srv, "FLAG_LISTS_KEPT", 1)
    flags = _flags(monkeypatch, 900)
    first = await call("cdexp_flagged")
    del flags[0]
    await call("cdexp_flagged")
    assert len(srv._flag_lists) == 1
    with pytest.raises(ToolFailed, match="no longer kept"):
        await call("cdexp_flagged", offset=first["next_offset"], flags_list=first["flags_list"])
    srv._flag_lists.clear()
    srv._flag_lists[("0", "another cdexp gui's")] = []
    assert (await call("cdexp_flagged", offset=1))["flagged_total"] == 899


# -- the pace -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, spoiled", [
    ({"reads": 1, "files": 0}, True), ({"reads": 0, "files": 2}, True), ({"reads": 0, "files": 0, "stopped": "x"}, True), ({"files": 0}, True),
    ({"reads": 0}, True), ("odd", True), ({"reads": 0, "files": 0, "index_folders": 2}, False)])
def test_a_run_that_did_not_do_its_work_sets_no_pace(said, spoiled):
    assert srv._pace_spoiled({"source_failures": said}, {}, 10.0, waits_known=True) is spoiled
    assert srv._pace_spoiled({}, {"source_failures": said}, 10.0, waits_known=True) is spoiled


# -- the folders offered ------------------------------------------------------------------------------------------------

MANY = [_dir("Pictures"), *(_dir(f"f{n}") for n in range(999))]


@pytest.mark.parametrize("listings, paths, partial", [
    ({"/Users/u": [_dir("Pictures")]}, ["/Users/u"], False), ({"/Users/u": MANY}, ["/Users/u"], True), ({"/Users/u": MANY[:999]}, ["/Users/u"], False),
    ({"/Users/a": [_dir("Desktop")], "/Users/b": TimeoutError()}, ["/Users/a", "/Users/b"], True),
    ({"/Users/a": [_dir("Desktop")], "/Users/b": srv.CdexpApiError(404, "not_found", "no")}, ["/Users/a", "/Users/b"], True),
    ({f"/Users/{n}": [_dir("Desktop")] for n in range(5)}, [f"/Users/{n}" for n in range(5)], False),
    ({f"/Users/{n}": [_dir("Desktop")] for n in range(6)}, [f"/Users/{n}" for n in range(6)], True),
    ({"/d/u": [_dir("My Documents"), _dir("Desktop")], "/d/u/My Documents": [_dir(f"f{n}") for n in range(1000)]}, ["/d/u"], True)])
async def test_folders_offered_from_a_cut_listing_say_so(monkeypatch, listings, paths, partial):
    monkeypatch.setattr(srv, "_exif_wide", lambda given: all(p in listings for p in given))
    _wide(monkeypatch, listings)
    text = await srv._too_costly("pc", "2", "exif", {"path": paths})
    assert _offered(text)["arguments"]["options"]["path"]
    assert (srv.PICTURE_FOLDERS_PARTIAL in text) is partial


# -- a secret URL's query after a form of it ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("shown", ["{url}", "{path}", "{host}", "{name}"])
@pytest.mark.parametrize("query", ["?sv=2024&sig=SIGAAAA", "?sig=ANOTHER1234%2B&sv=2023", "?sv=2024&sig=SIGAAAAAAAAAAAA"])
def test_a_query_after_a_form_of_a_secret_url_goes_with_it(secret, shown, query):
    path = "/shareAAAAAAAA/first-disk.vhd"
    form = shown.format(url=HOST + path, path=path, host="one.example.net" + path, name="first-disk.vhd")
    hidden = srv.SECRET_SOURCE.format(ref="op://V/a/url")
    text = f"open of '{form}{query}' failed: {form}{query} (404)"
    assert srv._scrub(text) == f"open of '{hidden}' failed: {hidden} (404)"
    assert srv._scrub_cells([{"m": text}]) == [{"m": srv._scrub(text)}]
    for size in (1 << 20, 97, 5):
        assert _scrubbed(text, size) == srv._scrub(text)


def test_a_question_is_not_a_query(secret):
    hidden = srv.SECRET_SOURCE.format(ref="op://V/a/url")
    assert srv._scrub("is it first-disk.vhd? yes a=b") == f"is it {hidden}? yes a=b"


def test_a_query_after_a_saved_disks_name_or_a_hidden_source_stays(monkeypatch, secret):
    monkeypatch.setenv("CDEXP_MCP_HIDE_SOURCES", "1")
    monkeypatch.setattr(srv, "_saved_sources", {"kept-name": "/cases/hidden-image.vhd"})
    monkeypatch.setattr(srv, "_check_sources", lambda: None)
    assert srv._scrub("kept-name?a=b hidden-image.vhd?a=b") == f"kept-name?a=b {srv.HIDDEN_SOURCE}?a=b"


# -- cdexp_job_result_text's window of a CSV ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("size", [40, 97, 333, None])
async def test_a_window_of_a_csv_keeps_its_columns(call, monkeypatch, secret, size):
    lone = f'said, "{HOST}/a,keptout and more'  # quoted, as every cell that holds a comma
    filler = [["/plain", 'a "quoted" one,\r\n with a line', "0", "end"]] * 60  # past the bytes read before a window
    rows = [ROWS[0], *filler, ["/l", lone, "12", "end"], *ROWS[1:]]
    data = _csv(rows).encode()

    async def job_in(_job_id):
        return "1"

    async def job(job_id):
        return {"id": job_id, "analysis": "exif", "status": "done", "kind": "analysis"}

    async def post(*_segments, body=None):
        return {"ticket": "t"}

    async def chunks(_segments, _ticket, _params=None, headers=None):
        for at in range(0, len(data), 101):
            yield data[at:at + 101]

    monkeypatch.setattr(srv, "SCRUB_URL_CONTEXT", 1)
    for where, name, fn in ((srv, "_job_in", job_in), (srv, "_job", job), (srv.client, "post", post), (srv.client, "chunks", chunks)):
        monkeypatch.setattr(where, name, fn)
    table, data = data, f"open of {HOST}/a,keptout failed\n".encode()  # in a txt, a comma ends nothing
    assert "keptout" not in (await call("cdexp_job_result_text", job_id="1-1", format="txt"))["data"]
    data = table
    text, at = "", 0
    while at is not None:
        page = await call("cdexp_job_result_text", job_id="1-1", format="csv", offset=at, **({"max_bytes": size} if size else {}))
        text, at = text + page["data"], page["next_offset"]
    got = list(csv.reader(io.StringIO(_once(text), newline="")))
    assert [len(row) for row in got] == [4] * len(rows) and [row[3] for row in got][:-6] == [row[3] for row in rows][:-6]
    assert "keptout" not in text and "one.example" not in text and "SIGAAAA" not in text and got[1:61] == filler


async def test_a_short_listing_that_cdexp_cut_says_so_too(monkeypatch):
    for headers, cut in (({}, False), ({"X-Cdexp-Truncated": "0"}, False), ({"X-Cdexp-Truncated": "1"}, True)):
        async def get(*_segments, params=None, headers=headers):
            return [_dir("Pictures")], headers

        monkeypatch.setattr(srv.client, "get", get)
        assert await srv._picture_folders("pc", "2", "/Users/alice", "exif") == (["/Users/alice/Pictures"], cut)
