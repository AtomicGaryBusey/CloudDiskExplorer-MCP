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


@pytest.mark.parametrize("matches, cut, on, pages, search, offered", [
    (1000, False, True, False, {}, True), (999, False, True, True, {}, False), (1000, False, False, True, {}, False),
    (1000, True, True, False, {}, False), (1000, True, True, True, {}, True), (1000, True, True, True, {"types": True}, False),
    (1000, True, True, True, {"type_mismatch": True}, False), (1000, True, True, True, {"with_": ["short-name"]}, False),
    (1000, False, True, True, {"types": True}, True)])
async def test_a_long_list_offers_it_on_its_first_page(call, fat, root, monkeypatch, matches, cut, on, pages, search, offered):
    async def many(*_, **__):
        return [{"path": f"/{i:04}", "name": f"{i:04}", "kind": "file", "size": 1} for i in range(matches)], cut, True

    async def nothing(*_):
        return None
    real = srv._features

    async def having():
        return [f for f in await real() or [] if f != srv.FIND_PAGES_FEATURE] + ([srv.FIND_PAGES_FEATURE] if pages else [])
    monkeypatch.setattr(srv, "_select", many)
    monkeypatch.setattr(srv, "_find_with", nothing)
    monkeypatch.setattr(srv, "_features", having)
    if not on:
        monkeypatch.delenv(export.ROOT_ENV)
    assert ("save_all_note" in await call("cdexp_find", **search, **fat)) is offered
    assert "save_all_note" not in await call("cdexp_find", offset=100, **search, **fat)


async def test_hidden_text_is_hidden_in_the_file_too(call, fat, root, monkeypatch):
    path = (await call("cdexp_find", kind=["file"], limit=1, **fat))["entries"][0]["path"]
    monkeypatch.setattr(srv, "_window_scrubber", lambda: ((lambda before, data, after, quoted=None: data.replace(path.encode(), b"HIDDEN")), 8))
    out = await call("cdexp_export_find", search={"kind": ["file"]}, purpose="test", **fat)
    data = srv.Path(out["file"]).read_bytes()
    assert b"HIDDEN" in data and path.encode() + b"," not in data and out["scrub_note"] == srv.RESULTS_SCRUBBED_NOTE


async def test_its_text_fits_and_says_what_it_does():
    tool = next(t for t in await srv.mcp.list_tools() if t.name == "cdexp_export_find")
    assert len(tool.description) < 1848 and "never a file's contents" in tool.description and tool.annotations.read_only_hint is False


def _paged(monkeypatch, total, builds=("b1",), declared=True, refused=False, note=None, stuck=False):
    """cdexp's find over total made-up matches, in pages where it declares them; the parameters of each request."""
    asked = []
    real, features = srv.client.get, srv._features

    async def get(*segments, params=None):
        if segments[-1] != "find":
            return await real(*segments, params=params)
        asked.append(params)
        if refused and ("limit" in params or refused == "always"):
            raise srv.CdexpApiError(400, "bad_request", "limit is not for a search that reads files' contents (type, type_mismatch)")
        build = builds[min(len(asked), len(builds)) - 1]
        if params.get("index_build", build) != build:
            raise srv.CdexpApiError(409, "index_changed", "the volume's index was built again since")
        at, most = params.get("offset", 0), params.get("limit", 5000)
        rows = [] if stuck and at else [{"path": f"/{i:06}", "name": f"{i:06}", "kind": "file", "size": i} for i in range(at, min(at + most, total))]
        return rows, {**({"X-Cdexp-Truncated": "1"} if at + most < total else {}), **({"X-Cdexp-Index-Build": build} if build else {}),
                      **({"X-Cdexp-Note": note} if note and not at else {})}

    async def having():
        return [f for f in await features() or [] if f != srv.FIND_PAGES_FEATURE] + ([srv.FIND_PAGES_FEATURE] if declared else [])
    monkeypatch.setattr(srv.client, "get", get)
    monkeypatch.setattr(srv, "_features", having)
    return asked


async def test_a_long_list_is_read_in_pages_of_one_build(call, fat, root, monkeypatch):
    asked = _paged(monkeypatch, 45_000, note="a%20first%20page%27s%20note")
    out = await call("cdexp_export_find", search={}, purpose="test", **fat)
    rows = _rows(srv.Path(out["file"]))
    assert out["rows"] == out["csv_rows"] == 45_000 and [r["path"] for r in rows] == [f"/{i:06}" for i in range(45_000)]
    assert [(p.get("limit"), p.get("offset"), p.get("index_build")) for p in asked[:3]] == [
        (20_000, None, None), (20_000, 20_000, "b1"), (20_000, 40_000, "b1")] and len(asked) == 3
    assert out["search_notes"]["note"] == "a first page's note"


async def test_an_index_built_again_between_two_pages_makes_no_file(call, fat, root, monkeypatch):
    _paged(monkeypatch, 45_000, builds=("b1", "b2"))
    with pytest.raises(ToolFailed, match="built again while its matches were read, so no file was made"):
        await call("cdexp_export_find", search={}, purpose="test", **fat)
    assert not list(root.rglob("*"))


@pytest.mark.parametrize("more, why", [({"declared": False}, "more than 5000"), ({"refused": True}, "more than 5000"), ({"builds": (None,)}, "not everything"),
                                       ({"stuck": True}, "not everything"), ({"refused": "always"}, "limit is not for")])
async def test_a_list_that_cannot_be_read_whole_makes_no_file(call, fat, root, monkeypatch, more, why):
    asked = _paged(monkeypatch, 45_000, **more)
    with pytest.raises(ToolFailed, match=why):
        await call("cdexp_export_find", search={}, purpose="test", **fat)
    assert not list(root.rglob("*")) and len(asked) <= 2


@pytest.mark.parametrize("at, status", [(1, 500), (2, 400)])
async def test_an_error_that_is_no_refusal_of_pages_is_given_as_it_is(call, fat, root, monkeypatch, at, status):
    asked, given = _paged(monkeypatch, 45_000), srv.client.get

    async def get(*segments, params=None):
        answer = await given(*segments, params=params)
        if segments[-1] == "find" and len(asked) == at:
            raise srv.CdexpApiError(status, "odd", "this page failed")
        return answer
    monkeypatch.setattr(srv.client, "get", get)
    with pytest.raises(ToolFailed, match="this page failed"):
        await call("cdexp_export_find", search={}, purpose="test", **fat)
    assert len(asked) == at and not list(root.rglob("*"))


async def test_a_short_search_that_has_no_pages_is_saved(call, fat, root, monkeypatch):
    asked = _paged(monkeypatch, 4000, refused=True)
    assert (await call("cdexp_export_find", search={}, purpose="test", **fat))["rows"] == 4000 and ["limit" in p for p in asked[:2]] == [True, False]


@pytest.mark.parametrize("total, saved", [(6, True), (7, False)])
async def test_what_is_held_has_an_end(call, fat, root, monkeypatch, total, saved):
    monkeypatch.setattr(srv, "FIND_PAGE_MOST", 2)
    monkeypatch.setattr(srv, "FIND_ALL_MAX", 6)
    asked = _paged(monkeypatch, total)
    if saved:
        assert (await call("cdexp_export_find", search={}, purpose="test", **fat))["rows"] == total
    else:  # also where some of what was read is left out here
        with pytest.raises(ToolFailed, match="too many for one list, so no file was made") as said:
            await call("cdexp_export_find", search={"noise": "exclude"}, purpose="test", **fat)
        assert "5000" not in str(said.value)
    assert len(asked) == 3


async def test_cdexp_find_itself_asks_for_no_pages(call, fat, root, monkeypatch):
    asked = _paged(monkeypatch, 6000)
    first = await call("cdexp_find", **fat)
    assert first["incomplete"] is True and first["matched"] == 5000 and "limit" not in asked[0]
    assert first["save_all_note"] == srv.FIND_SAVE_NOTE


async def test_real_pages_join_without_a_gap(call, fat, root, monkeypatch):
    if srv.FIND_PAGES_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp gives no pages")
    whole = [e["path"] for e in (await call("cdexp_find", limit=5000, fields=["size"], **fat))["entries"]]
    monkeypatch.setattr(srv, "FIND_PAGE_MOST", 3)
    out = await call("cdexp_export_find", search={}, purpose="test", **fat)
    assert [r["path"] for r in _rows(srv.Path(out["file"]))] == whole and len(whole) > 6
    typed = await call("cdexp_export_find", search={"types": True}, purpose="test", folder="typed", **fat)
    assert typed["rows"] == len(whole)
