"""cdexp_export_find (owner decision, 2026-12-28): everything a cdexp_find matches as one CSV under the export root, never a part of it
without a word, never elsewhere."""

from __future__ import annotations

import csv
import hashlib
import io
import json

import pytest
from conftest import ToolFailed

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export


@pytest.fixture
def root(tmp_path, monkeypatch):
    base = tmp_path / "exports"
    base.mkdir()
    monkeypatch.setenv(export.ROOT_ENV, str(base))
    return base.resolve()


@pytest.fixture
async def fat(call):
    await call("cdexp_index_volume", disk="fat", volume="0", wait_seconds=60)
    return {"disk": "fat", "volume": "0"}


def _rows(path):
    return list(csv.DictReader(io.StringIO(path.read_bytes().decode(), newline="")))


def _records(log):
    return [json.loads(line) for line in log.read_text().splitlines()]


async def test_every_match_is_saved_and_logged(call, fat, root):
    out = await call("cdexp_export_find", search={"pattern": "*", "limit": 3}, purpose="the list, for the report", folder="lists/a", **fat)
    found = await call("cdexp_find", rows_as="objects", limit=5000, fields=["size", "kind", "mtime", "deleted"], **fat)
    file = root / "lists" / "a" / "find-fat-0.csv"
    data, rows = file.read_bytes(), _rows(file)
    assert out["status"] == "done" and out["file"] == str(file) and out["check"] == {"verified": True}
    assert [r["path"] for r in rows] == [e["path"] for e in found["entries"]] and len(rows) == found["matched"] == out["rows"] == out["csv_rows"] > 3
    assert [(r["size"], r["kind"], r["mtime"]) for r in rows] == [(str(e["size"]), e["kind"], e["mtime"] or "") for e in found["entries"]]
    assert {r["deleted"] for r in rows} == {"true", "false"} and out["columns"][:1] == ["path"] == list(rows[0])[:1]
    assert out["ignored"] == ["limit"] and "rows_note" not in out
    assert all(r["local_times"] == srv.FIND_LOCAL_CELL for r in rows)  # FAT: the Z is not UTC, and the file says so itself
    assert out["sha256"] == hashlib.sha256(data).hexdigest() and out["bytes"] == len(data)
    for log in (file.parent / export.LOG_NAME, root / export.PRIVATE / export.LOG_NAME):
        start, record, end = _records(log)
        assert (start["record"], start["kind"], start["purpose"]) == ("export", "find", "the list, for the report")
        assert start["requested"] == {"disk": "fat", "volume": "0", "search": {"pattern": "*"}, "rows": len(rows)}
        assert record["hashes"]["sha384"] == out["sha384"] and end["status"] == "done"


async def test_the_filters_are_cdexp_finds_and_fields_are_the_columns(call, fat, root, monkeypatch):
    search = {"deleted": "only", "kind": ["file"], "fields": ["size", "ref"]}
    out = await call("cdexp_export_find", search=search, purpose="test", name="gone.csv", **fat)
    found = await call("cdexp_find", limit=5000, **search, **fat)
    rows = _rows(srv.Path(out["file"]))
    assert [(r["path"], r["size"], r["ref"]) for r in rows] == [(e["path"], str(e["size"]), str(e["ref"] or "")) for e in found["entries"]] and rows
    assert out["columns"] == ["path", "size", "deleted", "local_times", "ref"] and "ignored" not in out
    typed = await call("cdexp_export_find", search={"pattern": "*.*", "types": True, "fields": ["size"]}, purpose="test", **fat)
    assert {"file_type", "type_mismatch"} <= set(typed["columns"])

    async def one(*_, **__):
        return [{"path": "/a.jpg", "kind": "file", "size": 1, "file_type": "text", "type_mismatch": True}], False, True
    monkeypatch.setattr(srv, "_select", one)
    odd = await call("cdexp_export_find", search={"type_mismatch": True, "fields": ["size"]}, purpose="test", folder="odd", **fat)
    assert odd["columns"] == ["path", "size", "file_type", "type_mismatch"]


async def test_a_search_that_is_cut_off_makes_no_file(call, fat, root, monkeypatch):
    real = srv.client.get

    async def get(*segments, **more):
        rows, headers = await real(*segments, **more)
        return rows, {**headers, "X-Cdexp-Truncated": "1"} if segments[-1] == "find" else headers
    monkeypatch.setattr(srv.client, "get", get)
    with pytest.raises(ToolFailed, match="no file was made.*Narrow"):
        await call("cdexp_export_find", search={}, purpose="test", **fat)
    assert not list(root.rglob("*"))


async def test_what_cdexp_find_warns_of_is_in_the_answer_and_the_log(call, fat, root, monkeypatch):
    real = srv.client.get

    async def get(*segments, **more):
        rows, headers = await real(*segments, **more)
        return rows, {**headers, srv.UNREAD_HEADER: "1", "X-Cdexp-Note": "a%20folder%20was%20not%20read"} if segments[-1] == "find" else headers
    monkeypatch.setattr(srv.client, "get", get)

    async def calls(*_):
        return {"next_calls": [{"tool": "cdexp_ls"}]}
    monkeypatch.setattr(srv, "_next_calls", calls)  # a call to go on with is no note on the list
    out = await call("cdexp_export_find", search={}, purpose="test", folder="n", **fat)
    assert "next_calls" not in out["search_notes"]
    assert out["search_notes"]["not_read"] is True and out["search_notes"]["note"] == "a folder was not read"
    assert not {"_untrusted", "matched", "incomplete"} & set(out["search_notes"])
    start, record, _ = _records(root / "n" / export.LOG_NAME)
    assert start["search_notes"] == record["search_notes"] == out["search_notes"]


async def test_what_is_refused_makes_nothing(call, fat, root, monkeypatch):
    for more, why in (({"search": {"patern": "*"}}, "patern"), ({"search": {"disk": "x"}}, "disk"), ({"search": {"deleted": "maybe"}}, "deleted"),
                      ({"search": {}, "name": "a.txt"}, "end in .csv"), ({"search": {}, "folder": "../out"}, "folder"),
                      ({"search": {}, "name": "../a.csv"}, "plain file name")):
        with pytest.raises(ToolFailed, match=why):
            await call("cdexp_export_find", purpose="test", **more, **fat)
    assert not [p for p in root.rglob("*") if p.is_file()]
    monkeypatch.delenv(export.ROOT_ENV)
    with pytest.raises(ToolFailed, match="export is off.*CDEXP_MCP_EXPORT_ROOT"):
        await call("cdexp_export_find", search={}, purpose="test", **fat)


async def test_a_search_that_takes_too_long_makes_nothing(call, fat, root, monkeypatch):
    async def slow(**_):
        await srv.asyncio.sleep(30)
    monkeypatch.setattr(srv, "_find", slow)
    with pytest.raises(ToolFailed, match="did not end within max_seconds .1 s."):
        await call("cdexp_export_find", search={}, purpose="test", max_seconds=1, **fat)
    assert not list(root.rglob("*"))


async def _csv(rows, fields=None):
    shaped, columns = srv._find_rows(rows, fields)
    data = b"".join([piece async for piece in srv._find_csv(shaped, columns)])
    return data, list(csv.DictReader(io.StringIO(data.decode(), newline="")))


async def test_cells_are_exact_and_no_formula():
    names = ["=1+1", "+a", "-b", "@c", "\tt", "\rr", "'q", 'a "b", c', "two\r\nlines", "plain", "\udce9x"]
    data, rows = await _csv([{"path": n, "kind": "file", "size": 0, "deleted": False, "ref": 2**60, "streams": {"s": 1}} for n in names])
    assert [r["path"] for r in rows] == ["'" + n for n in names[:7]] + names[7:10] + ["\\udce9x"]
    assert {(r["size"], r["deleted"], r["ref"], r["streams"]) for r in rows} == {("0", "false", str(2**60), '{"s": 1}')}
    assert data.count(b"\r\n") == len(names) + 2  # the header, each line, and the one inside a name


async def test_numbers_and_empty_values_are_as_they_are():
    _, rows = await _csv([{"path": "/a", "size": -5, "streams": {}}, {"path": "/b", "size": 1, "streams": {"\u00e9": 2}}])
    assert [(r["size"], r["streams"]) for r in rows] == [("-5", ""), ("1", '{"\u00e9": 2}')]


async def test_a_name_that_hides_characters_has_its_escaped_form_beside_it():
    _, rows = await _csv([{"path": "/a\u202egpj.exe"}, {"path": "/b"}])
    assert rows[0]["path"] == "/a\u202egpj.exe" and rows[0]["path_display"] == srv._display_of("/a\u202egpj.exe") and rows[1]["path_display"] == ""
    assert "path_display" not in (await _csv([{"path": "/b"}]))[1][0]
    assert (await _csv([{"path": "/a\u202e", "size": 1}], ["size"]))[1][0]["path_display"]


async def test_the_columns_are_the_fields_that_some_entry_has():
    rows = [{"path": "/a", "parent_path": "/", "name": "a", "link": None, "streams": {}, "carved": "", "local_times": False},
            {"path": "/b", "parent_path": "/", "name": "b", "link": "/a", "streams": {}, "carved": "", "stream": "s"}]
    _, columns = srv._find_rows(rows, None)
    assert columns == ["path", "stream", "kind", "size", "deleted", "mtime", "btime", "ctime", "atime", "name", "link"]
    assert srv._find_rows(rows, ["link", "parent_path"])[1] == ["path", "stream", "link", "parent_path"]
    assert srv._find_rows([], None)[1] == [c for c in srv.FIND_CSV_FIRST if c in srv.FIND_CSV_ALWAYS]


async def test_nothing_found_is_a_file_with_its_header_only(call, fat, root):
    out = await call("cdexp_export_find", search={"pattern": "no such name"}, purpose="test", **fat)
    assert out["rows"] == out["csv_rows"] == 0 and _rows(srv.Path(out["file"])) == [] and srv.Path(out["file"]).read_bytes().startswith(b"path,kind,")


async def test_more_than_one_piece_is_one_file():
    data, rows = await _csv([{"path": f"/{i}"} for i in range(401)])
    assert [r["path"] for r in rows] == [f"/{i}" for i in range(401)] and data.count(b"path,") == 1


@pytest.mark.parametrize("matches, cut, on, offered", [(1000, False, True, True), (999, False, True, False), (1000, True, True, False),
                                                       (1000, False, False, False)])
async def test_a_long_list_offers_it_on_its_first_page(call, fat, root, monkeypatch, matches, cut, on, offered):
    async def many(*_, **__):
        return [{"path": f"/{i:04}", "name": f"{i:04}", "kind": "file", "size": 1} for i in range(matches)], cut, True
    monkeypatch.setattr(srv, "_select", many)
    if not on:
        monkeypatch.delenv(export.ROOT_ENV)
    assert ("save_all_note" in await call("cdexp_find", **fat)) is offered
    assert "save_all_note" not in await call("cdexp_find", offset=100, **fat)


async def test_hidden_text_is_hidden_in_the_file_too(call, fat, root, monkeypatch):
    path = (await call("cdexp_find", kind=["file"], limit=1, **fat))["entries"][0]["path"]
    monkeypatch.setattr(srv, "_window_scrubber", lambda: ((lambda before, data, after, quoted=None: data.replace(path.encode(), b"HIDDEN")), 8))
    out = await call("cdexp_export_find", search={"kind": ["file"]}, purpose="test", **fat)
    data = srv.Path(out["file"]).read_bytes()
    assert b"HIDDEN" in data and path.encode() + b"," not in data and out["scrub_note"] == srv.RESULTS_SCRUBBED_NOTE


async def test_its_text_fits_and_says_what_it_does():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_export_find")
    assert len(tool.description) < 1848 and "never a file's contents" in tool.description and tool.annotations.read_only_hint is False
