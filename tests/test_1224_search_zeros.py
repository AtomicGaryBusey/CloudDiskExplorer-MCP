"""A search that finds nothing in a file of nothing but zeros says so: there is no text to find in it now."""

from __future__ import annotations

import subprocess

import pytest
from conftest import CDEXP, _archive

import clouddiskexplorer_mcp.server as srv

SIZE = 3 << 20  # more than one piece of a download


@pytest.fixture(scope="module")
def blank(cdexp_env, tmp_path_factory):
    files = {"z/blank.bin": bytes(SIZE), "z/blank2.bin": bytes(700), "z/first.bin": b"x" + bytes(SIZE),
             "z/last.bin": bytes(SIZE) + b"x", "z/empty.bin": b"", "z/text.txt": b"some words\n"}
    image = _archive(tmp_path_factory.mktemp("blank") / "blank.tar", {k: (v, 1339009491) for k, v in files.items()})
    subprocess.run([str(CDEXP), "add", "blankfiles", str(image)], env=cdexp_env, check=True, capture_output=True)
    yield {"disk": "blankfiles", "volume": "0"}
    subprocess.run([str(CDEXP), "remove", "blankfiles"], env=cdexp_env, capture_output=True)


@pytest.mark.parametrize("name, said", [("blank.bin", True), ("blank2.bin", True), ("first.bin", False), ("last.bin", False),
                                        ("empty.bin", False), ("text.txt", False)])
@pytest.mark.parametrize("more", [{}, {"count_only": True}])
async def test_one_file(call, blank, name, said, more):
    await call("cdexp_index_volume", **blank, wait_seconds=60)
    out = await call("cdexp_search_file", **blank, path=f"/z/{name}", pattern="nobody", **more)
    assert (out.get("data_is"), out.get("data_is_note")) == (("only_zeros", srv.SEARCHED_ZEROS_NOTE) if said else (None, None))


async def test_what_was_found_or_not_read_is_not_said_to_be_blank(call, blank):
    await call("cdexp_index_volume", **blank, wait_seconds=60)
    found = await call("cdexp_search_file", **blank, path="/z/blank2.bin", pattern="\\x00{4}", regex=True, max_matches=1)
    assert found["matches"] and "data_is" not in found
    # What was read of it is, and the note goes by scanned_bytes.
    part = await call("cdexp_search_file", **blank, path="/z/last.bin", pattern="nobody", scan_max_bytes=4096)
    assert part["data_is"] == "only_zeros" and part["scanned_bytes"] == 4096 and part["stopped"] == "scan_max_bytes"
    assert "scanned_bytes" in srv.SEARCHED_ZEROS_NOTE


async def test_many_files(call, blank):
    await call("cdexp_index_volume", **blank, wait_seconds=60)
    out = await call("cdexp_search_files", **blank, pattern="words")
    assert out["matches"] == 1 and out["only_zeros_files"] == 2 and srv.SEARCHED_ZEROS_FILES_NOTE in out["notes"]
    out = await call("cdexp_search_files", **blank, pattern="words", name="*.txt")
    assert "only_zeros_files" not in out and srv.SEARCHED_ZEROS_FILES_NOTE not in out.get("notes", [])
    found = await call("cdexp_search_files", **blank, pattern="\\x00{4}", regex=True, name="blank2.bin", max_matches=1)
    assert found["matches"] == 1 and "only_zeros_files" not in found


async def test_a_file_taken_off_a_full_page_is_not_counted(call, blank, monkeypatch):
    await call("cdexp_index_volume", **blank, wait_seconds=60)

    async def cut(*_a, **_kw):
        return 10, False, "read_error", [], {"utf16": True, "only_zeros": True, "read_error": "read_failed"}
    monkeypatch.setattr(srv, "_search_stream", cut)
    whole = await call("cdexp_search_files", **blank, pattern="n.body", regex=True)
    assert whole["only_zeros_files"] == whole["utf16_files_without_matches"] == whole["files_scanned"] == 6
    monkeypatch.setattr(srv, "PAGE_BUDGET", 4200)
    page = await call("cdexp_search_files", **blank, pattern="n.body", regex=True)
    assert page["stopped"] == "page_budget" and 0 < page["files_scanned"] < 6
    assert page["only_zeros_files"] == page["utf16_files_without_matches"] == page["files_scanned"] == page["next_offset"]
